"""One trusted grant per operation. No Slack data in the replay ledger."""

import fcntl
import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(req, files):
    body = [req, {k: sha(v) for k, v in files.items()}]
    return sha(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


@contextmanager
def locked(root):
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    with (root / "device.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def attachments(root, names):
    if len(names) > 4 or len(set(names)) != len(names):
        raise ValueError()
    result = {}
    for name in names:
        if not re.fullmatch(
            r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}\.(html|pdf|md|txt|png)", name
        ):
            raise ValueError()
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError()
            data = f.read(8 * 1024**2 + 1)
            if not 0 < len(data) <= 8 * 1024**2:
                raise ValueError()
            result[name] = data
    return result


def durable(path, value):
    with path.open("x") as out:
        out.write(value)
        out.flush()
        os.fsync(out)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def check_expiry(grant):
    if "expires_at" in grant:
        end = grant["expires_at"]
        return type(end) is int and end > time.time()
    return True


def confirmed(done, fingerprint, ui=None, source=None):
    result = {"status": "confirmed"}
    path = done.with_suffix(".receipt")
    if ui is None:
        result["replayed"] = True
        if path.is_file():
            try:
                saved = json.loads(path.read_text())
                if saved["digest"] == fingerprint:
                    result.update({k: saved[k] for k in ("message_ts", "permalink")})
                    if saved.get("broadcast_confirmed") is True:
                        result["broadcast_confirmed"] = True
            except (ValueError, KeyError, TypeError, OSError):
                pass
    else:
        result["evidence"] = source
        observed = getattr(ui, "receipt", None)
        if isinstance(observed, dict):
            result.update({k: observed[k] for k in ("message_ts", "permalink")})
            if observed.get("broadcast_confirmed") is True:
                result["broadcast_confirmed"] = True
            if not path.exists():
                durable(path, json.dumps(dict(result, digest=fingerprint)))
        durable(done, fingerprint)
    return result


def execute(req, grant, root, state, ui):
    def reject(reason):
        return {"status": "not_submitted", "reason": reason}

    if not grant:
        return reject("approval_required")
    uncertain = False
    try:
        with locked(state):
            token = sha(grant["id"].encode())
            if not grant["id"].strip():
                return reject("invalid_request_or_grant")
            if not req["text"].strip() or (
                "native" not in req
                and re.search(r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w", req["text"])
            ):
                return reject("plain_text_only")
            try:
                files = attachments(root, req.get("files", []))
            except (OSError, ValueError):
                return reject("attachment_unavailable")
            fingerprint = digest(req, files)
            if fingerprint != grant["digest"]:
                return reject("approval_mismatch")
            pending = state / (token + ".pending")
            done = state / (token + ".done")
            if pending.exists() or done.exists():
                uncertain = True
                if (
                    pending.exists()
                    and pending.read_text().partition(":")[0] != fingerprint
                ):
                    return reject("grant_id_conflict")
                if (
                    pending.exists()
                    and pending.read_text().partition(":")[0] == fingerprint
                    and done.exists()
                    and done.read_text() == fingerprint
                ):
                    return confirmed(done, fingerprint)
                return {"status": "unknown", "reason": "reconcile_before_retry"}
            if not check_expiry(grant):
                return reject("approval_expired")

            def reserve_repair():
                ui.issue = "recovery_pending"
                if any(
                    not p.with_suffix(".done").exists() for p in state.glob("*.pending")
                ):
                    raise ValueError()
                ui.issue = "approval_expired"
                if not check_expiry(grant):
                    raise ValueError()
                ui.issue = "recovery_already_attempted"
                durable(pending.with_suffix(".repair"), fingerprint)
                ui.issue = "session_recovery_failed"

            if grant["profile"].get("repair_session") is True:
                ui.reserve_repair = reserve_repair
            start = time.monotonic_ns()
            if not ui.prepare(req, grant["profile"], files):
                return reject("preflight_failed_check_draft")
            if req.get("reply_broadcast"):
                if not check_expiry(grant):
                    return reject("approval_expired_check_draft")
                ui.issue = "broadcast_setup_failed_check_draft"
                ui.enable_broadcast()
                ui.ready()
                ui.issue = None
            if not check_expiry(grant):
                return reject("approval_expired_check_draft")
            stamp = time.time_ns() // 1000
            durable(pending, f"{fingerprint}:{stamp}")
            uncertain = True
            ui.started_us = ui.native_since = stamp
            ready = time.monotonic_ns()
            ui.deadline = grant.get("expires_at")
            ui.submit()
            sent = time.monotonic_ns()
            verified = ui.verify()
            end = time.monotonic_ns()
            timing = {
                "prepare": (ready - start) // 1000000,
                "submit": (sent - ready) // 1000000,
                "verify": (end - sent) // 1000000,
            }
            outcome = (
                confirmed(done, fingerprint, ui, "native_ui")
                if verified
                else {"status": "unknown", "reason": "reconcile_before_retry"}
            )
            return outcome | {"timing_ms": timing}
    except BlockingIOError:
        if not uncertain:
            return reject("device_busy")
    except Exception:  # noqa: BLE001 — transport failures must never expose a draft or invite retry
        if not uncertain:
            return reject(getattr(ui, "issue", None) or "preflight_failed_check_draft")
    return {"status": "unknown", "reason": "reconcile_before_retry"}


def reconcile(req, grant, root, state, ui):
    """Read back one already-pending submission; never prepares or submits."""

    def reject(reason):
        return {"status": "reconcile_unavailable", "reason": reason}

    unknown = {"status": "unknown", "reason": "reconcile_before_retry"}
    if not grant:
        return reject("approval_required")
    try:
        with locked(state):
            if not grant["id"].strip():
                return reject("invalid_request_or_grant")
            if not req["text"].strip() or (
                "native" not in req
                and re.search(r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w", req["text"])
            ):
                return reject("plain_text_only")
            fingerprint = digest(req, attachments(root, req.get("files", [])))
            if fingerprint != grant["digest"]:
                return reject("approval_mismatch")
            token = sha(grant["id"].encode())
            pending = state / (token + ".pending")
            done = state / (token + ".done")
            if not pending.exists():
                return reject("no_pending_submission")
            if pending.read_text().partition(":")[0] != fingerprint:
                return reject("grant_id_conflict")
            if done.exists():
                if done.read_text() == fingerprint:
                    return confirmed(done, fingerprint)
                return unknown
            stamp = pending.read_text().partition(":")[2]
            ui.started_us = ui.native_since = (
                int(stamp) if re.fullmatch(r"[1-9][0-9]{15}", stamp) else None
            )
            if ui.reconcile(req, grant["profile"]):
                return confirmed(done, fingerprint, ui, "native_ui_reconcile")
    except BlockingIOError:
        return reject("device_busy")
    except Exception:  # noqa: BLE001 — never leak message text or invite a resend
        if "fingerprint" not in locals():
            return reject("reconcile_preflight_failed")
    return unknown
