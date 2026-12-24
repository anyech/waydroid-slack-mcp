"""Offline comparison of normalized read traces. Never print captured data."""
import json
import sys
import re


class DuplicateMessage(Exception):
    pass


def _rows(trace):
    if trace["status"] != "ok" or trace["complete"] is not True:
        raise ValueError
    pages = trace["pages"]
    if not isinstance(pages, list) or not pages:
        raise ValueError
    expected = None
    seen = set()
    rows = {}
    for page in pages:
        if page["cursor"] != expected or expected in seen:
            raise ValueError
        seen.add(expected)
        expected = page["next_cursor"]
        if expected is not None and (not isinstance(expected, str) or not expected):
            raise ValueError
        if not isinstance(page["messages"], list):
            raise ValueError
        for row in page["messages"]:
            if not all(isinstance(row[k], str) and row[k] for k in ("channel", "ts", "author")):
                raise ValueError
            if not isinstance(row["text"], str):
                raise ValueError
            key = row["channel"], row["ts"]
            if key in rows:
                raise DuplicateMessage
            rows[key] = row
    if expected is not None:
        raise ValueError
    return rows


def compare(reference, candidate):
    denied = {"status": "denied"}
    if reference == denied:
        return "match" if candidate == denied else "access"
    try:
        original = _rows(reference)
    except (TypeError, KeyError, ValueError, DuplicateMessage):
        return "invalid_reference"
    if candidate == denied:
        return "access"
    if isinstance(candidate, dict) and candidate.get("complete") is False:
        return "partial"
    try:
        observed = _rows(candidate)
    except DuplicateMessage:
        return "duplicate"
    except (TypeError, KeyError, ValueError):
        return "invalid_candidate"
    if observed.keys() - original.keys():
        return "unexpected"
    if original.keys() - observed.keys():
        return "missing"
    if list(original) != list(observed):
        return "order"
    return "match" if original == observed else "content"


def _identity(row, field):
    m = re.fullmatch(
        r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})"
        r"/p([0-9]{10})([0-9]{6})(?:\?thread_ts=([0-9]{10}\.[0-9]{6})&cid=\2)?",
        row["permalink"])
    if not m or row[field] != m[3] + "." + m[4]:
        raise ValueError
    parent = m[5] if m[5] != row[field] else None
    if parent and parent > row[field]:
        raise ValueError
    return (m[1], m[2]), row[field], parent


def receipt_coverage(receipts, scans):
    """Check known native identities, never certify a complete history."""
    expected = {}
    origin = None
    try:
        if not isinstance(receipts, list) or not receipts:
            raise ValueError
        for ref in receipts:
            target, ts, parent = _identity(ref, "message_ts")
            if ref["status"] != "confirmed" or ts in expected or (expected and target != origin):
                raise ValueError
            origin = target
            expected[ts] = parent
    except (KeyError, TypeError, ValueError):
        return "invalid_reference"
    seen = set()
    try:
        if not isinstance(scans, list) or not scans:
            raise ValueError
        thread_root = None
        scope = scans[0]["scope"]
        if scope not in ("channel_viewports", "thread_viewports", "linked_channel_search_viewports"):
            raise ValueError
        for batch in scans:
            if (batch["scope"] != scope or batch["status"] != "ok"
                    or not isinstance(batch["pages"], list) or not batch["pages"]):
                raise ValueError
            if batch["gap_detected"] is not False:
                return "gap"
            if "parent" in batch:
                root = batch["parent"]
                target, root_ts, ancestor = _identity(root, "ts")
                if (scope != "thread_viewports" or target != origin or root["channel"] != origin[1]
                        or ancestor or root.get("thread_ts") not in (None, root_ts)):
                    raise ValueError
                if thread_root is not None and thread_root != root_ts:
                    return "parent"
                thread_root = root_ts
            for page in batch["pages"]:
                if not isinstance(page, list):
                    raise ValueError
                for row in page:
                    target, ts, parent = _identity(row, "ts")
                    if target != origin or row["channel"] != origin[1]:
                        raise ValueError
                    if scope == "thread_viewports":
                        if not parent:
                            raise ValueError
                        if thread_root is not None and parent != thread_root:
                            return "parent"
                        thread_root = parent
                    if row.get("thread_ts") != parent or (ts in expected and expected[ts] != parent):
                        return "parent"
                    if scope == "channel_viewports" and row.get("broadcast", False) is not bool(parent):
                        return "broadcast"
                    if ts in seen:
                        return "duplicate"
                    seen.add(ts)
    except (KeyError, TypeError, ValueError):
        return "invalid_candidate"
    return "missing" if expected.keys() - seen else "known_once"


def channel_traversal(receipts, scans):
    """Check linked batches down to a native boundary, not server completeness."""
    return _traversal(receipts, scans, thread=False)


def thread_traversal(receipts, scans):
    """Check forward handoffs from a verified parent; no end-of-thread claim."""
    return _traversal(receipts, scans, thread=True)


