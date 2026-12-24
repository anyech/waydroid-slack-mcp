"""One trusted grant per operation. No Slack data in the replay ledger."""

import fcntl
import hashlib
import json
import os
import re
import stat
import time
import tempfile

from .scheduling import plan, schedule
from contextlib import contextmanager


def message_reference(url, *, allow_reply=False):
    """Return the exact linked message, never substitute its thread root."""
    if not isinstance(url, str):
        raise ValueError("invalid_permalink")
    match = re.fullmatch(
        r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CDG][A-Z0-9]{7,})/"
        r"p([0-9]{10})([0-9]{6})(?:\?thread_ts=([0-9]{10}\.[0-9]{6})&cid=\2)?", url)
    if not match:
        raise ValueError("invalid_permalink")
    host, channel, sec, sub, root = match.groups()
    stamp = sec + "." + sub
    if root and (root > stamp or (root != stamp and not allow_reply)):
        raise ValueError("invalid_thread_target")
    return host, channel, stamp


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(req, files):
    body = [req, {k: sha(v) for k, v in files.items()}]
    return sha(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())


class ExpiredBeforeFirstGesture(ValueError):
    """The final approval check stopped the first possible submit gesture."""


class DeviceBusy(BlockingIOError):
    """The shared Waydroid lease is already held."""


class DumpFailure(Exception):
    def __init__(self, error):
        super().__init__("ui_dump_failed")
        message = (error.stderr or b"")[:4096].lower()
        self.code = error.returncode
        self.category = next((kind for token, kind in (
            (b"permission denied","permission"), (b"unauthorized","unauthorized"),
            (b"device offline","offline"), (b"timed out","timeout"),
            (b"connection reset by peer","reset"), (b"broken pipe","pipe"))
            if token in message), "other")

    def detail(self, stage):
        return {"dump_failure": dict(stage=stage, category=self.category, exit_code=self.code)}


@contextmanager
def locked(root):
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    with (root / "device.lock").open("a") as lock:
        for attempt in range(4):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if attempt == 3:
                    raise DeviceBusy() from error
                time.sleep(0.1)
        yield


def validate_filename(name):
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}\.(html|pdf|md|txt|png)", name):
        raise ValueError()


def read_attachment(stream):
    limit = 8 * 1024**2
    data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError()
    return data


def stage_file(root, name, stream):
    """Publish a complete, private local attachment without replacing any entry."""
    validate_filename(name)
    data = read_attachment(stream)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o022:
        raise ValueError()
    with tempfile.NamedTemporaryFile(dir=root, prefix=".stage-") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
        os.link(out.name, root / name)
    return dict(status="staged_local", name=name, bytes=len(data), sha256=sha(data))


def attachments(root, names):
    if len(names) > 4 or len(set(names)) != len(names):
        raise ValueError()
    result = {}
    for name in names:
        validate_filename(name)
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError()
            result[name] = read_attachment(f)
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


def matching_completion(pending):
    """An empty or unrelated completion must not authorize session recovery."""
    done = pending.with_suffix(".done")
    try:
        if any(not stat.S_ISREG(path.lstat().st_mode) for path in (pending, done)):
            return False
        fingerprint, separator, stamp = pending.read_text().partition(":")
        if separator and not re.fullmatch(r"[1-9][0-9]{15}", stamp):
            return False
        return bool(fingerprint.strip()) and done.read_text() == fingerprint
    except (OSError, UnicodeError):
        return False


def check_expiry(grant):
    if "expires_at" in grant:
        end = grant["expires_at"]
        return type(end) is int and end > time.time()
    return True


def receipt_matches(receipt, req, profile):
    if not isinstance(receipt, dict):
        return False
    url = receipt.get("permalink")
    parent = req.get("thread_ts")
    try:
        host, channel, ts = message_reference(url, allow_reply=bool(parent))
    except ValueError:
        return False
    if (host != profile.get("host", host) or host != req.get("expected_host", host)
            or channel != req["channel_id"] or ts != receipt.get("message_ts")
            or ts != req.get("ts", ts)):
        return False
    # Legacy, unpinned receipts may lack the thread query string.
    if parent and ("host" in profile or "?" in url):
        if ts <= parent or not url.endswith(f"?thread_ts={parent}&cid={channel}"):
            return False
    return receipt.get("broadcast_confirmed", False) is req.get("reply_broadcast", False)


