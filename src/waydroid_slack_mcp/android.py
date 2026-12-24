"""MobileCLI adapter. Refuse ambiguous UI rather than guessing coordinates."""

import json
import os
import re
import shlex
import subprocess as sp
import tempfile
import time
from pathlib import Path

from .core import DumpFailure, ExpiredBeforeFirstGesture, sha
from .native_format import NativeComposer, parse
from .runtime_support import ensure_session, mobilecli

SLACK = "com.Slack"
DEFAULT_CLI = "mobilecli"

CLI = mobilecli(DEFAULT_CLI)


def url_body(node):
    return any(
        n.get("identifier") == "com.Slack:id/msg_text"
        and re.search(r"https?://", label(n), re.I)
        for n in walk([node])
    )


def guarded_tap(ui, button, deadline, *, long=False, validate=None, first=False):
    """Revalidate after the potentially slow accessibility refresh, for this gesture only."""
    def check():
        if deadline is not None and time.time() >= deadline:
            if first:
                raise ExpiredBeforeFirstGesture()
            raise ValueError("approval_expired")
        if validate is not None:
            validate()

    ui._before_dispatch = check
    try:
        if long:
            ui.tap(button, True)
        else:
            ui.tap(button)
    finally:
        ui._before_dispatch = None


class NoSafeMargin(ValueError):
    """A geometrically obstructed candidate. No gesture was dispatched."""


def margin_required(ok):
    if not ok:
        raise NoSafeMargin("message_margin_unavailable")


def press_url_margin(device, listing, body):
    """Display text cannot establish whether a link is present."""
    device.issue = (
        "thread_margin_unavailable"
        if listing.get("identifier") == "com.Slack:id/replies_list"
        else "message_margin_unavailable"
    )
    # A fresh UI dump allocates new objects. Rebind only one identical
    # body, including its geometry and ref, never a text-only match.
    row, body = one(
        (n, c) for n in listing.get("children") or []
        if n.get("identifier") in ("com.Slack:id/message_layout", "com.Slack:id/message_details_layout")
        for c in walk([n]) if c == body
    )
    parts = list(walk([row]))
    require(device.visible(listing))
    box, r, b = listing["rect"], row["rect"], body["rect"]
    top = max(box["y"], r["y"], b["y"])
    bottom = min(v["y"] + v["height"] for v in (box, r, b))
    require(bottom > top)  # A disjoint body is a stale layout, not an obstructed candidate.
    margin_required(bottom - top >= 16)
    x, y = (r["x"] + b["x"]) // 2, (top + bottom) // 2
    bounds = (box, r)
    if x - r["x"] < 30 and b["height"] > box["height"]:
        # A clipped full-width text node may leave only the list gutter.
        edge = max(r["x"] + r["width"], b["x"] + b["width"])
        margin_required(box["x"] + box["width"] - edge >= 36)
        x = edge + 12
        bounds = (box,)
        parts = list(walk([listing]))
    elif x - r["x"] < 30:
        require(row["identifier"] == "com.Slack:id/message_details_layout")
        clock = control(parts, "message_time")["rect"]
        edge = clock["y"] + clock["height"]
        x = b["x"] + b["width"] // 2
        if 18 <= b["y"] - edge <= 48:
            y = (edge + b["y"]) // 2
        else:
            # Only the explicit gap between the body container and reactions.
            content = control(parts, "message_details_content")
            require(any(c is body for c in walk([content])))
            lower = content["rect"]["y"] + content["rect"]["height"]
            upper = control(parts, "reactions_layout")["rect"]["y"]
            require(lower >= b["y"] + b["height"] and 18 <= upper - lower <= 48)
            y = (lower + upper) // 2
    # Subtract padded obstacles before dispatch. Intervals are half-open.
    blocked = []
    for n in parts[1:]:
        if n.get("children") and not n.get("clickable"):
            continue
        rect = n["rect"]
        if rect["x"] - 8 <= x <= rect["x"] + rect["width"] + 8:
            blocked.append((rect["y"] - 8, rect["y"] + rect["height"] + 9))
    if x < b["x"] and any(lo <= y < hi for lo, hi in blocked):
        start = max(top, box["y"] + 24, r["y"] + 24)
        end = min(bottom, *(v["y"] + v["height"] - 23 for v in bounds))
        # A leading avatar can cover the midpoint. Do not jump over a
        # floating obstruction that splits the gutter into unrelated areas.
        for lo, hi in sorted(blocked):
            if lo > start:
                end = min(end, lo)
                break
            start = max(start, hi)
        margin_required(start > y and end - start >= 16)
        y = (start + end) // 2
    for v in bounds:
        margin_required(v["x"] + 24 <= x <= v["x"] + v["width"] - 24)
        margin_required(v["y"] + 24 <= y <= v["y"] + v["height"] - 24)
    margin_required(not any(lo <= y < hi for lo, hi in blocked))
    device.unlocked()
    require(device.foreground() == SLACK)
    current = control(device.view(), listing["identifier"].split("/")[-1])
    require(current["rect"] == box)
    require(current == listing)
    device.issue = "message_menu_unverified"
    device.adb("shell", f"input swipe {x} {y} {x} {y} 700")
    time.sleep(0.7)
    if device.foreground() != SLACK:
        device.issue = "message_menu_left_slack"
        raise ValueError(device.issue)
    device.issue = None


def viewport(device, messages):
    def inside(node):
        box = messages["rect"]
        rect = node["rect"]
        return device.visible(node) and all(
            box[k] <= rect[k] and rect[k] + rect[d] <= box[k] + box[d]
            for k, d in (("x", "width"), ("y", "height"))
        )

    return inside


def press_for_link(device, listing, body, *, require_margin=False):
    if url_body(body):
        return press_url_margin(device, listing, body)
    # A long press in rich text can open the URL sheet instead of the message.
    b = body["rect"]
    if (require_margin or b["height"] >= 200) and viewport(device, listing)(body):
        for row in listing.get("children") or []:
            if row.get("identifier") not in ("com.Slack:id/message_layout", "com.Slack:id/message_details_layout"):
                continue
            parts = list(walk([row]))
            if not any(n is body for n in parts) or not viewport(device, listing)(row):
                continue
            r = row["rect"]
            x, y = (r["x"] + b["x"]) // 2, b["y"] + b["height"] // 2
            if not (r["x"] + 30 <= x <= r["x"] + r["width"] - 30
                    and r["y"] + 30 <= y <= r["y"] + r["height"] - 30):
                break
            def covers(rect):
                return all(rect[k] - 8 <= pos <= rect[k] + rect[d] + 8
                           for k, d, pos in (("x", "width", x), ("y", "height", y)))
            if any(covers(n["rect"]) for n in parts if not n.get("children")):
                break
            device.unlocked()
            require(device.foreground() == SLACK)
            device.adb("shell", f"input swipe {x} {y} {x} {y} 700")
            time.sleep(0.7)
            return
    require(not require_margin)
    device.tap(body, True)


class IncompleteAttachmentRow(ValueError):
    """An exact reply row has not yet exposed all expected filenames."""


class ThreadReply(ValueError):
    """A valid reply permalink is not a parent post."""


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


class EmptySlackSurface(ValueError):
    pass


def loading_home(hierarchy):
    """Slack's Compose Home can expose navigation while the feed is empty."""
    nodes = [n for n in walk(hierarchy) if n.get("visible")]
    if not any(n.get("content-desc") == "Workspace menu" for n in nodes):
        return False
    if not any(n.get("selected") is True and any(c.get("text") == "Home"
               and c.get("visible") for c in walk([n])) for n in nodes):
        return False
    for n in nodes:
        children = n.get("children") or []
        if n.get("class") != "android.view.View" or len(children) != 2:
            continue
        feed, indicator = children
        if (not feed or not indicator or not feed.get("visible") or not indicator.get("visible")
                or feed.get("class") != "android.view.View" or feed.get("children")
                or feed.get("text") or feed.get("content-desc") or feed.get("clickable")):
            continue
        if any(c.get("class") == "android.widget.ProgressBar" and c.get("visible")
               for c in walk([indicator])):
            return True
    return False


def check_surface(nodes, field="identifier"):
    shells = {"android:id/content", "android:id/navigationBarBackground",
              "com.Slack:id/action_bar_root", "com.Slack:id/container"}
    if nodes and all(n.get(field) in shells and not label(n) and not n.get("clickable")
                     for n in nodes):
        raise EmptySlackSurface()


def label(n):
    return n.get("text") or n.get("label") or n.get("contentDescription", "")


def chrome(node):
    # Only Slack's channel chrome wraps these separators. Never normalize bodies.
    return label(node).replace("_\u200b", "_").replace("-\u200b", "-")


def command(*args, env=None):
    return sp.run(
        args,
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=sp.STDOUT if args[:2] == ("adb", "connect") else (sp.PIPE if args[:3] == (CLI, "dump", "ui") else sp.DEVNULL),
        check=True,
        timeout=12,
        env=env,
    ).stdout.decode()


