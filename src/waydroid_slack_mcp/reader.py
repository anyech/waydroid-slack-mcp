"""Screen-local extraction plus independently enabled scrolling and link capture."""

import hashlib
import json
import re
import time

from .android import press_for_link, viewport, SLACK, Channel, chrome, control, label, one, require, walk


def canvas_snapshot(device):
    nodes = [n for n in device.view() if device.visible(n)]
    header = tuple(label(n) for n in nodes if n.get("type") == "android.widget.TextView"
                   and n["rect"]["y"] < 95 and label(n).strip())
    require(header)
    web = one(n for n in nodes if n.get("type") == "android.webkit.WebView")
    field = one(n for n in walk([web]) if n.get("type") == "android.widget.EditText"
                and device.visible(n))
    more = one(n for n in nodes if n.get("clickable") and label(n) == "Open more actions")
    require(field.get("text"))
    return more, (header, field["text"]), field

class CanvasEditor:
    """Only for a dedicated, operator-verified plain text scratch canvas."""
    @staticmethod
    def host(profile):
        host = profile.get("host")
        if "host" in profile:
            require(isinstance(host, str) and re.fullmatch(r"[a-z0-9-]+(?:\.enterprise)?\.slack\.com", host))
        return host

    def check_canvas(self, req, profile):
        host = self.host(profile)
        return visible_canvas(open_device(), req["canvas_pin"], host=host)["text"] == req["text"]

    def prepare(self, req, profile, files):
        require(not files)
        host = self.host(profile)
        device = open_device()
        pin = req["canvas_pin"]
        old = visible_canvas(device, pin, host=host)["text"]
        require(hashlib.sha256(old.encode()).hexdigest() == req["expected_sha256"])
        require(old != req["text"])
        _, before, field = canvas_snapshot(device)
        require(before[1] == old)
        if not field.get("focused"):
            device.tap(field)
        _, current, field = canvas_snapshot(device)
        require(current == before and field.get("focused") is True)
        self.reserve_draft()
        # Ledger fsync may block while focus or the editor contents change.
        _, latest, focused = canvas_snapshot(device)
        require(latest == before and focused == field and focused.get("focused") is True)
        deadline = getattr(self, "deadline", None)
        require(deadline is None or time.time() < deadline)
        device.fill(req["text"])
        time.sleep(2)
        device.hide_keyboard()
        return visible_canvas(device, pin, host=host)["text"] == req["text"]


def visible_canvas(device, pin, *, host=None):
    """Verify the already-open canvas without navigating or editing."""
    require(re.fullmatch(r"[0-9a-f]{64}", pin))

    more, before, _ = canvas_snapshot(device)
    device.tap(more)
    time.sleep(0.7)
    menu = [n for n in device.view() if device.visible(n)]
    one(n for n in menu if label(n) == "Share in Slack")
    copy = one(n for n in menu if label(n) == "Copy link")
    link = ""
    try:
        link = device.copy_link(copy)
        require(hashlib.sha256(link.encode()).hexdigest() == pin)
        if host is not None:
            require(link.startswith("https://" + host + "/docs/"))
    finally:
        device.observed_url = None
        if (link.startswith("https://")
                and device.cli("io", "clipboard", "get")["text"] == link):
            device.cli("io", "clipboard", "set", " ")
            require(not device.cli("io", "clipboard", "get")["text"].strip())
    device.wait_clipboard()
    require(canvas_snapshot(device)[1] == before)
    return dict(status="ok", scope="visible_canvas", text=before[1], complete=False, untrusted=True)


def canvas_tab_state(device, nodes):
    """Observe only. An Add canvas label is never permission to tap."""
    entries = []
    for row in nodes:
        children = row.get("children") or []
        if not (row.get("type") == "android.view.View" and row.get("clickable")
                and row.get("enabled", True) and device.visible(row) and len(children) == 1):
            continue
        group = children[0]
        if not label(group).startswith("Canvas. "):
            continue
        fields = group.get("children") or []
        if (not viewport(device, row)(group) or len(fields) != 1
                or fields[0].get("type") != "android.widget.TextView"
                or not viewport(device, group)(fields[0])):
            return None
        name = label(fields[0]).strip()
        if not name or label(group) != "Canvas. " + name:
            return None
        entries.append("add_label" if name == "Add canvas" else "present")
    return entries[0] if len(entries) == 1 else None


def verified_channel_details(device, profile, link):
    """Navigate from the channel sheet, checking the native channel link first."""
    match = re.fullmatch(r"https://[a-z0-9-]+(?:\.enterprise)?\.slack\.com/archives/([CG][A-Z0-9]{7,})", link)
    require(match)

    def item(nodes, text):
        return one(n for n in nodes if device.visible(n) and chrome(n) == text)

    def sheet():
        nodes = device.view()
        for title in ("#" + profile["channel"], "Messages", "Members", "Settings & details"):
            item(nodes, title)
        return nodes

    def member_count(nodes):
        values = {}
        for node in nodes:
            if not (node.get("type") == "android.view.View" and node.get("clickable")
                    and device.visible(node)):
                continue
            fields = [chrome(c) for c in node.get("children") or []
                      if c.get("type") == "android.widget.TextView" and viewport(device, node)(c)]
            if len(fields) == 2:
                values.setdefault(fields[0], []).append(fields[1])
        numbers = values.get("Members", [])
        if len(numbers) != 1 or not re.fullmatch(r"[1-9][0-9]{0,8}", numbers[0]):
            return None
        count = int(numbers[0])
        title = f"{count} member" + ("s" if count != 1 else "")
        return count if values.get("#" + profile["channel"]) == [title] else None

    before = sheet()
    count = member_count(before)
    canvas = canvas_tab_state(device, before)
    device.tap(item(before, "Open more actions"))
    menu = device.view()
    item(menu, "Channel details")
    require(device.copy_link(item(menu, "Copy channel link")) == link)
    after = sheet()
    if canvas_tab_state(device, after) != canvas:
        canvas = None
    if member_count(after) != count:
        count = None
    device.tap(item(after, "Settings & details"))
    return channel_details(device, profile) | {"channel_id": match[1], "channel_link": link,
                                                "displayed_member_count": count, "canvas_tab_state": canvas}


def channel_details(device, profile):
    """Only the open Settings & details screen, never adjacent conversation text."""
    root = control(device.view(), "channel_details_container_motion_layout")
    require(device.visible(root))
    inside = viewport(device, root)
    def field(key):
        node = control(walk([root]), key)
        require(inside(node))
        return chrome(node).strip(" \u2060") if key == "channel_name" else label(node)

    name, workspace = field("channel_name"), field("workspace_name")
    require(name and workspace and profile == {"channel": name, "workspace": workspace})
    description = field("channel_description")
    return dict(status="ok", scope="visible_channel_details", complete=False,
                channel=name, workspace=workspace,
                description=None if description == "Add topic or description" else description)