def confirmed(done, fingerprint, req, profile, ui=None, source=None):
    result = {"status": "confirmed"}
    conflict = {"status": "unknown", "reason": "receipt_conflict"}
    path = done.with_suffix(".receipt")
    saved = None
    if path.exists():
        try:
            saved = json.loads(path.read_text())
        except (ValueError, OSError):
            return conflict
        if not receipt_matches(saved, req, profile) or saved.get("digest") != fingerprint:
            return conflict
    if ui is None:
        result["replayed"] = True
        # Preserve provenance without implying a live check or inferring the
        # initial transport outcome from a later observation.
        if saved and saved.get("evidence") in ("native_ui", "native_ui_reconcile"):
            result["recorded_evidence"] = saved["evidence"]
        observed = saved
    else:
        result["evidence"] = source
        observed = getattr(ui, "receipt", None)
        if isinstance(observed, dict):
            if not receipt_matches(observed, req, profile):
                return conflict
        elif saved is not None:
            return conflict
    if isinstance(observed, dict):
        result.update({k: observed[k] for k in ("message_ts", "permalink")})
        if observed.get("broadcast_confirmed") is True:
            result["broadcast_confirmed"] = True
        if saved is not None:
            # The process may have died between durable receipt and done.
            if saved["permalink"] != observed["permalink"]:
                return conflict
        else:
            durable(path, json.dumps(dict(result, digest=fingerprint)))
    if ui is not None:
        durable(done, fingerprint)
    return result


def verification_detail(ui):
    stage = getattr(ui, "verify_stage", None)
    if type(stage) is str and stage in (
        "post_link", "post_row", "post_ambiguous", "post_not_visible",
        "reply_ambiguous", "reply_not_visible",
        "reopen", "parent_lookup", "thread_open", "reply_search", "reply_row",
        "reply_files", "reply_link", "cleanup", "broadcast_copy", "message_menu_opened_profile",
    ):
        hint = getattr(ui, "display_hint", None)
        if (stage in ("post_not_visible", "reply_not_visible") and type(hint) is str
                and hint in ("mention_display", "link_display", "line_endings")):
            return {"verify_stage": stage, "display_hint": hint}
        return {"verify_stage": stage}
    return {}


