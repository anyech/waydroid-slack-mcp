"""Local edits of a visible, attested channel message. No send fallback."""
import re
import shlex
import time

from .core import message_reference
from .android import Channel, chrome, control, exact, label, one, require, walk

DELETE = "slack_delete_file"
FILE = r"^[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}$"
ASCII = r"[a-zA-Z0-9 .,()/_-]+"


def plan(args):
    source = args["expected_text"]
    names = args["attachment_names"]
    parent = args.get("thread_ts")
    require(source.strip() and args["channel_id"][0] in "CG")
    require(not parent or parent < args["ts"])
    require(len(set(names)) == len(names) and all(re.fullmatch(FILE, f) for f in names))
    if "delete_filename" in args:
        require(args["delete_slack_file"] is True and args["delete_filename"] in names)
        if "delete_file_id" in args:
            require(re.fullmatch(r"F[A-Z0-9]{7,}", args["delete_file_id"]))
        return source, []
    steps = []
    for change in args["replacements"]:
        old, new = change["old"], change["new"]
        require(old != new and old.strip() and new.strip() and re.fullmatch(ASCII, new))
        start = source.index(old)
        end = start + len(old)
        require(source.rfind(old) == start and re.fullmatch(ASCII, old))
        require(re.fullmatch(r"[ -~\n\u4e00-\u9fff]*", source[:end]) and "@" not in source[:end])
        steps.append((start, end, new))
    result = source
    boundary = len(source)
    for start, end, new in sorted(steps, reverse=True):
        require(end <= boundary)
        result = result[:start] + new + result[end:]
        boundary = start
    # A literal suffix must not make the old and new UI states indistinguishable.
    require({source, source+" (edited)"}.isdisjoint({result, result+" (edited)"}))
    require(len(result) <= 5000)
    return result, sorted(steps, reverse=True)


def normalize(args):
    result, _ = plan(args)
    return dict(args, text=result, files=[], operation="delete_file" if "delete_filename" in args else "patch")


def action(nodes, text):
    item = exact(nodes, text)
    if item.get("clickable"):
        return item
    return one(n for n in nodes if n.get("clickable") and n["rect"]["height"] <= 100
               and any(c is item for c in walk([n])))