def channel_list(device, title, *, nodes=None):
    if nodes is None:
        nodes = device.view()
    if any(n.get("identifier") == "com.Slack:id/toolbar_compose" for n in nodes):
        bar = control(nodes, "toolbar_compose")
        require(device.visible(bar))
        one(n for n in walk([bar]) if device.visible(n) and chrome(n) == title)
    else:
        heading = device.private_toolbar(nodes)["children"][1]
        require(device.visible(heading) and chrome(heading) == title)
    require(
        not any(
            n.get("identifier") == "com.Slack:id/message_details_layout" for n in nodes
        )
    )
    return control(nodes, "messages_list")


def visible(device, title, query):
    messages = channel_list(device, title)
    return [row["text"] for row in extract(device, messages, query, "")]


def thread_list(device, title, *, nodes=None):
    if nodes is None:
        nodes = device.view()
    sub = control(nodes, "toolbar_subtitle")
    require(
        device.visible(sub) and chrome(sub) in ("#" + title, "Message in  " + title)
    )
    require(not any(x.get("identifier") == "com.Slack:id/messages_list" for x in nodes))
    listing = control(nodes, "replies_list")
    require(device.visible(listing))
    return listing


def thread_rows(device, title, query, author):
    return extract(device, thread_list(device, title), query, author)


def reaction_counts(parts, inside):
    """Return only corroborated visible chip counts, never inferred actors."""
    layouts = [x for x in parts if x.get("identifier") == "com.Slack:id/reactions_layout"]
    if len(layouts) != 1 or not inside(layouts[0]):
        return None
    counts = {}
    for chip in walk([layouts[0]]):
        match = re.fullmatch(r"([a-z0-9_+-]{1,60}) emoji, ([1-9][0-9]{0,8}) reactions?", label(chip))
        if not match:
            continue
        labels = [x for x in walk([chip]) if x.get("identifier") == "com.Slack:id/reaction_count"]
        if (not inside(chip) or len(labels) != 1 or not inside(labels[0])
                or label(labels[0]) != match[2] or match[1] in counts):
            return None
        counts[match[1]] = int(match[2])
    return [{"name": name, "count": count} for name, count in counts.items()] or None


def member_page(device, profile, query):
    """Extract only visible direct member rows; never use mention suggestions."""
    keys = ["workspace_id", "channel_id", "heading", "listing", "row", "name", "handle"]
    if "user_id" in profile:
        keys.append("user_id")
    ids = [profile[k] for k in keys]
    require(len(set(ids)) == len(ids) and all(re.fullmatch(r"[A-Za-z0-9_]+", x) for x in ids))
    nodes = device.view()
    blocked = {"com.Slack:id/" + k for k in ("message_input_field", "messages_list", "replies_list")}
    require(not any(x.get("identifier") in blocked for x in nodes))
    for key, expected in (("workspace_id", profile["workspace"]),
                          ("channel_id", profile["channel"]), ("heading", "Members")):
        node = control(nodes, profile[key])
        require(expected.strip() and device.visible(node) and label(node) == expected)
    for field in nodes:
        if field.get("identifier") == "com.Slack:id/multi_select_view":
            require(device.visible(field) and label(field) == "Search" and not field.get("focused"))
    listing = control(nodes, profile["listing"])
    require(device.visible(listing))
    inside = viewport(device, listing)
    found = []
    seen = set()
    for row in listing.get("children") or []:
        if row.get("identifier") != "com.Slack:id/" + profile["row"] or not inside(row):
            continue
        parts = list(walk([row]))
        fields = {k: control(parts, profile[k]) for k in keys[5:]}
        if not all(inside(x) for x in fields.values()):
            continue
        name, handle = label(fields["name"]), label(fields["handle"])
        require(name.strip() and handle.strip())
        uid = None
        if "user_id" in fields:
            uid = label(fields["user_id"])
            require(re.fullmatch(r"[UW][A-Z0-9]{7,}", uid) and uid not in seen)
            seen.add(uid)
        found.append({"name": name, "handle": handle, "id": uid})
    require(found)
    needle = query.casefold()
    return listing, [row for row in found if any(needle in (v or "").casefold() for v in row.values())]


def members(device, profile, query):
    _, found = member_page(device, profile, query)
    return {"status": "ok", "scope": "visible_members", "complete": False, "members": found}


def extract(device, messages, query, author, *, bodies=None, include_reactions=False):
    inside = viewport(device, messages)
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
            if include_reactions:
                result[-1]["visible_reactions"] = reaction_counts(parts, inside)
            if bodies is not None:
                bodies.append(texts[0])
    return result


def linked_rows(device, snapshot, listing, rows, bodies, target, thread, allowed=None):
    pattern = r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})"
    if thread:
        pattern += r"/p([0-9]{10})([0-9]{6})"
    match = re.fullmatch(pattern, target)
    require(match)
    identity = {"host": match[1], "channel_id": match[2]}
    parent = match[3] + "." + match[4] if thread else None
    original = [(r["text"], r["author"], b["rect"]) for r, b in zip(rows, bodies)]
    accepted = []
    for index, row in enumerate(rows):
        if allowed is not None:
            digest = hashlib.sha256(row["text"].encode()).hexdigest()
            if digest not in allowed.values():
                continue
        press_for_link(device, listing, bodies[index])
        url = device.copy_message_url(False)
        root = parent
        if not thread and "?thread_ts=" in url:
            root = url.partition("?thread_ts=")[2].partition("&")[0]
            require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", root))
        ts = device.message_ts(url, root, target=identity)
        require(not thread or ts > parent)
        if allowed is not None:
            require(allowed.get(ts) == digest)
        accepted.append(row)
        row.update(channel=match[2], ts=ts, permalink=url)
        if root and root != ts:
            row.update(thread_ts=root)
            if not thread:
                row["broadcast"] = True
        bodies = []
        listing = snapshot()
        current = extract(device, listing, "", "", bodies=bodies)
        require(original == [(r["text"], r["author"], b["rect"])
                             for r, b in zip(current, bodies)])
    rows[:] = accepted
    require(len({r["ts"] for r in rows}) == len(rows))
    return identity


class StaleCursor(ValueError):
    """The open viewport no longer matches the previous scan."""


def channel_beginning(device, listing, title):
    """An explicit UI boundary, not proof of complete history."""
    children = listing.get("children") or []
    if not children or children[0].get("identifier") != "com.Slack:id/header_container":
        return False
    inside = viewport(device, listing)
    fields = {key: [x for x in children[0].get("children") or []
                    if x.get("identifier") == "com.Slack:id/" + key and inside(x)]
              for key in ("channel_name", "description")}
    return (all(len(v) == 1 for v in fields.values())
            and chrome(fields["channel_name"][0]) == title
            and label(fields["description"][0]).endswith(
                f"This is the very beginning of the {title} channel."))


_VERIFIED_ROOT_JOIN = object()


