"""Native Slack schedule sheet, calibrated for same-day local time."""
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


def plan(stamp, now, timezone=DEFAULT_ZONE):
    if not isinstance(timezone, str) or timezone not in ZONE_NAMES:
        raise ValueError("unsupported_schedule_zone")
    zone = ZoneInfo(timezone)
    if type(stamp) is not int or stamp % 60 or not 60 <= stamp - now < 86400:
        raise ValueError("invalid_schedule_time")
    local = datetime.fromtimestamp(stamp, zone)
    if (local.date() != datetime.fromtimestamp(now, zone).date()
            or local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset()):
        raise ValueError("unsupported_schedule_date")
    hour = str(local.hour % 12 or 12)
    return hour, local.minute, f"{hour}:{local.minute:02d} " + ("PM" if local.hour >= 12 else "AM")


def schedule(ui, stamp, deadline, timezone=DEFAULT_ZONE):
    from .android import exact, label, one, require

    def valid():
        now = time.time()
        require(deadline is None or now < deadline)
        return plan(stamp, now, timezone)

    hour, minute, display = valid()
    zone_label = f"All times in {ZONE_NAMES[timezone]} Time (US and Canada)"
    button = ui.ready()
    valid()
    ui.tap(button, True)  # If Android registers a short tap, never try again.
    sheet = ui.view()
    exact(sheet, zone_label)
    exact(sheet, "Schedule message")
    ui.tap(exact(sheet, "Custom time"))
    sheet = ui.view()
    exact(sheet, zone_label)
    exact(sheet, "Today")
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
    sheet = ui.view()
    exact(sheet, zone_label)
    exact(sheet, "Today")
    shown = exact(sheet, display)
    confirm = one(n for n in sheet if label(n) == "Schedule message"
                  and n["rect"]["y"] > shown["rect"]["y"] and ui.visible(n))
    valid()
    ui.tap(confirm)
    nodes = ui.view()
    ui.header(nodes)
    ui.empty(nodes)
    exact(nodes, f"Your message will be sent today at {display}. See all scheduled messages")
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
