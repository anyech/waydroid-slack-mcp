"""Opt-in Slack native composition. Selectors must come from a trusted calibration."""

import re
import time
from urllib.parse import urlsplit


def parse(text):
    parts = []
    if re.search(r"[\x00-\x09\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]", text):
        raise ValueError()
    for item in re.findall(r"<[^<>]*>|[^<>]+|[<>]", text):
        if not item.startswith("<") and ">" not in item and "@" not in item:
            parts.append(("text", item, ""))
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
    if not any(k != "text" for k, _, _ in parts):
        raise ValueError()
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
    return parts


class NativeComposer:
    """English Android UI. Native content is never confirmed from labels alone."""

    def candidate(self, nodes, name, handle):
        from .android import control, label, one, walk

        def match(row):
            if (
                row.get("identifier") != "com.Slack:id/sk_list_user_view"
                or not row.get("clickable")
                or not self.visible(row)
            ):
                return False
            children = list(walk([row]))
            return (
                label(control(children, "text_primary")) == name
                and label(control(children, "text_secondary")) == handle
            )

        return one(n for n in nodes if match(n))

    def check_native(self, field):
        if "native" in self.req and (
            getattr(self, "native_proof", None) != self.req["native"]
            or field.get("text") != self.req["text"]
        ):
            raise ValueError("missing composition evidence")

    def editor(self, expected):
        from .android import require

        e = self.field(self.view())
        require(e.get("text") == expected)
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

    def insert_mention(self, handle, identity):
        from .android import label, require, walk

        if any(label(n) == "Dismiss formatting toolbar" for n in self.view()):
            self.action("Dismiss formatting toolbar")
        self.action("Mention someone")
        query = self.prefix + "@"
        require(self.editor(query).get("focused"))
        # Handle is validated ASCII. Never replace the entire rich editor.
        self.adb("shell", "input text " + handle)
        time.sleep(0.6)
        require(self.editor(query + handle).get("focused"))
        for attempt in range(5):
            nodes = list(walk(self.cli("dump", "ui", "--full")["elements"]))
            try:
                row = self.candidate(nodes, identity["name"], handle)
                break
            except ValueError:
                if attempt == 4:
                    raise
                time.sleep(0.35)
        r = row["rect"]
        require(self.foreground() == "com.Slack")
        self.adb(
            "shell", f"input tap {r['x'] + r['width'] // 2} {r['y'] + r['height'] // 2}"
        )
        time.sleep(0.7)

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
        u = self.view()
        if any(label(n) == "Remove unfurl" for n in u):
            require(control(u, "message_input_field")["text"] == expected)
            if self.req.get("thread_ts"):
                self.broadcast(u)
            self.tap(exact(u, "Remove unfurl"))
        e = self.editor(expected)
        if not e.get("focused"):
            self.tap(e)
        require(self.editor(expected).get("focused"))
        self.adb("shell", "input keycombination KEYCODE_CTRL_LEFT KEYCODE_MOVE_END")
        self.adb("shell", "input keyevent KEYCODE_DPAD_LEFT KEYCODE_DPAD_LEFT")
        time.sleep(0.4)
        self.action("Selected, Link text formatting")
        require(label(control(self.view(), "url")) == target)
        self.back()
        e = self.editor(expected)
        if not e.get("focused"):
            self.tap(e)
        require(self.editor(expected).get("focused"))
        self.adb("shell", "input keycombination KEYCODE_CTRL_LEFT KEYCODE_MOVE_END")
        time.sleep(0.3)

    def compose(self):
        from .android import label, require

        self.native_proof = None
        parts = parse(self.req["native"])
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
                and parts[i - 1][0] != "text"
                and title.startswith(" ")
            ):
                title = title[1:]  # Reuse exactly one automatic space.
            require(self.editor(self.prefix).get("focused"))
            if kind == "text":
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
        import os

        from .android import exact, require

        require(self.visible(row))
        self.tap(row, True)
        u = self.view()
        exact(u, "Edit message")
        marker = os.urandom(12).hex()
        self.cli("io", "clipboard", "set", marker)
        require(self.cli("io", "clipboard", "get")["text"] == marker)
        self.tap(exact(u, "Copy link to message"))
        self.verify_reply_url(self.cli("io", "clipboard", "get")["text"])
        self.thread_context(self.view())