def scan(device, title, limit, query="", author="", thread=False, target=None,
         *, oldest=None, latest=None, inclusive=False, cursor=None, include_reactions=False, allowed=None, include_parent=False, direction="older", file_profile=None):
    require(direction in ("older", "newer"))
    forward = direction == "newer"
    if file_profile is not None:
        require(target and not thread and allowed is None and file_profile["channel"] == title)
        require(re.fullmatch(re.escape(target) + r"/p[0-9]{16}", file_profile["permalink"]))
        metadata = {k: file_profile[k] for k in ("channel", "author", "filename", "permalink")}
    require(not forward or include_parent)
    require(not include_parent or (thread and target and allowed is None))
    parent = None
    require(type(limit) is int and 1 <= limit <= (16 if forward else 8))
    if allowed is not None:
        require(target and isinstance(allowed, dict) and allowed and not include_reactions)
        for key, value in allowed.items():
            require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", key) and re.fullmatch("[a-f0-9]{64}", value))
    require(target or not (oldest or latest or inclusive or cursor))
    for stamp in (oldest, latest):
        require(stamp is None or re.fullmatch(r"[0-9]{10}\.[0-9]{6}", stamp))
    require(not oldest or not latest or oldest <= latest)

    def matches(row):
        if query.casefold() not in row["text"].casefold() or (author and author != row["author"]):
            return False
        if oldest and (row["ts"] < oldest or not inclusive and row["ts"] == oldest):
            return False
        return not latest or row["ts"] < latest or inclusive and row["ts"] == latest

    def snapshot():
        listing = (thread_list if thread else channel_list)(device, title)
        require(device.visible(listing))
        return listing

    totals, verified = set(), set()
    adjacent_root = None
    resuming = cursor is not None

    def page():
        nonlocal parent, resuming, adjacent_root
        previous_root, adjacent_root = adjacent_root, None
        listing = snapshot()
        bodies = []
        rows = extract(device, listing, "", "", bodies=bodies, include_reactions=include_reactions)
        if target is not None:
            identity = linked_rows(device, snapshot, listing, rows, bodies, target, thread, allowed)
        if file_profile is not None:
            for row in rows:
                if row["permalink"] != metadata["permalink"] or not matches(row):
                    continue
                require(row["author"] == metadata["author"])
                info = file_identity(device, metadata)
                require(info["permalink"] == row["permalink"] and info["filename"] == metadata["filename"])
                for pin in ("file_text_id", "file_todo_id"):
                    require(pin not in file_profile or file_profile[pin] == info["file_id"])
                row["attachment"] = {k: info[k] for k in ("filename", "file_id")}
        if include_parent and parent is None:
            listing = snapshot()
            children = listing.get("children") or []
            if children and children[0].get("identifier") == "com.Slack:id/message_details_layout":
                parts = list(walk([children[0]]))
                names = [n for n in parts if n.get("identifier") == "com.Slack:id/name"]
                has_author = bool(names) and viewport(device, listing)(one(names))
                # A backward swipe can leave only the clipped root. The last
                # reply URL proves the thread on the preceding shared screen.
                texts = [label(n) for n in parts if n.get("identifier") == "com.Slack:id/msg_text"]
                if not forward and rows and len(texts) == 1:
                    adjacent_root = texts[0]
                bridge = (bool(previous_root) and texts == [previous_root] and not rows
                          and not any(n.get("identifier") == "com.Slack:id/message_layout" for n in children))
                if has_author or (forward and resuming and not rows) or bridge:
                    body = control(parts, "msg_text")
                    require(viewport(device, listing)(body) and label(body))
                    press_for_link(device, listing, body)
                    url = device.copy_message_url(False)
                    ts = device.message_ts(url, target=identity)
                    require(url.partition("?")[0] == target)
                    current = control(snapshot()["children"], "message_details_layout")
                    require(label(control(walk([current]), "msg_text")) == label(body))
                    if bridge:
                        listing = {**listing, _VERIFIED_ROOT_JOIN: True}
                    if has_author or forward:
                        parent = dict(text=label(body), author=label(names[0]) if has_author else None,
                                      ts=ts, channel=identity["channel_id"], permalink=url)
                    if has_author:
                        require(label(control(walk([current]), "name")) == parent["author"])
        require(not forward or parent is not None or cursor is not None)
        if forward:
            verified.update(row["ts"] for row in rows)
            inside = viewport(device, listing)
            for node in walk([listing]):
                if node.get("identifier") == "com.Slack:id/msg_details_footer_thread_info_label" and inside(node):
                    match = re.fullmatch(r"(1 reply|[0-9]{1,9} replies)", label(node))
                    if match:
                        totals.add(int(match[0].split()[0]))
        resuming = False
        return listing, rows

    context = [target, thread, title, query, author, oldest, latest, inclusive, include_reactions, allowed]
    if file_profile is not None:
        context.append(file_profile)
    if include_parent:
        context.append("parent")
    if forward:
        context.append(direction)
    def root_checkpoint(listing):
        if parent is None:
            return None
        roots = [n for n in listing.get("children") or []
                 if n.get("identifier") == "com.Slack:id/message_details_layout"]
        if not roots:
            return None
        body = control(walk([one(roots)]), "msg_text")
        require(label(body) == parent["text"])
        return ["root", parent["ts"], parent["text"]]

    def boundary(box):
        if not thread:
            return "channel_beginning" if channel_beginning(device, box, title) else None
        if not forward and parent is not None:
            return "thread_parent"
        if forward and limit > 8 and not cursor and verified and totals == {len(verified)}:
            return "reply_count_matched"
        return None

    extra, pages, stop = _paginate(device, page, matches, context, limit, cursor,
                                   empty_checkpoint=root_checkpoint if forward else None,
                                   key="ts" if target else None, allow_repeated=allowed is not None or (forward and limit > 8), reverse=forward,
                                   boundary=boundary)
    if target:
        # Native timestamps are fixed-width strings. Preserve raw UI order and gaps.
        positions = ([i, j] for i, page_rows in enumerate(pages) for j in range(len(page_rows)))
        extra["chronological_index"] = sorted(positions, key=lambda pos: pages[pos[0]][pos[1]]["ts"])
    if forward:
        total = next(iter(totals)) if len(totals) == 1 else None
        status = "unknown"
        if len(totals) > 1 or (total is not None and len(verified) > total):
            status = "inconsistent"
        elif total is not None:
            status = "count_matched" if len(verified) == total else "partial"
        extra["reply_coverage"] = dict(visible_total=total, verified=len(verified), status=status)
    if parent is not None:
        if not (forward and cursor) and matches(parent):
            extra["parent"] = parent
    return {**extra, "status": "ok", "scope": "thread_viewports" if thread else "channel_viewports",
            "complete": False, "pages": pages, "stop": stop, "overlap_possible": target is None}


def scan_members(device, profile, limit, query="", cursor=None):
    require("user_id" in profile and type(limit) is int and 1 <= limit <= 8)

    def matches(row):
        return any(query.casefold() in x.casefold() for x in row.values())

    extra, pages, stop = _paginate(
        device, lambda: member_page(device, profile, ""), matches,
        ["members", profile, query], limit, cursor, "id", reverse=True,
    )
    return {**extra, "status": "ok", "scope": "member_viewports", "complete": False,
            "stop": stop, "members": [row for batch in pages for row in batch]}


