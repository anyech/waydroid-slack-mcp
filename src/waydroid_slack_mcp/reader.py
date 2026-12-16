"""Opt-in, screen-local extraction. No input, scrolling, clipboard or API."""

import re

from .android import Channel, control, label, one, require, walk


def visible(device, title, query):
    nodes = device.view()
    bar = control(nodes, "toolbar_compose")
    require(device.visible(bar))
    one(n for n in walk([bar]) if device.visible(n) and label(n) == title)
    require(
        not any(
            n.get("identifier") == "com.Slack:id/message_details_layout" for n in nodes
        )
    )
    messages = control(nodes, "messages_list")
    result = []
    for row in messages.get("children") or []:
        if row.get("identifier") != "com.Slack:id/message_layout" or not device.visible(
            row
        ):
            continue
        texts = [
            n for n in walk([row]) if n.get("identifier") == "com.Slack:id/msg_text"
        ]
        if len(texts) != 1 or not device.visible(texts[0]):
            continue
        text = label(texts[0])
        if text and query.casefold() in text.casefold():
            result.append(text)
    return result


def read(title, query):
    device = Channel()
    device.connect()
    device.size = tuple(
        map(
            int,
            re.search(
                r"Physical size: (\d+)x(\d+)", device.adb("shell", "wm size")
            ).groups(),
        )
    )
    return {
        "status": "ok",
        "scope": "visible_rows_only",
        "complete": False,
        "messages": visible(device, title, query),
    }