class Android:
    channel_pattern = r"D[A-Z0-9]{7,}"

    def await_boot(self, reconnect=False):
        self.issue = "android_starting"
        for attempt in range(40):
            if self.transport():
                if self.adb("shell", "getprop sys.boot_completed").strip() == "1":
                    self.issue = None
                    return
            elif reconnect and attempt in (0, 6, 16):
                self.reconnect()
            time.sleep(0.5)
        raise ValueError("Android startup timed out")

    def transport(self):
        states = [
            row.split()[1]
            for row in command("adb", "devices").splitlines()
            if row.startswith(self.serial + "\t")
        ]
        if states == ["device"]:
            return True
        if states not in ([], ["offline"]):
            self.issue = (
                "adb_unauthorized" if "unauthorized" in states else "adb_unavailable"
            )
            raise ValueError(self.issue)
        self.issue = "adb_offline" if states else "adb_unavailable"
        return False

    def link_failed(self, ip):
        try:
            rows = json.loads(
                command("ip", "-j", "neigh", "show", "to", ip, "dev", "waydroid0")
            )
        except (OSError, sp.SubprocessError, ValueError):
            return False
        if (
            len(rows) == 1
            and rows[0].get("dst") == ip
            and rows[0].get("state") == ["FAILED"]
        ):
            self.issue = "waydroid_link_failed"
            return True
        return False

    def reconnect(self):
        try:
            result = command("adb", "connect", self.serial)
        except sp.CalledProcessError as exc:
            result = (exc.output or b"").decode(errors="replace")
        if re.search("unauthorized|authenticat|denied", result, re.IGNORECASE):
            self.issue = "adb_unauthorized"
            raise ValueError(self.issue)
        return result

    def connect(self, *, recover=False, boot=False, repair=False):
        status = command("waydroid", "status")
        import ipaddress

        match = re.search(r"IP address:\s*([0-9.]+)", status)
        if not match:
            self.issue = "session_or_network_unavailable"
            raise ValueError()
        ip = str(ipaddress.IPv4Address(match.group(1)))
        self.serial = ip + ":5555"
        require(not recover or recover == self.serial)
        if not self.transport():
            if recover != self.serial:
                self.link_failed(ip)
                raise ValueError(self.issue)
            require(
                ipaddress.IPv4Address(ip).is_private
                and not ipaddress.IPv4Address(ip).is_loopback
            )
            for attempt in range(2):
                result = self.reconnect()
                if self.transport() or not self.link_failed(ip):
                    break
                if not (boot and repair and "No route to host" in result):
                    break
                require(
                    command("ip", "route", "get", ip).split()[:3]
                    == [ip, "dev", "waydroid0"]
                )
                if attempt == 0:
                    time.sleep(4)
                    if self.transport():
                        break
            else:
                ensure_session(command, rebuild=ip, reserve=self.reserve_repair)
                match = re.search(
                    r"IP address:\s*([0-9.]+)", command("waydroid", "status")
                )
                require(match and match[1] == ip)
            if not boot:
                require(self.transport())
            self.issue = None
        if boot:
            self.await_boot(reconnect=recover == self.serial)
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
        self.issue = "android_locked_or_asleep"
        require(
            re.search(
                r"(?m)^\s*showing=false\s*$", self.adb("shell", "dumpsys window policy")
            )
        )
        require("mWakefulness=Awake" in self.adb("shell", "dumpsys power"))

        self.issue = None

    def cli(self, *a):
        try:
            r = json.loads(command(CLI, *a, env=self.env))
        except sp.CalledProcessError as error:
            if a[:2] != ("dump", "ui"):
                raise
            raise DumpFailure(error) from None
        require(r["status"] == "ok")
        return r.get("data")

    def foreground(self):
        return self.cli("apps", "foreground")["packageName"]

    def view(self):
        self.unlocked()
        require(self.foreground() == SLACK)
        for attempt in range(2):
            try:
                nodes = list(walk(self.cli("dump", "ui")["elements"]))
                break
            except DumpFailure as fault:
                if attempt or fault.category not in ("reset", "pipe"):
                    raise
                time.sleep(.2)
                self.unlocked()
                require(self.foreground() == SLACK)
        require(self.foreground() == SLACK and nodes)
        return nodes

    def health(self):
        report = {
            "status": "unavailable",
            "login": "unverified",
            "virtual_display_required": True,
            "desktop_required": "backend_dependent",
        }
        try:
            self.connect()
            report.update(adb="connected", android="awake")
            package = self.foreground()
            if package != SLACK:
                return report | {
                    "reason": "android_permission_prompt"
                    if package == "com.android.permissioncontroller"
                    else "slack_background"
                }
            nodes = self.view()
            check_surface(nodes)
            if {"Workspace menu", "Home", "DMs", "Search"} <= {label(n) for n in nodes}:
                raw = json.loads(self.cli("dump", "ui", "--format", "raw")["rawData"])
                require(self.foreground() == SLACK)
                if loading_home(raw["hierarchy"]):
                    return report | {"reason": "home_loading"}
            return report | {
                "status": "reachable",
                "package": SLACK,
                "controls": len(nodes),
            }
        except EmptySlackSurface:
            return report | {"reason": "slack_surface_empty"}
        except (ValueError, KeyError, OSError, sp.SubprocessError, TypeError, DumpFailure):
            return report | {
                "reason": getattr(self, "issue", None) or "runtime_unavailable"
            }

    def check_tap_target(self, n, package=SLACK):
        # MobileCLI refs are snapshot positions, not persistent identities.
        self.unlocked()
        require(self.foreground() == package)
        ref = n["ref"]
        require(isinstance(ref, str) and ref)
        elements = self.cli("dump", "ui")["elements"]
        current = one(node for node in walk(elements) if node.get("ref") == ref)
        require(current == n and current.get("enabled", True))
        reaction_row = getattr(self, "_reaction_row", None)
        if reaction_row is not None and getattr(self, "_before_dispatch", None) is not None:
            nodes = list(walk(elements))
            self.empty(nodes)
            row = self.row(nodes, self.p["anchor"], self.anchor_author())
            require(row == reaction_row and self.reaction_chip(row, False) is current)
        todo_target = getattr(self, "_todo_target", None)
        if todo_target is not None:
            require(todo_target(list(walk(elements))) is current)
        list_check = getattr(self, "_list_editor_check", None)
        if list_check is not None:
            require(list_check(list(walk(elements))) is current)
        schedule_frame = getattr(self, "_schedule_frame", None)
        if schedule_frame is not None:
            require(schedule_frame(list(walk(elements))) is current)
        reply_menu = getattr(self, "_reply_menu", None)
        if reply_menu is not None:
            require(self.reply_menu_actions(list(walk(elements))) == reply_menu)
        listing = getattr(self, "_card_menu_listing", None)
        if listing is not None:
            # An unchanged timestamp ref can belong to a different message.
            frame = control(walk(elements), listing["identifier"].split("/")[-1])
            require(frame == listing and any(child is current for child in walk([frame])))
        require(self.foreground() == package)
        return ref

    def tap(self, n, long=False, package=SLACK):
        ref = self.check_tap_target(n, package)
        check = getattr(self, "_before_dispatch", None)
        if check is not None:
            check()
        self._dispatch_tap(ref, long)

    def _dispatch_tap(self, ref, long=False):
        self.cli("io", "longpress" if long else "tap", ref)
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
        return self.editor_node(nodes)

    def editor_node(self, nodes):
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
        require(
            re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.(html|pdf|md|txt|png)", name)
        )
        nodes = self.view()
        editor = self.field(nodes)
        require(NativeComposer.editor_value(self, editor) == self.req["text"])
        if "native" in self.req:
            self.check_native(editor)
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
        self.staged = [*getattr(self, "staged", []), (remote, folder, sha(data))]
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
                ref = self.check_tap_target(item, picker)
                if entry == name:
                    selecting = True
                self._dispatch_tap(ref)
            time.sleep(0.8)

        finally:
            if not selecting:
                self.cleanup(last_only=True)

    def cleanup(self, last_only=False):
        while getattr(self, "staged", None):
            remote, folder, expected = self.staged[-1]
            if self.adb("shell", "sha256sum " + remote).split()[0] == expected:
                self.adb("shell", "rm " + remote + " && rmdir " + folder)
                self.staged.pop()
                if last_only:
                    break
            else:
                break

    def chips(self, nodes):
        return [label(n) for n in nodes if n.get("identifier") == self.p["ids"]["chip"]]

    def ready(self):
        if self.req.get("emoji"):
            return self.reaction_target(False)
        nodes = self.view()
        editor = self.field(nodes)
        require(NativeComposer.editor_value(self, editor) == self.req["text"])
        if "native" in self.req:
            self.check_native(editor)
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
        deadline = getattr(self, "deadline", None)
        require(deadline is None or time.time() < deadline)
        self._reaction_row = None
        try:
            button = self.ready()
            require(deadline is None or time.time() < deadline)
            guarded_tap(self, button, deadline, first=True)
        finally:
            self._reaction_row = None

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

    def message_ts(self, url, parent=None, *, target=None):
        profile = self.p if target is None else target
        host = profile["host"]
        channel = profile["channel_id"]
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
            return ts
        if url != path:
            reply = re.fullmatch(
                r"thread_ts=([0-9]{10}\.[0-9]{6})&cid=" + re.escape(channel),
                url.partition("?")[2],
            )
            require(reply)
            if reply[1] != ts:
                raise ThreadReply()
        return ts

    def visible(self, n):
        r = n["rect"]
        return all(
            0 <= r[k] and 0 < r[d] and r[k] + r[d] <= limit
            for k, d, limit in zip(("x", "y"), ("width", "height"), self.size)
        )

    def unchecked(self, n):
        require(n.get("checkable") is True and n.get("checked") is False)


def png_frame(parts, name):
    frame = control(parts, "file_frame_layout")
    require(frame.get("clickable") and label(frame) == "Open image: " + name + ".")
    image = control(walk([frame]), "image_preview_view")
    control(walk([image]), "image_preview")
    return frame


def message_cards(listing, text):
    return [row for row in walk([listing])
            if row.get("identifier") == "com.Slack:id/message_layout"
            and any(n.get("identifier") == "com.Slack:id/msg_text" and label(n) == text
                    for n in walk([row]))]


def control(nodes, key):
    return one(n for n in nodes if n.get("identifier") == "com.Slack:id/" + key)


def exact(nodes, text):
    return one(n for n in nodes if label(n) == text)


