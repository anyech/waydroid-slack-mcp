"""Native Slack schedule sheet, local calendar dates."""
import math
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

DEFAULT_ZONE = "America/Los_Angeles"
ZONE_NAMES = {
    DEFAULT_ZONE: "Pacific",
    "America/Denver": "Mountain",
    "America/Chicago": "Central",
    "America/New_York": "Eastern",
}
ZONE_LABEL = "All times in Pacific Time (US and Canada)"


def plan(stamp, now, timezone=DEFAULT_ZONE, *, allow_tomorrow=False, allow_next_month=False, calendar_date=None):
    if not isinstance(timezone, str) or timezone not in ZONE_NAMES:
        raise ValueError("unsupported_schedule_zone")
    zone = ZoneInfo(timezone)
    if calendar_date is not None:
        # Guard timestamp conversion before checking local calendar boundaries.
        if type(stamp) is not int or not 60 <= stamp - now < 64 * 86400:
            raise ValueError("invalid_schedule_time")
        today = datetime.fromtimestamp(now, zone).date()
        target = datetime.fromtimestamp(stamp, zone).date()
        date_range(today, target)
        if (calendar_date != target.isoformat() or (target - today).days < 2
                or (target.month != today.month and allow_next_month is not True)):
            raise ValueError("unsupported_schedule_date")
        return preflight_clock(target, timezone, stamp)
    # A US fall-back day lasts 25 hours. Guard timestamp conversion here;
    # the local date check below determines whether Slack can use Today.
    if type(stamp) is not int or stamp % 60 or not 60 <= stamp - now < 49 * 3600:
        raise ValueError("invalid_schedule_time")
    local = datetime.fromtimestamp(stamp, zone)
    today = datetime.fromtimestamp(now, zone).date()
    tomorrow = (allow_tomorrow is True and (local.date() - today).days == 1
                and (local.month == today.month or allow_next_month is True))
    if ((local.date() != today and not tomorrow)
            or local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()):
        raise ValueError("unsupported_schedule_date")
    hour = str(local.hour % 12 or 12)
    return hour, local.minute, f"{hour}:{local.minute:02d} " + ("PM" if local.hour >= 12 else "AM")


def next_month_button(ui, nodes):
    from .android import label, one, require
    icon = one(n for n in nodes if label(n) in ("Next month", "Change to next month"))
    require(ui.visible(icon) and icon.get("enabled", True))
    button = icon
    if label(icon) == "Change to next month" and not icon.get("clickable"):
        require(icon.get("type") == "android.view.View")
        button = one(n for n in nodes if n.get("type") == "android.view.View"
                     and len(n.get("children") or []) == 1 and n["children"][0] is icon)
    require(button.get("clickable") and button.get("enabled", True) and ui.visible(button))
    return button


def selected_day(ui, nodes, day, target, calendar_verified):
    """Exclude quick options such as Tomorrow at 9:00 AM."""
    from .android import label, one, require
    shown = one(n for n in nodes if label(n) in ("Today", "Tomorrow")
                or re.fullmatch(r"[A-Za-z]{3}, [A-Za-z]{3} [0-9]{1,2}", label(n)))
    require(ui.visible(shown))
    require(label(shown) == day or (calendar_verified and day == "Tomorrow"
                                    and label(shown) == target.strftime("%a, %b %-d")))
    return shown


def date_range(today, target):
    months = (target.year - today.year) * 12 + target.month - today.month
    if target <= today or months not in (0, 1):
        raise ValueError("unsupported_schedule_date")


def select_date(ui, today, target, zone_label, valid):
    """Start on the calendar, return to the sheet. Never confirm a booking."""
    from .android import exact, label, require
    date_range(today, target)
    day = "Tomorrow" if (target - today).days == 1 else target.strftime("%a, %b %-d")
    calendar = ui.view()
    exact(calendar, "Select date")
    if target.month != today.month:
        require(ui.visible(exact(calendar, today.strftime("%B %Y"))))
        arrow = next_month_button(ui, calendar)
        valid()
        ui.tap(arrow)
        calendar = ui.view()
        exact(calendar, "Select date")
        require(ui.visible(exact(calendar, target.strftime("%B %Y"))))
    choice = exact(calendar, target.strftime("%A, %B %-d, %Y"))
    require(choice.get("clickable") and choice.get("enabled", True) and ui.visible(choice))
    valid()
    ui.tap(choice)
    calendar = ui.view()
    exact(calendar, "Select date")
    require(ui.visible(exact(calendar, target.strftime("%b %-d, %Y"))))
    valid()
    ui.tap(exact(calendar, "OK"))
    sheet = ui.view()
    exact(sheet, zone_label)
    calendar_verified = True
    expected_label = label(selected_day(ui, sheet, day, target, calendar_verified))
    return sheet, expected_label


