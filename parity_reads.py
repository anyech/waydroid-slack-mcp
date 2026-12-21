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


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        if sys.argv[1:] == ["--known-receipts"]:
            verdict = receipt_coverage(data["receipts"], data["scans"])
        elif len(sys.argv) == 1:
            verdict = compare(data["reference"], data["candidate"])
        else:
            sys.exit("invalid_input")
    except (TypeError, ValueError, KeyError):
        sys.exit("invalid_input")
    print(verdict)
    sys.exit(0 if verdict in ("match", "known_once") else 1)
