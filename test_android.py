import unittest

from waydroid_slack_mcp.android import Android


def node(text, kind="TextView", **kwargs):
    return dict(text=text, type="android.widget." + kind, **kwargs)


class Replay(Android):
    def __init__(self):
        self.nodes = [
            node("Work", identifier="workspace"),
            node("general", identifier="channel"),
            node("Thread"),
            node("unique parent", identifier="parent"),
            node("", "EditText", identifier="editor", placeholder="Reply…"),
        ]
        self.clicks = []

    def view(self):
        return self.nodes

    def navigate(self, *args):
        pass

    def tap(self, n, long=False):
        self.clicks.append(n["text"])
        n["focused"] = True

    def fill(self, s):
        self.nodes[4]["text"] = s
        self.nodes.append(node("Send", "Button", clickable=True, identifier="send"))

    def attach(self, name, data):
        self.nodes.append(node(name, identifier="chip"))


class Test(unittest.TestCase):
    def setUp(self):
        self.ui = Replay()
        self.req = {
            "channel_id": "C12345678",
            "text": "中 • →\nline2",
            "thread_ts": "1700000000.123456",
            "files": ["a.html"],
        }
        self.profile = {
            "team": "T12345678",
            "domain": "example",
            "workspace": "Work",
            "channel": "general",
            "parent": "unique parent",
            "author": "Me",
            "ids": {
                k: k
                for k in [
                    "workspace",
                    "channel",
                    "parent",
                    "editor",
                    "chip",
                    "send",
                    "row",
                    "delivered",
                    "author",
                ]
            },
        }

    def prep(self):
        return self.ui.prepare(self.req, self.profile, {"a.html": b"x"})

    def test_send(self):
        self.assertTrue(self.prep())
        self.assertNotIn("Send", self.ui.clicks)
        self.ui.submit()
        self.assertEqual(self.ui.clicks.count("Send"), 1)

    def test_wrong_thread(self):
        self.ui.nodes[3]["text"] = "other"
        with self.assertRaises(ValueError):
            self.prep()

    def test_existing(self):
        self.ui.nodes[4]["text"] = "draft"
        with self.assertRaises(ValueError):
            self.prep()
        self.assertFalse(self.ui.clicks)

    def test_newline(self):
        orig = self.ui.fill
        self.ui.fill = lambda s: orig(s.replace("\n", " "))
        with self.assertRaises(ValueError):
            self.prep()

    def test_missing_file(self):
        self.ui.attach = lambda *a: None
        with self.assertRaises(ValueError):
            self.prep()

    def test_drift(self):
        self.prep()
        self.ui.nodes[1]["text"] = "other"
        with self.assertRaises(ValueError):
            self.ui.submit()
        self.assertNotIn("Send", self.ui.clicks)


class Native(Test):
    def setUp(self):
        super().setUp()
        self.profile["ids"].update(editor="com.Slack:id/message_input_field", send=None)
        self.ui.nodes[4] = node(
            "", "MultiAutoCompleteTextView", identifier=self.profile["ids"]["editor"]
        )

        def fill(text):
            self.ui.nodes[4]["text"] = text
            self.ui.nodes.append(
                node("", "View", clickable=True, children=[node("Send", "View")])
            )

        self.ui.fill = fill

    def test_send(self):
        self.assertTrue(self.prep())
        self.ui.submit()
        self.assertEqual(len(self.ui.clicks), 2)

    def test_denied(self):
        def blocked(*args):
            raise PermissionError()

        self.ui.attach = blocked
        with self.assertRaises(PermissionError):
            self.prep()
        self.assertEqual(len(self.ui.clicks), 1)

    def test_confirm_only_with_delivered_row(self):
        self.prep()
        self.ui.nodes[4]["text"] = ""
        self.ui.nodes = [n for n in self.ui.nodes if n.get("identifier") != "chip"]
        row = node(
            "",
            "RelativeLayout",
            identifier="row",
            children=[
                node("Me", identifier="author"),
                node(self.req["text"]),
                node("a.html"),
            ],
        )
        self.ui.nodes.append(row)
        with self.assertRaises(ValueError):
            self.ui.verify()
        row["children"].append(node("12:20", identifier="delivered"))
        self.assertTrue(self.ui.verify())


class EditTests(unittest.TestCase):
    def setUp(self):
        self.ui = Replay()
        self.req = {"channel_id": "C12345678", "ts": "1700000000.123456", "text": "new"}
        self.p = {
            "workspace": "Work",
            "channel": "general",
            "author": "Me",
            "original": "old",
            "timestamp": "12:03",
            "ids": {
                k: k
                for k in [
                    "workspace",
                    "channel",
                    "row",
                    "editor",
                    "chip",
                    "original",
                    "timestamp",
                    "author",
                    "save",
                    "edit",
                ]
            },
        }
        self.ui.nodes[2] = node(
            "",
            "RelativeLayout",
            identifier="row",
            clickable=True,
            children=[
                node("Me", identifier="author"),
                node("12:03", identifier="timestamp"),
                node("old", identifier="original"),
            ],
        )
        self.ui.nodes[3] = node(
            "Edit message", "Button", identifier="edit", clickable=True
        )

        def tap(n, long=False):
            self.ui.clicks.append(n["text"])
            if n["text"] == "Edit message":
                self.ui.nodes[4]["text"] = "old"
            n["focused"] = True

        self.ui.tap = tap

        def fill(t):
            self.ui.nodes[4]["text"] = t
            self.ui.nodes.append(
                node("Save changes", "Button", clickable=True, identifier="save")
            )

        self.ui.fill = fill

    def test_edit(self):
        self.assertTrue(self.ui.prepare(self.req, self.p, {}))
        self.ui.submit()
        self.assertEqual(self.ui.clicks.count("Save changes"), 1)

    def test_wrong_author(self):
        self.p["author"] = "Not me"
        with self.assertRaises(ValueError):
            self.ui.prepare(self.req, self.p, {})
        self.assertFalse(self.ui.clicks)

    def test_wrong_message(self):
        self.p["timestamp"] = "13:03"
        with self.assertRaises(ValueError):
            self.ui.prepare(self.req, self.p, {})
        self.assertFalse(self.ui.clicks)

    def test_wrong_channel_broadcast(self):
        self.ui.nodes.insert(1, node("Also send to #general", checked=True))
        with self.assertRaises(ValueError):
            self.ui.prepare(self.req, self.p, {})
        self.assertFalse(self.ui.clicks)


class PickerTests(unittest.TestCase):
    def test_permission_before_transfer(self):
        ui = Android()
        ui.view = lambda: [node("Upload a file", identifier="com.Slack:id/title")]
        ui.field = lambda nodes: {"text": "ok"}
        ui.req = {"text": "ok"}
        ui.button = lambda *args: {}
        ui.tap = lambda *args: None
        ui.foreground = lambda: "com.android.permissioncontroller"
        ui.adb = lambda *args: self.fail("file transfer before permission")
        with self.assertRaises(ValueError):
            ui.attach("sample.html", b"x")
