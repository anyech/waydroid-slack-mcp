"""Screen-local extraction plus independently enabled scrolling and link capture."""

import hashlib
import json
import re
import time
import unicodedata

from .android import private_group_header, NoSafeMargin, check_surface, loading_home, press_for_link, viewport, SLACK, Channel, chrome, control, label, one, require, walk


def canvas_snapshot(device, *, allow_blank=False):
    nodes = [n for n in device.view() if device.visible(n)]
    header = tuple(label(n) for n in nodes if n.get("type") == "android.widget.TextView"
                   and n["rect"]["y"] < 95 and label(n).strip())
    require(header)
    web = one(n for n in nodes if n.get("type") == "android.webkit.WebView")
    field = one(n for n in walk([web]) if n.get("type") == "android.widget.EditText"
                and device.visible(n))
    more = one(n for n in nodes if n.get("clickable") and label(n) == "Open more actions")
    require(isinstance(field.get("text"), str))
    require(allow_blank or re.search(r"[^\s\u200b\ufffc]", field["text"]))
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


def copy_canvas_digest(device, more, host):
    device.tap(more)
    time.sleep(0.7)
    menu = [n for n in device.view() if device.visible(n)]
    one(n for n in menu if label(n) == "Share in Slack")
    copy = one(n for n in menu if label(n) == "Copy link")
    link = ""
    try:
        link = device.copy_link(copy)
        digest = hashlib.sha256(link.encode()).hexdigest()
        if host is not None:
            require(link.startswith("https://" + host + "/docs/"))
    finally:
        device.observed_url = None
        if (link.startswith("https://")
                and device.cli("io", "clipboard", "get")["text"] == link):
            device.cli("io", "clipboard", "set", " ")
            require(not device.cli("io", "clipboard", "get")["text"].strip())
    device.wait_clipboard()
    return digest


def canvas_fingerprint(device, host):
    """Observe the open editor, never configure or authorize it."""
    CanvasEditor.host({"host": host})
    more, before, _ = canvas_snapshot(device, allow_blank=True)
    first = copy_canvas_digest(device, more, host)
    more, middle, _ = canvas_snapshot(device, allow_blank=True)
    require(before == middle)
    require(copy_canvas_digest(device, more, host) == first)
    require(canvas_snapshot(device, allow_blank=True)[1] == before)
    return dict(status="observed", link_sha256=first,
                text_exposed=bool(re.search(r"[^\s\u200b\ufffc]", before[1])))


def visible_canvas(device, pin, *, host=None, wait=False, diagnose_blank=False):
    """Verify the already-open canvas without navigating or editing."""
    require(re.fullmatch(r"[0-9a-f]{64}", pin))

    for attempt in range(6):
        try:
            more, before, _ = canvas_snapshot(device, allow_blank=diagnose_blank and (not wait or attempt == 5))
            break
        except ValueError:
            if not wait or attempt == 5:
                raise
            time.sleep(0.5)
    require(copy_canvas_digest(device, more, host) == pin)
    require(canvas_snapshot(device, allow_blank=diagnose_blank)[1] == before)
    if diagnose_blank and not re.search(r"[^\s\u200b\ufffc]", before[1]):
        return {"status": "unavailable", "reason": "canvas_text_not_exposed"}
    return dict(status="ok", scope="visible_canvas", text=before[1], complete=False, untrusted=True)


def canvas_tab(device, nodes):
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
        entries.append(("add_label" if name.casefold() == "add canvas" else "present", row))
    return entries[0] if len(entries) == 1 else None


def canvas_tab_state(device, nodes):
    entry = canvas_tab(device, nodes)
    return entry[0] if entry else None


def channel_canvas(device, pin, profile, link, *, diagnose_blank=False):
    """Navigate only to an existing canvas; never use the creation control."""
    require(re.fullmatch("[a-f0-9]{64}", pin))
    require(isinstance(profile, dict) and set(profile) == {"channel", "workspace"})
    require(all(isinstance(v, str) and v.strip() for v in profile.values()))
    details = verified_channel_details(device, profile, link, from_channel=True)
    require(details["channel_link"] == link and details["canvas_tab_state"] == "present")
    open_details_panel(device, profile["channel"])

    def existing():
        nodes = device.view()
        for title in ("#" + profile["channel"], "Messages", "Members", "Settings & details"):
            one(n for n in nodes if device.visible(n) and chrome(n) == title)
        entry = canvas_tab(device, nodes)
        require(entry and entry[0] == "present")
        return entry[1]

    row = existing()
    require(existing() == row)
    device.tap(row)
    options = {"diagnose_blank": True} if diagnose_blank else {}
    return visible_canvas(device, pin, host=link.split("/")[2], wait=True, **options)


def details_channel_bar(device, nodes, title):
    listing = channel_list(device, title, nodes=nodes)
    device.empty(nodes)
    require(device.visible(listing) and not any(n.get("identifier") in {
        "com.Slack:id/replies_list", "com.Slack:id/message_details_toolbar"} for n in nodes))
    bar = (control(nodes, "toolbar_compose")
           if any(n.get("identifier") == "com.Slack:id/toolbar_compose" for n in nodes)
           else device.private_toolbar(nodes))
    require(bar.get("clickable") and bar.get("enabled", True))
    require(bar["rect"]["y"] + bar["rect"]["height"] <= listing["rect"]["y"])
    return bar


def _private_marker(device, bar):
    # Only the native, untagged private_toolbar layout attests privacy.
    # Missing or clipped evidence does not mean public.
    if not bar.get("identifier"):
        icon = bar["children"][0]
        if label(icon) == "Private" and device.visible(icon):
            return True
    return None


def open_details_panel(device, title):
    bar = details_channel_bar(device, device.view(), title)
    marker = _private_marker(device, bar)
    device.tap(bar)
    return marker


def restore_details_channel(device, title):
    device.back()
    nodes = device.view()
    if not any(n.get("identifier") == "com.Slack:id/messages_list" for n in nodes):
        for text in ("#" + title, "Members", "Settings & details", "Open more actions"):
            one(n for n in nodes if device.visible(n) and chrome(n) == text)
        device.tap(one(n for n in nodes if device.visible(n) and label(n) == "Messages"))
        nodes = device.view()
    return _private_marker(device, details_channel_bar(device, nodes, title))


def verified_channel_details(device, profile, link, *, discover_host=None, from_channel=False, from_search=False):
    """Verify a pinned link or independently observe it twice on a pinned host."""
    pattern = r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})"
    if discover_host is not None:
        require(link is None and re.fullmatch(r"[a-z0-9-]+(?:\.enterprise)?\.slack\.com", discover_host))
    else:
        require(link and re.fullmatch(pattern, link))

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

    if from_search:
        require(not from_channel)
        navigate_channel(device, profile["channel"])
        from_channel = True
        for attempt in range(6):
            if any(n.get("identifier") == "com.Slack:id/messages_list" for n in device.view()):
                break
            require(attempt < 5)
            time.sleep(0.35)
    if from_channel:
        before_private = open_details_panel(device, profile["channel"])
    before = sheet()
    count = member_count(before)
    canvas = canvas_tab_state(device, before)
    after = before
    for _ in range(2 if discover_host else 1):
        device.tap(item(after, "Open more actions"))
        menu = device.view()
        item(menu, "Channel details")
        observed = device.copy_link(item(menu, "Copy channel link"))
        match = re.fullmatch(pattern, observed)
        require(match and (not discover_host or match[1] == discover_host))
        if link is None:
            link = observed
        require(observed == link)
        after = sheet()
        if canvas_tab_state(device, after) != canvas:
            canvas = None
        if member_count(after) != count:
            count = None
    device.tap(item(after, "Settings & details"))
    result = channel_details(device, profile)
    if from_channel:
        after_private = restore_details_channel(device, profile["channel"])
        if before_private is True and after_private is True:
            result["observed_private"] = True
    return result | {"channel_id": match[2], "channel_link": link,
                                                "displayed_member_count": count, "canvas_tab_state": canvas}


class HomeLoading(ValueError):
    pass


class SearchLoading(ValueError):
    pass


class SearchFieldOccupied(ValueError):
    pass


class SuggestionsUnverified(ValueError):
    pass


