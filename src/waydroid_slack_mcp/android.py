"""MobileCLI adapter. Refuse ambiguous UI rather than guessing coordinates."""

import json
import os
import re
import shlex
import subprocess as sp
import tempfile
import time
from pathlib import Path

from .core import sha
from .runtime_support import mobilecli

SLACK = "com.Slack"
CLI = mobilecli()


def require(ok):
    if not ok:
        raise ValueError("UI mismatch")


def one(items):
    (result,) = items
    return result


def walk(nodes):
    for n in nodes:
        yield n
        yield from walk(n.get("children") or [])


def label(n):
    return n.get("text") or n.get("label") or n.get("contentDescription", "")


def command(*args, env=None):
    return sp.run(
        args,
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        check=True,
        timeout=12,
        env=env,
    ).stdout.decode()


class Android:
    channel_pattern = r"D[A-Z0-9]{7,}"

    def connect(self):
        status = command("waydroid", "status")
        ip = re.search(r"IP address:\s*([0-9.]+)", status).group(1)
        self.serial = ip + ":5555"
        require(self.serial + "\tdevice" in command("adb", "devices").splitlines())
        self.env = dict(
            os.environ,
            MOBILECLI_DEVICE=self.serial,
            DO_NOT_TRACK="1",
            MOBILEMCP_DISABLE_TELEMETRY="1",
        )
        for key in ("DISPLAY", "WAYLAND_DISPLAY"):
            self.env.pop(key, None)
        self.unlocked()

    def adb(self, *a):
        return command("adb", "-s", self.serial, *a)

    def unlocked(self):
        require(
            re.search(
                r"(?m)^\s*showing=false\s*$", self.adb("shell", "dumpsys window policy")
            )
        )
        require("mWakefulness=Awake" in self.adb("shell", "dumpsys power"))

    def cli(self, *a):
        r = json.loads(command(CLI, *a, env=self.env))
        require(r["status"] == "ok")
        return r.get("data")

    def foreground(self):
        return self.cli("apps", "foreground")["packageName"]

    def view(self):
        self.unlocked()
        require(self.foreground() == SLACK)
        nodes = list(walk(self.cli("dump", "ui")["elements"]))
        require(self.foreground() == SLACK and nodes)
        return nodes

    def health(self):
        self.connect()
        if self.foreground() == "com.android.permissioncontroller":
            return {"status": "unavailable", "reason": "android_permission_prompt"}
        nodes = self.view()
        return {
            "status": "reachable",
            "package": SLACK,
            "controls": len(nodes),
            "login": "unverified",
            "display_required": False,
        }

    def tap(self, n, long=False, package=SLACK):
        self.unlocked()
        require(self.foreground() == package)
        self.cli("io", "longpress" if long else "tap", n["ref"])
        time.sleep(0.55)

    def fill(self, s):
        require(self.foreground() == SLACK)
        self.cli("io", "fill", "--", s)
        time.sleep(0.45)

    def navigate(self, req, p):
        self.connect()
        before = self.view()
        self.find(before, "account")
        require(
            not any(
                n.get("identifier") == p["ids"]["editor"] and n.get("text")
                for n in before
            )
        )
        team = p["team"]
        channel = req["channel_id"]
        require(
            re.fullmatch(r"T[A-Z0-9]+", team)
            and re.fullmatch(r"[CDG][A-Z0-9]+", channel)
        )
        url = f"slack://channel?team={team}&id={channel}"
        ts = req.get("ts") or req.get("thread_ts")
        if ts:
            require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", ts))
            domain = p["domain"]
            require(re.fullmatch(r"[a-z0-9-]+", domain))
            link = (
                f"https://{domain}.slack.com/archives/{channel}/p{ts.replace('.', '')}"
            )
            if req.get("thread_ts"):
                link += f"?thread_ts={req['thread_ts']}&cid={channel}"
            if SLACK + "/" in self.adb(
                "shell",
                "cmd package resolve-activity --brief -a android.intent.action.VIEW -d "
                + shlex.quote(link)
                + " -p "
                + SLACK,
            ):
                url = link
        out = self.adb(
            "shell",
            "am start -W -a android.intent.action.VIEW -d "
            + shlex.quote(url)
            + " -p "
            + SLACK,
        )
        require("Status: ok" in out)
        time.sleep(0.8)
        nodes = self.view()
        if req.get("thread_ts") and not any(label(n) == "Thread" for n in nodes):
            self.identity(nodes, False)
            parent = self.find(nodes, "parent")
            require(
                parent.get("clickable")
                and parent.get("identifier") == p["ids"]["parent"]
            )
            self.tap(parent)

    def find(self, nodes, key):
        return one(
            n
            for n in nodes
            if label(n) == self.p[key] and n.get("identifier") == self.p["ids"][key]
        )

    def identity(self, nodes, thread):
        self.find(nodes, "workspace")
        if "account" in self.p:
            self.find(nodes, "account")
        self.find(nodes, "channel")
        require(
            not any(
                "also send" in label(n).lower() and n.get("checked") is not False
                for n in nodes
            )
        )
        if thread:
            self.find(nodes, "parent")
            one(n for n in nodes if label(n) == "Thread")
        else:
            require(not any(label(n) == "Thread" for n in nodes))

    def field(self, nodes):
        self.identity(nodes, bool(self.req.get("thread_ts")))
        e = one(
            n
            for n in nodes
            if n["type"].endswith((".EditText", ".MultiAutoCompleteTextView"))
        )
        require(e.get("identifier") == self.p["ids"]["editor"])
        return e

    def button(self, nodes, key, text):
        return one(
            n
            for n in nodes
            if (
                label(n) == text or any(label(c) == text for c in n.get("children", []))
            )
            and n.get("clickable")
            and n.get("enabled", True)
            and n.get("identifier") == self.p["ids"][key]
            and not n["type"].endswith("TextView")
        )

    def attach(self, name, data):
        # Use a new directory; never overwrite an existing user file.
        require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.html", name))
        nodes = self.view()
        require(self.field(nodes)["text"] == self.req["text"])
        self.tap(self.button(nodes, "add", "Attachments"))
        self.tap(
            one(
                n
                for n in self.view()
                if label(n) == "Upload a file"
                and n.get("identifier") == "com.Slack:id/title"
            )
        )
        picker = self.foreground()
        require(picker in ("com.android.documentsui", "com.google.android.documentsui"))
        folder = self.adb("shell", "mktemp -d /sdcard/Download/wslack.XXXXXXXX").strip()
        require(re.fullmatch("/sdcard/Download/wslack[.][A-Za-z0-9]+", folder))
        remote = folder + "/" + name
        self.staged = (remote, folder, sha(data))
        selecting = False
        try:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / name
                path.write_bytes(data)
                self.adb("push", str(path), remote)
            require(self.adb("shell", "sha256sum " + remote).split()[0] == sha(data))
            self.adb(
                "shell",
                "am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d file://"
                + remote,
            )
            time.sleep(1)
            entries = ["Downloads", folder.split("/")[-1], name]
            current = list(walk(self.cli("dump", "ui")["elements"]))
            if any(label(n) == "Show roots" for n in current):
                entries.insert(0, "Show roots")
            for entry in entries:
                require(self.foreground() == picker)
                items = list(walk(self.cli("dump", "ui")["elements"]))
                item = one(
                    n
                    for n in items
                    if label(n) == entry
                    and (
                        entry == "Show roots"
                        or n.get("identifier", "").endswith("/title")
                    )
                )
                if entry == name:
                    require(
                        any(
                            n.get("identifier", "").endswith("/breadcrumb_text")
                            and label(n) == folder.split("/")[-1]
                            for n in items
                        )
                    )
                    require(
                        self.adb("shell", "sha256sum " + remote).split()[0] == sha(data)
                    )
                if entry == name:
                    selecting = True
                self.tap(item, package=picker)
            time.sleep(0.8)

        finally:
            if not selecting:
                self.cleanup()

    def cleanup(self):
        if getattr(self, "staged", None):
            remote, folder, expected = self.staged
            if self.adb("shell", "sha256sum " + remote).split()[0] == expected:
                self.adb("shell", "rm " + remote + " && rmdir " + folder)
                self.staged = None

    def chips(self, nodes):
        return [label(n) for n in nodes if n.get("identifier") == self.p["ids"]["chip"]]

    def ready(self):
        nodes = self.view()
        require(self.field(nodes)["text"] == self.req["text"])
        require(self.chips(nodes) == self.req.get("files", []))
        if self.req.get("ts"):
            return self.button(nodes, "save", "Save changes")
        return self.button(nodes, "send", "Send")

    def prepare(self, req, p, files):
        self.req, self.p = req, p
        self.navigate(req, p)
        nodes = self.view()
        editor = self.field(nodes)
        require(not editor["text"] and not self.chips(nodes))
        require(
            not any(
                n.get("identifier", "").endswith("/message_summary") and label(n)
                for n in nodes
            )
        )
        require(not any(label(n) == req["text"] for n in nodes))
        if req.get("ts"):
            original = one(
                n
                for n in nodes
                if n.get("identifier") == p["ids"]["row"]
                and any(
                    label(x) == p["original"]
                    and x.get("identifier") == p["ids"]["original"]
                    for x in walk([n])
                )
            )
            children = list(walk([original]))
            self.find(children, "author")
            self.find(children, "timestamp")
            require(not self.chips(children) and original.get("clickable"))
            self.tap(original, True)
            self.tap(self.button(self.view(), "edit", "Edit message"))
            editor = self.field(self.view())
            require(editor["text"] == p["original"])
        self.tap(editor)
        e = self.field(self.view())
        require(
            e.get("focused") and e["text"] == (p["original"] if req.get("ts") else "")
        )
        self.fill(req["text"])
        require(self.field(self.view())["text"] == req["text"])
        for name, data in files.items():
            self.attach(name, data)
        self.ready()
        return True

    def submit(self):
        self.tap(self.ready())

    def verify(self):
        time.sleep(1)
        self.navigate(self.req, self.p)
        nodes = self.view()
        require(not self.field(nodes)["text"] and not self.chips(nodes))
        row = one(
            n
            for n in nodes
            if n.get("identifier") == self.p["ids"]["row"]
            and any(label(x) == self.req["text"] for x in walk([n]))
        )
        parts = list(walk([row]))
        self.find(parts, "author")
        require(
            not any(
                re.search(
                    "pending|sending|failed|retry|sent (with|using)",
                    label(x),
                    re.IGNORECASE,
                )
                for x in parts
            )
        )
        require(any(n.get("identifier") == self.p["ids"]["delivered"] for n in parts))
        verified = all(
            any(label(n) == name for n in parts) for name in self.req.get("files", [])
        )
        if verified:
            self.cleanup()
        return verified

    def message_ts(self, url, parent=None):
        host = self.p["host"]
        channel = self.p["channel_id"]
        require(re.fullmatch(r"[a-z0-9-]+(?:\.enterprise)?\.slack\.com", host))
        require(re.fullmatch(self.channel_pattern, channel))
        path, _, _ = url.partition("?")
        m = re.fullmatch(
            re.escape(f"https://{host}/archives/{channel}/p") + r"(\d{10})(\d{6})", path
        )
        require(m)
        ts = ".".join(m.groups())
        if parent:
            require(url == path + f"?thread_ts={parent}&cid={channel}")
        else:
            require(url in (path, path + f"?thread_ts={ts}&cid={channel}"))
        return ts

    def visible(self, n):
        r = n["rect"]
        return all(
            0 <= r[k] and 0 < r[d] and r[k] + r[d] <= limit
            for k, d, limit in zip(("x", "y"), ("width", "height"), self.size)
        )

    def unchecked(self, n):
        require(n.get("checkable") is True and n.get("checked") is False)


