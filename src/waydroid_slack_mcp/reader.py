"""Opt-in, screen-local extraction. No input, scrolling, clipboard or API."""

import re

from .android import Channel, chrome, control, label, one, require, walk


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
    return [row["text"] for row in extract(device, messages, query, "")]


def thread_rows(device, title, query, author):
    nodes = device.view()
    sub = control(nodes, "toolbar_subtitle")
    require(
        device.visible(sub) and chrome(sub) in ("#" + title, "Message in  " + title)
    )
    require(not any(x.get("identifier") == "com.Slack:id/messages_list" for x in nodes))
    listing = control(nodes, "replies_list")
    require(device.visible(listing))
    return extract(device, listing, query, author)


def extract(device, messages, query, author):
    def inside(node):
        box = messages["rect"]
        rect = node["rect"]
        return device.visible(node) and all(
            box[k] <= rect[k] and rect[k] + rect[d] <= box[k] + box[d]
            for k, d in (("x", "width"), ("y", "height"))
        )

    result = []
    for row in messages.get("children") or []:
        if row.get("identifier") != "com.Slack:id/message_layout" or not inside(row):
            continue
        parts = list(walk([row]))
        texts = [x for x in parts if x.get("identifier") == "com.Slack:id/msg_text"]
        if len(texts) != 1 or not inside(texts[0]):
            continue
        names = [
            label(x)
            for x in parts
            if x.get("identifier") == "com.Slack:id/name" and inside(x)
        ]
        name = names[0] if len(names) == 1 else None
        text = label(texts[0])
        if (
            text
            and query.casefold() in text.casefold()
            and (not author or name == author)
        ):
            result.append({"text": text, "author": name})
    return result


def read(title, query, *, thread=False, author=""):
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
        "scope": "visible_replies_only" if thread else "visible_rows_only",
        "complete": False,
        "messages": thread_rows(device, title, query, author)
        if thread
        else visible(device, title, query),
    }