class Mutation(Channel):
    def bind_target(self, req, profile):
        require(profile["mode"] == "channel" and profile["author"] and profile["host"])
        self.bind({"channel_id":req["channel_id"], "ts":req["ts"]},
                  dict(profile, repair_session=False, start_session=False, reconnect_serial=False))
        self.req = req

    def card(self, after):
        u = self.view()
        self.empty(u)
        require(not any(label(n) == "Save changes" for n in u))
        thread = self.req.get("thread_ts")
        if thread:
            require(chrome(control(u, "toolbar_subtitle")) == self.subtitle())
        else:
            self.header(u)
        listing = "replies_list" if thread else "messages_list"
        body = self.req["text" if after else "expected_text"]
        rows = control(u, listing)["children"]
        row = one(r for r in rows if r.get("identifier") == "com.Slack:id/message_layout"
                  and any(n.get("identifier") == "com.Slack:id/msg_text"
                          and label(n) in (body, body+" (edited)") for n in walk([r])))
        parts = list(walk([row]))
        require(not any(re.search(r"\b(pending|sending|failed|retry)\b", label(n), re.I)
                        for n in parts if n.get("identifier") not in (
                            "com.Slack:id/msg_text", "com.Slack:id/file_name",
                            "com.Slack:id/snippet_preview_text")))
        author = control(parts, "name")
        require(self.visible(author) and label(author) == self.p["author"])
        names = list(self.req["attachment_names"])
        if after and "delete_filename" in self.req:
            names.remove(self.req["delete_filename"])
        require([label(n) for n in parts if n.get("identifier") == "com.Slack:id/file_name"] == names)
        require(sum(label(n) == "This file was deleted." for n in parts) ==
                int(after and "delete_filename" in self.req))
        return u, row, listing

    def attest_card(self, after):
        u, row, listing = self.card(after)
        self.press_card_menu(row, u, listing)
        url = self.copy_message_url(True)
        parent = self.req.get("thread_ts")
        host, channel, ts = message_reference(url, allow_reply=bool(parent))
        require(host == self.p["host"] and channel == self.req["channel_id"])
        if parent:
            require(url.endswith(f"?thread_ts={parent}&cid={channel}"))
        require(ts == self.req["ts"])
        self.wait_clipboard()
        u, current, _ = self.card(after)
        require(row["rect"] == current["rect"])
        if not after:
            require(row == current)
        return u, current, listing, dict(message_ts=ts, permalink=url)

    def _dispatch_tap(self, ref, long=False):
        # The parent has just refreshed the UI reference. Check again here,
        # not only before the potentially slow accessibility dump.
        if getattr(self, "_commit_tap", False):
            require(type(self.deadline) is int and time.time() < self.deadline)
        super()._dispatch_tap(ref, long)

    def checked_tap(self, lookup, *, final=False, long=False):
        node = lookup()
        require(self.visible(node) and node.get("enabled",True) and node.get("ref"))
        require(long or node.get("clickable") is True)
        require(lookup() == node)
        if final:
            require(self.deadline is None or time.time() < self.deadline)
        self._commit_tap = final
        try:
            self.tap(node, long)
        finally:
            self._commit_tap = False

    def editor(self, expected):
        u = self.view()
        e = control(u, "message_input_field")
        require(one(n for n in u if n.get("focused")) is e and e["text"] == expected)
        require(self.visible(e))
        exact(u, "Save changes")
        return u

    def cancel_known_edit(self):
        # Never cancel a draft that no longer matches our last known state.
        try:
            self.checked_tap(lambda: action(self.editor(self.edit_state), "Cancel"))
        except Exception:
            self.issue = "inspect_edit_before_retry"

    def edit_input(self, command):
        if getattr(self, "deadline", None) is not None:
            require(time.time() < self.deadline)
        self.adb("shell", command)

    def patch_text(self):
        current = self.req["expected_text"]
        for start, end, new in plan(self.req)[1]:
            self.edit_state = current
            self.editor(current)
            self.edit_input("input keycombination 113 122")
            for key, count in ((22,end),(67,end-start)):
                for offset in range(0,count,64):
                    self.editor(current)
                    size = min(64,count-offset)
                    self.edit_input("input keyevent " + " ".join([str(key)]*size))
                    if key == 67:
                        current = current[:end-size] + current[end:]
                        end -= size
                        self.edit_state = current
            self.editor(current)
            self.edit_input("input text " + shlex.quote(new.replace(" ","%s")))
            current = current[:start]+new+current[start:]
            self.edit_state = current
            self.editor(current)
        require(current == self.req["text"])

    def verify_file_link(self):
        sheet = control(self.view(), "design_bottom_sheet")
        name = self.req["delete_filename"]
        title = one(n for n in sheet["children"] if n.get("identifier") == "com.Slack:id/title"
                    and label(n) == name)
        require(self.visible(title))
        copy = action(list(walk([sheet])), "Copy link")
        require(self.visible(copy) and time.time() < self.deadline)
        self.observed_url = None
        url = None
        try:
            url = self.copy_link(copy)
            match = re.fullmatch(r"https://" + re.escape(self.p["host"]) +
                                 r"/files/[UW][A-Z0-9]{7,}/(F[A-Z0-9]{7,})/" + re.escape(name), url)
            require(match and match[1] == self.req["delete_file_id"])
        finally:
            self.observed_url = None
            if url and re.fullmatch(r"https://[a-z0-9.-]+\.slack\.com/files/[^\s]+", url):
                if self.cli("io", "clipboard", "get")["text"] == url:
                    self.cli("io", "clipboard", "set", " ")
                    require(not self.cli("io", "clipboard", "get")["text"].strip())
        self.wait_clipboard()

    def prepare(self, req, profile, files):
        if type(getattr(self, "deadline", None)) is not int:
            self.issue = "approval_expiry_required"
            raise ValueError()
        require(time.time() < self.deadline)
        self.bind_target(req, profile)
        u, row, listing, evidence = self.attest_card(False)
        if "delete_filename" in req:
            def preview():
                _, current, _ = self.card(False)
                require(current == row)
                return one(n for n in walk([current])
                           if n.get("identifier") == "com.Slack:id/file_preview_view"
                           and label(control(walk([n]), "file_name")) == req["delete_filename"])
            self.checked_tap(preview, long=True)
            if "delete_file_id" in req:
                self.verify_file_link()
                require(time.time() < self.deadline)
                _, current, box, receipt = self.attest_card(False)
                require(current == row and box == listing and receipt == evidence)
                require(time.time() < self.deadline)
                self.checked_tap(preview, long=True)
        else:
            self.press_card_menu(row, u, listing)
            def edit():
                menu = self.view()
                exact(menu,"Copy link to message")
                return action(menu,"Edit message")
            self.checked_tap(edit)
            try:
                self.patch_text()
            except Exception:
                self.cancel_known_edit()
                raise
        return True

    def confirm_button(self):
        if "delete_filename" not in self.req:
            return action(self.editor(self.req["text"]), "Save changes")
        u = self.view()
        # Do not accept a filename token in a message, old deletion notice,
        # or a prompt for a longer filename. Unknown dialog layouts fail closed.
        name = self.req["delete_filename"]
        if any(n.get("identifier") == "com.Slack:id/custom" for n in u):
            panel = control(u, "custom")
            children = panel["children"]
            require(len(children) == 4)
            for key, text, clickable in (
                ("title", "Delete file", False),
                ("text", f"Are you sure you want to delete {name}?", False),
                ("cancel_button", "Cancel", True),
                ("ok_button", "Delete", True),
            ):
                node = control(children, key)
                require(self.visible(node) and label(node) == text)
                require(bool(node.get("clickable")) == clickable and node.get("enabled", True))
            ok = control(children, "ok_button")
            require(control(u, "ok_button") is ok)
            return ok
        prompts = {
            f"Delete {name}?",
            f"Delete “{name}”?",
            f'Are you sure you want to delete "{name}"?',
            f"Are you sure you want to delete “{name}”?",
        }
        prompt = one(n for n in u if n.get("identifier") in {
            "com.Slack:id/prompt", "com.Slack:id/dialog_message",
            "com.Slack:id/message", "android:id/message"
        } and self.visible(n))
        require(label(prompt) in prompts and not prompt.get("clickable"))
        ok = control(u,"ok_button")
        require(label(ok) in ("Delete","Delete file") and ok.get("clickable"))
        return ok

    def submit(self):
        if "delete_filename" in self.req:
            def delete():
                menu = self.view()
                sheet = control(menu, "design_bottom_sheet")
                title = control(sheet["children"], "title")
                require(self.visible(title) and label(title) == self.req["delete_filename"])
                return action(list(walk([sheet])),"Delete file")
            self.checked_tap(delete, final=True)
        self.checked_tap(self.confirm_button, final=True)

    def verify(self):
        self.receipt = self.attest_card(True)[3]
        return True

    def reconcile(self, req, profile):
        self.bind_target(req, profile)
        return self.verify()