def execute(req, grant, root, state, ui):
    def reject(reason):
        return {"status": "not_submitted", "reason": reason}

    if not grant:
        return reject("approval_required")
    scheduled = "post_at" in req
    pending_schedule = {"status": "schedule_unknown", "reason": "inspect_schedule_do_not_retry"}
    canvas = "canvas_pin" in req
    draft = canvas or req.get("stage_draft") is True
    observed = "canvas_observed" if canvas else "draft_staged"
    draft_unknown = {"status": "draft_unknown", "reason": "inspect_composer_do_not_retry"}
    if canvas:
        draft_unknown = {"status":"canvas_unknown","reason":"inspect_canvas_do_not_retry"}
    stage = "prepare"
    uncertain = False
    try:
        with locked(state):
            token = sha(grant["id"].encode())
            if not grant["id"].strip():
                return reject("invalid_request_or_grant")
            if not req["text"].strip() or (
                "native" not in req and req.get("operation") not in ("patch", "delete_file")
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
                    if draft:
                        return {"status": observed, "replayed": True}
                    if scheduled:
                        return {"status": "scheduled", "post_at": req["post_at"], "replayed": True}
                    return confirmed(done, fingerprint, req, grant["profile"])
                if scheduled:
                    return pending_schedule
                if draft:
                    return draft_unknown
                return {"status": "unknown", "reason": "reconcile_before_retry"}
            if not check_expiry(grant):
                return reject("approval_expired")

            if scheduled:
                try:
                    profile = grant["profile"]
                    zone_args = {"timezone": profile["schedule_timezone"]} if "schedule_timezone" in profile else {}
                    if "schedule_date" in profile:
                        if not isinstance(profile["schedule_date"], str):
                            raise ValueError()
                        zone_args["calendar_date"] = profile["schedule_date"]
                        zone_args["allow_next_month"] = profile.get("schedule_next_month") is True
                    elif profile.get("schedule_tomorrow") is True:
                        zone_args["allow_tomorrow"] = True
                        if profile.get("schedule_next_month") is True:
                            zone_args["allow_next_month"] = True
                    plan(req["post_at"], time.time(), **zone_args)
                except ValueError:
                    return reject("unsupported_schedule_time")

            def reserve_repair():
                ui.issue = "recovery_pending"
                if any(
                    not matching_completion(p) for p in state.glob("*.pending")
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
            if draft:
                def reserve_draft():
                    nonlocal uncertain
                    if not check_expiry(grant):
                        raise ValueError()
                    durable(pending, fingerprint)
                    uncertain = True

                if canvas:
                    ui.deadline = grant.get("expires_at")
                ui.reserve_draft = reserve_draft
                if not ui.prepare(req, grant["profile"], files) or not uncertain:
                    return draft_unknown if uncertain else reject("preflight_failed_check_draft")
                durable(done, fingerprint)
                return {"status": observed, "evidence": "editor_only" if canvas else "composer_only"}
            if req.get("operation") in ("patch","delete_file"):
                ui.deadline = grant.get("expires_at")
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
            if scheduled:
                # UI preparation can consume the remaining booking window.
                # No long press has been attempted at this point.
                try:
                    plan(req["post_at"], time.time(), **zone_args)
                except ValueError:
                    return reject("schedule_window_elapsed_check_draft")
            stamp = time.time_ns() // 1000
            durable(pending, f"{fingerprint}:{stamp}")
            uncertain = True
            ui.started_us = ui.native_since = stamp
            stage = "submit"
            ready = time.monotonic_ns()
            ui.deadline = grant.get("expires_at")
            try:
                if scheduled:
                    if schedule(ui, req["post_at"], ui.deadline, **zone_args) is not True:
                        return pending_schedule
                    durable(done, fingerprint)
                    return {"status": "scheduled", "post_at": req["post_at"], "evidence": "native_schedule_banner"}
                ui.submit()
            except ExpiredBeforeFirstGesture:
                # This invocation owns the reservation and still holds the lock.
                pending.unlink()
                return reject("approval_expired_check_draft")
            sent = time.monotonic_ns()
            stage = "verify"
            verified = ui.verify()
            end = time.monotonic_ns()
            timing = {
                "prepare": (ready - start) // 1000000,
                "submit": (sent - ready) // 1000000,
                "verify": (end - sent) // 1000000,
            }
            outcome = (
                confirmed(done, fingerprint, req, grant["profile"], ui, "native_ui")
                if verified
                else {"status": "unknown", "reason": "reconcile_before_retry"}
            )
            return outcome | {"timing_ms": timing}
    except DumpFailure as error:
        if not uncertain:
            return reject("preflight_failed_check_draft") | error.detail(stage)
        if scheduled or draft:
            return (pending_schedule if scheduled else draft_unknown) | error.detail(stage)
        return ({"status":"unknown","reason":"reconcile_before_retry"}
                | verification_detail(ui) | error.detail(stage))
    except DeviceBusy:
        if not uncertain:
            return reject("device_busy")
    except Exception:  # noqa: BLE001 — transport failures must never expose a draft or invite retry
        if not uncertain:
            return reject(getattr(ui, "issue", None) or "preflight_failed_check_draft")
    if scheduled:
        return pending_schedule
    if draft:
        return draft_unknown
    return {"status": "unknown", "reason": "reconcile_before_retry"} | verification_detail(ui)


def reconcile(req, grant, root, state, ui, *, fresh_canvas=False, fresh_draft=False):
    """Read back one already-pending submission; never prepares or submits."""

    def reject(reason):
        return {"status": "reconcile_unavailable", "reason": reason}

    draft = req.get("stage_draft") is True
    unknown = ({"status": "draft_unknown", "reason": "inspect_composer_do_not_retry"}
               if draft else {"status": "unknown", "reason": "reconcile_before_retry"})
    canvas = "canvas_pin" in req
    if canvas:
        unknown = {"status":"canvas_unknown","reason":"inspect_canvas_do_not_retry"}
    if not grant:
        return reject("approval_required")
    try:
        with locked(state):
            if not grant["id"].strip():
                return reject("invalid_request_or_grant")
            if not req["text"].strip() or (
                "native" not in req and req.get("operation") not in ("patch", "delete_file")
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
            if canvas:
                recorded = done.exists()
                if recorded:
                    if done.read_text() != fingerprint:
                        return unknown
                    if not fresh_canvas:
                        return {"status":"canvas_observed","replayed":True}
                if ui.check_canvas(req, grant["profile"]) is not True:
                    return unknown
                if not recorded:
                    durable(done, fingerprint)
                return {"status":"canvas_observed","evidence":"editor_recheck"}
            if "post_at" in req:
                # .done means booked, never delivered. Only the separate receipt
                # represents a post observed in the target channel.
                if not done.exists() or done.read_text() != fingerprint:
                    return {"status": "schedule_unknown", "reason": "inspect_schedule_do_not_retry"}
                due = req["post_at"]
                if time.time() < due:
                    return reject("not_due")
                path = done.with_suffix(".receipt")
                replay = path.exists()
                if replay:
                    observed = json.loads(path.read_text())
                    if observed["digest"] != fingerprint:
                        return unknown
                else:
                    # fresh() uses a strict lower bound; delivery exactly at due is valid.
                    ui.started_us = ui.native_since = due * 1000000 - 1
                    if ui.reconcile(req, grant["profile"]) is not True:
                        return unknown
                    observed = ui.receipt
                ts = observed["message_ts"]
                url = observed["permalink"]
                # Check the native link on both initial observation and replay.
                # Scheduled posts cannot be replies to another message.
                host, channel, linked_ts = message_reference(url)
                if (channel != req["channel_id"] or linked_ts != ts
                        or grant["profile"].get("host", host) != host):
                    return unknown
                delay = int(ts.replace(".", "")) - due * 1000000
                if delay < 0:
                    return unknown
                result = dict(status="confirmed", evidence="native_ui_reconcile",
                              post_at=due, message_ts=ts, permalink=url, delay_us=delay)
                if replay:
                    # Do not repair contradictory stored evidence by recomputing it.
                    if any(type(observed.get(k)) is not type(v) or observed[k] != v
                           for k, v in result.items()):
                        return {"status": "unknown", "reason": "receipt_conflict"}
                    result["recorded_evidence"] = result.pop("evidence")
                else:
                    durable(path, json.dumps(dict(result, digest=fingerprint)))
                return dict(result, replayed=replay)
            recorded = done.exists()
            if recorded:
                if done.read_text() != fingerprint:
                    return unknown
                if not draft:
                    return confirmed(done, fingerprint, req, grant["profile"])
                if not fresh_draft:
                    return {"status": "draft_staged", "replayed": True}
            if draft:
                if ui.check_draft(req, grant["profile"]) is not True:
                    return unknown
                if not recorded:
                    durable(done, fingerprint)
                return {"status": "draft_staged", "evidence": "composer_recheck"}
            stamp = pending.read_text().partition(":")[2]
            ui.started_us = ui.native_since = (
                int(stamp) if re.fullmatch(r"[1-9][0-9]{15}", stamp) else None
            )
            if ui.reconcile(req, grant["profile"]):
                return confirmed(done, fingerprint, req, grant["profile"], ui, "native_ui_reconcile")
    except DumpFailure as error:
        return unknown | verification_detail(ui) | error.detail("reconcile")
    except DeviceBusy:
        return reject("device_busy")
    except Exception:  # noqa: BLE001 — never leak message text or invite a resend
        if "fingerprint" not in locals():
            return reject("reconcile_preflight_failed")
    return unknown | verification_detail(ui)


class CreationNotDispatched(ValueError):
    """The adapter stopped before issuing any Create gesture."""


def create_channel_once(req, grant, state, ui):
    """A native click is not proof of creation. Never replay an attempted click."""
    def reject(reason):
        return dict(status="not_submitted", reason=reason)

    unknown = dict(status="creation_unknown", reason="inspect_workspace_do_not_retry")
    attempted = False
    try:
        if (grant["profile"].get("mode") != "create_channel" or not grant["id"].strip()
                or req["operation"] != "create_channel" or "expires_at" not in grant):
            return reject("invalid_request_or_grant")
        fingerprint = digest(req, {})
        if fingerprint != grant["digest"]:
            return reject("approval_mismatch")
        with locked(state):
            token = sha(grant["id"].encode())
            pending = state / (token + ".pending")
            if pending.exists():
                if pending.read_text().partition(":")[0] != fingerprint:
                    return reject("grant_id_conflict")
                return unknown
            if pending.with_suffix(".done").exists():
                return reject("grant_id_conflict")
            if not check_expiry(grant):
                return reject("approval_expired")
            # A new grant ID or a visibility change cannot resolve an
            # uncertain attempt at the same workspace/name.
            target_key = digest({"operation":"create_channel", "workspace":req["workspace"].casefold(),
                                 "name":req["name"]}, {})
            guard = state / (target_key + ".channel-attempt")
            if guard.exists():
                return dict(status="creation_unknown", reason="channel_attempt_pending")
            ui.prepare(req)
            if not check_expiry(grant):
                return reject("approval_expired_inspect_form")
            attempted = True
            durable(guard, token)
            durable(pending, f"{fingerprint}:{time.time_ns() // 1000}")
            try:
                ui.submit(grant["expires_at"])
            except CreationNotDispatched:
                # Both reservations are ours and the ledger lock is still held.
                pending.unlink()
                guard.unlink()
                return reject("preflight_failed_inspect_form")
    except DeviceBusy:
        if not attempted:
            return reject("device_busy")
    except Exception:
        if not attempted:
            return reject("preflight_failed_inspect_form")
    return unknown


def inspect_channel_attempt(req, grant, state, host, observe):
    """Check an open candidate against an attempted operation. Never release the replay guard."""
    def reject(reason):
        return dict(status="reconcile_unavailable", reason=reason)

    try:
        if (grant["profile"].get("mode") != "create_channel" or not grant["id"].strip()
                or req["operation"] != "create_channel"
                or not re.fullmatch(r"[a-z0-9-]+(?:\.enterprise)?\.slack\.com", host)):
            return reject("invalid_request_or_grant")
        fingerprint = digest(req, {})
        if fingerprint != grant["digest"]:
            return reject("approval_mismatch")
        with locked(state):
            pending = state / (sha(grant["id"].encode()) + ".pending")
            if not pending.exists():
                return reject("no_pending_submission")
            stored, _, stamp = pending.read_text().partition(":")
            if stored != fingerprint or not re.fullmatch(r"[1-9][0-9]{15}", stamp):
                return reject("invalid_pending_record")
            observed = observe(req, host)
            channel = observed["channel_id"]
            if (not re.fullmatch(r"[CG][A-Z0-9]{7,}", channel)
                    or observed["channel_link"] != f"https://{host}/archives/{channel}"):
                return reject("channel_unverified")
            private = observed.get("observed_private") is True
            if private and req["is_private"] is not True:
                return reject("visibility_mismatch")
            return dict(status="channel_observed", channel_id=channel,
                        channel_link=observed["channel_link"], creation_verified=False,
                        visibility_verified=private, retry_allowed=False)
    except DeviceBusy:
        return reject("device_busy")
    except Exception:
        return reject("channel_unverified")
