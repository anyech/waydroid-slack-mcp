"""Local to-do argument preview, not a Slack client."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo


def require(ok):
    if not ok:
        raise ValueError("invalid to-do arguments")


def seconds(value, zone, minimum):
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?: [0-9]{2}:[0-9]{2}:[0-9]{2})?", value):
            local = datetime.fromisoformat(value)
            options = {int(local.replace(tzinfo=zone, fold=i).timestamp()) for i in (0, 1)}
            valid = [ts for ts in options if datetime.fromtimestamp(ts, zone).replace(tzinfo=None) == local]
            require(len(valid) == 1)
            value = valid[0]
        else:
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])", value))
            value = int(datetime.fromisoformat(value).timestamp())
    require(type(value) is int and minimum <= value <= 4294967295)
    return value


def preview(operation, arguments, timezone):
    require(type(arguments) is dict and isinstance(timezone, str))
    zone = ZoneInfo(timezone)
    args = arguments.copy()
    if operation == "create":
        require(args.keys() <= {"title", "date_due", "channel_id", "message_ts", "permalink"})
        if "permalink" in args:
            from .core import message_reference
            host, channel, stamp = message_reference(args.pop("permalink"), allow_reply=True)
            require(args.get("channel_id", channel) == channel and args.get("message_ts", stamp) == stamp)
            args.update(expected_host=host, channel_id=channel, message_ts=stamp)
        if "channel_id" in args or "message_ts" in args:
            require(re.fullmatch(r"[CDG][A-Z0-9]{7,}", args.get("channel_id", "")))
            require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", args.get("message_ts", "")))
            args.pop("title", None)
        else:
            require("title" in args)
    elif operation == "update":
        require(args.keys() <= {"todo_id", "title", "status", "date_due", "date_snoozed_until"})
        require(isinstance(args.get("todo_id"), str) and args["todo_id"].strip() and len(args) > 1)
        if "status" in args:
            require(args["status"] in ("pending", "completed", "snoozed"))
        if args.get("status") == "snoozed":
            require("date_snoozed_until" in args)
        if "date_snoozed_until" in args:
            if args.get("status") in ("pending", "completed"):
                del args["date_snoozed_until"]
            else:
                args["date_snoozed_until"] = seconds(args["date_snoozed_until"], zone, 1)
    elif operation == "list":
        require(args.keys() <= {"status", "sort_by", "sort_direction", "limit", "cursor"})
        require(args.setdefault("status", "pending") in ("pending", "completed", "snoozed", "all"))
        require(args.setdefault("sort_by", "date_due") in ("date_due", "date_created"))
        require(args.setdefault("sort_direction", "asc") in ("asc", "desc"))
        require(type(args.setdefault("limit", 20)) is int and 1 <= args["limit"] <= 50)
        require("cursor" not in args or isinstance(args["cursor"], str) and args["cursor"])
    else:
        raise ValueError("unknown operation")
    if "date_due" in args:
        args["date_due"] = seconds(args["date_due"], zone, 2 if operation == "create" else 0)
    if "title" in args:
        title = args["title"]
        require(isinstance(title, str) and title.strip() and len(title) <= 500)
    return args


def render_pages(pages, timezone, now):
    """Render an offline todos.list trace in service order, or reject it entirely."""
    import html

    zone = ZoneInfo(timezone)
    require(type(now) is int and isinstance(pages, list) and pages)
    expected = None
    seen = set()
    ids = set()
    baseline = None
    lines = []
    for page in pages:
        require(isinstance(page, dict))
        args = preview("list", page.get("arguments"), timezone)
        cursor = args.get("cursor")
        require(cursor == expected and cursor not in seen)
        seen.add(cursor)
        filters = (args["status"], args["sort_by"], args["sort_direction"])
        if baseline is None:
            baseline = filters
        require(filters == baseline)
        result = page.get("result")
        require(isinstance(result, dict) and result.get("ok") is True)
        rows = result.get("todos")
        require(isinstance(rows, list) and len(rows) <= args["limit"])
        metadata = result.get("response_metadata", {})
        require(isinstance(metadata, dict))
        expected = metadata.get("next_cursor", "")
        require(isinstance(expected, str))
        for row in rows:
            require(isinstance(row, dict))
            key, status = row.get("id"), row.get("status")
            require(isinstance(key, str) and key and key not in ids)
            ids.add(key)
            require(status in ("pending", "snoozed", "completed"))
            require(args["status"] in ("all", status))
            created = row.get("date_created")
            require(type(created) is int and created > 0)
            due = row.get("date_due", 0)
            require(type(due) is int and 0 <= due <= 4294967295)
            if due == created:
                due = 0  # Slack stores cleared deadlines this way.
            when = datetime.fromtimestamp(due, zone).isoformat() if due else "No due date"
            overdue = "[OVERDUE] " if status == "pending" and 0 < due < now else ""
            title = row.get("title")
            require(isinstance(title, str) and title.strip())
            text = " ".join(title.split())
            require(text.isprintable())
            text = re.sub(r"([\\*_`\[\]~|])", r"\\\1", html.escape(text))
            lines.append(f"- {overdue}{status} · {when} · {text}")
    require(not expected)
    return "\n".join(lines) or "No to-dos."


def reminder_time(day, clock, selected, zone_name):
    """Validate English form labels against the checked calendar day, not today's year."""
    date = datetime.strptime(selected.removeprefix("Today, "), "%A, %B %d, %Y")
    require(selected.removeprefix("Today, ") == date.strftime("%A, %B ") + str(date.day) + date.strftime(", %Y"))
    require(day.removesuffix("\ufffd") == date.strftime("%a, %b ") + str(date.day))
    value = clock.removesuffix("\ufffd")
    require(re.fullmatch(r"(?:[1-9]|1[012]):[0-5][0-9] [AP]M", value))
    local = datetime.strptime(date.strftime("%Y-%m-%d ") + value, "%Y-%m-%d %I:%M %p")
    zone = ZoneInfo(zone_name)
    stamp = seconds(local.strftime("%Y-%m-%d %H:%M:%S"),zone,1)
    return datetime.fromtimestamp(stamp,zone).isoformat(timespec="minutes")