def _swipe_list(device, listing, reverse, *, retain_y=None):
    r = listing["rect"]
    require(r["height"] >= 200 and r["width"] >= 100)
    x = int(r["x"] + r["width"] / 2)
    y = int(r["y"] + r["height"] / 4)
    end = int(r["y"] + r["height"] * 3 / 4)
    if reverse:
        y, end = end, y
        if retain_y is not None:
            # Leave room for inertial scrolling while keeping forward progress.
            step = max(r["height"] // 5, retain_y - r["y"] - r["height"] // 16)
            end = max(end, y - step)
    device.adb("shell", f"input swipe {x} {y} {x} {end} 500")
    time.sleep(0.7)


def _paginate(device, page, matches, context, limit, cursor, key, reverse=False, allow_repeated=False, boundary=None, empty_checkpoint=None, swipe=_swipe_list):
    def checkpoint(rows):
        raw = json.dumps([*context, rows], sort_keys=True).encode()
        return hashlib.sha256(raw).hexdigest()

    prior = None
    gap = False
    token = None
    resume = int(cursor is not None)
    pages = []
    seen = set()
    collected = {}
    stop = "limit"

    for index in range(-resume, limit):
        listing, rows = page()
        # A single long message can span several half-viewport swipes.
        # Its accessibility text and native ID can stay identical throughout.
        spanning = key != "id" and any(
            row.get("identifier") in ("com.Slack:id/message_layout", "com.Slack:id/message_details_layout")
            and row["rect"]["height"] * 2 >= listing["rect"]["height"]
            for row in listing.get("children") or []
        )
        if key:
            signature = tuple(row[key] for row in rows)
            evidence = rows or (empty_checkpoint(listing) if empty_checkpoint else None)
            token = checkpoint(evidence) if evidence else None
            if index < 0 and cursor != token:
                raise StaleCursor()
            if prior and not (not signature and listing.get(_VERIFIED_ROOT_JOIN)):
                # Both viewports are in display order. Shared IDs must form
                # a contiguous suffix/prefix at the join, before filtering.
                upper, lower = (prior, signature) if reverse else (signature, prior)
                overlap = len(set(upper).intersection(lower))
                if not overlap or upper[-overlap:] != lower[:overlap]:
                    gap = True
            prior = signature
            fresh = []
            for row in rows:
                previous = collected.get(row[key])
                if previous is not None:
                    require(previous == row if key == "id" else previous["text"] == row["text"])
                    continue
                collected[row[key]] = row
                fresh.append(row)
            rows = fresh
        else:
            def screen_key(items):
                return tuple((item["author"], item["text"]) for item in items)

            signature = screen_key(rows)
            # Before any movement is observed, a slow first swipe can look
            # like exhaustion. Re-read only: never swipe or copy links again.
            if index == 1 and not allow_repeated and not spanning and signature in seen:
                for delay in (0.25, 0.5):
                    time.sleep(delay)
                    listing, rows = page()
                    signature = screen_key(rows)
                    if signature not in seen:
                        break
        # A filtered viewport can repeat while scrolling through a long
        # post or unlisted rows. Only the explicit page budget bounds it.
        boundary_reason = boundary(listing) if boundary else None
        if not (allow_repeated or spanning) and signature in seen and not boundary_reason:
            stop = "repeated_view"
            break
        seen.add(signature)
        if index >= 0:
            pages.append([row for row in rows if matches(row)])
        if boundary_reason:
            stop = boundary_reason
            break
        if index + 1 == limit:
            break
        swipe(device, listing, reverse)
    extra = {}
    if key:
        if stop == "limit" and cursor is not None and token == cursor:
            stop = "repeated_view"
        extra = {"gap_detected": gap, "next_cursor": token if stop in ("limit", "reply_count_matched") else None}
    return extra, pages, stop


def search_screen(device, profile, expected, editing):
    ids = [profile[k] for k in ("workspace_id", "field", "button", "results", "tab")]
    require(len(set(ids)) == len(ids) and profile["workspace"].strip())
    require(all(re.fullmatch("[a-zA-Z0-9_]+", key) for key in ids))
    blocked = {"message_input_field", "messages_list", "replies_list", "message_layout"}

    nodes = device.view()
    workspace = control(nodes, profile["workspace_id"])
    require(device.visible(workspace) and label(workspace) == profile["workspace"])
    field = control(nodes, profile["field"])
    require(device.visible(field) and field.get("text") == expected)
    if editing:
        require(field.get("focused") is True and field.get("type") == "android.widget.EditText")
        require(one(x for x in nodes if x.get("focused") is True) is field)
        require(not any(x.get("identifier") in {
            "com.Slack:id/" + key for key in blocked | {profile["results"]}
        } for x in nodes))
        button = control(nodes, profile["button"])
        require(device.visible(button) and label(button) == "Search")
        require(button.get("clickable") is True and button.get("enabled", True))
        return button
    return nodes

def scoped_field(device, nodes, expected):
    bar = control(nodes, "nav_search_bar")
    field = control(walk([bar]), "nav_search_text_input")
    require(device.visible(bar) and device.visible(field))
    require(field.get("type") == "android.widget.MultiAutoCompleteTextView")
    require(field.get("text") == expected)
    require(not any(n.get("identifier") in ("com.Slack:id/message_input_field",
                "com.Slack:id/messages_list", "com.Slack:id/replies_list") for n in nodes))
    return field


def channel_results(device, nodes, channel, *, hits=None):
    tabs = control(nodes, "nav_search_tab_layout")
    require(device.visible(tabs))
    selected = {label(n) for n in walk([tabs]) if n.get("selected") and device.visible(n) and label(n)}
    count = re.fullmatch(r"Messages ([0-9]{1,9})", one(selected))
    require(count)
    listing = control(nodes, "recyclerview")
    inside = viewport(device, listing)
    require(device.visible(listing))
    rows = []
    for row in listing.get("children") or []:
        if row.get("type") != "android.widget.RelativeLayout" or not inside(row):
            continue
        parts = list(walk([row]))
        if not any(x.get("identifier") == "com.Slack:id/search_channel_name" for x in parts):
            continue
        title = control(parts, "search_channel_name")
        require(inside(title) and chrome(title) == channel)
        if not any(x.get("identifier") == "com.Slack:id/msg_text" for x in parts):
            continue
        name, body = control(parts, "name"), control(parts, "msg_text")
        if inside(name) and inside(body) and label(body):
            rows.append(dict(author=label(name), text=label(body)))
            if hits is not None:
                hits.append(row)
    empty = [n for n in walk([listing]) if n.get("identifier") == "com.Slack:id/empty_search_view"]
    if empty:
        panel = one(empty)
        require(count[1] == "0" and inside(panel))
        one(x for x in walk([panel]) if label(x) == "Nothing turned up" and inside(x))
        require(not any(x.get("identifier") in ("com.Slack:id/search_channel_name",
                        "com.Slack:id/msg_text") for x in walk([listing])))
    else:
        require(rows and len(rows) <= int(count[1]))
    return dict(status="ok", scope="visible_channel_search", complete=False,
                displayed_total=int(count[1]), messages=rows)


def channel_query(channel, query):
    from datetime import date
    require(re.fullmatch(r"[a-z0-9_-]{1,80}", channel))
    prefix = f"in:#{channel} "
    require(len(prefix + query) <= 500)
    sender = None
    terms = re.findall(r'"[\w-]+(?: [\w-]+)*"|[^" ]+', query)
    require(terms and " ".join(terms) == query)
    for term in terms:
        if term.startswith('"'):
            require("OR" not in term[1:-1].upper().split())
            continue
        if term in ("is:thread", "has:pin") or re.fullmatch(r"has(?:my)?::[a-zA-Z0-9_+-]{1,80}:", term):
            continue
        if term.startswith("from:"):
            require(sender is None)
            sender = term[5:]
            require(sender == "me" or re.fullmatch(r"@[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}", sender))
            require(sender.lower() not in ("@here", "@channel", "@everyone"))
            continue
        require(term.upper() != "OR" and re.fullmatch(
            r"[\w-]+|(?:after|before|on):[0-9]{4}-[0-9]{2}-[0-9]{2}", term))
        if ":" in term:
            date.fromisoformat(term.split(":")[1])
    return prefix, prefix + query


def file_panel(device, channel, query):
    """Observe only the selected native Files tab for the existing query."""
    _, expected = channel_query(channel, query)
    nodes = device.view()
    scoped_field(device, nodes, expected)
    tabs = control(nodes, "nav_search_tab_layout")
    pager = control(nodes, "pager")
    require(device.visible(tabs) and device.visible(pager))
    selected = {label(n) for n in walk([tabs]) if n.get("selected") and device.visible(n) and label(n)}
    match = re.fullmatch(r"Files (0|[1-9][0-9]{0,8})", one(selected))
    require(match)
    total = int(match[1])
    panel = one(n for n in pager.get("children") or []
                if n.get("identifier") == "com.Slack:id/compose_view" and viewport(device, pager)(n))
    empty = any(label(n) == "Nothing turned up" and viewport(device, panel)(n) for n in walk([panel]))
    require(empty == (total == 0))
    return panel, total


def channel_file_count(device, channel, query):
    _, total = file_panel(device, channel, query)
    return dict(status="ok", scope="channel_file_count", displayed_total=total, complete=False)


def file_rows(device, panel):
    inside = viewport(device, panel)
    for node in walk([panel]):
        if (node.get("type") == "android.view.View" and node.get("clickable")
                and inside(node) and label(node).startswith("File, ")):
            yield node


def _file_metadata(device, panel, total):
    files = []
    for node in file_rows(device, panel):
        fields = label(node).split(", ")
        require(len(fields) == 4 and all(v.isprintable() and v.strip() for v in fields))
        _, filename, author, day = fields
        require(day in ("Today", "Yesterday"))
        files.append(dict(filename=filename, author=author, displayed_date=day))
    require(len(files) <= total and bool(files) == bool(total))
    return files


def visible_files(device, channel, query, *, pages=None):
    require(pages is None or (type(pages) is int and 1 <= pages <= 8))
    panel, total = file_panel(device, channel, query)
    files = _file_metadata(device, panel, total)
    if pages is None:
        return dict(status="ok", scope="visible_file_results", complete=False,
                    displayed_total=total, files=files)
    observations = [files]
    while len(observations) < pages and len(files) < total:
        require(device.visible(panel))
        _swipe_list(device, panel, reverse=True)
        panel, current = file_panel(device, channel, query)
        require(current == total)
        files = _file_metadata(device, panel, total)
        observations.append(files)
    return dict(status="ok", scope="channel_file_viewports", complete=False,
                displayed_total=total, pages=observations, overlap_possible=True,
                untrusted=True)


def preview_lines(device, web):
    inside = viewport(device, web)
    lines = []
    for node in web.get("children") or []:
        require(inside(node) and node.get("type") == "android.widget.TextView")
        rect = node["rect"]
        if not lines or rect["y"] > lines[-1][0]:
            require(label(node) == str(len(lines) + 1))
            lines.append([rect["y"], rect["x"] + rect["width"], None])
        else:
            y, edge, text = lines[-1]
            require(rect["y"] == y and rect["x"] > edge and text is None)
            lines[-1][2] = label(node)
    require(lines and any(line[2] for line in lines))
    return "\n".join(line[2] or "" for line in lines)


def file_identity(device, profile):
    """Bind a unique visible snippet to the same post before and after copying."""
    fields = {"channel", "author", "filename", "permalink"}
    optional = {"file_text_id", "file_todo_id"}
    require(fields <= set(profile) <= fields | optional)
    pins = [profile[k] for k in optional if k in profile]
    require(all(isinstance(v, str) and re.fullmatch(r"F[A-Z0-9]{7,}", v) for v in pins))
    require(len(set(pins)) <= 1)
    text_id = profile.get("file_text_id")
    name, target = profile["filename"], profile["permalink"]
    require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}\.txt", name))
    post = re.fullmatch(r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})/p[0-9]{16}", target)
    require(post and profile["channel"].strip() and profile["author"].strip())

    file_pattern = re.compile(r"https://" + re.escape(post[1]) +
                              r"/files/[UW][A-Z0-9]{7,}/(F[A-Z0-9]{7,})/" + re.escape(name))

    def locate():
        box = channel_list(device, profile["channel"])
        require(device.visible(box))
        inside = viewport(device, box)
        row = one(n for n in box["children"] if n.get("identifier") == "com.Slack:id/message_layout"
                  and any(x.get("identifier") == "com.Slack:id/snippet_preview_view" for x in walk([n])))
        parts = list(walk([row]))
        author = control(parts, "name")
        snippet = control(parts, "snippet_preview_view")
        body = control(parts, "msg_text")
        require(all(inside(n) for n in (row, author, snippet, body)))
        require(label(author) == profile["author"] and label(body))
        content = None
        if text_id:
            field = control(walk([snippet]), "snippet_preview_text")
            require(inside(field) and viewport(device, snippet)(field) and label(field))
            content = label(field)
        return box, body, snippet, content

    def verify():
        box, body, _, content = locate()
        text = label(body)
        press_for_link(device, box, body)
        require(device.copy_message_url(False) == target)
        return text, content

    device.observed_url = None
    try:
        evidence = verify()
        _, body, snippet, content = locate()
        require((label(body), content) == evidence)
        device.tap(snippet, True)
        menu = device.view()
        one(n for n in menu if n.get("identifier") == "com.Slack:id/title"
            and label(n) == name and device.visible(n))
        copy = one(n for n in menu if label(n) == "Copy link" and device.visible(n))
        url = device.copy_link(copy)
        match = file_pattern.fullmatch(url)
        require(match and all(match[1] == pin for pin in pins) and verify() == evidence)
        result = dict(status="ok", scope="visible_post_file", filename=name, file_id=match[1],
                      file_link=url, permalink=target, channel=post[2])
        if "file_todo_id" in profile:
            actions = {"Clear to-do": "clear", "Add to to-dos": "add"}
            found = [actions[label(n)] for n in menu if n.get("identifier") == "com.Slack:id/title"
                     and device.visible(n) and label(n) in actions]
            result["todo_action"] = found[0] if len(found) == 1 else None
        if text_id:
            result.update(text=content, complete=False, untrusted=True)
        return result
    finally:
        copied = device.observed_url
        device.observed_url = None
        if copied and (copied == target or file_pattern.fullmatch(copied)):
            if device.cli("io", "clipboard", "get")["text"] == copied:
                device.cli("io", "clipboard", "set", " ")
                require(not device.cli("io", "clipboard", "get")["text"].strip())