def control(nodes, key):
    return one(n for n in nodes if n.get("identifier") == "com.Slack:id/" + key)


def exact(nodes, text):
    return one(n for n in nodes if label(n) == text)


class SelfDM(Android):
    """Already-open self conversation, attested by a native message permalink."""

    def title(self):
        return self.p["author"] + " (you)"

    def anchor_author(self):
        return self.p["author"]

    def subtitle(self):
        return "Direct message"

    def broadcast_label(self):
        return "Also send as a direct message"

    def header(self, u):
        bar = control(u, "toolbar_compose")
        require(self.visible(exact(walk([bar]), self.title())))
        require(
            not any(
                x.get("identifier") == "com.Slack:id/message_details_toolbar" for x in u
            )
        )

    def row(self, u, text, author=None):
        self.header(u)
        rows = walk([control(u, "messages_list")])
        row = one(
            n
            for n in rows
            if n.get("identifier") == "com.Slack:id/message_layout"
            and any(
                label(x) == text and x.get("identifier") == "com.Slack:id/msg_text"
                for x in walk([n])
            )
        )
        require(self.visible(row))
        require(label(control(walk([row]), "name")) == (author or self.p["author"]))
        return row

    def link(self, text, author=None):
        ts = self.copy_ts(self.row(self.view(), text, author), author)
        self.row(self.view(), text, author)
        return ts

    def fresh(self, ts):
        require(self.started_us and int(ts.replace(".", "")) > self.started_us)
        require(ts > self.p["anchor_ts"])

    def copy_ts(self, row, author=None, parent=None):
        require(self.visible(row))
        self.tap(row, True)
        menu = self.view()
        if author is None:
            exact(menu, "Edit message")
        copy = exact(menu, "Copy link to message")
        marker = os.urandom(12).hex()
        self.cli("io", "clipboard", "set", marker)
        require(self.cli("io", "clipboard", "get")["text"] == marker)
        self.tap(copy)
        return self.message_ts(self.cli("io", "clipboard", "get")["text"], parent)

    def identity(self, nodes, thread):
        if not thread:
            self.header(nodes)
            require(not any(
                n.get("identifier") == "com.Slack:id/broadcast_checkbox"
                or "also send" in label(n).lower()
                for n in self.controls(nodes)
            ))
            return
        self.parent(nodes)
        self.broadcast(nodes)

    def parent(self, nodes):
        require(label(control(nodes, "toolbar_subtitle")) == self.subtitle())
        parent = list(walk([control(nodes, "message_details_layout")]))
        require(label(control(parent, "msg_text")) == self.p["anchor"])
        require(label(control(parent, "name")) == self.anchor_author())

    def broadcast(self, nodes):
        box = control(nodes, "broadcast_checkbox")
        require(label(box) == self.broadcast_label() and self.visible(box))
        raw = json.loads(self.cli("dump", "ui", "--format", "raw")["rawData"])
        self.unchecked(
            one(
                n
                for n in walk(raw["hierarchy"])
                if n.get("resource-id") == box["identifier"]
            )
        )

    def back(self):
        self.view()
        self.adb("shell", "input keyevent BACK")
        time.sleep(0.8)

    def hide_keyboard(self):
        if "mInputShown=true" in self.adb("shell", "dumpsys input_method"):
            self.back()
            require("mInputShown=false" in self.adb("shell", "dumpsys input_method"))

    def destination(self, u):
        return one(n for n in u if label(n) == self.title() and self.visible(n))

    def editable(self, row):
        parts = list(walk([row]))
        require(label(control(parts, "name")) == self.p["author"])
        require(label(control(parts, "msg_text")) == self.p["anchor"])
        require(
            not any(
                n.get("identifier", "").startswith(
                    ("com.Slack:id/file_", "com.Slack:id/attachment")
                )
                for n in parts
            )
        )

    def reopen(self):
        self.hide_keyboard()
        if self.req.get("thread_ts"):
            self.parent(self.view())
            self.back()
        self.header(self.view())
        self.back()
        u = self.view()
        require(
            not any(
                n.get("identifier") == "com.Slack:id/toolbar_compose"
                and self.visible(n)
                for n in u
            )
        )
        self.tap(self.destination(u))
        time.sleep(0.5)
        self.header(self.view())

    def open_thread(self, readback=False):
        row = self.row(self.view(), self.p["anchor"], self.anchor_author())
        if readback:
            self.tap(control(walk([row]), "replies_count"))
            time.sleep(0.6)
            self.parent(self.view())
            return
        self.tap(row, True)
        self.tap(exact(self.view(), "Reply"))
        u = self.view()
        self.parent(u)
        if not any(n.get("identifier") == "com.Slack:id/broadcast_checkbox" for n in u):
            self.tap(control(u, "message_input_field"))
        self.identity(self.view(), True)

    @staticmethod
    def controls(nodes):
        return [n for n in nodes if n.get("identifier") not in {
            "com.Slack:id/msg_text", "com.Slack:id/message_input_field", "com.Slack:id/file_name"
        }]

    def chips(self, nodes):
        nodes = self.controls(nodes)
        names = [
            label(n)[6:-6]
            for n in nodes
            if label(n).startswith("File, ") and label(n).endswith(", html")
        ]
        require(
            len(names) == sum(label(n).lower().startswith("remove ") for n in nodes)
        )
        return names

    def bind(self, req, p):
        self.req, self.p = req, p
        self.connect()
        self.size = tuple(
            map(
                int,
                re.search(
                    r"Physical size: (\d+)x(\d+)", self.adb("shell", "wm size")
                ).groups(),
            )
        )
        require(
            req["channel_id"] == p["channel_id"]
            and not (req.get("ts") and req.get("thread_ts"))
        )
        require(re.fullmatch(self.channel_pattern, req["channel_id"]))
        if req.get("ts"):
            require(req["ts"] == p["anchor_ts"])
            require(not p["anchor"].endswith(" (edited)"))
            require(req["text"] != p["anchor"])

    def empty(self, u):
        require(not control(u, "message_input_field")["text"] and not self.chips(u))
        require(
            not any(
                n.get("identifier") == "com.Slack:id/message_summary" and label(n)
                for n in u
            )
        )

    def attest(self):
        p = self.p
        target = self.req.get("ts") or self.req.get("thread_ts") or p["anchor_ts"]
        require(target == p["anchor_ts"])
        other = self.anchor_author() != p["author"]
        if other:
            require(self.req.get("thread_ts") and not self.req.get("ts"))
            require(self.link(p["witness"]) == p["witness_ts"])
        require(
            self.link(p["anchor"], self.anchor_author() if other else None) == target
        )

    def prepare(self, req, p, files):
        self.bind(req, p)
        u = self.view()
        self.header(u)
        self.empty(u)
        self.attest()
        if req.get("thread_ts"):
            self.open_thread()
        u = self.view()
        e = self.field(u)
        require(
            not e["text"]
            and not self.chips(u)
            and not any(label(n) == req["text"] for n in u)
        )
        if req.get("ts"):
            row = self.row(u, p["anchor"])
            self.editable(row)
            self.tap(row, True)
            self.tap(exact(self.view(), "Edit message"))
            e = self.field(self.view())
            require(e["text"] == p["anchor"])
        if not e.get("focused"):
            self.tap(e)
        e = self.field(self.view())
        require(
            e.get("focused") and e["text"] == (p["anchor"] if req.get("ts") else "")
        )
        self.fill(req["text"])
        for name, data in files.items():
            self.attach(name, data)
            self.hide_keyboard()
        self.ready()
        return True

    def delivered(self, nodes, expected=None):
        expected = self.req["text"] if expected is None else expected
        row = one(
            n
            for n in nodes
            if n.get("identifier") == "com.Slack:id/message_layout"
            and any(
                x.get("identifier") == "com.Slack:id/msg_text"
                and label(x) == expected
                for x in walk([n])
            )
        )
        parts = list(walk([row]))
        require(label(control(parts, "name")) == self.p["author"])
        require(
            [label(x) for x in parts if x.get("identifier") == "com.Slack:id/file_name"]
            == self.req["files"]
        )
        require(
            not any(
                re.search(
                    r"\b(pending|sending|failed|retry|sent (with|using))\b",
                    label(x),
                    re.IGNORECASE,
                )
                for x in parts
                if x.get("identifier") not in ("com.Slack:id/msg_text", "com.Slack:id/file_name")
            )
        )
        return row

    def reconcile(self, req, p):
        self.bind(req, p)
        self.hide_keyboard()
        u = self.view()
        self.empty(u)
        if req.get("thread_ts") and any(
            n.get("identifier") == "com.Slack:id/message_details_layout" for n in u
        ):
            self.parent(u)
            self.back()
            u = self.view()
        self.header(u)
        self.empty(u)
        return self.readback()

    def verify(self):
        time.sleep(2)
        self.reopen()
        return self.readback()

    def readback(self):
        if self.req.get("thread_ts"):
            self.attest()
            self.open_thread(readback=True)
            u = self.view()
            self.parent(u)
            require(not control(u, "message_input_field")["text"])
            row = self.delivered(walk([control(u, "replies_list")]))
            self.fresh(self.copy_ts(row, parent=self.req["thread_ts"]))
        else:
            text = self.req["text"] + (" (edited)" if self.req.get("ts") else "")
            ts = self.link(text)
            u = self.view()
            require(not self.field(u)["text"])
            if self.req.get("ts"):
                require(ts == self.req["ts"])
            else:
                self.fresh(ts)
            self.delivered(walk([control(u, "messages_list")]), text)
        self.cleanup()
        return True


class Channel(SelfDM):
    """Explicitly calibrated, visible channels only; never infer a title from message content."""

    channel_pattern = r"[CG][A-Z0-9]{7,}"

    def title(self):
        return self.p["channel"]

    def anchor_author(self):
        return self.p["anchor_author"]

    def subtitle(self):
        return "#" + self.title()

    def broadcast_label(self):
        return "Also send to " + self.subtitle()