class SelfDM(NativeComposer, Android):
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
        if any(n.get("identifier") == "com.Slack:id/toolbar_compose" for n in u):
            bar = control(u, "toolbar_compose")
        else:
            root = one(n for n in u if n.get("identifier") == "android:id/content")
            bar = one(n for n in root["children"]
                      if n.get("type") == "android.view.View" and not n.get("identifier")
                      and len(n.get("children") or []) == 3
                      and label(n["children"][1]) == self.title())
            r = bar["rect"]
            require(self.visible(bar) and r["y"] + r["height"] <= control(u, "messages_list")["rect"]["y"])
        require(self.visible(exact(walk([bar]), self.title())))
        require(
            not any(
                x.get("identifier") == "com.Slack:id/message_details_toolbar" for x in u
            )
        )

    def press_card_menu(self, row, u, list_id):
        parts = list(walk([row]))
        if list_id not in ("messages_list", "replies_list") or not any(
            n.get("identifier") == "com.Slack:id/message_time" for n in parts
        ):
            return self.press_message(row, u, list_id)
        require(row.get("identifier") == "com.Slack:id/message_layout")
        listing = control(u, list_id)
        require(any(child is row for child in listing["children"]))
        header = control(parts, "header_container")
        clock = control(parts, "message_time")
        author = control(parts, "name")
        body = control(parts, "msg_text")
        require(header["children"] == [author, clock] and not header.get("clickable"))
        require(not clock.get("clickable") and clock.get("enabled", True) and clock.get("ref"))
        require(label(clock).strip() and viewport(self, listing)(clock)
                and viewport(self, row)(clock) and viewport(self, header)(clock))
        rect = clock["rect"]
        require(author["rect"]["x"] + author["rect"]["width"] < rect["x"])
        require(rect["y"] + rect["height"] <= body["rect"]["y"])
        require(control(self.view(), list_id) == listing)
        self._card_menu_listing = listing
        try:
            self.tap(clock, True)
        finally:
            self._card_menu_listing = None

    def press_message(self, node, nodes, list_id):
        self.issue = "message_margin_unavailable"
        body = control(walk([node]), "msg_text")
        press_url_margin(self, control(nodes, list_id), body)

    @staticmethod
    def single_member_label(node):
        value = label(node)
        return value == "1 member" or value.startswith("1 member •")

    def solo_channel(self, u):
        if not isinstance(self, Channel) or self.p.get("private") is not True:
            return False
        bar = list(walk([self.toolbar(u)]))
        return (
            sum(label(x) == "Private" for x in bar) == 1
            and sum(
                self.single_member_label(x) for x in bar
            )
            == 1
        )

    def row(self, u, text, author=None, *, probing=False):
        self.header(u)
        row = one(message_cards(control(u, "messages_list"), text))
        require(
            self.visible(row)
            or (
                not getattr(self, "req", {}).get("ts")
                and not getattr(self, "req", {}).get("emoji")
                and row["rect"]["height"] > self.size[1]
            )
        )
        names = [n for n in walk([row]) if n.get("identifier") == "com.Slack:id/name"]
        if names:
            require(label(one(names)) == (author or self.p["author"]))
        else:
            require(
                author in (None, self.p["author"])
                and isinstance(self, Channel)
                and self.p.get("private") is True
            )
            require(self.solo_channel(u))
            if (
                not self.req.get("ts")
                and not self.req.get("emoji")
                and (probing or getattr(self, "verified_own", None) == text)
            ):
                return row
            siblings = control(u, "messages_list")["children"]
            idx = one(i for i, x in enumerate(siblings) if x is row)
            require(idx > 0)
            prev = siblings[idx - 1]
            require(
                prev.get("identifier") == "com.Slack:id/message_layout"
                and self.visible(prev)
            )
            require(label(control(walk([prev]), "name")) == self.p["author"])
        return row

    def press_parent(self, u, row):
        if getattr(self, "scan_parent_margin", False):
            if getattr(self, "scan_peer_parent", False):
                return self.press_card_menu(row, u, "messages_list")
            body = control(walk([row]), "msg_text")
            return press_for_link(self, control(u, "messages_list"), body, require_margin=True)
        req = getattr(self, "req", {})
        profile = getattr(self, "p", {})
        if (isinstance(self, Channel) and profile.get("anchor_author")
                and profile["anchor_author"] != profile.get("author")
                and (req.get("thread_ts") or set(req) == {"channel_id"})):
            listing = control(u, "messages_list")
            if row["rect"]["height"] < listing["rect"]["height"]:
                # A short peer or witness row's left gutter may open a profile.
                margin_required(any(n.get("identifier") == "com.Slack:id/message_time"
                                    for n in walk([row])))
                return self.press_card_menu(row, u, "messages_list")
        if req.get("files") and not req.get("thread_ts"):
            parts = list(walk([row]))
            names = [label(n) for n in parts if n.get("identifier") == "com.Slack:id/file_name"]
            if not names and len(req["files"]) == 1 and req["files"][0].endswith(".png"):
                if any(n.get("identifier") == "com.Slack:id/file_frame_layout"
                       and label(n) == "Open image: " + req["files"][0] + "." for n in parts):
                    png_frame(parts, req["files"][0])
                    names = req["files"]
            inline = (not names and len(req["files"]) == 1
                      and req["files"][0].endswith((".md", ".txt"))
                      and any(n.get("identifier") == "com.Slack:id/message_time" for n in parts)
                      and any(n.get("identifier") == "com.Slack:id/snippet_preview_view" for n in parts))
            if (inline or names == req["files"]) and label(control(parts, "msg_text")) == req["text"]:
                return self.press_card_menu(row, u, "messages_list")
        self.press_message(control(walk([row]), "msg_text"), u, "messages_list")

    def missing_display_hint(self, listing):
        """Classify a unique visible difference; NEVER establish delivery."""
        self.display_hint = None
        if self.req.get("ts"):
            return
        expected = self.req["text"]
        variants = {"line_endings": expected.replace("\n", "\r\n")}
        markup = self.req.get("native")
        if isinstance(markup, str):
            parts = parse(markup, self.req.get("bold_headings", False))
            mentions, links = [], []
            for kind, title, target in parts:
                original = (" " if kind == "quote" else "") + title
                links.append(target if kind == "link" else original)
                if kind == "mention":
                    member = self.p.get("members", {}).get(target, {})
                    if member.get("handle") != title[1:] or not member.get("name"):
                        return
                    mentions.append("@" + member["name"])
                else:
                    mentions.append(original)
            variants.update(mention_display="".join(mentions), link_display="".join(links))
        hints = []
        for hint, text in variants.items():
            if text == expected:
                continue
            for row in message_cards(listing, text):
                parts = list(walk([row]))
                names = [n for n in parts if n.get("identifier") == "com.Slack:id/name"]
                if (len(names) == 1 and self.visible(names[0])
                        and label(names[0]) == self.p.get("author")):
                    hints.append(hint)
        if len(hints) == 1:
            self.display_hint = hints[0]

    def link(self, text, author=None):
        u = self.view()
        if getattr(self, "verify_stage", None) == "post_link":
            # Only reread before the first gesture. Never retry link extraction.
            for attempt in range(3):
                self.header(u)
                self.empty(u)
                matches = message_cards(control(u, "messages_list"), text)
                if len(matches) == 1:
                    break
                if matches or attempt == 2:
                    self.verify_stage = "post_ambiguous" if matches else "post_not_visible"
                    if not matches:
                        self.missing_display_hint(control(u, "messages_list"))
                    raise ValueError(self.verify_stage)
                time.sleep(0.35)
                u = self.view()
        row = self.row(u, text, author, probing=author is None)
        self.press_parent(u, row)
        ts = self.copy_timestamp(author is None)
        if author is None:
            self.verified_own = text
        self.row(self.view(), text, author)
        return ts

    def parent_card(self, nodes):
        cards = [n for n in nodes if n.get("identifier") == "com.Slack:id/message_details_layout"]
        if len(cards) != 2 or not isinstance(self, Channel):
            return one(cards)
        # Slack can render a second attachment as a headerless continuation.
        first, last = cards
        rows = control(nodes, "replies_list")["children"]
        require(len(rows) >= 2 and rows[0] is first and rows[1] is last)
        r, t = first["rect"], last["rect"]
        require(self.visible(first) and self.visible(last) and r["x"] == t["x"]
                and r["width"] == t["width"] and r["y"] + r["height"] == t["y"])
        for card, keys in ((first, ["message_details_header", "message_details_content"]),
                           (last, ["message_details_content", "reactions_layout",
                                   "message_details_thread_actions_bar"])):
            require([n.get("identifier") for n in card["children"]] ==
                    ["com.Slack:id/" + key for key in keys])
            content = control(card["children"], "message_details_content")
            frame = control(walk([content]), "file_frame_layout")
            require(label(control(walk([frame]), "file_name")).strip())
        control(walk([first]), "name")
        control(walk([first]), "msg_text")
        for key in ("name", "msg_text", "message_details_thread_actions_bar"):
            control(walk(cards), key)
        return {"children": cards, "rect": dict(r, height=r["height"] + t["height"])}

    def thread_link(self, nodes):
        # Use the native parent action bar, never the body or a guessed gap.
        self.issue = "thread_menu_unavailable"
        self.parent(nodes)
        parent = self.parent_card(nodes)
        scrolled = False
        for attempt in range(10):
            if any(n.get("identifier") == "com.Slack:id/message_details_thread_actions_bar"
                   for n in walk([parent])):
                break
            listing = control(nodes, "replies_list")
            r, card = listing["rect"], parent["rect"]
            require(self.visible(listing) and card["y"] + card["height"] >= r["y"] + r["height"])
            require(attempt < 9)
            self.empty(nodes)
            if r["height"] < 200:
                require(not attempt)
                self.hide_keyboard()
            else:
                x = r["x"] + r["width"] // 2
                y = r["y"] + r["height"] // 4
                self.unlocked()
                require(self.foreground() == SLACK)
                self.adb("shell", f"input swipe {x} {y + r['height'] // 2} {x} {y} 550")
                time.sleep(0.6)
            nodes = self.view()
            self.empty(nodes)
            self.parent_complete(nodes)  # Reject any conflicting author, text or channel.
            parent = self.parent_card(nodes)
            require(label(control(walk([parent]), "msg_text")) == self.p["anchor"])
            scrolled = True
        bar = control(walk([parent]), "message_details_thread_actions_bar")
        button = control(walk([bar]), "overflow_actions_icon")
        require(button.get("clickable") and button.get("enabled", True))
        require(self.visible(bar) and self.visible(button))
        current = self.view()
        if scrolled:
            self.empty(current)
            self.parent_complete(current)
        else:
            self.parent(current)
        require(self.parent_card(current) == parent)
        self.tap(button)
        return self.copy_timestamp(self.anchor_author() == self.p["author"])

    def copy_timestamp(self, own):
        return self.message_ts(self.copy_message_url(own))

    def message_menu(self, own):
        self.issue = "message_menu_unverified"
        try:
            for attempt in range(5):
                menu = self.view()
                if any(n.get("identifier") == "com.Slack:id/profile_recyclerView" for n in menu):
                    self.issue = self.verify_stage = "message_menu_opened_profile"
                    raise ValueError(self.issue)
                if any(label(n) == "Copy link to message" for n in menu):
                    break
                if attempt < 4:
                    time.sleep(0.25)
        except ValueError:
            if self.foreground() != SLACK:
                self.issue = "message_menu_left_slack"
            raise
        exact(menu, "Copy link to message")
        if own:
            exact(menu, "Edit message")
        self.issue = None
        return menu

    def copy_message_url(self, own):
        return self.copy_link(exact(self.message_menu(own), "Copy link to message"))

    def copy_link(self, copy):
        marker = os.urandom(12).hex()
        self.cli("io", "clipboard", "set", marker)
        require(self.cli("io", "clipboard", "get")["text"] == marker)
        self.tap(copy)
        for attempt in range(5):
            if attempt:
                time.sleep(0.2)
            value = self.cli("io", "clipboard", "get")["text"]
            if value and value != marker:
                self.observed_url = value
                return value
        raise ValueError("clipboard_not_updated")

    def identity(self, nodes, thread):
        if not thread:
            self.header(nodes)
            require(
                not any(
                    n.get("identifier") == "com.Slack:id/broadcast_checkbox"
                    or (
                        "also send" in label(n).lower()
                        and n.get("identifier") != "com.Slack:id/msg_text"
                    )
                    for n in nodes
                )
            )
            return
        if (
            isinstance(self, Channel)
            and getattr(self, "p", {}).get("auto_open") is True
        ):
            self.check_reply_editor(nodes)
        else:
            self.parent(nodes)
        self.broadcast(nodes)

    def parent(self, nodes):
        require(chrome(control(nodes, "toolbar_subtitle")) == self.subtitle())
        parent = list(walk([self.parent_card(nodes)]))
        require(label(control(parent, "msg_text")) == self.p["anchor"])
        require(label(control(parent, "name")) == self.anchor_author())

    def broadcast_state(self, nodes):
        box = control(nodes, "broadcast_checkbox")
        require(chrome(box) == self.broadcast_label() and self.visible(box))
        raw = json.loads(self.cli("dump", "ui", "--format", "raw")["rawData"])
        item = one(
            n
            for n in walk(raw["hierarchy"])
            if n.get("resource-id") == box["identifier"]
        )
        require(item.get("checkable") is True and type(item.get("checked")) is bool)
        return item["checked"]

    def broadcast(self, nodes):
        expected = self.req.get("reply_broadcast") is True and getattr(
            self, "broadcast_enabled", False
        )
        require(self.broadcast_state(nodes) is expected)

    def enable_broadcast(self):
        require(
            isinstance(self, Channel)
            and self.req.get("reply_broadcast") is True
            and self.req.get("thread_ts")
            and self.thread_bound == self.req["thread_ts"]
        )
        nodes = self.view()
        self.parent_complete(nodes)
        require(self.broadcast_state(nodes) is False)
        self.tap(control(nodes, "broadcast_checkbox"))
        self.broadcast_enabled = True
        self.broadcast(self.view())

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

    def editable(self, row, channel_view=None):
        parts = list(walk([row]))
        if channel_view is not None and not any(
            x.get("identifier") == "com.Slack:id/name" for x in parts
        ):
            require(self.row(channel_view, self.p["anchor"]) is row)
        else:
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

    def parent_complete(self, nodes):
        require(chrome(control(nodes, "toolbar_subtitle")) == self.subtitle())
        cards = [
            n
            for n in nodes
            if n.get("identifier") == "com.Slack:id/message_details_layout"
        ]
        if not cards:
            control(nodes, "replies_list")
            return False
        parts = list(walk([self.parent_card(nodes)]))
        complete = True
        for key, expected in (
            ("name", self.anchor_author()),
            ("msg_text", self.p["anchor"]),
        ):
            matches = [n for n in parts if n.get("identifier") == "com.Slack:id/" + key]
            if matches:
                require(label(one(matches)) == expected)
            else:
                complete = False
        return complete

    def reveal_parent(self, nodes):
        for step in range(7):
            if self.parent_complete(nodes):
                self.parent(nodes)
                return
            require(step < 6)
            listing = control(nodes, "replies_list")
            require(self.visible(listing))
            r = listing["rect"]
            require(r["height"] >= 80)
            x = r["x"] + r["width"] // 2
            y = r["y"] + 10
            end = r["y"] + r["height"] - 10
            self.unlocked()
            require(self.foreground() == SLACK)
            self.adb("shell", f"input swipe {x} {y} {x} {end} 350")
            time.sleep(0.5)
            nodes[:] = self.view()

    def check_reply_editor(self, nodes):
        if self.parent_complete(nodes):
            return
        r = control(nodes, "replies_list")["rect"]
        if r["height"] >= 110:
            self.reveal_parent(nodes)
            return
        # Multiline drafts can leave less space than the name + body need.
        # Only continue an already attested composition. At each ready()
        # collapse the keyboard and recheck the full parent before expanding
        # the SAME draft for the independent broadcast and button checks.
        require(getattr(self, "thread_bound", None) == self.req["thread_ts"])
        text = self.editor_value(control(nodes, "message_input_field"))
        if text != self.req["text"] or text == getattr(self, "_mention_query", None):
            require(
                text
                and (
                    self.req["text"].startswith(text)
                    or (text.endswith(" ") and self.req["text"].startswith(text[:-1]))
                )
            )
            return
        self.hide_keyboard()
        wide = self.view()
        self.reveal_parent(wide)
        field = control(wide, "message_input_field")
        require(self.editor_value(field) == text and self.visible(field))
        if not field.get("focused"):
            self.tap(field)
        nodes[:] = self.composer_view()
        self.parent_complete(nodes)
        require(self.editor_value(control(nodes, "message_input_field")) == text)

    def thread_context(self, nodes):
        # Only readback can accept a clipped parent; the reply URL proves the thread.
        if (
            isinstance(self, Channel)
            and self.req.get("thread_ts")
            and "anchor" not in self.p
        ):
            require(chrome(control(nodes, "toolbar_subtitle")) == self.subtitle())
            control(nodes, "replies_list")
            return
        if self.parent_complete(nodes):
            self.parent(nodes)
        else:
            control(nodes, "replies_list")

    def reply_menu_actions(self, nodes):
        if any(n.get("identifier") == "com.Slack:id/profile_recyclerView" for n in nodes):
            self.issue = self.verify_stage = "message_menu_opened_profile"
            raise ValueError(self.issue)
        actions = exact(nodes, "Reply"), exact(nodes, "Copy link to message")
        for action in actions:
            require(self.visible(action) and action.get("enabled", True))
            require(action.get("identifier") not in ("com.Slack:id/msg_text", "com.Slack:id/name"))
        for row in nodes:
            if row.get("identifier") in ("com.Slack:id/message_layout", "com.Slack:id/message_details_layout"):
                require(not any(n is action for n in walk([row]) for action in actions))
        return actions

    def tap_reply_menu(self):
        menu = self.message_menu(False)
        self.issue = "message_menu_unverified"
        actions = self.reply_menu_actions(menu)
        self._reply_menu = actions
        try:
            self.tap(actions[0])
        finally:
            self._reply_menu = None
        self.issue = None

    def open_thread(self, readback=False):
        u = self.view()
        if self.p.get("require_private_group"):
            self.header(u)
        row = self.row(u, self.p["anchor"], self.anchor_author())
        if (
            readback
            and getattr(self, "by_timestamp", False)
            and not any(
                x.get("identifier") == "com.Slack:id/replies_count" for x in walk([row])
            )
        ):
            self.press_parent(u, row)
            self.tap_reply_menu()
            self.hide_keyboard()
            self.thread_context(self.view())
            return
        if readback:
            for _ in range(10):
                if any(
                    n.get("identifier") == "com.Slack:id/replies_count"
                    for n in walk([row])
                ):
                    break
                time.sleep(1)
                row = self.row(self.view(), self.p["anchor"], self.anchor_author())
            button = control(walk([row]), "replies_count")
            require(self.visible(button))
            self.tap(button)
            time.sleep(0.6)
            self.thread_context(self.view())
            return
        counts = [
            n
            for n in walk([row])
            if n.get("identifier") == "com.Slack:id/replies_count"
        ]
        if counts:
            count = one(counts)
            require(self.visible(count))
            self.tap(count)
        else:
            self.press_parent(u, row)
            self.tap_reply_menu()
        u = self.view()
        self.empty(u)
        self.reveal_parent(u)
        if isinstance(self, Channel) and self.p.get("auto_open") is True:
            require(self.thread_link(u) == self.req["thread_ts"])
            u = self.view()
            self.empty(u)
            self.reveal_parent(u)
        self.thread_bound = self.req["thread_ts"]
        if not any(n.get("identifier") == "com.Slack:id/broadcast_checkbox" for n in u):
            self.tap(control(u, "message_input_field"))
        self.identity(self.view(), True)

    def chips(self, nodes):
        posted = {
            id(child)
            for row in nodes
            if row.get("identifier")
            in ("com.Slack:id/message_layout", "com.Slack:id/message_details_layout")
            for child in walk([row])
        }
        nodes = [
            n
            for n in nodes
            if id(n) not in posted and n.get("identifier") != "com.Slack:id/msg_text"
        ]
        names = []
        photos = 0
        for n in nodes:
            text = label(n)
            if text.startswith("File, ") and text.count(", ") == 2:
                names.append(text[6:].rsplit(", ", 1)[0])
            elif text.startswith("Photo preview ") and n.get("type") == "android.view.View":
                name = text.removeprefix("Photo preview ")
                require(n.get("clickable") and re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,109}\.png", name))
                names.append(name)
                photos += 1
        require(photos == sum(label(n) == "Remove photo" and n.get("type") == "android.widget.Button"
                              and n.get("clickable") is True for n in nodes))
        require(
            len(names) == sum(label(n).lower().startswith("remove ") for n in nodes)
        )
        return names

    def toolbar(self, u):
        return control(u, "toolbar_compose")

    def calibration_start(self):
        nodes = self.view()
        if any(n.get("identifier") == "com.Slack:id/replies_list" for n in nodes):
            sub = control(nodes, "toolbar_subtitle")
            require(self.visible(sub) and chrome(sub) == self.subtitle())
            self.empty(nodes)
            self.back()
            nodes = self.view()
            self.header(nodes)
            self.empty(nodes)

    def exit_same_channel_thread(self, u):
        if not (
            isinstance(self, Channel)
            and self.req.get("thread_ts")
            and self.p.get("auto_open") is True
            and self.p.get("team")
        ):
            return False
        if not any(n.get("identifier") == "com.Slack:id/replies_list" for n in u):
            return False
        sub = control(u, "toolbar_subtitle")
        if chrome(sub) != self.subtitle():
            return False
        require(self.visible(sub))
        self.empty(u)
        self.tap(sub)
        return True

    def ensure_target(self):
        if self.p.get("auto_open") is not True:
            return
        self.unlocked()
        pkg = self.foreground()
        if pkg == SLACK:
            u = self.view()
            home = {"Home", "Activity", "DMs", "Search", "Threads"} <= {
                label(n) for n in u
            }
            if (
                home
                and not any(
                    n.get("type") == "android.widget.EditText"
                    or n.get("identifier")
                    in (
                        "com.Slack:id/message_input_field",
                        "com.Slack:id/message_summary",
                        "com.Slack:id/messages_list",
                    )
                    for n in u
                )
                and not self.chips(u)
            ):
                self.open_channel()
                self.empty(self.view())
                return
            self.empty(u)
            if self.exit_same_channel_thread(u):
                u = self.view()
                self.empty(u)
            try:
                self.header(u)
                return
            except ValueError:
                pass
        elif pkg not in (
            "com.android.launcher3",
            "org.lineageos.trebuchet",
            "com.google.android.apps.nexuslauncher",
        ):
            self.issue = "device_in_use"
            raise ValueError()
        self.open_channel()
        self.empty(self.view())

    def reveal_target(self, u):
        matches = [
            n
            for n in u
            if chrome(n) == self.title()
            and n["rect"]["x"] >= self.size[0]
            and 0 <= n["rect"]["y"] < 105
        ]
        if len(matches) != 1 or not any(
            n.get("identifier") == "com.Slack:id/home_index_nav_home_shroud" for n in u
        ):
            return False
        r = control(u, "view_pager")["rect"]
        require(r["width"] == self.size[0])
        self.unlocked()
        require(self.foreground() == SLACK)
        self.adb(
            "shell",
            f"input swipe {int(r['width'] * 0.9)} {r['height'] // 2} {r['width'] // 10} {r['height'] // 2} 340",
        )
        return True

    def open_channel(self):
        require(self.p.get("team"))
        team = self.p["team"]
        require(re.fullmatch(r"T[A-Z0-9]{7,}", team))
        channel = self.req["channel_id"]
        require(re.fullmatch(self.channel_pattern, channel))
        self.adb(
            "shell",
            f"am start -W -a android.intent.action.VIEW -d 'slack://channel?team={team}&id={channel}' -p com.Slack",
        )
        exited = False
        for attempt in range(12):
            time.sleep(0.25)
            nodes = self.view()
            if not exited and self.exit_same_channel_thread(nodes):
                exited = True
                continue
            try:
                if attempt == 3 and self.reveal_target(nodes):
                    time.sleep(0.7)
                    continue
                self.header(nodes)
                return
            except (KeyError, ValueError):
                if getattr(self, "issue", None) not in (None, "target_not_verified"):
                    raise
        raise ValueError("target_not_verified")

    def bind(self, req, p):
        if "require_private_group" in p:
            require(isinstance(self, Channel) and p["require_private_group"] is True
                    and p.get("private") is True)
        if isinstance(self, Channel) and req.get("stage_draft") and not (
            isinstance(p.get("anchor_author"), str) and p["anchor_author"].strip()
        ):
            self.issue = "anchor_author_required"
            raise ValueError(self.issue)
        self.req, self.p = req, p
        self.broadcast_enabled = False
        self.verified_own = None
        self.by_timestamp = False
        require(
            req["channel_id"] == p["channel_id"]
            and re.fullmatch(self.channel_pattern, req["channel_id"])
        )
        if (
            isinstance(self, Channel)
            and p.get("anchor_author") != p.get("author")
            and "anchor" not in p
            and (req.get("thread_ts") or set(req) == {"channel_id"})
        ):
            self.check_witness_ts(req.get("thread_ts") or p.get("anchor_ts"))
        running = False
        if p.get("start_session") is True:
            self.issue = "session_start_unavailable"
            running = ensure_session(command)
            self.issue = None
        self.connect(
            recover=p.get("reconnect_serial"),
            boot=p.get("start_session") is True,
            repair=running and p.get("repair_session") is True,
        )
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

    def empty(self, u):
        require(not control(u, "message_input_field")["text"] and not self.chips(u))
        require(
            not any(
                n.get("identifier") == "com.Slack:id/message_summary" and label(n)
                for n in u
            )
        )

    def reaction_chip(self, row, selected):
        pattern = re.escape(self.req["emoji"]) + r" emoji, [1-9][0-9]* reactions?"
        return one(
            n
            for n in walk([row])
            if re.fullmatch(pattern, label(n))
            and n.get("selected") is selected
            and n.get("clickable")
            and n.get("enabled", True)
            and self.visible(n)
        )

    QUICK_REACTIONS = {
        "white_check_mark": "white check mark",
        "eyes": "eyes",
        "tada": "tada",
        "+1": "+1",
    }

    def allow_first(self, u, row):
        require(self.p.get("first_reaction") is True and self.p.get("private") is True)
        require(
            self.anchor_author() == self.p["author"]
            and self.req["emoji"] in self.QUICK_REACTIONS
        )
        one(n for n in walk([self.toolbar(u)]) if self.single_member_label(n))
        require(
            not any(
                "reaction" in label(n).lower() or "reaction" in str(n.get("identifier"))
                for n in walk([row])
            )
        )

    def quick_button(self):
        name = self.QUICK_REACTIONS.get(self.req["emoji"])
        require(name is not None)
        u = self.view()
        exact(u, "Open emoji picker")
        exact(u, "Edit message")
        parent = one(
            n
            for n in u
            if n.get("clickable")
            and any(label(x) == name for x in walk([n]))
        )
        require(self.visible(parent))
        raw = json.loads(self.cli("dump", "ui", "--format", "raw")["rawData"])
        match = one(
            n
            for n in walk(raw["hierarchy"])
            if n.get("rect") == parent["rect"]
            and n.get("clickable")
            and any(
                (x.get("content-desc") or x.get("text")) == name
                for x in walk([n])
            )
        )
        require(
            match.get("selected") is False
            and match.get("checked") is False
            and match.get("enabled") is True
        )
        return parent

    def reaction_target(self, selected):
        if not selected and getattr(self, "quick_menu", False):
            return self.quick_button()
        u = self.view()
        self.empty(u)
        row = self.row(u, self.p["anchor"], self.anchor_author())
        if self.p.get("first_reaction") is True and not selected:
            self.allow_first(u, row)
            self.press_parent(u, row)
            self.quick_menu = True
            return self.quick_button()
        if self.p.get("first_reaction") is True and selected:
            require(
                self.p.get("private") is True
                and self.anchor_author() == self.p["author"]
            )
            one(n for n in walk([self.toolbar(u)]) if self.single_member_label(n))
            require(self.req["emoji"] in self.QUICK_REACTIONS)
            layout = control(walk([row]), "reactions_layout")
            require(label(layout) == "1 reaction")
            chip = exact(walk([layout]), self.req["emoji"] + " emoji, 1 reaction")
            require(
                self.visible(chip)
                and label(control(walk([chip]), "reaction_count")) == "1"
            )
            return chip
        chip = self.reaction_chip(row, selected)
        expected = self.p["ids"]["reaction"]
        require(
            re.fullmatch(r"com\.Slack:id/\w+", expected)
            and chip.get("identifier") == expected
        )
        if not selected:
            self._reaction_row = row
        return chip

    def attest(self):
        p = self.p
        if (
            isinstance(self, Channel)
            and self.req.get("thread_ts")
            and ("anchor" not in p or getattr(self, "by_timestamp", False))
        ):
            self.resolve_parent()
            return
        if (
            isinstance(self, Channel)
            and "anchor" not in p
            and p.get("anchor_ts")
            and not self.req.get("ts")
            and not self.req.get("emoji")
            and not p.get("first_post")
        ):
            self.resolve_parent(history=True)
            return
        target = self.req.get("ts") or self.req.get("thread_ts") or p["anchor_ts"]
        require(target == p["anchor_ts"])
        other = self.anchor_author() != p["author"]
        if (
            isinstance(self, Channel)
            and self.req.get("thread_ts")
            and self.p.get("auto_open") is True
            and self.p.get("team")
            and not other
        ):
            self.seek_parent()
        if p.get("first_post") is True:
            require(
                isinstance(self, Channel) and p.get("private") is True and not other
            )
            require(not any(self.req.get(k) for k in ("thread_ts", "ts", "emoji")))
            u = self.view()
            self.header(u)
            self.empty(u)
            require(label(self.toolbar(u)["children"][2]) == "1 member")
            require(p["anchor"] == "joined " + self.title())
            require(self.link(p["anchor"], p["author"]) == target)
            return
        if other:
            require(
                self.req.get("emoji")
                or (self.req.get("thread_ts") and not self.req.get("ts"))
            )
            require(self.link(p["witness"]) == p["witness_ts"])
        require(
            self.link(p["anchor"], self.anchor_author() if other else None) == target
        )

    def prepare(self, req, p, files):
        if req.get("ts") and "native" in req:
            require(p.get("replace_plain") is True)
        if req.get("ts") and not req.get("emoji"):
            self.display_request(req, p)
        # A locator-only profile may have no calibrated composer. Reject it
        # before navigating; readback and anchor-only checks remain independent.
        if isinstance(self, Channel) and req.get("thread_ts") and files:
            ids = p.get("ids")
            editor = ids.get("editor") if isinstance(ids, dict) else None
            if not isinstance(editor, str) or not editor.strip():
                self.issue = "reply_editor_not_configured"
                raise ValueError(self.issue)
        self.bind(req, p)
        if isinstance(self, Channel) and "search_workspace" in p:
            self.search_reply_channel()
        if (
            isinstance(self, Channel)
            and p.get("auto_open") is True
            and self.foreground() == SLACK
        ):
            self.hide_keyboard()
        if p.get("auto_open") and (p.get("team") or not isinstance(self, Channel)):
            self.ensure_target()
        u = self.view()
        self.header(u)
        self.empty(u)
        self.attest()
        if req.get("emoji"):
            self.reaction_target(False)
            return True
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
            self.editable(row, u)
            self.press_parent(u, row)
            self.tap(exact(self.message_menu(True), "Edit message"))
            e = self.field(self.view())
            require(e["text"] == p["anchor"])
        if not e.get("focused"):
            self.tap(e)
        e = self.field(self.view())
        require(
            e.get("focused") and e["text"] == (p["anchor"] if req.get("ts") else "")
        )
        if req.get("stage_draft"):
            self.reserve_draft()
        if "native" in req:
            if req.get("ts"):
                require(p.get("replace_plain") is True)
                self.fill("")
                require(not self.field(self.view())["text"])
            self.issue = "composition_failed_draft_may_remain"
            self.compose()
            self.issue = None
        else:
            self.fill(req["text"])
        for name, data in files.items():
            self.attach(name, data)
            self.hide_keyboard()
        self.ready()
        return True

    def check_draft(self, req, profile):
        """Only inspect the already open composer and copy its visible anchor link."""
        # A leading space after reopening cannot prove native quote formatting.
        require(req.get("stage_draft") is True and "native" not in req)
        p = profile | {"start_session": False, "auto_open": False,
                       "repair_session": False, "reconnect_serial": None}
        self.bind(req, p)

        def inspect():
            nodes = self.composer_view()
            if (isinstance(self, Channel) and req.get("thread_ts") and
                    not any(n.get("identifier") == "com.Slack:id/broadcast_checkbox" for n in nodes)):
                # The collapsed thread editor hides broadcast controls. Only
                # inspect draft text here; never use this branch for sending.
                require(not req.get("reply_broadcast"))
                self.parent(nodes)
                control(nodes, "replies_list")
                editor = self.editor_node(nodes)
                require(self.visible(editor) and editor is control(nodes, "message_input_field"))
            else:
                editor = self.field(nodes)
            require(editor["text"] == req["text"] and not self.chips(nodes))
            return nodes

        nodes = inspect()
        if req.get("thread_ts"):
            require(self.thread_link(nodes) == req["thread_ts"])
        elif isinstance(self, Channel) and "anchor" not in p:
            self.header(nodes)
            self.resolve_parent(history=True, draft_nodes=nodes)
        else:
            require(self.link(p["anchor"]) == p["anchor_ts"])
        inspect()
        return True

    def single_reply_rows(self, rs):
        require(
            label(control(walk([rs]), "msg_details_footer_thread_info_label"))
            == "1 reply"
        )
        rows = [
            r
            for r in rs["children"]
            if r.get("identifier") == "com.Slack:id/message_layout"
        ]
        require(len(rows) == len(self.req["files"]) and rows)
        require(label(control(walk([rows[0]]), "msg_text")) == self.req["text"])
        for i, row in enumerate(rows):
            control(walk([row]), "snippet_preview_view")
            for x in walk([row]):
                if i:
                    require(
                        x.get("identifier")
                        not in ("com.Slack:id/name", "com.Slack:id/msg_text")
                    )
                if x.get("identifier") not in ("com.Slack:id/snippet_preview_text", "com.Slack:id/msg_text"):
                    require(
                        not re.search(
                            r"\b(pending|sending|failed|retry)\b",
                            label(x),
                            re.IGNORECASE,
                        )
                    )
        return rows

    def verify_snippet_name(self, row, name):
        preview = control(walk([row]), "snippet_preview_view")
        require(self.visible(preview))
        self.tap(preview, True)
        menu = self.view()
        exact(menu, "Copy link")
        try:
            one(n for n in menu if n.get("identifier") == "com.Slack:id/title"
                and self.visible(n) and label(n) == name)
        finally:
            self.back()

    def verify_snippets(self, original):
        if len(self.req["files"]) == 1:
            # A single inline preview belongs to its own message card.
            # Split rows still require the original one-reply proof below.
            self.verify_snippet_name(original, self.req["files"][0])
            u = self.view()
            self.thread_context(u)
            self.empty(u)
            rows = control(u, "replies_list")["children"]
            current = one(r for r in rows if r.get("identifier") == "com.Slack:id/message_layout"
                          and any(n.get("identifier") == "com.Slack:id/msg_text"
                                  and label(n) == self.req["text"] for n in walk([r])))
            require(current == original)
            return current
        for i, name in enumerate(self.req["files"]):
            u = self.view()
            self.parent(u)
            rows = self.single_reply_rows(control(u, "replies_list"))
            self.verify_snippet_name(rows[i], name)
        u = self.view()
        self.parent(u)
        return self.single_reply_rows(control(u, "replies_list"))[0]

    def delivered(self, nodes, expected=None, channel_view=None):
        row = one(
            n
            for n in nodes
            if n.get("identifier") == "com.Slack:id/message_layout"
            and any(
                x.get("identifier") == "com.Slack:id/msg_text"
                and label(x) == (expected or self.req["text"])
                for x in walk([n])
            )
        )
        parts = list(walk([row]))
        if channel_view is not None and not any(
            x.get("identifier") == "com.Slack:id/name" for x in parts
        ):
            require(self.row(channel_view, expected) is row)
        else:
            require(label(control(parts, "name")) == self.p["author"])
        names = [
            label(x) for x in parts if x.get("identifier") == "com.Slack:id/file_name"
        ]
        if not names and len(self.req["files"]) == 1 and self.req["files"][0].endswith(".png"):
            image_name = self.req["files"][0]
            require(self.visible(png_frame(parts, image_name)))
            names = [image_name]
        if (
            not names
            and self.req["files"]
            and any(
                n.get("identifier") == "com.Slack:id/snippet_preview_view"
                for n in parts
            )
        ):
            if not self.req.get("thread_ts"):
                require(channel_view is not None and not self.req.get("ts"))
                self.verify_snippet_name(row, one(self.req["files"]))
            elif channel_view is None:
                row = self.verify_snippets(row)
                require(label(control(walk([row]), "name")) == self.p["author"])
            else:
                # The thread verified files. The projection must share its permalink.
                require(self.req.get("reply_broadcast") is True)
        else:
            expected_files = self.req["files"]
            if (channel_view is None and len(names) < len(expected_files)
                    and names == expected_files[:len(names)]):
                raise IncompleteAttachmentRow()
            require(names == expected_files)
        require(
            not any(
                re.search(
                    r"\b(pending|sending|failed|retry|sent (with|using))\b",
                    label(x),
                    re.IGNORECASE,
                )
                for x in parts
                if x.get("identifier")
                not in ("com.Slack:id/msg_text", "com.Slack:id/file_name", "com.Slack:id/snippet_preview_text")
            )
        )
        return row

    def latest_controls(self, u):
        return [
            n
            for n in u
            if (label(n) == "Jump to most recent message" or (
                n.get("identifier") == "com.Slack:id/advanced_message_return_to_recent_view"
                and any(label(c) == "Jump to most recent message" for c in n.get("children") or [])
            ))
            and n.get("clickable") is True
            and self.visible(n)
            and n.get("identifier") != "com.Slack:id/msg_text"
        ]

    def reveal_long_message(self, u, thread):
        # Follow only the requested full text back to its author. In thread
        # readback the viewport may initially show only the attested parent.
        jumped = False
        checked_keyboard = False
        for attempt in range(14):
            if thread:
                self.thread_context(u)
            else:
                self.header(u)
            self.empty(u)
            listing = control(u, "replies_list" if thread else "messages_list")
            matches = message_cards(listing, self.req["text"])
            if len(matches) > 1:
                self.verify_stage = "reply_ambiguous" if thread else "post_ambiguous"
                raise ValueError(self.verify_stage)
            if matches:
                row = one(matches)
                if any(
                    y.get("identifier") == "com.Slack:id/name" and self.visible(y)
                    for y in walk([row])
                ):
                    return u
                if not thread and self.solo_channel(u):
                    return u
            elif not thread:
                jumps = self.latest_controls(u)
                if jumps and not jumped:
                    self.tap(one(jumps))
                    jumped = True
                    time.sleep(0.5)
                    u = self.view()
                    continue
                # A closed thread can leave the channel at its old parent.
                if not self.req.get("reply_broadcast") or attempt < 2:
                    if attempt >= 5:
                        return u
                    time.sleep(0.5)
                    u = self.view()
                    continue
                if attempt == 13:
                    raise ValueError("broadcast_not_visible")
            require(self.visible(listing))
            r = listing["rect"]
            if thread and r["height"] < 200 and not checked_keyboard:
                checked_keyboard = True
                self.hide_keyboard()
                u = self.view()
                continue
            require(r["height"] >= 200)
            x = r["x"] + r["width"] // 2
            y = r["y"] + r["height"] // 6
            end = y + r["height"] // 2
            if not matches:
                y, end = end, y
            self.unlocked()
            require(self.foreground() == SLACK)
            self.adb("shell", f"input swipe {x} {y} {x} {end} 550")
            time.sleep(0.5)
            u = self.view()
        return u

    @staticmethod
    def reply_signature(row):
        return tuple((n.get("identifier"), label(n), len(n.get("children") or []))
                     for n in walk([row]))

    def check_reply_card(self, nodes):
        signature = getattr(self, "_reply_signature", None)
        if signature is None:
            return
        self.thread_context(nodes)
        self.empty(nodes)
        listing = control(nodes, "replies_list")
        row = one(r for r in walk([listing])
                  if r.get("identifier") == "com.Slack:id/message_layout"
                  and any(n.get("identifier") == "com.Slack:id/msg_text"
                          and label(n) == self.req["text"] for n in walk([r])))
        require(self.reply_signature(row) == signature)

    def press_reply_evidence(self, body, nodes):
        if getattr(self, "req", {}).get("files") and self.p.get("anchor_author") and self.anchor_author() != self.p["author"]:
            listing = control(nodes, "replies_list")
            row = one(message_cards(listing, self.req["text"]))
            if any(n.get("identifier") == "com.Slack:id/message_time" for n in walk([row])):
                return self.press_card_menu(row, nodes, "replies_list")
        self.press_message(body, nodes, "replies_list")

    def confirm_reply(self, u):
        self.verify_stage = "reply_search"
        if getattr(self, "by_timestamp", False):
            u = self.reveal_long_message(u, True)
        # A nonzero reply count may refer only to earlier messages.
        for attempt in range(6):
            self.verify_stage = "reply_search"
            self.thread_context(u)
            self.empty(u)
            listing = control(u, "replies_list")
            matches = message_cards(listing, self.req["text"])
            if len(matches) > 1:
                self.verify_stage = "reply_ambiguous"
                raise ValueError(self.verify_stage)
            if matches:
                self.verify_stage = "reply_row"
                try:
                    row = self.delivered(walk([listing]))
                    break
                except IncompleteAttachmentRow:
                    self.verify_stage = "reply_files"
            elif attempt == 5:
                self.verify_stage = "reply_not_visible"
                self.missing_display_hint(listing)
            require(attempt < 5)
            time.sleep(0.5)
            u = self.view()
        self.verify_stage = "reply_link"
        self._reply_signature = self.reply_signature(row)
        try:
            self.reply_evidence(control(walk([row]), "msg_text"))
        finally:
            self._reply_signature = None
        self.verify_stage = "cleanup"
        self.cleanup()
        self.verify_stage = None
        return True

    def reconcile(self, req, p):
        if req.get("ts") and not req.get("emoji"):
            self.display_request(req, p)
        self.bind(req, p | {"repair_session": False})
        if req.get("thread_ts") or isinstance(self, Channel):
            self.hide_keyboard()
        u = self.view()
        if req.get("thread_ts") and any(
            n.get("identifier") == "com.Slack:id/replies_list" for n in u
        ):
            self.thread_context(u)
            self.empty(u)
            self.reopen()
            return self.readback()
        if req.get("thread_ts") and any(
            n.get("identifier") == "com.Slack:id/message_details_layout" for n in u
        ):
            self.empty(u)
            self.parent(u)
            self.back()
            u = self.view()
        elif p.get("auto_open") is True and (
            p.get("team") or not isinstance(self, Channel)
        ):
            self.ensure_target()
            u = self.view()
        self.header(u)
        self.empty(u)
        return self.readback()

    def verify(self):
        self.verify_stage = "reopen"
        time.sleep(2)
        target = self.req.get("thread_ts")
        if (isinstance(self, Channel) and target and self.req.get("files")
                and not self.req.get("reply_broadcast") and self.p.get("auto_open")
                and self.p.get("anchor_author") and self.anchor_author() != self.p["author"]
                and getattr(self, "thread_bound", None) == target == self.p["anchor_ts"]):
            self.hide_keyboard()
            nodes = self.view()
            # With a known workspace and no parent card, use the existing
            # channel re-entry path instead of scrolling an unbounded thread.
            has_parent = any(n.get("identifier") == "com.Slack:id/message_details_layout" for n in nodes)
            if (has_parent or not self.p.get("team")) and any(
                    n.get("identifier") == "com.Slack:id/replies_list" for n in nodes):
                self.verify_stage = "parent_lookup"
                self.thread_context(nodes)
                self.empty(nodes)
                # A new attachment can scroll the parent header offscreen.
                # The timestamp-bound reply scan below walks back to the reply.
                if getattr(self, "by_timestamp", False):
                    self.reveal_parent(nodes)
                    self.empty(nodes)
                require(self.thread_link(nodes) == target)
                self.wait_clipboard()
                current = self.view()
                self.parent(current)
                original = self.req
                try:
                    self.req = self.display_request(original, self.p)
                    return self.confirm_reply(current)
                finally:
                    self.req = original
        self.reopen()
        self.verify_stage = None
        return self.readback()

    def fresh(self, ts):
        require(self.started_us and int(ts.replace(".", "")) > self.started_us)
        require(ts > self.p["anchor_ts"])

    @staticmethod
    def display_request(original, profile):
        markup = original.get("native")
        displayed = original
        if isinstance(markup, str) and re.search(r"(?m)^> ", markup):
            parts = parse(markup, original.get("bold_headings", False))
            require("".join(part[1] for part in parts) == original["text"])
            # Slack exposes one extra space only at native quote starts.
            rendered = "".join((" " if kind == "quote" else "") + title
                               for kind, title, _ in parts)
            displayed = dict(original, text=rendered)
        if original.get("ts") and not original.get("emoji"):
            # An unchanged row must never be valid evidence for a saved edit.
            old = profile["anchor"]
            for new in (original["text"], displayed["text"]):
                require({old, old+" (edited)"}.isdisjoint({new, new+" (edited)"}))
        return displayed

    def readback(self):
        original = self.req
        self.req = self.display_request(original, getattr(self, "p", {}))
        try:
            return self._readback_display()
        finally:
            self.req = original

    def _readback_display(self):
        if self.req.get("emoji"):
            self.attest()
            chip = self.reaction_target(True)
            # The count identifies the reaction, not the reacting account.
            handle = self.p.get("first_reaction_handle")
            if self.p.get("first_reaction") is True and handle is not None:
                from .reader import reactor_details
                require(isinstance(handle, str) and handle.strip() == handle and handle)
                evidence = reactor_details(self, self.req["emoji"])
                require(evidence["count"] == 1 and evidence["emoji"] == self.req["emoji"])
                actor = one(evidence["visible_actors"])
                require(actor["handle"] == handle and actor["name"] == self.p["author"] + " (you)")
            else:
                require(chip.get("selected") is True)
            self.receipt = {
                "message_ts": self.req["ts"],
                "permalink": self.observed_url,
            }
            return True
        if self.req.get("thread_ts"):
            self.verify_stage = "parent_lookup"
            self.attest()
            self.verify_stage = "thread_open"
            self.open_thread(readback=True)
            require(self.confirm_reply(self.view()))
            if self.req.get("reply_broadcast"):
                self.verify_stage = "broadcast_copy"
                require(self.channel_reply_url() == self.receipt["permalink"])
                self.verify_stage = None
                self.receipt["broadcast_confirmed"] = True
            return True
        else:
            text = self.req["text"] + (" (edited)" if self.req.get("ts") else "")
            if isinstance(self, Channel) and not self.req.get("ts"):
                self.reveal_long_message(self.view(), False)
            self.verify_stage = "post_link"
            ts = self.link(text)
            self.verify_stage = "post_row"
            u = self.view()
            require(not self.field(u)["text"])
            if self.req.get("ts"):
                require(ts == self.req["ts"])
            else:
                self.fresh(ts)
            self.delivered(walk([control(u, "messages_list")]), text, channel_view=u)
            self.receipt = {"message_ts": ts, "permalink": self.observed_url}
        self.cleanup()
        self.verify_stage = None
        return True