def file_preview(device, profile, query):
    require(set(profile) == {"channel", "filename", "author"})
    name, author = profile["filename"], profile["author"]
    require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}\.txt", name))
    require(author.strip() and "," not in author and author.isprintable())

    def locate():
        panel, count = file_panel(device, profile["channel"], query)
        require(count > 0)
        prefix = f"File, {name}, {author}, "
        row = one(n for n in file_rows(device, panel) if label(n).startswith(prefix))
        date = label(row)[len(prefix):]
        require(date in ("Today", "Yesterday"))
        return row, count, date

    row, total, day = locate()
    device.tap(row)
    for _ in range(10):
        time.sleep(0.4)
        nodes = device.view()
        if any(n.get("type") == "android.webkit.WebView" and n.get("children") for n in nodes):
            break
    web = one(n for n in nodes if n.get("type") == "android.webkit.WebView" and device.visible(n))
    for value in (name, author, "Close"):
        one(n for n in nodes if label(n) == value and device.visible(n)
            and n["rect"]["y"] + n["rect"]["height"] <= web["rect"]["y"])
    try:
        content = preview_lines(device, web)
    finally:
        device.back()
    require(locate()[1:] == (total, day))
    return dict(status="ok", scope="visible_text_preview", untrusted=True, filename=name, author=author,
                displayed_date=day, text=content, complete=False)