def select_clock(ui, sheet, clock, zone_label, day, target, calendar_verified, expected_label):
    from .android import exact, label, one, require
    hour, minute, display = clock
    ui.tap(one(n for n in sheet if re.fullmatch(r"[0-9]{1,2}:[0-9]{2} [AP]M", label(n))))
    dial = ui.view()
    exact(dial, "Select time")
    exact(dial, "Select hour")
    ui.tap(exact(dial, display[-2:]))
    ui.tap(exact(ui.view(), hour + " o'clock"))
    dial = ui.view()
    exact(dial, "Select minutes")
    dial = set_minute(ui, dial, minute)
    exact(dial, "Select time")
    ui.tap(exact(dial, "OK"))

    def confirmation(nodes):
        zone_node = one(n for n in nodes if label(n).startswith("All times in "))
        day_node = selected_day(ui, nodes, day, target, calendar_verified)
        shown = one(n for n in nodes if re.fullmatch(r"[0-9]{1,2}:[0-9]{2} [AP]M", label(n)))
        require(all(ui.visible(n) for n in (zone_node, day_node, shown)))
        require((label(zone_node), label(day_node), label(shown)) == (zone_label, expected_label, display))
        return one(n for n in nodes if label(n) == "Schedule message"
                   and n["rect"]["y"] > shown["rect"]["y"] and ui.visible(n))

    return confirmation


def preflight_clock(target, timezone, stamp):
    if type(stamp) is not int or stamp % 60 or not 0 < stamp < 253402300800:
        raise ValueError("invalid_schedule_time")
    local = datetime.fromtimestamp(stamp, ZoneInfo(timezone))
    if (local.date() != target or
            local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()):
        raise ValueError("unsupported_schedule_date")
    hour = str(local.hour % 12 or 12)
    return hour, local.minute, f"{hour}:{local.minute:02d} " + ("PM" if local.hour >= 12 else "AM")


def preflight_date(ui, today, target, timezone, *, post_at=None):
    from .android import exact, label, require
    date_range(today, target)
    clock = preflight_clock(target, timezone, post_at) if post_at is not None else None
    zone = ZoneInfo(timezone)
    zone_label = f"All times in {ZONE_NAMES[timezone]} Time (US and Canada)"
    def valid():
        require(datetime.now(zone).date() == today)
    valid()
    sheet = ui.view()
    for text in (zone_label, "Custom time"):
        require(ui.visible(exact(sheet, text)))
    require(any(label(n) == "Schedule message" and ui.visible(n) for n in sheet))
    button = selected_day(ui, sheet, "Today", today, False)
    valid()
    ui.tap(button)
    sheet, expected_label = select_date(ui, today, target, zone_label, valid)
    valid()
    if clock is not None:
        day = "Tomorrow" if (target - today).days == 1 else target.strftime("%a, %b %-d")
        confirmation = select_clock(ui, sheet, clock, zone_label, day, target, True, expected_label)
        confirmation(ui.view())  # Inspect the button, never press it.
        valid()
        return dict(status="time_matched", date=target.isoformat(), timezone=timezone,
                    submitted=False, time_verified=True, post_at=post_at)
    return dict(status="date_matched", date=target.isoformat(), timezone=timezone,
                submitted=False, time_verified=False)