def suggestion_reader(query, kind):
    if kind == "full_name":
        require(1 <= len(query) <= 80 and all(
            token.casefold() != "or" and re.fullmatch(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", token)
            for token in query.split(" ")))
        return full_name_suggestions
    pattern, read = {"user": (r"[a-zA-Z0-9_.-]{1,80}", user_suggestion),
                     "name": (r"(?!OR\Z)[^\W\d_]{1,80}", name_suggestions),
                     "people": (r"[a-zA-Z0-9_.-]{1,80}", people_suggestions),
                     "channel": (r"[a-z0-9_-]{1,80}", channel_suggestions)}[kind]
    require(re.fullmatch(pattern, query))
    return read


def query_suggestions(device, query, kind, *, focus=False):
    """Only type a configured token into a verified empty autocomplete field."""
    read = suggestion_reader(query, kind)

    def check(expected):
        autocomplete_field(device, device.view(), expected)

    nodes, field = autocomplete_start(device, focus=focus)
    if focus and not field.get("focused"):
        landing = control(nodes, "find_with_header_container")
        require(device.visible(landing) and control(walk([landing]), "nav_search_text_input") is field)
        require(field.get("clickable") is True and field.get("enabled", True))
        device.tap(field)
        check("")
    try:
        device.fill(query)
        previous = None
        for attempt in range(6):
            if attempt:
                time.sleep(0.3)
            check(query)
            try:
                current = read(device, query)
            except ValueError:
                previous = None
                continue
            if current == previous:
                return current
            previous = current
        raise SuggestionsUnverified()
    finally:
        check(query)
        device.fill("")
        check("")


def autocomplete_start(device, *, focus=False, reuse=None):
    placeholders = {"com.Slack:id/skeleton_title", "com.Slack:id/skeleton_image"}
    for attempt in range(4):
        if attempt:
            time.sleep(0.4)
        nodes = device.view()
        field = control(nodes, "nav_search_text_input")
        existing = field.get("text")
        require(isinstance(existing, str))
        autocomplete_field(device, nodes, existing, retained=focus or bool(existing))
        if existing and existing != reuse:
            raise SearchFieldOccupied()
        lists = [n for n in nodes if n.get("identifier") == "com.Slack:id/recyclerview"]
        rows = (one(lists).get("children") or []) if lists else []
        if not rows or not all(n.get("identifier") in placeholders for n in rows):
            return nodes, field
    raise SearchLoading()


def autocomplete_field(device, nodes, query, *, retained=False):
    field = scoped_field(device, nodes, query)
    focused = [n for n in nodes if n.get("focused") is True]
    require((retained and not focused) or one(focused) is field)
    require(not any(n.get("identifier") == "com.Slack:id/nav_search_tab_layout" for n in nodes))


def autocomplete_list(device, query, *, retained=False):
    nodes = device.view()
    autocomplete_field(device, nodes, query, retained=retained)
    listing = control(nodes, "recyclerview")
    require(device.visible(listing))
    return listing


def channel_candidates(device, prefix, *, retained=False, navigating=False):
    """Visible channel suggestions; preserve namesakes without inferring IDs."""
    require(re.fullmatch(r"[a-z0-9_-]{1,80}", prefix))
    listing = autocomplete_list(device, prefix, retained=retained)
    if navigating:
        # A cropped or disabled namesake still makes the destination ambiguous.
        require(sum(1 for n in walk([listing])
                    if n.get("identifier") == "com.Slack:id/channel_name"
                    and chrome(n) == prefix) <= 1)
    inside = viewport(device, listing)
    for row in listing.get("children") or []:
        if not (inside(row) and row.get("type") == "android.view.ViewGroup"
                and row.get("clickable") is True and row.get("enabled", True)):
            continue
        parts = list(walk([row]))
        if not any(n.get("identifier") == "com.Slack:id/channel_icon" for n in parts):
            continue
        icon = control(parts, "channel_icon")
        title = control(parts, "channel_name")
        name = chrome(title)
        if inside(icon) and inside(title) and name.startswith(prefix):
            yield name, row


def navigate_channel(device, title):
    require(re.fullmatch(r"[a-z0-9_-]{1,80}", title))
    _, field = autocomplete_start(device, reuse=title)
    retained = field["text"] == title
    if not retained:
        device.fill(title)

    def matches():
        return [row for name, row in channel_candidates(device, title, retained=retained, navigating=True)
                if name == title]

    try:
        for attempt in range(6):
            rows = matches()
            if rows:
                break
            require(attempt < 5)
            time.sleep(0.3)
        row = one(rows)
        time.sleep(0.3)
        require(one(matches()) == row)
        box = row["rect"]
        x, y = box["x"] + box["width"] // 2, box["y"] + box["height"] // 2
        for child in walk(row["children"]):
            if child.get("clickable"):
                r = child["rect"]
                require(not (r["x"] <= x < r["x"] + r["width"] and
                             r["y"] <= y < r["y"] + r["height"]))
    except ValueError:
        if not retained:
            autocomplete_field(device, device.view(), title)
            device.fill("")
        raise
    device.tap(row)


def channel_suggestions(device, prefix):
    names = [name for name, _ in channel_candidates(device, prefix)]
    require(names)
    return dict(status="ok", scope="visible_channel_suggestions", complete=False,
                untrusted=True, names=names)


def visible_people(device, query, *, partial=False):
    listing = autocomplete_list(device, query)
    inside = viewport(device, listing)
    for row in listing.get("children") or []:
        if row.get("identifier") != "com.Slack:id/sk_list_user_view" or not inside(row):
            continue
        parts = list(walk([row]))
        if partial and not any(label(n) for n in parts):
            continue
        primary = control(parts, "text_primary")
        require(inside(primary) and label(primary).strip())
        details = [n for n in parts if n.get("identifier") == "com.Slack:id/text_secondary"]
        secondary = one(details) if details else None
        require(partial or (secondary and inside(secondary)))
        handle = None
        if secondary and inside(secondary):
            match = re.fullmatch(r"∙ @([a-zA-Z0-9_.-]{1,80})", label(secondary))
            if match:
                handle = match[1]
        yield label(primary), handle


def full_name_suggestions(device, expected):
    people = [dict(display_name=name, handle=handle, user_id=None)
              for name, handle in visible_people(device, expected, partial=True)
              if name in (expected, expected + " (you)")]
    require(people)
    return dict(status="ok", scope="visible_full_name", complete=False,
                untrusted=True, people=people)


def name_suggestions(device, prefix):
    return people_suggestions(device, prefix, name_only=True)


def people_suggestions(device, prefix, *, name_only=False):
    """Keep namesakes, but never return arbitrary subtitle or contact fields."""
    token = prefix.casefold()
    people = []
    for name, handle in visible_people(device, prefix, partial=True):
        if name_only:
            matched = any(part.casefold().startswith(token) for part in name.split())
        else:
            matched = name.casefold().startswith(token) or (handle and handle.casefold().startswith(token))
        if matched:
            people.append(dict(display_name=name, handle=handle, user_id=None))
    require(people)
    scope = "visible_name_prefix" if name_only else "visible_people_prefix"
    return dict(status="ok", scope=scope, complete=False, untrusted=True, people=people)


def user_suggestion(device, handle):
    """Exact handle from an already open autocomplete, never a stable ID."""
    require(re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", handle))
    matches = [name for name, account in visible_people(device, handle) if account == handle]
    return dict(status="ok", scope="visible_user_suggestion", complete=False,
                untrusted=True, display_name=one(matches), handle=handle, user_id=None)


def custom_emoji_panel(device, *, continuation=False):
    """Read only fully visible image labels in the already-open Custom picker."""
    nodes = device.view()
    panel = one(n for n in nodes if n.get("type") == "android.view.View"
                and any(label(c) == "Custom" and c.get("type") == "android.view.View"
                        for c in n.get("children") or []))
    require(device.visible(panel))
    inside = viewport(device, panel)
    parts = panel["children"]

    def unique(kind, text):
        node = one(n for n in parts if n.get("type") == kind and label(n) == text)
        require(inside(node) and not node.get("clickable"))
        return node["rect"]["y"]

    field = one(n for n in parts if n.get("type") == "android.widget.EditText")
    require(inside(field) and not label(field) and not field.get("focused"))
    category = unique("android.view.View", "Custom")
    require(unique("android.widget.TextView", "Emoji") < field["rect"]["y"] < category)
    header = category
    if not continuation or any(label(n) == "Custom" and n.get("type") == "android.widget.TextView"
                               for n in parts):
        header = unique("android.widget.TextView", "Custom")
        require(header > category)
    bottom = panel["rect"]["y"] + panel["rect"]["height"]
    labels = []
    for node in parts:
        if not inside(node) or node["rect"]["y"] <= header:
            continue
        if node.get("type") == "android.widget.TextView" and not node.get("clickable"):
            break
        r = node["rect"]
        if continuation and r["height"] < r["width"]:
            continue
        if (node.get("type") == "android.widget.ImageView" and node.get("clickable")
                and node.get("enabled", True) and r["y"] + r["height"] < bottom
                and label(node).strip()):
            labels.append(label(node))
    require(labels)
    return panel, labels


def emoji_swipe(device, panel):
    require(panel["rect"]["height"] >= device.size[1] * 0.85)
    cells = [n["rect"] for n in panel["children"]
             if n.get("type") == "android.widget.ImageView" and n.get("clickable")
             and n["rect"]["height"] == n["rect"]["width"]]
    ys = sorted({r["y"] for r in cells})
    require(len(ys) >= 4)
    first = sorted((r["x"], r["width"]) for r in cells if r["y"] == ys[0])
    low, high = ys[1], ys[-2]
    lanes = [(x + w + right) // 2 for (x, w), (right, _) in zip(first, first[1:])
             if right - x - w >= 16]
    for n in panel["children"]:
        r = n["rect"]
        if n.get("clickable") and r["y"] <= high and r["y"] + r["height"] >= low:
            lanes = [x for x in lanes if not r["x"] - 6 <= x <= r["x"] + r["width"] + 6]
    require(lanes and high - low >= 60)
    x = min(lanes, key=lambda v: abs(v - device.size[0] // 2))
    require(panel["rect"]["x"] < x < panel["rect"]["x"] + panel["rect"]["width"])
    require(0 < low < high < device.size[1])
    device.adb("shell", f"input swipe {x} {high} {x} {high - (high-low)*2//3} 620")


def emoji_checkpoint(panel, labels):
    geometry = [node["rect"] for node in panel["children"]
                if node.get("type") == "android.widget.ImageView"]
    return page_checkpoint(("custom_emoji", panel["rect"], geometry), labels)


def visible_custom_emoji(device, *, expand=False, pages=None, cursor=None):
    resume = cursor is not None
    require(not resume or (pages is not None and not expand))
    panel, labels = custom_emoji_panel(device, continuation=resume)
    if resume and cursor != emoji_checkpoint(panel, labels):
        raise StaleCursor()
    height = device.size[1]
    if expand and panel["rect"]["height"] < height * 0.85:
        require(panel["rect"]["height"] <= height * 0.65)
        handle = one(n for n in panel["children"] if n.get("clickable")
                     and n.get("enabled", True) and device.visible(n)
                     and n.get("type") == "android.view.View"
                     and any(label(c) == "Drag handle" for c in n.get("children") or []))
        require(handle["rect"]["y"] <= panel["rect"]["y"])
        device.tap(handle)
        for attempt in range(4):
            expanded, current = custom_emoji_panel(device)
            if expanded["rect"]["height"] >= height * 0.85:
                require(current[:len(labels)] == labels)
                labels = current
                break
            require(attempt < 3)
            time.sleep(0.25)
    if pages is not None:
        require(1 <= pages <= 8)
        results, overlaps = ([] if resume else [labels]), []
        stop = "limit"
        for index in range(0 if resume else 1, pages):
            fresh, same = custom_emoji_panel(device, continuation=resume or index > 1)
            require(fresh == panel and same == labels)
            emoji_swipe(device, panel)
            time.sleep(0.8)
            panel, current = custom_emoji_panel(device, continuation=True)
            if current == labels:
                stop = "repeated_view"
                break
            common = [i for i in range(2, min(len(labels), len(current)) + 1)
                      if labels[-i:] == current[:i]]
            overlaps.append(one(common))
            results.append(current)
            labels = current
        return dict(status="ok", scope="custom_emoji_pages", complete=False,
                    untrusted=True, pages=results, overlap=overlaps, stop=stop,
                    next_cursor=emoji_checkpoint(panel, labels) if stop == "limit" else None)
    return dict(status="ok", scope="visible_custom_emoji", complete=False,
                untrusted=True, labels=labels)


def _navigation(device, selected, workspace=None):
    device.unlocked()
    require(device.foreground() == SLACK)
    raw = json.loads(device.cli("dump", "ui", "--format", "raw")["rawData"])
    require(device.foreground() == SLACK)
    nodes = [n for n in walk(raw["hierarchy"]) if n.get("visible") and device.visible(n)]
    top = menu_height = None
    if selected == "Home":
        menu = one(n for n in nodes if n.get("content-desc") == "Workspace menu")
        top = menu["rect"]["y"]
        require(workspace and top < device.size[1] // 5)
        one(n for n in nodes if n.get("class") == "android.widget.TextView"
            and n.get("text") == workspace and n["rect"]["y"] == top)
        menu_height = menu["rect"]["height"]
    tabs = [one(n for n in nodes if n.get("text") == title
                and n["rect"]["y"] > device.size[1] * 0.8) for title in ("Home", "DMs", "Search")]
    active = one(n for n in nodes if n.get("selected") is True
                 and n["rect"]["y"] > device.size[1] * 0.8
                 and any(c is tab for c in walk([n]) for tab in tabs))
    selected_index = ("Home","DMs","Search").index(selected)
    require([tab for tab in tabs if any(c is tab for c in walk([active]))] == [tabs[selected_index]])
    if selected == "Home" and loading_home(raw["hierarchy"]):
        raise HomeLoading()
    return nodes, tabs, top, menu_height, active["rect"]["y"]


def _switch_tab(device, tabs, index):
    target = tabs[index]
    label_node = one(n for n in device.view() if label(n) == target["text"]
                     and n.get("rect") == target["rect"] and device.visible(n))
    require("mInputShown=false" in device.adb("shell", "dumpsys input_method"))
    device.tap(label_node)


def channel_search_from_home(device, workspace, title):
    require(re.fullmatch(r"[a-z0-9_-]{1,80}", title))
    _switch_tab(device, _navigation(device, "Home", workspace)[1], 2)
    nodes, field = autocomplete_start(device, focus=True, reuse=title)
    # The IME can hide the raw bottom-tab nodes. Never dismiss it over an
    # unrelated query, and reacquire the field if dismissing changed focus.
    if "mInputShown=true" in device.adb("shell", "dumpsys input_method"):
        device.hide_keyboard()
        nodes, field = autocomplete_start(device, focus=True, reuse=title)
    _navigation(device, "Search")
    if not field["text"] and not field.get("focused"):
        landing = control(nodes, "find_with_header_container")
        require(device.visible(landing) and control(walk([landing]), "nav_search_text_input") is field)
        require(field.get("clickable") is True and field.get("enabled", True))
        device.tap(field)
        autocomplete_start(device)


def query_from_home(device, workspace, query, kind):
    suggestion_reader(query, kind)
    _switch_tab(device, _navigation(device, "Home", workspace)[1], 2)
    autocomplete_start(device, focus=True)
    try:
        result = query_suggestions(device, query, kind, focus=True)
    except SuggestionsUnverified:
        # Only leave a search whose cleanup succeeded and still owns no input.
        autocomplete_start(device, focus=True)
        result = None
    device.hide_keyboard()
    tabs = _navigation(device, "Search")[1]
    autocomplete_start(device, focus=True)
    _switch_tab(device, tabs, 0)
    _navigation(device, "Home", workspace)
    if result is None:
        raise SuggestionsUnverified()
    return result


def _home_page(device, workspace):
    """Only the English Home layout with corroborated private unread rows."""
    nodes, _, top, menu_height, bottom = _navigation(device, "Home", workspace)
    rows = []
    for row in nodes:
        if (not row.get("clickable") or row.get("class") != "android.view.View"
                or len(row.get("children") or []) != 1):
            continue
        children = row["children"][0].get("children") or []
        if len(children) != 2:
            continue
        title = children[1]
        if (title.get("class") != "android.widget.TextView" or not title.get("visible")
                or not viewport(device, row)(title)):
            continue
        match = re.fullmatch(r"([a-z0-9_-]{1,80}), unread, Private", title.get("content-desc") or "")
        if not match:
            continue
        require(chrome(title) == match[1])
        r = row["rect"]
        if top + menu_height <= r["y"] and r["y"] + r["height"] < bottom:
            rows.append((match[1], r))
    require(rows)
    return rows


def _home_region(rows):
    # Only swipe inside a continuous stack of verified channel rows.
    rects = sorted((r for _, r in rows), key=lambda r: r["y"])
    groups = []
    for rect in rects:
        if groups:
            prev = groups[-1][-1]
            end = prev["y"] + prev["height"]
            if rect["y"] < end:
                return None
            if rect["y"] == end:
                groups[-1].append(rect)
                continue
        groups.append([rect])
    rects = max(groups, key=lambda group: sum(r["height"] for r in group))
    if len(rects) < 3:
        return None
    x = max(r["x"] for r in rects)
    width = min(r["x"] + r["width"] for r in rects) - x
    height = sum(r["height"] for r in rects)
    if width >= 100 and height >= 150:
        return {"rect": dict(x=x, y=rects[0]["y"], width=width, height=height)}


def home_channels(device, workspace, *, pages=1):
    require(type(pages) is int and 1 <= pages <= 8)
    result = dict(status="ok", scope="visible_private_unread_home", complete=False,
                  untrusted=True)
    batches = []
    stop = "page_limit"
    for index in range(pages):
        rows = _home_page(device, workspace)
        names = [name for name, _ in rows]
        if pages == 1:
            return dict(result, names=names)
        if batches and names == batches[-1]:
            stop = "repeated_view"
            break
        batches.append(names)
        if index + 1 < pages:
            region = _home_region(rows)
            if region is None:
                stop = "insufficient_region"
                break
            _swipe_list(device, region, reverse=True, min_height=150)
    return dict(result, pages=batches, stop=stop)


def profile_from_home(device, workspace, account, expected, *, email_pin=None):
    def opener():
        _navigation(device, "Home", workspace)
        return one(n for n in device.view() if device.visible(n) and n.get("clickable")
                   and n["rect"]["y"] < device.size[1] / 5
                   and any(label(c) == "User menu for " + account for c in walk([n])))

    require(workspace.strip() and account.strip() and expected.strip())
    device.tap(opener())
    menu = device.view()
    for title in ("Preferences", "Set a status"):
        one(n for n in menu if label(n) == title and device.visible(n))
    row = one(n for n in menu if device.visible(n) and n.get("clickable")
              and n["rect"]["y"] < device.size[1] / 4
              and any(label(c) == account for c in walk([n])))
    device.tap(row)
    nodes = device.view()
    one(n for n in nodes if n.get("identifier") == "com.Slack:id/button"
        and n.get("type") == "android.widget.Button" and n.get("clickable")
        and label(n).casefold() == "edit profile" and device.visible(n))
    if email_pin:
        visible_profile(device, expected, nodes=nodes)
        listing = control(nodes, "profile_recyclerView")
        if not any(n.get("identifier") == "com.Slack:id/heading_text_view" and
                   label(n).casefold() == "contact information" for n in walk([listing])):
            require(device.visible(listing))
            _swipe_list(device, listing, True)
            nodes = device.view()
    result = visible_profile(device, expected, nodes=nodes, email_pin=email_pin)
    device.back()
    opener()
    return result | {"scope":"home_self_profile_header"}


def visible_profile(device, expected, *, nodes=None, email_pin=None):
    """Displayed fields only. A name match is not proof of account identity."""
    if nodes is None:
        nodes = device.view()
    require(expected.strip() and not any(n.get("identifier") in {
        "com.Slack:id/message_input_field", "com.Slack:id/messages_list",
        "com.Slack:id/replies_list"} for n in nodes))
    toolbar = control(nodes, "toolbar")
    require(device.visible(toolbar))
    one(n for n in walk([toolbar]) if label(n) == "Profile" and device.visible(n))
    listing = control(nodes, "profile_recyclerView")
    header = control(walk([listing]), "profile_header_holder")
    inside = viewport(device, listing)

    def field(key):
        values = [n for n in walk([header]) if n.get("identifier") == "com.Slack:id/profile_" + key]
        if not values:
            return None
        node = one(values)
        return (label(node) or None) if inside(node) else None

    require(field("name") == expected)
    result = dict(status="ok", scope="visible_profile_header", complete=False,
                untrusted=True, user_id=None, name=expected, title=field("title"),
                presence_text=field("presence_text"))
    if email_pin is not None:
        require(re.fullmatch(r"[a-f0-9]{64}", email_pin))
        rows = listing["children"]
        section = one(i for i, row in enumerate(rows)
                      if row.get("identifier") == "com.Slack:id/profile_section_heading_container"
                      and inside(row) and any(x.get("identifier") == "com.Slack:id/heading_text_view"
                      and inside(x) and label(x).casefold() == "contact information" for x in walk([row])))
        emails = []
        for row in rows[section+1:]:
            if row.get("identifier") == "com.Slack:id/profile_section_heading_container":
                break
            if row.get("identifier") != "com.Slack:id/container":
                continue
            parts = list(walk([row]))
            if not any(n.get("identifier") == "com.Slack:id/subtitle" and label(n) == "Work" for n in parts):
                continue
            title = control(parts, "title")
            require(inside(row) and inside(title) and inside(control(parts, "subtitle")))
            if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", label(title)):
                emails.append(label(title))
        require(hashlib.sha256(one(emails).encode()).hexdigest() == email_pin)
        result["work_email_verified"] = True
    return result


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


def _attachment_layout(listing):
    keys = {"com.Slack:id/" + k for k in (
        "name", "msg_text", "file_name", "file_frame_layout", "snippet_preview_view")}
    return tuple(tuple((n["identifier"], label(n), tuple(sorted(n["rect"].items())))
                       for n in walk([card]) if n.get("identifier") in keys)
                 for card in listing["children"])


def scan_file_targets(profile, title, target, thread, allowed):
    from .core import message_reference, validate_filename
    require(target and allowed is None)
    if thread:
        require(isinstance(profile, list) and "?" not in target)
        host, channel, parent = message_reference(target)
        require(channel[0] in "CG")
    items = profile if isinstance(profile, list) else [profile]
    require(1 <= len(items) <= 8)
    fields = {"channel", "author", "filename", "permalink"}
    result = {}
    for item in items:
        require(isinstance(item, dict) and fields <= set(item) <= fields | {"file_text_id","file_todo_id"})
        require(all(isinstance(v, str) and v.strip() for v in item.values()))
        require(item["channel"] == title)
        validate_filename(item["filename"])
        url = item["permalink"]
        if thread:
            reply_host, reply_channel, stamp = message_reference(url, allow_reply=True)
            require((reply_host, reply_channel) == (host, channel) and stamp > parent)
            require(url.endswith(f"?thread_ts={parent}&cid={channel}"))
            require(not item["filename"].endswith(".txt"))
        else:
            require(re.fullmatch(re.escape(target) + r"/p[0-9]{16}", url))
        group = result.setdefault(url, [])
        require(len(group) < 4 and all(
            old["author"] == item["author"] and old["filename"] != item["filename"]
            for old, _ in group))
        pins = set(item[k] for k in item.keys() - fields)
        require(len(pins) <= 1 and all(re.fullmatch(r"F[A-Z0-9]{7,}", v) for v in pins))
        group.append(({k:item[k] for k in fields}, pins))
    return result


def scan(device, title, limit, query="", author="", thread=False, target=None,
         *, oldest=None, latest=None, inclusive=False, cursor=None, include_reactions=False, allowed=None, include_parent=False, direction="older", file_profile=None, root_pin=None):
    require(direction in ("older", "newer"))
    forward = direction == "newer"
    if root_pin is not None:
        require(forward and thread and include_parent and target and cursor is None)
    if file_profile is not None:
        file_targets = scan_file_targets(file_profile, title, target, thread, allowed)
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

    def root_card(listing):
        return device.parent_card(list(walk([listing])))

    def split_files(card):
        if card.get("identifier") == "com.Slack:id/message_details_layout":
            return []
        return [label(control(walk([part]), "file_name")) for part in card["children"]]

    def snapshot():
        listing = (thread_list if thread else channel_list)(device, title)
        require(device.visible(listing))
        if root_pin is not None:
            cards = [row for row in listing.get("children") or []
                     if row.get("identifier") == "com.Slack:id/message_details_layout"]
            require(cards or parent is not None)
            if cards:
                parts = list(walk([root_card(listing)]))
                names = [n for n in parts if n.get("identifier") == "com.Slack:id/name"]
                bodies = [n for n in parts if n.get("identifier") == "com.Slack:id/msg_text"]
                if parent is None:
                    require(names and bodies and viewport(device, listing)(one(names)))
                if names:
                    require(label(one(names)) == root_pin["author"])
                if bodies:
                    require(hashlib.sha256(label(one(bodies)).encode()).hexdigest() == root_pin["sha256"])
        return listing

    totals, verified, checkpoint_ids = set(), set(), set()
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
                if row["permalink"] not in file_targets or not matches(row):
                    continue
                attachments = []
                group = file_targets[row["permalink"]]
                layout = _attachment_layout(listing) if len(group) > 1 else None
                for metadata, pins in group:
                    require(row["author"] == metadata["author"])
                    info = file_identity(device, metadata)
                    require(info["permalink"] == row["permalink"] and info["filename"] == metadata["filename"])
                    require(not pins or info["file_id"] in pins)
                    if layout is not None:
                        require(_attachment_layout(snapshot()) == layout)
                    attachments.append({k: info[k] for k in ("filename", "file_id")})
                require(len({item["file_id"] for item in attachments}) == len(attachments))
                if len(attachments) == 1:
                    row["attachment"] = attachments[0]
                else:
                    row["attachments"] = attachments
        if include_parent and parent is None:
            listing = snapshot()
            children = listing.get("children") or []
            if children and children[0].get("identifier") == "com.Slack:id/message_details_layout":
                card = root_card(listing)
                files = split_files(card)
                parts = list(walk([card]))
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
                    if files:
                        bar = control(parts, "message_details_thread_actions_bar")
                        button = control(walk([bar]), "overflow_actions_icon")
                        require(button.get("clickable") and button.get("enabled", True))
                        require(viewport(device, listing)(bar) and viewport(device, listing)(button))
                        require(root_card(snapshot()) == card)
                        device.tap(button)
                    else:
                        press_for_link(device, listing, body)
                    url = device.copy_message_url(False)
                    ts = device.message_ts(url, target=identity)
                    require(url.partition("?")[0] == target)
                    current = root_card(snapshot())
                    require(split_files(current) == files)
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
        if forward and resuming:
            checkpoint_ids.update(row['ts'] for row in rows)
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
        card = root_card(listing)
        body = control(walk([card]), "msg_text")
        require(label(body) == parent["text"])
        return ["root", parent["ts"], parent["text"], *split_files(card)]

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
        extra["resume_cursor"] = cursor
        if thread:
            extra["direction"] = direction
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
        if (cursor and stop == "repeated_view" and not extra["gap_detected"]
                and verified == checkpoint_ids and not any(pages)):
            extra["continuation_status"] = "no_progress"
    if parent is not None:
        if not (forward and cursor) and matches(parent):
            extra["parent"] = parent
    if target:
        # Attach only to returned rows, after filtering and checkpointing.
        linked = [row for page in pages for row in page]
        if "parent" in extra:
            linked.append(extra["parent"])
        for row in linked:
            row["known_message"] = {
                "permalink": row["permalink"],
                "body_sha256": hashlib.sha256(row["text"].encode()).hexdigest(),
            }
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


def _swipe_list(device, listing, reverse, *, retain_y=None, min_height=200):
    r = listing["rect"]
    require(r["height"] >= min_height and r["width"] >= 100)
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


def page_checkpoint(context, rows):
    raw = json.dumps([*context, rows], sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def _paginate(device, page, matches, context, limit, cursor, key, reverse=False, allow_repeated=False, boundary=None, empty_checkpoint=None, swipe=_swipe_list):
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
            token = page_checkpoint(context, evidence) if evidence else None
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
                    if key == "id":
                        require(previous == row)
                        continue
                    require(all(previous.get(k) == row.get(k)
                                for k in ("text", "channel", "thread_ts", "broadcast")))
                    for field in ("attachment", "attachments"):
                        if field in previous and field in row:
                            require(previous[field] == row[field])
                    before, now = previous.get("author"), row.get("author")
                    if before and now:
                        require(before == now)
                    if not before and now:
                        # Keep the strongest evidence without rewriting a prior page.
                        collected[row[key]] = row
                        if not matches(previous) and matches(row):
                            fresh.append(row)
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
        if not (allow_repeated or spanning or (key and rows)) and signature in seen and not boundary_reason:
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


def channel_results(device, nodes, channel, *, hits=None, result_channels=None):
    tabs = control(nodes, "nav_search_tab_layout")
    require(device.visible(tabs))
    selected = {label(n) for n in walk([tabs]) if n.get("selected") and device.visible(n) and label(n)}
    count = re.fullmatch(r"Messages ([0-9]{1,9})", one(selected))
    require(count)
    listing = control(nodes, "recyclerview")
    inside = viewport(device, listing)
    require(device.visible(listing))
    rows = []
    excluded = 0
    for row in listing.get("children") or []:
        if row.get("type") != "android.widget.RelativeLayout" or not inside(row):
            continue
        parts = list(walk([row]))
        if not any(x.get("identifier") == "com.Slack:id/search_channel_name" for x in parts):
            continue
        title = control(parts, "search_channel_name")
        require(inside(title))
        if result_channels is None:
            require(chrome(title) == channel)
        if not any(x.get("identifier") == "com.Slack:id/msg_text" for x in parts):
            continue
        name, body = control(parts, "name"), control(parts, "msg_text")
        if inside(name) and inside(body) and label(body):
            if result_channels is not None and chrome(title) not in result_channels:
                if chrome(title) and label(name).strip() and label(body).strip():
                    excluded += 1
                continue
            rows.append(dict(author=label(name), text=label(body)))
            if result_channels is not None:
                rows[-1]["channel"] = chrome(title)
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
        require(0 < len(rows) + excluded <= int(count[1]))
    scope = "visible_workspace_search" if result_channels is not None else "visible_channel_search"
    result = dict(status="ok", scope=scope, complete=False,
                displayed_total=int(count[1]), messages=rows)
    if excluded and not rows:
        result["reason"] = "no_allowed_visible_rows"
    return result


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


def file_rows(device, panel, *, prefix="File, "):
    inside = viewport(device, panel)
    for node in walk([panel]):
        if (node.get("type") == "android.view.View" and node.get("clickable")
                and inside(node) and label(node).startswith(prefix)):
            yield node


def _absolute_display_date(day):
    from datetime import date
    match = re.fullmatch(r"([A-Z][a-z]{2}) ([1-9]|[12][0-9]|3[01]), ([0-9]{4})", day)
    require(match)
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return date(int(match[3]), months.index(match[1]) + 1, int(match[2]))


def _file_metadata(device, panel, total):
    files = []
    for node in file_rows(device, panel):
        fields = label(node).split(", ", 3)
        require(len(fields) == 4 and all(v.isprintable() and v.strip() for v in fields))
        _, filename, author, day = fields
        if day not in ("Today", "Yesterday"):
            _absolute_display_date(day)
        files.append(dict(filename=filename, author=author, displayed_date=day))
    canvases = sum(1 for _ in file_rows(device, panel, prefix="Canvas, "))
    visible = len(files) + canvases
    require(visible <= total and bool(visible) == bool(total))
    return files, canvases


def visible_files(device, channel, query, *, pages=None):
    require(pages is None or (type(pages) is int and 1 <= pages <= 8))
    panel, total = file_panel(device, channel, query)
    files, canvases = _file_metadata(device, panel, total)
    if pages is None:
        return dict(status="ok", scope="visible_file_results", complete=False,
                    displayed_total=total, files=files, visible_canvas_count=canvases)
    observations = [files]
    canvas_counts = [canvases]
    while len(observations) < pages and len(files) + canvases < total:
        require(device.visible(panel))
        _swipe_list(device, panel, reverse=True)
        panel, current = file_panel(device, channel, query)
        require(current == total)
        files, canvases = _file_metadata(device, panel, total)
        observations.append(files)
        canvas_counts.append(canvases)
    return dict(status="ok", scope="channel_file_viewports", complete=False,
                displayed_total=total, pages=observations, visible_canvas_counts=canvas_counts, overlap_possible=True,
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
    """Bind a visible attachment to the same post before and after copying."""
    from .core import message_reference, validate_filename
    from .android import png_frame
    fields = {"channel", "author", "filename", "permalink"}
    optional = {"file_text_id", "file_todo_id"}
    require(fields <= set(profile) <= fields | optional)
    pins = [profile[k] for k in optional if k in profile]
    require(all(isinstance(v, str) and re.fullmatch(r"F[A-Z0-9]{7,}", v) for v in pins))
    require(len(set(pins)) <= 1)
    text_id = profile.get("file_text_id")
    name, target = profile["filename"], profile["permalink"]
    validate_filename(name)
    named = not name.endswith(".txt")
    require(not named or not pins)
    host, channel, stamp = message_reference(target, allow_reply=named)
    reply = "?" in target
    require(channel[0] in "CG" and profile["channel"].strip() and profile["author"].strip())
    if reply:
        require(named and not target.endswith(f"?thread_ts={stamp}&cid={channel}"))
    listing = "replies_list" if reply else "messages_list"

    file_pattern = re.compile(r"https://" + re.escape(host) +
                              r"/files/[UW][A-Z0-9]{7,}/(F[A-Z0-9]{7,})/" + re.escape(name))

    def locate():
        box = (thread_list if reply else channel_list)(device, profile["channel"])
        require(device.visible(box))
        inside = viewport(device, box)
        def candidate(row):
            for item in walk([row]):
                if (name.endswith(".png") and item.get("identifier") == "com.Slack:id/file_frame_layout"
                        and label(item) == "Open image: " + name + "."):
                    return True
                if named and item.get("identifier") == "com.Slack:id/file_name" and label(item) == name:
                    return True
                if name.endswith((".txt", ".md")) and item.get("identifier") == "com.Slack:id/snippet_preview_view":
                    return True
            return False

        row = one(n for n in box["children"] if n.get("identifier") == "com.Slack:id/message_layout"
                  and candidate(n))
        parts = list(walk([row]))
        author = control(parts, "name")
        if name.endswith(".png") and any(n.get("identifier") == "com.Slack:id/image_preview_view" for n in parts):
            snippet = png_frame(parts, name)
            require(viewport(device, row)(snippet))
            require(not any(n.get("identifier") in ("com.Slack:id/file_name","com.Slack:id/snippet_preview_view") for n in parts))
        elif named and any(n.get("identifier") == "com.Slack:id/file_preview_view" for n in parts):
            filename = one(n for n in parts if n.get("identifier") == "com.Slack:id/file_name"
                           and label(n) == name)
            snippet = one(n for n in parts if n.get("identifier") == "com.Slack:id/file_preview_view"
                          and control(walk([n]), "file_name") is filename)
            require(inside(filename) and viewport(device, snippet)(filename)
                    and viewport(device, row)(snippet))
            require(not any(n.get("identifier") == "com.Slack:id/snippet_preview_view" for n in parts))
        else:
            require(name.endswith((".txt", ".md")))
            require(not any(n.get("identifier") == "com.Slack:id/file_name" for n in parts))
            snippet = control(parts, "snippet_preview_view")
        body = control(parts, "msg_text")
        require(all(inside(n) for n in (row, author, snippet, body)))
        require(label(author) == profile["author"] and label(body))
        content = None
        if text_id:
            field = control(walk([snippet]), "snippet_preview_text")
            require(inside(field) and viewport(device, snippet)(field) and label(field))
            content = label(field)
        return box, row, body, snippet, content

    def verify():
        box, row, body, _, content = locate()
        text = label(body)
        if named:
            device.press_card_menu(row, [box], listing)
        else:
            press_for_link(device, box, body)
        require(device.copy_message_url(False) == target)
        return text, content

    device.observed_url = None
    try:
        evidence = verify()
        _, _, body, snippet, content = locate()
        require((label(body), content) == evidence)
        device.tap(snippet, True)
        menu = device.view()
        one(n for n in menu if n.get("identifier") == "com.Slack:id/title"
            and label(n) == name and device.visible(n))
        copy = one(n for n in menu if label(n) == "Copy link" and device.visible(n))
        url = device.copy_link(copy)
        match = file_pattern.fullmatch(url)
        require(match and all(match[1] == pin for pin in pins) and verify() == evidence)
        result = dict(status="ok", scope="visible_reply_file" if reply else "visible_post_file", filename=name, file_id=match[1],
                      file_link=url, permalink=target, channel=channel)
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
        if date not in ("Today", "Yesterday"):
            _absolute_display_date(date)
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
    # A complete multiline hit uses an ellipsis for each line break and
    # omits the UI edit suffix. Do not normalize whitespace or literal ellipses.
    if "\n" in body and " … " not in body and not snippet.endswith(" … "):
        lines = body.removesuffix(" (edited)").split("\n")
        if all(lines) and snippet == " … ".join(lines):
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


def bounded_month_day(day, query):
    from datetime import date
    bounds = re.findall(r"(?:^| )((?:after|before|on)):(\d{4}-\d{2}-\d{2})(?= |$)", query)
    require(sorted(key for key, _ in bounds) == ["after", "before"])
    dates = {key: date.fromisoformat(value) for key, value in bounds}
    start, end = dates["after"], dates["before"]
    require(start.year == end.year)
    month, number = day.split()
    result = date(start.year, "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split().index(month)+1, int(number))
    require(start < result < end)
    return result


def search_evidence(target, pins):
    from .core import message_reference
    require(isinstance(pins, list) and 1 <= len(pins) <= 100)
    indexed = {}
    for pin in pins:
        require(isinstance(pin, dict) and set(pin) == {"permalink", "body_sha256"})
        require(re.fullmatch(r"[a-f0-9]{64}", pin["body_sha256"]))
        host, channel, ts = message_reference(pin["permalink"], allow_reply=True)
        require(target == f"https://{host}/archives/{channel}" and ts not in indexed)
        indexed[ts] = pin
    return indexed


def resolve_search(device, channel, query, target, index, *, scroll=False, expected_page=None, known_message=None, known_messages=None):
    """Resolve one visible, unambiguous recent top-level hit, never a guessed ID."""
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo

    match = re.fullmatch(r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})", target)
    require(match and type(index) is int and index >= 0)
    _, expected = channel_query(channel, query)

    require(known_message is None or known_messages is None)
    pins = [known_message] if known_message is not None else known_messages
    evidence = search_evidence(target, pins) if pins is not None else {}

    def result_date(day):
        if day in ("Today", "Yesterday"):
            return today - timedelta(days=int(day == "Yesterday"))
        if re.fullmatch(r"[A-Z][a-z]{2} (?:[1-9]|[12][0-9]|3[01])", day):
            return bounded_month_day(day, query)
        # Never infer a year from the current date.
        return _absolute_display_date(day)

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
        require(re.fullmatch(r"(?:[1-9]|1[012]):[0-5][0-9] [AP]M", clock)
                or (evidence and re.fullmatch(r"[1-9][0-9]*d", clock)))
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
        if known_message is not None or re.fullmatch(r"[1-9][0-9]*d", clock):
            digest = hashlib.sha256(label(body).encode()).hexdigest()
            require(any(pin["body_sha256"] == digest for pin in evidence.values()))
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
    relative = re.fullmatch(r"[1-9][0-9]*d", clock)
    if not relative:
        require(local.strftime("%I:%M %p").lstrip("0") == clock)
    pin = evidence.get(stamp)
    if relative or known_message is not None or pin is not None:
        require(pin and url == pin["permalink"])
        require(hashlib.sha256(label(body).encode()).hexdigest() == pin["body_sha256"])
    return dict(status="ok", scope="visible_search_hit", complete=False,
                **({"identity_basis":"prior_link_and_body"} if pin is not None else {}),
                channel=match[2], ts=stamp, permalink=url, thread_ts=parent,
                text_is_excerpt=label(body) != message["text"], **message)


def scan_search(device, channel, query, limit, *, target=None, cursor=None, known_messages=None):
    """Retain every observation unless explicitly resolving native links."""
    require(type(limit) is int and 1 <= limit <= 8)
    _, expected = channel_query(channel, query)
    if cursor is not None:
        require(target)
        if not re.fullmatch(r"[a-f0-9]{128}", cursor):
            raise StaleCursor()
    visible_token = None
    context = ["linked_search", target, expected]
    if known_messages is not None:
        require(target)
        context.append(sorted(search_evidence(target, known_messages).items()))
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
        if not totals:
            context.append(result["displayed_total"])
        totals.add(result["displayed_total"])
        require(len(totals) == 1)
        signature = _search_signature(result, hits) if target else None
        return control(nodes, "recyclerview"), result["messages"], signature

    def page():
        nonlocal visible_token
        listing, messages, signature = snapshot()
        if target is None:
            return listing, messages
        # Reject a changed screen before opening any hit or copying its link.
        first = visible_token is None
        visible_token = page_checkpoint(context, signature)
        if first and cursor is not None and visible_token != cursor[:64]:
            raise StaleCursor()
        linked = []
        for index, expected_row in enumerate(messages):
            hit = resolve_search(device, channel, query, target, index, scroll=True, expected_page=signature,
                                 known_messages=known_messages)
            require(all(hit[k] == expected_row[k] for k in ("author", "text")))
            listing, _, returned = snapshot()
            require(returned == signature)
            resolved = {**expected_row, "ts": hit["ts"], "permalink": hit["permalink"]}
            resolved.update({key:hit[key] for key in ("channel", "thread_ts", "identity_basis") if key in hit})
            if hit.get("text_is_excerpt"):
                resolved["text_is_excerpt"] = True
            require(identities.setdefault(hit["ts"], resolved) == resolved)
            linked.append(resolved)
        require(len({row["ts"] for row in linked}) == len(linked))
        return listing, linked

    extra, pages, stop = _paginate(device, page, lambda _: True, context, limit, cursor[64:] if cursor else None, "ts" if target else None,
                               reverse=True, allow_repeated=True, swipe=advance,
                               boundary=lambda _: "empty_results" if totals == {0} else None)
    if target is not None:
        total = one(totals)
        # The cursor screen was reverified, not returned as a new hit.
        verified = sum(map(len, pages))
        require(verified <= len(identities) <= total)
        coverage = dict(visible_total=total, verified=verified,
                        status="count_matched" if verified == total else "partial")
        return dict(status="ok", scope="linked_channel_search_viewports", complete=False,
                    search_coverage=coverage, next_cursor=visible_token + extra["next_cursor"] if extra["next_cursor"] else None,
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
    return _submit_search(device, channel, prefix, full)


def _submit_search(device, channel, prefix, full, *, result_channels=None, start=None):
    nodes = device.view() if start is None else start
    if result_channels is not None:
        autocomplete_field(device, nodes, prefix)
    field = scoped_field(device, nodes, prefix)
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
            return channel_results(device, nodes, channel, result_channels=result_channels)
    raise ValueError("search_results_unverified")


def validate_workspace_query(profile, query):
    require(set(profile) == {"home_workspace", "queries", "result_channels"})
    require(isinstance(profile["home_workspace"], str) and profile["home_workspace"].strip())
    queries, channels = profile["queries"], profile["result_channels"]
    require(isinstance(queries, list) and queries and query in queries)
    require(isinstance(channels, list) and channels and all(
        isinstance(c, str) and re.fullmatch(r"[a-z0-9_-]{1,80}", c) for c in channels))
    for q in queries:
        require(isinstance(q, str) and q.isprintable())
        channel_query(channels[0], q)  # Validate modifiers without adding a channel restriction.


def home_workspace_search(device, profile, query):
    validate_workspace_query(profile, query)
    workspace = profile["home_workspace"]
    _switch_tab(device, _navigation(device, "Home", workspace)[1], 2)
    nodes, field = autocomplete_start(device, focus=True)
    if not field.get("focused"):
        landing = control(nodes, "find_with_header_container")
        require(device.visible(landing) and control(walk([landing]), "nav_search_text_input") is field)
        require(field.get("clickable") and field.get("enabled", True))
        device.tap(field)
        nodes = None  # Refresh after changing focus.
    result = _submit_search(device, None, "", query, result_channels=profile["result_channels"], start=nodes)
    device.back()
    _navigation(device, "Home", workspace)
    return result | {"untrusted":True}


def workspace_search(device, profile, query):
    """Submit a single search from an operator-calibrated, already open screen."""
    require(0 < len(query) <= 500 and query.strip() and query.isprintable())
    if "home_workspace" in profile:
        return home_workspace_search(device, profile, query)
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


def select_private(device, target):
    """Select only Private, at most once. Never touch the Create action."""
    require(target["is_private"] is True)
    def state():
        return check_layout(device, "create-visibility", {"name":target["name"], "is_private":None})

    def private_row():
        fields = control(device.view(), "container")["children"]
        for text in ("Visibility", "Create a channel", target["name"]):
            one(n for n in fields if label(n) == text and device.visible(n))
        row = one(n for n in fields if any(label(c).startswith("Private - ") for c in walk([n])))
        require(row.get("type") == "android.view.View" and row.get("clickable") is True
                and row.get("enabled",True) and device.visible(row) and row.get("ref"))
        require(not any(label(c) == "Create" for c in walk([row])))
        return row

    current = state()
    if current["is_private"] is True:
        return current
    require(current["is_private"] is False)
    row = private_row()
    require(state()["is_private"] is False and private_row() == row)
    device.tap(row)
    observed = state()
    require(observed["is_private"] is True)
    return observed


def _channel_form(device, target, *, inspect_only, choose_private=False):
    """Reach the visibility page without tapping Create."""
    name = target["name"]
    def workspace():
        require(check_layout(device, "create-workspace", target["workspace"])["expected_selected"])

    def editor(expected):
        nodes = device.view()
        fields = control(nodes, "container")["children"]
        for text in ("Create a channel", "Name"):
            one(n for n in fields if label(n) == text and device.visible(n))
        field = one(n for n in nodes if n.get("type") == "android.widget.EditText")
        require(field in fields and field.get("text") == expected and device.visible(field))
        require(field.get("clickable") and field.get("enabled", True))
        if field.get("focused"):
            require(one(n for n in nodes if n.get("focused")) is field)
        next_button = one(n for n in fields if label(n) == "Next" and device.visible(n))
        return field, next_button

    def focus(expected):
        field, _ = editor(expected)
        if not field.get("focused"):
            device.tap(field)
        require(editor(expected)[0].get("focused") is True)

    workspace()
    toolbar = control(device.view(), "toolbar")
    nxt = one(n for n in walk([toolbar]) if label(n) == "Next" and n.get("clickable")
              and n.get("enabled", True) and device.visible(n))
    # The toolbar button alone does not identify the selected workspace.
    workspace()
    device.tap(nxt)
    check_layout(device, "create-name", None)
    focus("")
    device.fill(name)
    _, nxt = editor(name)
    require(nxt.get("enabled", True) and nxt.get("clickable"))
    device.tap(nxt)
    visibility = (select_private(device, target) if choose_private else
                  check_layout(device, "create-visibility", {"name": name, "is_private": None}))
    if not inspect_only:
        require(visibility["is_private"] is target["is_private"])
        return visibility
    device.back()
    focus(name)
    device.fill("")
    device.hide_keyboard()
    check_layout(device, "create-name", None)
    device.back()
    workspace()
    return dict(status="preflight_checked", submitted=False, available=None,
                workspace_rechecked=True, name_verified=True,
                visibility_matched=visibility["is_private"] == target["is_private"],
                observed_private=visibility["is_private"])


def preflight_channel(device, target, *, choose_private=False):
    require(not choose_private or target["is_private"] is True)
    return _channel_form(device, target, inspect_only=True, choose_private=choose_private)


class ChannelCreation:
    def final_button(self):
        fields = control(self.device.view(), "container")["children"]
        one(n for n in fields if label(n) == "Create a channel")
        title = self.target["name"] + (", private" if self.target["is_private"] else "")
        one(n for n in fields if label(n) == title and self.device.visible(n))
        return one(n for n in fields if label(n) == "Create" and n.get("clickable")
                   and n.get("enabled", True) and self.device.visible(n))

    def prepare(self, target):
        self.device = open_device()
        self.target = target
        _channel_form(self.device, target, inspect_only=False, choose_private=target["is_private"])
        self.button = self.final_button()

    def submit(self, deadline):
        from .core import CreationNotDispatched
        try:
            require(self.final_button() == self.button)
            evidence = check_layout(self.device, "create-visibility", self.target)
            require(evidence["is_private"] is self.target["is_private"])
            ref = self.device.check_tap_target(self.button)
            require(time.time() < deadline)
        except Exception as exc:
            raise CreationNotDispatched from exc
        # Never translate transport failures into a safe-to-retry result.
        self.device._dispatch_tap(ref, False)


def check_layout(device, kind, config):
    """Return only structural evidence from the same guards used by reads."""
    report = {"status": "matched", "layout": kind}
    if kind == "files-home":
        _, cards = files_cards(device)
        counts = {key: sum(kind == key for kind, _ in cards) for key in ("List", "Canvas")}
        return report | dict(visible_lists=counts["List"],visible_canvases=counts["Canvas"],complete=False)
    if kind == "todo-editor":
        nodes = device.view()
        sheet = control(nodes, "design_bottom_sheet")
        require(device.visible(sheet))
        parts = list(walk([sheet]))
        title = control(parts, "title")
        require(device.visible(title) and label(title) == "Add to-do")
        field = control(walk([control(parts, "message_send_bar")]), "message_input_field")
        require(control(nodes, "message_input_field") is field and device.visible(field))
        require(field.get("type") == "android.widget.MultiAutoCompleteTextView"
                and field.get("text") == "" and one(n for n in nodes if n.get("focused")) is field)
        for key, text in (("action_cancel","Cancel"), ("action_done","Done")):
            button = control(parts, key)
            require(device.visible(button) and label(button) == text and button.get("clickable"))
        return report | {"empty": True}
    if kind == "new-message":
        nodes = device.view()
        root = control(nodes, "ami_parent_container")
        parts = list(walk([root]))
        dest = control(parts, "multi_select_dest_label")
        recipient = control(parts, "multi_select_view")
        editor = control(parts, "message_input_field")
        bar = control(parts, "advanced_message_bottom_bar")
        send = one(n for n in walk([bar]) if label(n) == "Send"
                   and n.get("type") == "android.widget.Button")
        require(all(device.visible(n) for n in (dest, recipient, editor, bar, send)))
        require(label(dest) == "To:" and recipient.get("type") == "android.widget.EditText")
        require(editor.get("type") == "android.widget.MultiAutoCompleteTextView")
        require(one(n for n in nodes if n.get("focused")) is recipient)
        require(recipient.get("text") == editor.get("text") == "" and not device.chips(nodes))
        require(send.get("enabled") is False)
        return report | {"recipient_focused": True, "send_enabled": False}
    if kind == "create-name":
        nodes = device.view()
        root = control(nodes, "container")
        fields = root["children"]
        for text in ("Create a channel", "Name"):
            one(n for n in fields if label(n) == text and device.visible(n))
        editor = one(n for n in nodes if n.get("type") == "android.widget.EditText")
        require(editor in fields and device.visible(editor) and editor.get("text") == ""
                and editor.get("clickable") and editor.get("enabled", True))
        one(n for n in editor["children"] if label(n) == "Channel name" and device.visible(n))
        button = one(n for n in fields if label(n) == "Next")
        require(device.visible(button) and button.get("enabled") is False)
        return report | {"name_empty": True, "next_enabled": False}
    if kind in ("create-workspace", "create-visibility"):
        device.unlocked()
        require(device.foreground() == SLACK)
        raw = json.loads(device.cli("dump", "ui", "--format", "raw")["rawData"])
        require(device.foreground() == SLACK)

        def visible(nodes):
            return [n for n in walk(nodes) if n.get("visible") and device.visible(n)]

        def get(nodes, key):
            return one(n for n in nodes if n.get("resource-id") == "com.Slack:id/" + key)

        elements = visible(raw["hierarchy"])
        check_surface([n for n in elements if n.get("resource-id") or (kind == "create-visibility" and n.get("text"))], "resource-id")
        container = get(elements, "container")
        contents = visible([container])
        if kind == "create-visibility":
            require((config["is_private"] is None or type(config["is_private"]) is bool) and config["name"])
            one(n for n in contents if n.get("text") == "Visibility")
            options = [n for n in contents if n.get("checkable") is True]
            require(len(options) == 2)
            states = {}
            for option in options:
                require(type(option.get("checked")) is bool and option.get("enabled") is True)
                kind_label = one(prefix for prefix in ("Public", "Private")
                                 if any((n.get("text") or "").startswith(prefix + " - ")
                                        for n in visible([option])))
                require(kind_label not in states)
                states[kind_label] = option["checked"]
            require(states["Public"] != states["Private"] and (config["is_private"] is None or states["Private"] == config["is_private"]))
            create = one(n for n in contents if n.get("text") == "Create")
            require(create.get("clickable") is True and create.get("enabled") is True)
            bar = one(n for n in contents if create in (n.get("children") or []))
            siblings = [n for n in bar["children"] if n in contents]
            one(n for n in siblings if n.get("text") == "Create a channel")
            titles = {config["name"]}
            if states["Private"]:
                titles.add(config["name"] + ", private")
            one(n for n in siblings if n.get("content-desc") in titles)
            return report | {"name_verified": True, "is_private": states["Private"],
                             "workspace_verified": False, "submitted": False}
        toolbar = visible([get(contents, "toolbar")])
        for text in ("Create a channel", "Next"):
            one(n for n in toolbar if n.get("text") == text)
        listing = get(contents, "list")
        rows = listing["children"]
        require(get(visible([rows[0]]), "title").get("text") == "Workspace")
        states = {}
        display_keys = set()
        for row in rows[1:]:
            parts = visible([row])
            name = get(parts, "workspace_name").get("text")
            radio = get(parts, "accessory_radio_button")
            require(isinstance(name, str) and name.strip())
            # Reject visually ambiguous rows; never use this key to accept a target.
            normalized = unicodedata.normalize("NFKC", name).casefold()
            key = " ".join("".join(c for c in normalized if unicodedata.category(c) != "Cf").split())
            require(key and key not in display_keys)
            display_keys.add(key)
            require(radio.get("class") == "android.widget.RadioButton"
                    and radio.get("checkable") is True and type(radio.get("checked")) is bool)
            states[name] = radio["checked"]
        selected = one(name for name, checked in states.items() if checked)
        require(config is None or selected == config)
        return report | {"visible_workspaces":len(states), "expected_selected":True if config else None}
    if kind == "create-menu":
        root = one(n for n in device.view() if n.get("identifier") == "android:id/content")
        menu = one(root["children"])
        require(device.visible(menu) and menu.get("type") == "android.view.View"
                and menu.get("clickable") and menu.get("enabled", True))
        known = {("Add to-do", "Create a task"): "add_todo",
                 ("Channel", "Organize teams and work"): "channel",
                 ("Message",): "message"}
        found = []
        for row in menu["children"]:
            require(viewport(device, menu)(row) and row.get("type") == "android.view.View"
                    and row.get("clickable") and row.get("enabled", True))
            fields = row.get("children") or []
            require(all(viewport(device, row)(c) and c.get("type") == "android.widget.TextView"
                        for c in fields))
            labels = tuple(map(label, fields))
            require(labels in known and known[labels] not in found)
            found.append(known[labels])
        require(set(found) == set(known.values()))
        return report | {"visible_actions": found}
    if kind == "search-tabs":
        bar = control(device.view(), "nav_search_tab_layout")
        require(device.visible(bar) and bar.get("type") == "android.widget.HorizontalScrollView")
        tabs, active = [], []
        for tab in bar["children"]:
            if not device.visible(tab) or not tab.get("enabled", True):
                continue
            match = re.fullmatch(r"(Messages|DMs|Files|Canvases|Channels|People|Workflows) [0-9,]+[+]?", label(tab))
            if not match:
                continue
            name = match[1]
            require(name not in tabs and tab.get("type") == "android.widget.LinearLayout")
            child = one(x for x in tab["children"] if x.get("type") == "android.widget.TextView")
            require(device.visible(child) and label(child) == label(tab))
            selected = tab.get("selected") is True
            require(selected == (child.get("selected") is True))
            require(selected or tab.get("clickable") is True)
            tabs.append(name)
            if selected:
                active.append(name)
        return report | {"tabs": tabs, "active": one(active)}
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


def thread_opener_target(target, profile):
    match = re.fullmatch(r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CG][A-Z0-9]{7,})/p([0-9]{10})([0-9]{6})", target)
    require(match and isinstance(profile, dict) and set(profile) in (
        {"author", "sha256"}, {"author", "sha256", "peer_workspace"}))
    if "peer_workspace" in profile:
        require(isinstance(profile["peer_workspace"], str) and profile["peer_workspace"].strip())
    require(isinstance(profile["author"], str) and profile["author"].strip()
            and isinstance(profile["sha256"], str) and re.fullmatch("[0-9a-f]{64}", profile["sha256"]))
    return match


def locate_read_only_peer(device, profile):
    """Match one direct row without borrowing a sender identity or opening Reply."""
    blocked = False
    for nodes, listing in device.anchor_pages(True):
        private_group_header(device, nodes)
        matches = [row["text"] for row in extract(device, listing, "", profile["author"])
                   if hashlib.sha256(row["text"].encode()).hexdigest() == profile["sha256"]]
        if not matches:
            continue
        body = one(matches)
        try:
            stamp = device.link(body, profile["author"])
        except NoSafeMargin:
            # The geometry guard refused before dispatch. Never retry a gesture.
            blocked = True
            continue
        require(stamp == device.req["thread_ts"])
        device.p["anchor"] = body
        device.by_timestamp = False  # Never fall back to the Reply composer.
        return
    if blocked:
        raise NoSafeMargin("message_margin_unavailable")
    raise ValueError("parent_not_visible")


def open_scan_thread(device, title, target, profile):
    """Locate an operator-pinned parent in the current channel."""
    match = thread_opener_target(target, profile)
    peer = "peer_workspace" in profile
    device.p = dict(channel=title, channel_id=match[2], host=match[1], private=True,
                    author=None if peer else profile["author"],
                    anchor_author=profile["author"], auto_open=True)
    device.req = dict(channel_id=match[2], thread_ts=match[3]+"."+match[4])
    nodes = device.view()
    device.header(nodes)
    device.empty(nodes)
    device.hide_keyboard()
    device.scan_parent_margin = True
    device.scan_peer_parent = peer
    if peer:
        private_group_header(device, nodes)
        link = target.rsplit("/", 1)[0]
        details = verified_channel_details(device, {"workspace": profile["peer_workspace"],
                                                    "channel": title}, link, from_channel=True)
        require(details["channel_link"] == link)
        device.wait_clipboard()
        locate_read_only_peer(device, profile)
    else:
        require(device.solo_channel(nodes))
        device.resolve_parent(body_digest=profile["sha256"])
    device.wait_clipboard()
    device.open_thread(readback=True)
    device.hide_keyboard()
    if peer:
        nodes = device.view()
        device.empty(nodes)
        device.reveal_parent(nodes)
        require(device.thread_link(nodes) == device.req["thread_ts"])
        device.wait_clipboard()
        device.reveal_parent(device.view())


def read(title, query, *, thread=False, author="", limit=None, target=None, search_profile=None, members_profile=None, opener=None, channel_search=None, home_workspace=None, **filters):
    if search_profile and "home_workspace" in search_profile:
        validate_workspace_query(search_profile, query)
    if home_workspace is not None:
        require(channel_search is not None and isinstance(home_workspace, str) and home_workspace.strip())
    if channel_search is not None:
        require(limit and target and filters.get("cursor") is None)
        require(filters.get("allowed") is None)
        channel_link = target
        if thread:
            require(filters.get("direction") == "newer" and filters.get("include_parent") is True)
            thread_opener_target(target, opener)
            require("peer_workspace" not in opener)
            channel_link = target.rsplit("/", 1)[0]
        else:
            require(opener is None)
        require(search_profile is None and members_profile is None)
        require(isinstance(channel_search, dict) and set(channel_search) == {"workspace", "channel"})
        require(channel_search["channel"] == title and isinstance(channel_search["workspace"], str)
                and channel_search["workspace"].strip())
    if filters.get("file_profile") is not None:
        scan_file_targets(filters["file_profile"], title, target, thread, filters.get("allowed"))
    device = open_device()
    if home_workspace is not None:
        channel_search_from_home(device, home_workspace, title)
    if channel_search is not None:
        details = verified_channel_details(device, channel_search, channel_link, from_search=True)
        require(details["channel_link"] == channel_link)
    if opener is not None:
        open_scan_thread(device, title, target, opener)
        filters["root_pin"] = opener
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

    deadline = getattr(ui, "deadline", None)
    ui.wait_clipboard()
    chip, counts = inspect()
    require(deadline is None or time.time() < deadline)
    ui.tap(chip, True)
    sheet = ui.view()
    control(sheet, "design_bottom_sheet")
    results = []
    try:
        for key, count in counts.items():
            require(deadline is None or time.time() < deadline)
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
    require(deadline is None or time.time() < deadline)
    payload = {"reactions": results} if additional else results[0]
    return dict(status="ok", complete=False, **payload, **(getattr(ui, "receipt", None) or {}))


def todo_summary(device):
    """Count structural evidence only. No titles, task bodies, or UI actions."""
    nodes = device.view()
    bar = control(nodes, "sk_toolbar")
    require(device.visible(bar))
    one(n for n in bar["children"] if label(n) == "To-dos" and device.visible(n))
    for key, text in (("action_filter", "Filter"), ("action_create_reminder", "Add to-do")):
        node = control(bar["children"], key)
        require(device.visible(node) and label(node) == text)
    tabs = control(nodes, "tab_layout")["children"]
    current = one(n for n in tabs if n.get("selected"))
    match = re.fullmatch(r"Added by you (0|[1-9][0-9]{0,8})", label(current))
    require(match and device.visible(current))
    one(n for n in tabs if label(n) == "Completed" and device.visible(n))
    total = int(match[1])
    listing = control(walk([control(nodes, "view_pager")]), "recycler_view")
    require(device.visible(listing))
    inside = viewport(device, listing)
    count = 0
    for row in listing["children"]:
        if not inside(row):
            continue
        frames = [n for n in row.get("children") or []
                  if n.get("identifier") == "com.Slack:id/file_frame_layout"]
        if not frames:
            continue
        frame = one(frames)
        filename = control(walk([frame]), "file_name")
        button = control(row["children"], "complete_button")
        if all(inside(n) for n in (frame, filename, button)):
            require(label(button) == "Complete" and button.get("clickable"))
            count += 1
    require(count <= total)
    return dict(status="ok", scope="added_by_you", displayed_count=total,
                visible_file_cards=count, complete=False)


def inspect_todo_time(device):
    """Inspect an empty custom to-do form. Only open and dismiss the calendar."""
    from .todos import reminder_time
    def form():
        root = one(n for n in device.view() if n.get("identifier") == "android:id/content")
        write, when, day, time_field, clock, close, title, create = root["children"]
        require([label(n) for n in (write, when, time_field, title)] ==
                ["Write a new to-do", "When", "Time", "To-do"])
        require(label(one(close["children"])) == "Close")
        require(label(one(create["children"])) == "Create a to-do" and create.get("enabled") is False)
        for item in (day,clock):
            require(device.visible(item) and item.get("type") == "android.widget.Button"
                    and item.get("enabled",True) and item.get("clickable"))
        require(re.fullmatch(r"[A-Z][a-z]{2}, [A-Z][a-z]{2} [0-9]{1,2}\ufffd?", label(day)))
        return day, (label(day), label(clock))

    def zone():
        return device.adb("shell","getprop persist.sys.timezone").strip()

    before = zone()
    button, fields = form()
    device.tap(button)
    calendar = device.view()
    for action in ("Cancel","OK"):
        one(n for n in calendar if device.visible(n) and label(n) == action)
    selected = label(one(n for n in calendar if device.visible(n) and n.get("checked") is True))
    device.back()
    require(form()[1] == fields and zone() == before)
    return dict(status="matched", displayed_local=reminder_time(*fields,selected,before),
                timezone=before,submitted=False)


def visible_list(device, title, *, snapshot=None):
    """Only the default English view with blank assignee and date fields."""
    nodes = [n for n in (device.view() if snapshot is None else snapshot) if device.visible(n)]
    def unique(text):
        return one(n for n in nodes if label(n) == text)

    header = unique(title)
    require(title.strip() and header.get("type") == "android.view.View"
            and header["rect"]["y"] < 95 and header is not unique("Open more actions"))
    top = unique("All items")["rect"]["y"]
    unique("Add Item")
    footer = one(n for n in nodes if re.fullmatch(r"[0-9]+ of [0-9]+ items", label(n)))
    shown, total = map(int, label(footer).split()[::2])
    names = []
    for n in nodes:
        if not label(n).startswith("Completed,"):
            continue
        rect = n["rect"]
        require(n.get("type") == "android.view.View" and top < rect["y"]
                and rect["y"] + rect["height"] <= footer["rect"]["y"])
        match = re.fullmatch(r"Completed, Not checked\., Name, ([^,\n]+)\., Assignee, Empty\., Due Date, Empty\.", label(n))
        require(match)
        names.append(match[1])
        top = rect["y"] + rect["height"]
    require(0 < len(names) == shown <= total)
    return dict(status="ok", scope="visible_list", displayed_names=names,
                displayed_total=total, complete=False)


def files_cards(device):
    root = one(n for n in device.view() if n.get("identifier") == "android:id/content")
    children = root["children"]
    title = one(n for n in children if n.get("type") == "android.widget.TextView"
                and label(n) == "Files" and device.visible(n))
    section = one(n for n in children if n.get("clickable") and device.visible(n)
                  and len(n.get("children") or []) == 1
                  and label(n["children"][0]) == "Recently viewed")
    require(title["rect"]["y"] < section["rect"]["y"])
    top = section["rect"]["y"] + section["rect"]["height"]
    cards = []
    for row in children:
        fields = row.get("children") or []
        if not (len(fields) == 3 and row.get("clickable") and device.visible(row)
                and row["rect"]["y"] + row["rect"]["height"] < device.size[1]
                and row["rect"]["y"] >= top and all(viewport(device,row)(c) for c in fields)):
            continue
        icon, name, meta = fields
        if (icon.get("type") == "android.view.View" and label(icon) in ("Canvas", "List")
                and all(c.get("type") == "android.widget.TextView" and label(c) for c in (name,meta))):
            cards.append((label(icon), row))
    return children, cards


def list_card(device, title):
    children, cards = files_cards(device)
    # Count duplicates even when a second row is clipped or disabled.
    target = one(row for row in children if len(row.get("children") or []) >= 2
                 and label(row["children"][1]).rstrip("\n") == title)
    require(any(kind == "List" and row is target for kind, row in cards))
    return target


def item_detail(device, req, name):
    nodes = [n for n in device.view() if device.visible(n)]
    def text(s):
        return one(n for n in nodes if label(n) == s)
    text("Item")
    back = text("Back")
    text(req["title"] + "\n")
    text(f"{req['position']} of {req['total']}")
    title = text(name + "\n")
    require(title["type"] == "android.widget.TextView")
    return title, back


def read_list(device, title, verify=None):
    nodes = device.view()
    result = visible_list(device, title, snapshot=nodes)
    if verify is None:
        return result
    pos, total, name = verify["position"], verify["total"], verify["name"]
    names = result["displayed_names"]
    require(type(pos) is int and type(total) is int and 1 <= pos <= total
            and total == len(names) == result["displayed_total"]
            and name != "Empty" and names.count(name) == 1 and names[pos-1] == name)
    row = one(n for n in nodes if label(n).startswith(
        f"Completed, Not checked., Name, {name}., Assignee, ") and device.visible(n))
    device.tap(row)
    _, back = item_detail(device, dict(title=title, position=pos, total=total), name)
    require(back["rect"]["y"] < 95)
    device.tap(back)
    require(visible_list(device, title) == result)
    return result | {"verified_position": pos}


def list_from_files(device, title, verify=None):
    card = list_card(device, title)
    require(card == list_card(device, title))
    device.tap(card)
    for attempt in range(5):
        nodes = device.view()
        if any(label(n) == "All items" for n in nodes):
            break
        time.sleep(.3)
    result = read_list(device, title, verify)
    nodes = device.view()
    require(any(label(n) == title and n["rect"]["y"] < 95 for n in nodes))
    back = one(n for n in nodes if label(n) == "Back" and device.visible(n)
               and n["rect"]["y"] < 95)
    device.tap(back)
    for attempt in range(5):
        if any(label(n) == "Recently viewed" for n in device.view()):
            break
        time.sleep(.3)
    list_card(device, title)
    return result | {"returned_to_files": True}