def search_text_matches(snippet, body):
    """Match exact text or a long, line-aligned native search excerpt."""
    if snippet == body:
        return True
    if not snippet.endswith(" … "):
        return False
    parts = [part.strip(" ") for part in snippet[:-3].split(" … ")]
    lines = [line.strip(" ") for line in body.split("\n") if line.strip(" ")]
    return (len(parts) >= 3 and all(parts) and sum(map(len, parts)) >= 100
            and len(lines) >= len(parts) and lines[:len(parts)-1] == parts[:-1]
            and lines[len(parts)-1].startswith(parts[-1])
            and (len(lines) > len(parts) or lines[-1] != parts[-1]))


def _search_signature(data, hits):
    # A refresh can replace a result without changing its author or snippet.
    fields = ("com.Slack:id/search_message_date", "com.Slack:id/message_time")
    return data["displayed_total"], tuple(
        (message["author"], message["text"],
         tuple((n["identifier"], label(n)) for n in walk([row]) if n.get("identifier") in fields))
        for message, row in zip(data["messages"], hits, strict=True)
    )


def resolve_search(device, channel, query, target, index, *, scroll=False, expected_page=None):
    """Resolve one visible, unambiguous recent top-level hit, never a guessed ID."""
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo

    match = re.fullmatch(r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})", target)
    require(match and type(index) is int and index >= 0)
    _, expected = channel_query(channel, query)

    def result_date(day):
        if day in ("Today", "Yesterday"):
            return today - timedelta(days=int(day == "Yesterday"))
        # Never infer a missing year or a locale-dependent numeric date.
        match = re.fullmatch(r"([A-Z][a-z]{2}) ([1-9]|[12][0-9]|3[01]), ([0-9]{4})", day)
        require(match)
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        return date(int(match[3]), months.index(match[1]) + 1, int(match[2]))

    def hit():
        nodes = device.view()
        scoped_field(device, nodes, expected)
        hits = []
        data = channel_results(device, nodes, channel, hits=hits)
        if expected_page is not None:
            require(_search_signature(data, hits) == expected_page)
        require(index < len(hits))
        row = hits[index]
        require(row.get("clickable") is True)
        date_node = control(walk([row]), "search_message_date")
        require(viewport(device, row)(date_node) and not date_node.get("clickable"))
        day = label(date_node)
        clock = label(control(walk([row]), "message_time"))
        result_date(day)
        clock = clock.removeprefix(day + " at ")
        require(re.fullmatch(r"(?:[1-9]|1[012]):[0-5][0-9] [AP]M", clock))
        message = data["messages"][index]
        require(data["messages"].count(message) == 1)
        return date_node, message, day, clock

    def original(box):
        inside = viewport(device, box)
        matches = []
        for row in box["children"]:
            if row.get("identifier") != "com.Slack:id/message_layout" or not inside(row):
                continue
            parts = list(walk([row]))
            if any(n.get("identifier") == "com.Slack:id/msg_text" and search_text_matches(message["text"], label(n)) for n in parts):
                matches.append(parts)
        parts = one(matches)
        for field, value in (("name", message["author"]), ("message_time", clock)):
            node = control(parts, field)
            observed = label(node)
            if field == "message_time":
                observed = observed.removeprefix(day + " at ")
            require(inside(node) and observed == value)
        body = control(parts, "msg_text")
        require(inside(body))
        return box, body

    zone = ZoneInfo(device.adb("shell", "getprop persist.sys.timezone").strip())
    today = date.fromisoformat(device.adb("shell", "date +%F").strip())
    date_node, message, day, clock = hit()
    # The row center can activate a mention, avatar or embedded URL.
    device.tap(date_node)
    nodes = device.view()
    thread = any(n.get("identifier") == "com.Slack:id/replies_list" for n in nodes)
    listing = thread_list if thread else channel_list
    box = listing(device, channel, nodes=nodes)
    for _ in range(7 if scroll and not thread else 0):
        rows = [n for n in box["children"] if n.get("identifier") == "com.Slack:id/message_layout"]
        # A sliver of the next row may be exposed before its text is loaded.
        bodies = [n for n in walk(rows) if n.get("identifier") == "com.Slack:id/msg_text"]
        if len(bodies) != 1 or search_text_matches(message["text"], label(bodies[0])):
            break
        if not any(row["rect"]["height"] * 2 >= box["rect"]["height"] for row in rows):
            break
        require(device.visible(box))
        _swipe_list(device, box, reverse=True)
        box = channel_list(device, channel)
    try:
        box, body = original(box)
    except ValueError:
        device.back()
        require(hit()[1:] == (message, day, clock))
        raise
    press_for_link(device, box, body)
    url = device.copy_message_url(False)
    _, current_body = original(listing(device, channel))
    require(label(current_body) == label(body))
    device.back()
    require(hit()[1:] == (message, day, clock))
    parent = None
    if thread:
        params = re.fullmatch(r"thread_ts=([0-9]{10}\.[0-9]{6})&cid=" + match[2], url.partition("?")[2])
        require(params)
        parent = params[1]
    stamp = device.message_ts(url, parent, target={"host": match[1], "channel_id": match[2]})
    require(not thread or stamp > parent)
    local = datetime.fromtimestamp(int(stamp.split(".")[0]), zone)
    require(local.date() == result_date(day))
    require(local.strftime("%I:%M %p").lstrip("0") == clock)
    return dict(status="ok", scope="visible_search_hit", complete=False,
                channel=match[2], ts=stamp, permalink=url, thread_ts=parent,
                text_is_excerpt=label(body) != message["text"], **message)