def schedule(ui, stamp, deadline, timezone=DEFAULT_ZONE, *, allow_tomorrow=False, allow_next_month=False, calendar_date=None):
    from .android import exact, guarded_tap, require, walk

    start = time.time()
    options = dict(allow_tomorrow=allow_tomorrow, allow_next_month=allow_next_month,
                   calendar_date=calendar_date)
    hour, minute, display = plan(stamp, start, timezone, **options)
    zone = ZoneInfo(timezone)
    today = datetime.fromtimestamp(start, zone).date()
    target = datetime.fromtimestamp(stamp, zone).date()
    day = ("Today" if target == today else "Tomorrow" if calendar_date is None
           else target.strftime("%a, %b %-d"))

    def valid():
        now = time.time()
        require(deadline is None or now < deadline)
        require(datetime.fromtimestamp(now, zone).date() == today)
        plan(stamp, now, timezone, **options)

    valid()
    zone_label = f"All times in {ZONE_NAMES[timezone]} Time (US and Canada)"
    button = ui.ready()
    valid()
    guarded_tap(ui, button, deadline, long=True, validate=valid, first=True)  # If Android registers a short tap, never try again.
    sheet = ui.view()
    exact(sheet, zone_label)
    exact(sheet, "Schedule message")
    ui.tap(exact(sheet, "Custom time"))
    sheet = ui.view()
    exact(sheet, zone_label)
    date_button = selected_day(ui, sheet, "Today", today, False)
    expected_label = day
    calendar_verified = False
    if target != today:
        valid()
        ui.tap(date_button)
        sheet, expected_label = select_date(ui, today, target, zone_label, valid)
        calendar_verified = True
    confirmation = select_clock(ui, sheet, (hour, minute, display), zone_label, day,
                                target, calendar_verified, expected_label)
    confirm = confirmation(ui.view())
    valid()
    # Reuse the tap's own refreshed tree, not a separate earlier snapshot.
    ui._schedule_frame = confirmation
    try:
        guarded_tap(ui, confirm, deadline, validate=valid)
    finally:
        ui._schedule_frame = None
    nodes = ui.view()
    ui.header(nodes)
    ui.empty(nodes)
    when = day.lower() if calendar_date is None else "on " + day
    banner = exact(nodes, f"Your message will be sent {when} at {display}. See all scheduled messages")
    # The same sentence can appear in user-authored content. Never
    # treat a message or any descendant of its card as booking evidence.
    require(ui.visible(banner) and banner.get("identifier") != "com.Slack:id/msg_text")
    for container in nodes:
        if container.get("identifier") in (
            "com.Slack:id/messages_list", "com.Slack:id/replies_list",
            "com.Slack:id/message_layout", "com.Slack:id/message_details_layout",
        ):
            require(not any(item is banner for item in walk([container])))
    return True

def set_minute(ui, dial, minute):
    """Correct small drag errors only inside the same native minute dial."""
    from .android import exact, label, require

    require(type(minute) is int and 0 <= minute < 60)
    exact(dial, "Select minutes")
    if minute % 5 == 0:
        ui.tap(exact(dial, f"{minute} minutes"))
        return ui.view()

    def center(nodes, value):
        node = exact(nodes, f"{value} minutes")
        require(ui.visible(node))
        r = node["rect"]
        return r["x"] + r["width"] / 2, r["y"] + r["height"] / 2

    x, top = center(dial, 0)
    right, y = center(dial, 15)
    radius = right - x
    require(radius > 50 and abs(y - top - radius) < 5)
    tick = (round(minute / 5) * 5 + 5) % 60
    aim = minute
    for _ in range(3):
        ui.unlocked()
        current = ui.view()
        exact(current, "Select time")
        exact(current, "Select minutes")
        require(center(current, 0) == (x, top) and center(current, 15) == (right, y))
        start = center(current, tick)
        angle = math.pi * aim / 30
        end = (round(x + radius * math.sin(angle)), round(y - radius * math.cos(angle)))
        ui.adb("shell", f"input swipe {int(start[0])} {int(start[1])} {end[0]} {end[1]} 500")
        time.sleep(0.5)
        result = ui.view()
        exact(result, "Select time")
        exact(result, "Select minutes")
        digits = [n for n in result if re.fullmatch("[0-9]{2}", label(n)) and ui.visible(n)]
        if not digits:
            # The final schedule sheet still has to show the exact approved time.
            return result
        require(len(digits) == 2)
        digits.sort(key=lambda n: n["rect"]["x"])
        require(digits[0]["rect"]["x"] < digits[1]["rect"]["x"])
        observed = int(label(digits[1]))
        require(observed < 60)
        delta = (minute - observed + 30) % 60 - 30
        if not delta:
            return result
        require(abs(delta) <= 2)
        aim += delta
    raise ValueError("minute_not_verified")