def _consistent_reply_counts(scans):
    # Per-batch verification can include filtered rows and a shared cursor
    # viewport. Only returned rows have already been deduplicated across calls.
    totals = set()
    returned = 0
    max_verified = 0
    for batch in scans:
        count = sum(map(len, batch["pages"]))
        returned += count
        if "reply_coverage" not in batch:
            continue  # Old traces have no native count evidence.
        info = batch["reply_coverage"]
        if not isinstance(info, dict) or "visible_total" not in info:
            return False
        verified, total = info.get("verified"), info["visible_total"]
        if type(verified) is not int or verified < count:
            return False
        max_verified = max(max_verified, verified)
        status = "unknown"
        if total is not None:
            if type(total) is not int or total < verified:
                return False
            totals.add(total)
            status = "count_matched" if verified == total else "partial"
        if info.get("status") != status:
            return False
    return not totals or (len(totals) == 1 and max(returned, max_verified) <= next(iter(totals)))


def _traversal(receipts, scans, *, thread):
    # A resumed scan can stop before appending its first page. Preserve
    # the cursor and all other checks, but never pass that as progress.
    stalled = (thread and isinstance(scans, list) and len(scans) >= 2
               and isinstance(scans[-1], dict) and scans[-1].get("pages") == []
               and scans[-1].get("stop") == "repeated_view")
    if stalled:
        scans = [*scans[:-1], dict(scans[-1], pages=[[]])]
    verdict = receipt_coverage(receipts, scans)
    if verdict != "known_once":
        return verdict
    expected = None
    seen = set()
    edge = None
    scope = "thread_viewports" if thread else "channel_viewports"
    if thread and len(scans) < 2:
        return "chain"
    for index, batch in enumerate(scans):
        if (batch["scope"] != scope or "next_cursor" not in batch
                or "resume_cursor" not in batch or batch["resume_cursor"] != expected):
            return "chain"
        if thread:
            if batch.get("direction") != "newer":
                return "chain"
            if ("parent" in batch) != (index == 0):
                return "parent"
        token = batch["next_cursor"]
        last = index == len(scans) - 1
        if last and not thread:
            if token is not None or batch.get("stop") != "channel_beginning":
                return "chain"
        elif last and token is None:
            if batch.get("stop") != "repeated_view":
                return "chain"
        else:
            pattern = r"[0-9a-f]{64}" if thread else r"[0-9a-f]{64}(?:[0-9a-f]{64})?"
            counted = thread and index == 0 and batch.get("stop") == "reply_count_matched"
            if counted:
                info = batch.get("reply_coverage")
                if (not isinstance(info, dict) or info.get("status") != "count_matched"
                        or type(info.get("verified")) is not int or info["verified"] < 1):
                    return "coverage_conflict"
            if ((batch.get("stop") != "limit" and not counted) or not isinstance(token, str)
                    or not re.fullmatch(pattern, token) or token in seen
                    or (expected and len(token) != len(expected))):
                return "chain"
            seen.add(token)
            expected = token
        rows = sorted((row["ts"], i, j) for i, page in enumerate(batch["pages"])
                      for j, row in enumerate(page))
        positions = batch.get("chronological_index")
        if (positions != [[i, j] for _, i, j in rows]
                or any(type(v) is not int for pair in positions for v in pair)):
            return "order"
        if rows:
            if edge is not None and (rows[0][0] <= edge if thread else rows[-1][0] >= edge):
                return "order"
            edge = rows[-1][0] if thread else rows[0][0]
    if thread and not _consistent_reply_counts(scans):
        return "coverage_conflict"
    if thread:
        for batch in scans:
            if "continuation_status" in batch:
                if (batch["continuation_status"] != "no_progress" or any(batch["pages"])
                        or batch["stop"] != "repeated_view" or batch["next_cursor"] is not None):
                    return "chain"
                stalled = True
    if stalled:
        return "no_progress"
    if thread and scans[-1].get("stop") == "repeated_view" and not any(scans[-1]["pages"]):
        # A legacy trace or filtering may hide movement. Per-call verification
        # counts include the checkpoint and cannot establish new timestamps.
        return "progress_unverified"
    return "thread_linked" if thread else "boundary_linked"


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        if sys.argv[1:] == ["--thread-traversal"]:
            verdict = thread_traversal(data["receipts"], data["scans"])
        elif sys.argv[1:] == ["--channel-traversal"]:
            verdict = channel_traversal(data["receipts"], data["scans"])
        elif sys.argv[1:] == ["--known-receipts"]:
            verdict = receipt_coverage(data["receipts"], data["scans"])
        elif len(sys.argv) == 1:
            verdict = compare(data["reference"], data["candidate"])
        else:
            sys.exit("invalid_input")
    except (TypeError, ValueError, KeyError):
        sys.exit("invalid_input")
    print(verdict)
    sys.exit(0 if verdict in ("match", "known_once", "boundary_linked", "thread_linked") else 1)
