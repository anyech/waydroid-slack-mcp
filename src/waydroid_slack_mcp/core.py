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
    if len(names) > 1:
        raise ValueError()
    result = {}
    for name in names:
        if not re.fullmatch(r"[\w-][\w. -]{0,110}\.html", name):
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


def execute(req, grant, root, state, ui):
    def reject(reason):
        return {"status": "not_submitted", "reason": reason}

    if not grant:
        return reject("approval_required")
    uncertain = False
    acquired = False
    try:
        with locked(state):
            acquired = True
            if not isinstance(grant.get("id"), str) or not grant["id"].strip():
                return reject("invalid_request_or_grant")
            token = sha(grant["id"].encode())
            if (
                not req["text"].strip()
                or re.search(r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w", req["text"])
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
                if not pending.exists() or pending.read_text().partition(":")[0] != fingerprint:
                    return reject("grant_id_conflict")
                if done.exists() and done.read_text() == fingerprint:
                    return {"status": "confirmed", "replayed": True}
                return {"status": "unknown", "reason": "delivery_unverified"}
            if not ui.prepare(req, grant["profile"], files):
                return reject("preflight_failed_check_draft")
            ui.started_us = time.time_ns() // 1000
            durable(pending, f"{fingerprint}:{ui.started_us}")
            uncertain = True
            ui.submit()
            if ui.verify():
                durable(done, fingerprint)
                return {"status": "confirmed", "evidence": "native_ui"}
    except Exception:  # noqa: BLE001 — transport failures must never expose a draft or invite retry
        if not acquired:
            return reject("device_lock_unavailable")
        if not uncertain:
            return reject("preflight_failed_check_draft")
    return {"status": "unknown", "reason": "delivery_unverified"}


def reconcile(req, grant, root, state, ui):
    """Read back one already-pending submission; never prepares or submits."""

    def reject(reason):
        return {"status": "reconcile_unavailable", "reason": reason}

    unknown = {"status": "unknown", "reason": "delivery_unverified"}
    if not grant:
        return reject("approval_required")
    try:
        with locked(state):
            if (
                not req["text"].strip()
                or re.search(r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w", req["text"])
            ):
                return reject("plain_text_only")
            fingerprint = digest(req, attachments(root, req.get("files", [])))
            if fingerprint != grant["digest"]:
                return reject("approval_mismatch")
            if not isinstance(grant.get("id"), str) or not grant["id"].strip():
                return reject("invalid_request_or_grant")
            token = sha(grant["id"].encode())
            pending = state / (token + ".pending")
            done = state / (token + ".done")
            if not pending.exists():
                return reject("no_pending_submission")
            if pending.read_text().partition(":")[0] != fingerprint:
                return reject("grant_id_conflict")
            if done.exists():
                if done.read_text() == fingerprint:
                    return {"status": "confirmed", "replayed": True}
                return unknown
            stamp = pending.read_text().partition(":")[2]
            ui.started_us = int(stamp) if re.fullmatch(r"[1-9][0-9]{15}", stamp) else None
            if ui.reconcile(req, grant["profile"]):
                durable(done, fingerprint)
                return {"status": "confirmed", "evidence": "native_ui_reconcile"}
    except Exception:  # noqa: BLE001 — never leak message text or invite a resend
        if "fingerprint" not in locals():
            return reject("reconcile_preflight_failed")
    return unknown
