"""Opt-in Slack native composition. Selectors must come from a trusted calibration."""

import re
import time
from urllib.parse import urlsplit


def parse(text, headings=False):
    if re.search(r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", text):
        raise ValueError()
    if not text.strip():
        raise ValueError("empty_message")
    if re.search(r"(?m)^> ", text):
        # Keep the paragraph separator with the quote so formatting is
        # switched off on the *next* line, not on the quoted paragraph.
        parts = []
        for index, block in enumerate(re.split(r"(?m)(^> [^\n]*(?:\n|$))", text)):
            if index % 2:
                content = block[2:]
                if not content.strip() or any(c in content for c in "<>@"):
                    raise ValueError("unsupported_quote")
                parts.append(("quote", content, ""))
            elif block:
                parts.extend(parse(block, headings) if block.strip() else [("text",block,"")])
        return parts
    parts = []
    for item in re.findall(r"<[^<>]*>|[^<>]+|[<>]", text):
        if not item.startswith("<") and ">" not in item and "@" not in item:
            if not headings:
                parts.append(("text", item, ""))
            else:
                for index, piece in enumerate(re.split(r"(?m)(^\*[^*\n]+\*$)", item)):
                    if piece:
                        parts.append(
                            ("heading", piece[1:-1], "")
                            if index % 2
                            else ("text", piece, "")
                        )
            continue
        match = re.fullmatch(
            r"<(@[UW][A-Z0-9]{7,}|https://[^<>|\s@\\]+)\|([^<>|@\n]{1,120})>", item
        )
        if not match:
            raise ValueError()
        target, title = match.groups()
        if not title.strip() or title.strip() != title:
            raise ValueError()
        if target.startswith("@"):
            if title.casefold() in ("here", "channel", "everyone"):
                raise ValueError()
            parts.append(("mention", "@" + title, target[1:]))
        else:
            url = urlsplit(target)
            if not re.fullmatch(r"[A-Za-z0-9.-]+", url.netloc) or not url.hostname:
                raise ValueError()
            parts.append(("link", title, target))
    for i, (kind, title, _) in enumerate(parts):
        if kind == "mention":
            if not re.fullmatch(r"@[a-z0-9_.-]+", title):
                raise ValueError()
            if i and not parts[i - 1][1][-1].isspace():
                raise ValueError()
            if i + 1 < len(parts) and parts[i + 1][1][0].isalnum():
                raise ValueError()
        if kind == "link" and len(title) < 2:
            raise ValueError()
    if headings:
        for i, (kind, title, _) in enumerate(parts):
            if kind == "heading" and (
                not title.strip()
                or (i and not parts[i - 1][1].endswith("\n"))
                or (i + 1 < len(parts) and not parts[i + 1][1].startswith("\n"))
            ):
                raise ValueError()
    return parts


class NativeComposer:
    """English Android UI. Native content is never confirmed from labels alone."""

    def composer_view(self):
        """Dismiss only the Android spell-check popup, at most once."""
        popup = "android:id/suggestionWindowContainer"
        nodes = self.view()
        if any(n.get("identifier") == popup for n in nodes):
            self.back()
            nodes = self.view()
            if any(n.get("identifier") == popup for n in nodes):
                raise ValueError("editor_obstructed")
        return nodes

    def candidate(self, nodes, name, handle):
        from .android import control, label, one, walk

        def match(row):
            if (
                row.get("identifier") != "com.Slack:id/sk_list_user_view"
                or not row.get("clickable")
                or not row.get("enabled", True)
                or not self.visible(row)
            ):
                return False
            children = list(walk([row]))
            return (
                name is None or label(control(children, "text_primary")) == name
            ) and label(control(children, "text_secondary")) == handle

        return one(n for n in nodes if match(n))

    def editor_value(self, field):
        # Android exposes one U+0020 at the start of each quoted paragraph.
        # Strip only an observed marker at an explicitly toggled location.
        from .android import require
        value = field["text"]
        for pos in getattr(self, "quote_offsets", ()):
            require(value[pos:pos+1] == " " and (pos == 0 or value[pos-1] == "\n"))
            value = value[:pos] + value[pos+1:]
        return value

    def check_native(self, field):
        if "native" in self.req and (
            getattr(self, "native_proof", None) != self.req["native"]
            or self.editor_value(field) != self.req["text"]
        ):
            raise ValueError("missing composition evidence")

    def editor(self, expected):
        from .android import require

        e = self.field(self.composer_view())
        require(self.editor_value(e) == expected)
        return e

    def action(self, title):
        from .android import exact

        self.tap(exact(self.view(), title))

    def append_text(self, s):
        from .android import require

        self.cli("io", "clipboard", "set", "--", s)
        require(self.cli("io", "clipboard", "get")["text"] == s)
        require(self.editor(self.prefix).get("focused"))
        self.adb("shell", "input keyevent KEYCODE_PASTE")
        self.wait_clipboard()

    def wait_clipboard(self):
        clear = 0
        for _ in range(30):
            time.sleep(0.25)
            windows = self.adb("shell", "dumpsys window windows | grep 'Window #'")
            if "Window #" not in windows or "clipboard" in windows.lower():
                clear = 0
            elif "com.Slack" in windows:
                clear += 1
                if clear >= 2:
                    return
        raise ValueError("clipboard overlay not cleared")

    def delete_space(self):
        self.adb("shell", "input keyevent KEYCODE_DEL")
        time.sleep(0.35)

    def calibrate(self, handles):
        from .android import require

        require(
            isinstance(handles, dict)
            and 1 <= len(handles) <= 8
            and len(set(handles.values())) == len(handles)
        )
        for uid, handle in handles.items():
            require(
                re.fullmatch(r"[UW][A-Z0-9]{7,}", uid)
                and re.fullmatch(r"[a-z0-9_.-]{1,80}", handle)
            )
            require(handle not in ("here", "channel", "everyone"))
        result = {}
        for uid, handle in handles.items():
            u = self.view()
            self.header(u)
            require(self.solo_channel(u))
            self.empty(u)
            field = self.field(u)
            require(not field["text"])
            if not field.get("focused"):
                self.tap(field)
            require(self.editor("").get("focused"))
            self.prefix = ""
            try:
                name = self.probe_name(handle)
                require(name)
                result[uid] = {"handle": handle, "name": name}
            finally:
                u = self.view()
                self.header(u)
                require(self.solo_channel(u))
                field = self.field(u)
                if field["text"]:
                    require(
                        field.get("focused") and field["text"] in ("@", "@" + handle)
                    )
                    self.fill("")
                self.empty(self.view())
                require(self.field(self.view())["text"] == "")
        return result

    def probe_name(self, handle):
        from .android import control, label, walk

        row = self.mention_row(handle, None)
        return label(control(walk([row]), "text_primary"))

    def mention_editor(self, expected):
        # The query can already equal the final text before Slack binds the mention.
        self._mention_query = expected
        try:
            return self.editor(expected)
        finally:
            self._mention_query = None

    def mention_row(self, handle, name):
        from .android import label, require, walk

        if any(label(n) == "Dismiss formatting toolbar" for n in self.view()):
            self.action("Dismiss formatting toolbar")
        self.action("Mention someone")
        query = self.prefix + "@"
        require(self.editor(query).get("focused"))
        # Handle is validated ASCII. Never replace the entire rich editor.
        self.adb("shell", "input text " + handle)
        time.sleep(0.6)
        require(self.mention_editor(query + handle).get("focused"))
        for attempt in range(5):
            nodes = list(walk(self.cli("dump", "ui", "--full")["elements"]))
            try:
                row = self.candidate(nodes, name, handle)
                break
            except ValueError:
                if attempt == 4:
                    raise
                time.sleep(0.35)
        return row

    def insert_mention(self, handle, identity):
        from .android import SLACK, require, walk

        row = self.mention_row(handle, identity["name"])
        # A popup may vanish or reorder while the editor updates. Do not
        # send a stale coordinate to the conversation behind it.
        require(self.mention_editor(self.prefix + "@" + handle).get("focused"))
        nodes = walk(self.cli("dump", "ui", "--full")["elements"])
        current = self.candidate(nodes, identity["name"], handle)
        r = current["rect"]
        require(r == row["rect"] and self.foreground() == SLACK)
        self.adb(
            "shell", f"input tap {r['x'] + r['width'] // 2} {r['y'] + r['height'] // 2}"
        )
        time.sleep(0.7)

    def expand_link_editor(self, nodes, expected):
        from .android import control, require

        if self.req.get("thread_ts") and not any(
            x.get("identifier") == "com.Slack:id/broadcast_checkbox" for x in nodes
        ):
            self.parent(nodes)
            field = control(nodes, "message_input_field")
            require(
                not field.get("focused")
                and self.editor_value(field) == expected
                and self.visible(field)
            )
            self.tap(field)
            nodes = self.composer_view()
            require(self.editor_value(control(nodes, "message_input_field")) == expected)
            self.broadcast(nodes)
        return nodes

    def insert_link(self, title, target, expected):
        from .android import control, exact, label, one, require

        if any(label(n) == "Show formatting" for n in self.view()):
            self.action("Show formatting")
        self.action("Link text formatting")

        def dialog():
            u = self.view()
            require(label(control(u, "alertTitle")) == "Link")
            return control(u, "link_name"), control(u, "link_url")

        x, y = dialog()
        require(x.get("focused") and not label(x) and not label(y))
        self.fill(title)
        self.tap(dialog()[1])
        require(dialog()[1].get("focused"))
        self.fill(target)
        require([label(n) for n in dialog()] == [title, target])
        self.tap(
            one(
                n
                for n in self.view()
                if n.get("identifier") == "android:id/button1" and label(n) == "Save"
            )
        )
        time.sleep(1)
        u = self.expand_link_editor(self.view(), expected)
        if any(label(n) == "Remove unfurl" for n in u):
            require(self.editor_value(control(u, "message_input_field")) == expected)
            if self.req.get("thread_ts"):
                self.broadcast(u)
            self.tap(exact(u, "Remove unfurl"))
            self.expand_link_editor(self.view(), expected)
        e = self.editor(expected)
        if not e.get("focused"):
            self.tap(e)
        require(self.editor(expected).get("focused"))
        self.adb("shell", "input keycombination KEYCODE_CTRL_LEFT KEYCODE_MOVE_END")
        self.adb("shell", "input keyevent KEYCODE_DPAD_LEFT KEYCODE_DPAD_LEFT")
        time.sleep(0.4)
        if any(label(n) == "Show formatting" for n in self.view()):
            self.action("Show formatting")
        self.action("Selected, Link text formatting")
        require(label(control(self.view(), "url")) == target)
        self.back()
        self.expand_link_editor(self.view(), expected)
        e = self.editor(expected)
        if not e.get("focused"):
            self.tap(e)
        require(self.editor(expected).get("focused"))
        self.adb("shell", "input keycombination KEYCODE_CTRL_LEFT KEYCODE_MOVE_END")
        time.sleep(0.3)

    def insert_quote(self, text):
        from .android import label, one, require

        name = "Quote text formatting"
        if any(label(n) == "Show formatting" for n in self.view()):
            self.action("Show formatting")

        def state():
            node = one(n for n in self.view() if label(n) in (name, "Selected, " + name)
                       and self.visible(n) and n.get("enabled", True)
                       and n.get("clickable") is not False)
            return node, label(node) != name

        def change(selected):
            node, active = state()
            require(active != selected and state() == (node, active))
            self.tap(node)
            require(state()[1] == selected)

        require(not self.prefix or self.prefix.endswith("\n"))
        change(True)
        self.quote_offsets.append(len(self.prefix))
        body = text.removesuffix("\n")
        self.append_text(body)
        self.prefix += body
        require(self.editor(self.prefix).get("focused") and state()[1])
        if text.endswith("\n"):
            self.append_text("\n")
            self.prefix += "\n"
            require(self.editor(self.prefix).get("focused"))
            if state()[1]:
                change(False)
            require(not state()[1])
        self.action("Dismiss formatting toolbar")

    def insert_heading(self, title):
        from .android import label, one, require

        name = self.p.get("bold_label")
        require(name in ("Bold", "Bold text formatting"))
        if any(label(n) == "Show formatting" for n in self.view()):
            self.action("Show formatting")

        def toggle(selected):
            button = one(
                n
                for n in self.view()
                if label(n) in (name, "Selected, " + name)
                and self.visible(n)
                and n.get("clickable") is not False
            )
            require(label(button) == ("Selected, " if selected else "") + name)
            return button

        self.tap(toggle(False))
        toggle(True)
        require(self.editor(self.prefix).get("focused"))
        self.append_text(title)
        require(self.editor(self.prefix + title).get("focused"))
        self.tap(toggle(True))
        toggle(False)
        self.action("Dismiss formatting toolbar")

    def compose(self):
        from .android import label, require

        self.native_proof = None
        self.quote_offsets = []
        parts = parse(self.req["native"], self.req.get("bold_headings", False))
        require(
            (not self.req.get("ts") or self.p.get("replace_plain") is True)
            and "".join(x[1] for x in parts) == self.req["text"]
        )
        # Check every mapping before the first draft mutation.
        bindings = {}
        for kind, title, target in parts:
            if kind == "mention":
                member = self.p["members"][target]
                require(member["handle"] == title[1:] and member["name"])
                require(bindings.setdefault(title[1:].casefold(), target) == target)
        self.prefix = ""
        for i, (kind, title, target) in enumerate(parts):
            if (
                kind == "text"
                and i
                and parts[i - 1][0] in ("mention", "link")
                and title.startswith(" ")
            ):
                title = title[1:]  # Reuse exactly one automatic space.
            require(self.editor(self.prefix).get("focused"))
            if kind == "quote":
                self.insert_quote(title)
            elif kind == "heading":
                self.insert_heading(title)
                self.prefix += title
            elif kind == "text":
                if title:
                    self.append_text(title)
                self.prefix += title
            else:
                expected = self.prefix + title + " "
                if kind == "mention":
                    self.insert_mention(title[1:], self.p["members"][target])
                else:
                    self.insert_link(title, target, expected)
                self.prefix = expected
                require(self.editor(expected).get("focused"))
                if i + 1 == len(parts) or not parts[i + 1][1].startswith(" "):
                    self.delete_space()
                    self.prefix = self.prefix[:-1]
            self.editor(self.prefix)
        if any(label(n) == "Remove unfurl" for n in self.view()):
            self.action("Remove unfurl")
        if any(label(n) == "Dismiss formatting toolbar" for n in self.view()):
            self.action("Dismiss formatting toolbar")
        self.editor(self.req["text"])
        self.native_proof = self.req["native"]

    def verify_reply_url(self, url):
        from .android import require

        channel = self.req["channel_id"]
        parent = self.req["thread_ts"]
        base = f"https://{self.p['host']}/archives/{channel}/p"
        tail = f"?thread_ts={parent}&cid={channel}"
        match = re.fullmatch(re.escape(base) + r"([0-9]{16})" + re.escape(tail), url)
        require(match and int(match.group(1)) > self.native_since)
        stamp = match.group(1)
        self.receipt = {"message_ts": stamp[:10] + "." + stamp[10:], "permalink": url}

    def reply_evidence(self, row):
        before = self.view()
        self.check_reply_card(before)
        self.press_reply_evidence(row, before)
        url = self.copy_message_url(True)
        after = self.view()
        self.thread_context(after)
        self.check_reply_card(after)
        self.verify_reply_url(url)