def private_group_header(device, nodes):
    bar = [n for n in walk([device.toolbar(nodes)]) if device.visible(n)]
    privacy = one(label(n) for n in bar if label(n) in ("Private", "Public"))
    require(privacy == "Private")
    count = one(label(n) for n in bar if re.match(r"^[0-9,]+ members?\b", label(n)))
    require(re.fullmatch(r"(?:[2-9]|[1-9][0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+) members(?: • .+)?", count))


class Channel(SelfDM):
    """Explicitly calibrated, visible channels only; never infer a title from message content."""

    channel_pattern = r"[CG][A-Z0-9]{7,}"

    def title(self):
        return self.p["channel"]

    def search_reply_channel(self, *, locate=False):
        """Opt-in preflight only; never called during reconciliation."""
        from .reader import verified_channel_details

        self.issue = "invalid_search_profile"
        p = self.p
        workspace = p["search_workspace"]
        require(isinstance(workspace, str) and workspace.strip())
        require(p.get("auto_open") is True and not p.get("team") and "anchor" not in p)
        require(self.req["channel_id"] == p["channel_id"])
        require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", p.get("anchor_ts", "")))
        if locate:
            require(set(self.req) == {"channel_id"})
        else:
            require(self.req.get("thread_ts") == p["anchor_ts"])
            require(not any(self.req.get(k) for k in ("ts", "emoji", "stage_draft", "post_at")))
        self.issue = "target_not_verified"
        link = f"https://{p['host']}/archives/{p['channel_id']}"
        result = verified_channel_details(
            self, {"workspace": workspace, "channel": p["channel"]}, link,
            from_search=True)
        require(result["channel_id"] == p["channel_id"])
        self.wait_clipboard()
        self.issue = None

    def channel_reply_url(self):
        self.hide_keyboard()
        u = self.view()
        self.thread_context(u)
        self.empty(u)
        self.back()
        u = self.reveal_long_message(self.view(), False)
        listing = control(u, "messages_list")
        row = self.delivered(walk([listing]), self.req["text"], channel_view=u)
        body = control(walk([row]), "msg_text")
        self.press_message(body, u, "messages_list")
        url = self.copy_message_url(True)
        self.header(self.view())
        return url

    def resolve_parent(self, history=False, *, current_only=False, draft_nodes=None, body_digest=None):
        p = self.p
        target = p["anchor_ts"] if history else self.req["thread_ts"]
        require(re.fullmatch(r"[0-9]{10}\.[0-9]{6}", target))
        require(p.get("anchor_ts", target) == target)
        if self.anchor_author() != p["author"]:
            require(not current_only and draft_nodes is None and body_digest is None)
            text = self.resolve_peer(target, history)
        else:
            if draft_nodes is None:
                require(p.get("auto_open") is True)
                pages = self.anchor_pages(not current_only)
            else:
                require(history and self.req.get("stage_draft") is True)
                pages = [(draft_nodes, control(draft_nodes, "messages_list"))]
            text = self.find_post(pages, target, p["author"], body_digest=body_digest)
        self.by_timestamp = True
        self.p = dict(p, anchor=text, anchor_ts=target)

    def check_witness_ts(self, target):
        budget = self.p.get("peer_pages", 9)
        if (type(budget) is not int or not 1 <= budget <= 48
                or type(self.p.get("peer_from_latest", False)) is not bool):
            self.issue = "invalid_peer_navigation"
            raise ValueError(self.issue)
        witness = self.p.get("witness_ts")
        if (
            not isinstance(witness, str)
            or not re.fullmatch(r"[0-9]{10}\.[0-9]{6}", witness)
            or witness == target
        ):
            self.issue = "witness_ts_required"
            raise ValueError(self.issue)
        return witness

    def resolve_peer(self, target, history):
        p = self.p
        require(p.get("auto_open") is True)
        require(self.req.get("thread_ts") == target or (history and set(self.req) == {"channel_id"}))
        require(not any(self.req.get(k) for k in ("ts", "emoji", "stage_draft")))
        require(p["author"] and self.anchor_author())
        witness = self.check_witness_ts(target)
        # First pass starts at the current/latest page. On re-entry we may
        # already be at the parent, with the witness further down the list.
        older = witness < target
        hint = p.get("anchor") if not older and getattr(self, "by_timestamp", False) else None
        limit = p.get("peer_pages", 9)
        independent = older and p.get("peer_from_latest") is True
        pages = self.anchor_pages(True, newer_from=hint, jump=not independent, limit=limit)
        self.find_post(pages, witness, p["author"], expected=p.get("witness"),
                       missing="witness_not_visible")
        self.wait_clipboard()
        newer = older
        if independent:
            # Reset the second search only on Slack's own recent-message control.
            # Without that control, keep walking toward newer messages.
            def recent():
                nodes = self.view()
                self.header(nodes)
                self.empty(nodes)
                return [node for node in nodes
                        if node.get("identifier") == "com.Slack:id/advanced_message_return_to_recent_view"
                        and node.get("clickable") is True and node.get("enabled", True)
                        and self.visible(node)
                        and any(label(c) == "Jump to most recent message"
                                for c in walk([node]))]

            buttons = recent()
            if buttons:
                button = one(buttons)
                require(one(recent()) == button)
                self.tap(button)
                newer = False
        pages = self.anchor_pages(True, newer=newer, jump=False, limit=limit)
        return self.find_post(pages, target, self.anchor_author(), expected=p.get("anchor"))

    def find_post(self, pages, target, author, *, expected=None, body_digest=None,
                  missing="parent_not_visible"):
        peer = author != self.p["author"]
        obstructed = False
        for u, listing in pages:
            if body_digest is not None:
                require(self.solo_channel(u))
            candidates = []
            for row in walk([listing]):
                if row.get("identifier") != "com.Slack:id/message_layout":
                    continue
                parts = list(walk([row]))
                names = [x for x in parts if x.get("identifier") == "com.Slack:id/name"]
                if names:
                    if (
                        len(names) != 1
                        or label(names[0]) != author
                        or not self.visible(names[0])
                    ):
                        continue
                elif peer or not self.solo_channel(u):
                    continue
                texts = [
                    x for x in parts if x.get("identifier") == "com.Slack:id/msg_text"
                ]
                if (
                    len(texts) == 1
                    and label(texts[0])
                    and (
                        self.visible(texts[0])
                        or texts[0]["rect"]["height"] > self.size[1]
                    )
                ):
                    candidates.append(label(texts[0]))
            for text in reversed(candidates):
                if expected and text != expected:
                    continue
                if body_digest is not None and sha(text.encode()) != body_digest:
                    continue
                try:
                    stamp = self.link(text, author) if peer else self.link(text)
                except NoSafeMargin:
                    obstructed = True
                    self.issue = None
                    continue
                except ThreadReply:
                    continue
                if stamp == target:
                    return text
        self.issue = "message_margin_unavailable" if obstructed else missing
        raise ValueError(self.issue)

    def seek_parent(self):
        for u, listing in self.anchor_pages(True):
            if any(
                x.get("identifier") == "com.Slack:id/msg_text"
                and label(x) == self.p["anchor"]
                and self.visible(x)
                for x in walk([listing])
            ):
                self.row(u, self.p["anchor"], self.anchor_author(), probing=True)
                return
        self.issue = "parent_not_visible"
        raise ValueError(self.issue)

    def anchor_pages(self, history, *, newer=False, jump=True, newer_from=None, limit=9):
        seen = set()
        for step in range(limit):
            u = self.view()
            self.header(u)
            self.empty(u)
            listing = control(u, "messages_list")
            texts = [
                n
                for n in walk([listing])
                if n.get("identifier") == "com.Slack:id/msg_text"
            ]
            snapshot = tuple(
                (label(n), n["rect"]["y"], n["rect"]["height"]) for n in texts
            )
            # Tall text can fill multiple consecutive viewports identically.
            tall = any(
                x["rect"]["height"] >= listing["rect"]["height"] * 0.8 for x in texts
            )
            if snapshot in seen and not tall:
                break
            seen.add(snapshot)
            jumps = self.latest_controls(u)
            if not history:
                require(not jumps)
            yield u, listing
            if not history or step + 1 == limit or not snapshot:
                return
            # Reopening may restore either the parent or the latest page.
            # Text guides the swipe only; both permalinks remain mandatory.
            if not step and newer_from and not jumps:
                newer = any(label(n) == newer_from and self.visible(n) for n in texts)
            if not step and jumps and jump and not newer:
                self.tap(one(jumps))
                continue
            require(self.visible(listing))
            r = listing["rect"]
            if r["height"] < 160:
                self.issue = "viewport_obstructed"
                raise ValueError(self.issue)
            x = r["x"] + r["width"] // 2
            y = r["y"] + r["height"] // 5
            end = y + r["height"] * 3 // 5
            if newer:
                y, end = end, y
            self.unlocked()
            require(self.foreground() == SLACK)
            self.adb("shell", f"input swipe {x} {y} {x} {end} 420")
            time.sleep(0.6)

    def toolbar(self, u):
        if not self.p.get("private") or any(
            n.get("identifier") == "com.Slack:id/toolbar_compose" for n in u
        ):
            return super().toolbar(u)
        return self.private_toolbar(u)

    def private_toolbar(self, u):
        # New Slack layout: untagged title group directly under the content root.
        root = one(n for n in u if n.get("identifier") == "android:id/content")
        bar = one(
            n
            for n in root["children"]
            if n.get("type") == "android.view.View"
            and not n.get("identifier")
            and len(n.get("children") or []) == 3
            and label(n["children"][0]) == "Private"
            and re.match(r"^[1-9][0-9,]* members?(?: •|$)", label(n["children"][2]))
        )
        r = bar["rect"]
        require(
            self.visible(bar)
            and r["y"] + r["height"] <= control(u, "messages_list")["rect"]["y"]
        )
        return bar

    def header(self, u):
        try:
            self.check_header(u)
        except (ValueError, KeyError, IndexError):
            self.issue = "target_not_verified"
            if any(x.get("identifier") == "com.Slack:id/message_details_toolbar" for x in u):
                self.issue = "thread_open"
            if {"Reply", "Copy link to message"} <= {label(x) for x in u}:
                self.issue = "message_menu_open"
            raise
        if getattr(self, "issue", None) in ("target_not_verified", "thread_open", "message_menu_open"):
            self.issue = None

    def check_header(self, u):
        if self.p.get("require_private_group"):
            private_group_header(self, u)
        bar = self.toolbar(u)
        require(self.visible(one(n for n in walk([bar]) if chrome(n) == self.title())))
        require(
            not any(
                n.get("identifier") == "com.Slack:id/message_details_toolbar" for n in u
            )
        )

    def reopen(self):
        self.hide_keyboard()
        if self.req.get("thread_ts"):
            u = self.view()
            self.issue = "target_not_verified"
            self.thread_context(u)
            self.issue = None
            self.empty(u)
            self.back()
        self.header(self.view())
        if not self.p.get("team"):
            return
        self.back()
        try:
            self.open_channel()
        except ValueError:
            u = self.view()
            require(
                {"Home", "Activity", "DMs", "Search", "Threads"}
                <= {label(n) for n in u}
            )
            require(
                not any(
                    n.get("type") == "android.widget.EditText"
                    or n.get("identifier") == "com.Slack:id/message_input_field"
                    for n in u
                )
            )
            self.unlocked()
            require(self.foreground() == SLACK)
            w, h = self.size
            self.adb(
                "shell", f"input swipe {int(w * 0.9)} {h // 2} {w // 10} {h // 2} 340"
            )
            time.sleep(1)
            u = self.view()
            self.header(u)
            self.empty(u)

    def anchor_author(self):
        return self.p["anchor_author"]

    def subtitle(self):
        if self.p.get("private") is True:
            return "Message in  " + self.title()
        return "#" + self.title()

    def broadcast_label(self):
        if self.p.get("private") is True:
            return "Also send to  \u2060" + self.title()
        return "Also send to " + self.subtitle()