def scan_search(device, channel, query, limit, *, target=None):
    """Retain every observation unless explicitly resolving native links."""
    require(type(limit) is int and 1 <= limit <= 8)
    _, expected = channel_query(channel, query)
    totals = set()

    identities = {}
    hits = []

    def advance(device, listing, reverse):
        retain_y = hits[-1]["rect"]["y"] if target and hits else None
        _swipe_list(device, listing, reverse, retain_y=retain_y)

    def snapshot():
        nodes = device.view()
        scoped_field(device, nodes, expected)
        hits.clear()
        result = channel_results(device, nodes, channel, hits=hits)
        totals.add(result["displayed_total"])
        require(len(totals) == 1)
        signature = _search_signature(result, hits) if target else None
        return control(nodes, "recyclerview"), result["messages"], signature

    def page():
        listing, messages, signature = snapshot()
        if target is None:
            return listing, messages
        linked = []
        for index, expected_row in enumerate(messages):
            hit = resolve_search(device, channel, query, target, index, scroll=True, expected_page=signature)
            require(all(hit[k] == expected_row[k] for k in ("author", "text")))
            listing, _, returned = snapshot()
            require(returned == signature)
            resolved = {**expected_row, "ts": hit["ts"], "permalink": hit["permalink"]}
            resolved.update({key:hit[key] for key in ("channel", "thread_ts") if key in hit})
            if hit.get("text_is_excerpt"):
                resolved["text_is_excerpt"] = True
            require(identities.setdefault(hit["ts"], resolved) == resolved)
            linked.append(resolved)
        require(len({row["ts"] for row in linked}) == len(linked))
        return listing, linked

    extra, pages, stop = _paginate(device, page, lambda _: True, [], limit, None, "ts" if target else None,
                               reverse=True, allow_repeated=True, swipe=advance,
                               boundary=lambda _: "empty_results" if totals == {0} else None)
    if target is not None:
        total = one(totals)
        verified = len(identities)
        require(sum(map(len, pages)) == verified <= total)
        coverage = dict(visible_total=total, verified=verified,
                        status="count_matched" if verified == total else "partial")
        return dict(status="ok", scope="linked_channel_search_viewports", complete=False,
                    search_coverage=coverage,
                    displayed_total=total, pages=pages, stop=stop, gap_detected=extra["gap_detected"],
                    untrusted=True)
    overlaps = []
    for left, right in zip(pages, pages[1:]):
        overlaps.append(max((n for n in range(1, min(len(left), len(right)) + 1)
                             if left[-n:] == right[:n]), default=0))
    return dict(status="ok", scope="channel_search_viewports", complete=False,
                displayed_total=one(totals), pages=pages, stop=stop,
                possible_overlap=overlaps, overlap_possible=True)


def channel_search(device, channel, query):
    prefix, full = channel_query(channel, query)
    field = scoped_field(device, device.view(), prefix)
    require(field.get("focused") is True)
    device.fill(full)
    for _ in range(8):
        time.sleep(0.35)
        nodes = device.view()
        require(scoped_field(device, nodes, full).get("focused") is True)
        options = [n for n in nodes if n.get("identifier") == "com.Slack:id/container"
                   and n.get("clickable") and device.visible(n)
                   and any(x.get("identifier") == "com.Slack:id/title" and device.visible(x)
                           and label(x) == full + " ∙ Search in Slack" for x in walk([n]))]
        if options:
            device.tap(one(options))
            break
    else:
        raise ValueError("search_action_unverified")
    for _ in range(10):
        time.sleep(0.4)
        nodes = device.view()
        scoped_field(device, nodes, full)
        if any(n.get("identifier") in ("com.Slack:id/search_channel_name",
                    "com.Slack:id/empty_search_view") for n in nodes):
            return channel_results(device, nodes, channel)
    raise ValueError("search_results_unverified")


def workspace_search(device, profile, query):
    """Submit a single search from an operator-calibrated, already open screen."""
    require(0 < len(query) <= 500 and query.strip() and query.isprintable())
    if set(profile) == {"channel"}:
        return channel_search(device, profile["channel"], query)
    search_screen(device, profile, "", True)
    device.fill(query)
    device.tap(search_screen(device, profile, query, True))
    for _ in range(8):
        time.sleep(0.4)
        nodes = search_screen(device, profile, query, False)
        if not any(x.get("identifier") == "com.Slack:id/" + profile["results"] for x in nodes):
            continue
        tab = control(nodes, profile["tab"])
        require(device.visible(tab) and label(tab) == "Messages" and tab.get("selected") is True)
        listing = control(nodes, profile["results"])
        require(device.visible(listing))
        return {"status": "ok", "scope": "visible_search_results", "complete": False,
                "messages": extract(device, listing, "", "")}
    raise ValueError("search_unverified")


def open_device():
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
    return device


def check_layout(device, kind, config):
    """Return only structural evidence from the same guards used by reads."""
    report = {"status": "matched", "layout": kind}
    if kind == "canvas-format":
        device.unlocked()
        require(device.foreground() == SLACK)
        raw = json.loads(device.cli("dump", "ui", "--format", "raw")["rawData"])
        require(device.foreground() == SLACK)
        nodes = [n for n in walk(raw["hierarchy"]) if n.get("visible") and device.visible(n)]
        one(n for n in nodes if n.get("text") == "Format")
        one(n for n in nodes if n.get("content-desc") == "Close")
        styles = {"Big heading", "Medium heading", "Small heading", "body"}
        known = styles | {"Bold", "Italic", "Underline", "Strikethrough", "Bullet list",
                          "Numbered list", "Checklist", "Block quote", "Code", "Link"}
        states = {}
        for n in nodes:
            children = n.get("children") or []
            if not n.get("checkable") or len(children) != 1:
                continue
            child = children[0]
            name = child.get("content-desc") or child.get("text")
            if name not in known:
                continue
            require(child.get("visible") and device.visible(child) and name not in states)
            require(n.get("clickable") and n.get("enabled") and type(n.get("checked")) is bool)
            states[name] = n["checked"]
        require(styles <= states.keys() and "Bold" in states)
        require(sum(states[k] for k in styles) == 1)
        # IME initial offsets can remain stale when the visible selection moves.
        return report | {"available": sorted(states), "checked": sorted(k for k in states if states[k]),
                         "selection_verified": False}
    if kind == "attachments":
        sheet = control(device.view(), "design_bottom_sheet")
        box = control(walk([sheet]), "actions_recycler_view")
        require(device.visible(sheet) and viewport(device, sheet)(box))
        inside = viewport(device, box)
        known = {"Upload a file":"upload_file", "Recent files":"recent_files",
                 "Recent canvases":"recent_canvases", "Create a List Item":"create_list_item"}
        found = []
        for row in box.get("children") or []:
            if not (row.get("clickable") and row.get("enabled", True) and inside(row)):
                continue
            for node in walk([row]):
                if node.get("identifier") == "com.Slack:id/title" and inside(node) and label(node) in known:
                    found.append(known[label(node)])
        require(found and len(found) == len(set(found)))
        return report | {"visible_actions":found}
    if kind == "search":
        profile = json.loads(config)
        if set(profile) == {"channel"}:
            require(re.fullmatch(r"[a-z0-9_-]{1,80}", profile["channel"]))
            field = scoped_field(device, device.view(), "in:#" + profile["channel"] + " ")
            require(field.get("focused") is True)
        else:
            search_screen(device, profile, "", True)
        return report
    if kind == "members":
        profile = json.loads(config)
        if set(profile) == {"channel"}:
            # Diagnostic only: Android can show a blank All Members page
            # even for a channel whose header reports one member.
            nodes = device.view()
            header = control(nodes, "channel_member_list_toolbar_container")
            tabs = control(nodes, "channel_member_list_tabs")
            field = control(nodes, "multi_select_view")
            blank = control(nodes, "empty_state_view")
            require(all(device.visible(n) for n in (header, tabs, field, blank)))
            titles = {chrome(n).removeprefix(" \u2060") for n in walk([header])
                      if n.get("type") == "android.widget.TextView" and device.visible(n)}
            require(profile["channel"].strip() and titles == {profile["channel"]})
            require(any(label(n) == "All Members" and n.get("selected") is True
                        and device.visible(n) for n in walk([tabs])))
            require(label(field) == "Search" and not field.get("focused"))
            require(not blank.get("children"))
            return {"status":"unavailable", "reason":"member_rows_not_visible"}
        _, rows = member_page(device, profile, "")
        require(rows)
        return report | {"rows": len(rows), "ids": all(row["id"] for row in rows)}
    require(kind in ("channel", "thread"))
    listing = (channel_list if kind == "channel" else thread_list)(device, config)
    require(device.visible(listing))
    rows = extract(device, listing, "", "")
    require(rows)
    return report | {"rows": len(rows)}


def open_scan_thread(device, title, target, profile):
    """Find the operator-pinned own parent in the already open solo channel."""
    match = re.fullmatch(r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})/p([0-9]{10})([0-9]{6})", target)
    require(match and isinstance(profile, dict) and set(profile) == {"author","sha256"})
    require(profile["author"].strip() and re.fullmatch("[0-9a-f]{64}", profile["sha256"]))
    device.p = dict(channel=title, channel_id=match[2], host=match[1], private=True,
                    author=profile["author"], anchor_author=profile["author"], auto_open=True)
    device.req = dict(channel_id=match[2], thread_ts=match[3]+"."+match[4])
    nodes = device.view()
    device.header(nodes)
    require(device.solo_channel(nodes))
    device.empty(nodes)
    device.hide_keyboard()
    device.scan_parent_margin = True
    device.resolve_parent(body_digest=profile["sha256"])
    device.wait_clipboard()
    device.open_thread(readback=True)
    device.hide_keyboard()


def read(title, query, *, thread=False, author="", limit=None, target=None, search_profile=None, members_profile=None, opener=None, **filters):
    device = open_device()
    if opener is not None:
        open_scan_thread(device, title, target, opener)
    if members_profile is not None:
        if limit is not None:
            return scan_members(device, members_profile, limit, query, **filters)
        return members(device, members_profile, query)
    if search_profile is not None:
        return workspace_search(device, search_profile, query)
    if limit is not None:
        return scan(device, title, limit, query, author, thread, target, **filters)
    return {
        "status": "ok",
        "scope": "visible_replies_only" if thread else "visible_rows_only",
        "complete": False,
        "messages": thread_rows(device, title, query, author)
        if thread
        else visible(device, title, query),
    }


def actor_tab_label(emoji, count):
    return f". {count} {'person' if count == 1 else 'people'} reacted with {emoji}"


def visible_reactors(device, nodes, emoji, count):
    """Calibrated English reaction sheet; labels are not Slack user IDs."""
    sheet = control(nodes, "design_bottom_sheet")
    parts = list(walk([sheet]))
    if sum(n.get("identifier") == "com.Slack:id/emoji_container" for n in parts) > 1:
        selected = [n for n in walk([control(parts, "sliding_tabs")]) if n.get("selected") is True]
        tab = control(selected, "emoji_container")
        number = control(selected, "reaction_count")
        require(label(tab) == actor_tab_label(emoji, count))
    else:
        tab = control(parts, "emoji_container")
        number = control(parts, "reaction_count")
    title = control(parts, "emoji_name")
    listing = control(parts, "recycler_view")
    require(all(device.visible(x) for x in (sheet, tab, number, title, listing)))
    require(label(title) == f":{emoji}:" and label(number) == str(count))
    inside = viewport(device, listing)
    actors = []
    for row in listing.get("children") or []:
        if row.get("identifier") != "com.Slack:id/sk_list_user_view" or not inside(row):
            continue
        fields = list(walk([row]))
        name = control(fields, "text_primary")
        handle = control(fields, "text_secondary")
        if inside(name) and inside(handle) and label(name).strip() and label(handle).strip():
            actors.append(dict(name=label(name), handle=label(handle), id=None))
    require(0 < len(actors) <= count)
    return actors


def reactor_details(ui, emoji, additional=()):
    """Inspect an already attested solo-channel message without toggling a chip."""
    def inspect():
        nodes = ui.view()
        ui.header(nodes)
        require(ui.solo_channel(nodes))
        parts = list(walk([ui.row(nodes, ui.p["anchor"])]))
        counts = reaction_counts(parts, viewport(ui, control(nodes, "messages_list")))
        require(counts)
        selected = {k: one(c for c in counts if c["name"] == k)["count"] for k in (emoji, *additional)}
        chip = one(n for n in parts if n.get("clickable") and ui.visible(n)
                   and label(n).startswith(emoji + " emoji, "))
        return chip, selected

    ui.wait_clipboard()
    chip, counts = inspect()
    require(ui.deadline is None or time.time() < ui.deadline)
    ui.tap(chip, True)
    sheet = ui.view()
    control(sheet, "design_bottom_sheet")
    results = []
    try:
        for key, count in counts.items():
            require(ui.deadline is None or time.time() < ui.deadline)
            if sum(n.get("identifier") == "com.Slack:id/emoji_container" for n in sheet) > 1:
                tabs = control(sheet, "sliding_tabs")
                target = one(t for t in tabs["children"] if any(
                    n.get("identifier") == "com.Slack:id/emoji_container"
                    and label(n) == actor_tab_label(key, count) for n in walk([t])))
                if target.get("selected") is not True:
                    require(target.get("clickable") and ui.visible(target))
                    ui.tap(target)
                    sheet = ui.view()
            actors = visible_reactors(ui, sheet, key, count)
            results.append(dict(emoji=key, count=count, visible_actors=actors))
    finally:
        ui.back()
    require(inspect()[1] == counts)
    require(ui.link(ui.p["anchor"]) == ui.req["ts"])
    require(ui.deadline is None or time.time() < ui.deadline)
    payload = {"reactions": results} if additional else results[0]
    return dict(status="ok", complete=False, **payload, **ui.receipt)
