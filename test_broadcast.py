import unittest
from unittest.mock import Mock, patch
from waydroid_slack_mcp.server import normalize, SEND, CHECK
from waydroid_slack_mcp.core import digest
from acceptance_history import BODY, PROFILE, Screen
from test_channel import n


class Broadcast(unittest.TestCase):
    def setUp(self):
        a = self.a = Screen()
        a.bind(
            dict(
                thread_ts=BODY["thread_ts"],
                channel_id=BODY["channel_id"],
                text="new",
                files=[],
                reply_broadcast=True,
            ),
            PROFILE,
        )
        a.pane = "thread"
        a.thread_bound = BODY["thread_ts"]
        self.enterContext(patch("time.sleep"))

    def test_binding(self):
        args = BODY | {"reply_broadcast": True}
        plain = normalize(SEND, BODY)
        self.assertEqual(plain, normalize(SEND, BODY | {"reply_broadcast": False}))
        req = normalize(SEND, args)
        self.assertEqual(req, normalize(CHECK, args))
        self.assertNotEqual(digest(req, {}), digest(plain, {}))
        for bad in (
            args | {"channel_id": "D12345678"},
            {k: v for k, v in args.items() if k != "thread_ts"},
        ):
            with self.assertRaises(ValueError):
                normalize(SEND, bad)

    def test_toggle_once(self):
        a = self.a
        a.tap = Mock()
        a.broadcast_state = Mock(side_effect=[False, True, True])
        a.enable_broadcast()
        a.broadcast(a.view())
        a.tap.assert_called_once()

    def test_no_blind_toggle(self):
        a = self.a
        for states in ([True], [False, False]):
            a.tap = Mock()
            a.broadcast_state = Mock(side_effect=states)
            with self.assertRaises(ValueError):
                a.enable_broadcast()
            self.assertEqual(a.tap.call_count, len(states) - 1)

    def test_default_reject(self):
        a = self.a
        a.req.pop("reply_broadcast")
        a.broadcast_state = Mock(return_value=True)
        with self.assertRaises(ValueError):
            a.broadcast(a.view())

    def test_dual_evidence(self):
        a = self.a
        a.attest = a.open_thread = Mock()
        a.confirm_reply = Mock(return_value=True)
        a.receipt = {
            "permalink": "https://test.slack.com/archives/C12345678/p1999999999000001?thread_ts=1700000000.000001&cid=C12345678",
            "message_ts": "1999999999.000001",
        }
        a.channel_reply_url = Mock(return_value=a.receipt["permalink"] + "x")
        with self.assertRaises(ValueError):
            a.readback()
        a.channel_reply_url.return_value = a.receipt["permalink"]
        self.assertTrue(a.readback())
        self.assertTrue(a.receipt["broadcast_confirmed"])


class Flow(Screen):
    checked = False
    taps = 0

    def cli(self, *args):
        import json

        return {
            "rawData": json.dumps(
                {
                    "hierarchy": [
                        {
                            "resource-id": "com.Slack:id/broadcast_checkbox",
                            "checkable": True,
                            "checked": self.checked,
                        }
                    ]
                }
            )
        }

    def tap(self, node, *args):
        if node.get("identifier") == "com.Slack:id/broadcast_checkbox":
            self.checked = not self.checked
        elif node.get("text") == "Send":
            assert (
                self.checked
                and self.text == self.req["text"]
                and self.names == ["Alex", "Sam"]
            )
            self.sent = True
            self.text = ""
            self.taps += 1
        else:
            super().tap(node)

    def insert_heading(self, title):
        self.text += title

    def insert_link(self, title, target, expected):
        self.text = expected

    def channel_reply_url(self):
        return self.receipt["permalink"] if self.match else "other"


class Replay(unittest.TestCase):
    @patch("time.sleep")
    def test_replay(self, sleep):
        import tempfile
        from pathlib import Path
        from waydroid_slack_mcp.core import execute, reconcile

        message = (
            "*Update*\n<@U12345678|alex1> <@W12345678|sam2>\n"
            + " ".join(f"<https://example.org/{i}|Doc {i}>" for i in range(3))
            + "\n"
            + "line\n" * 330
        )
        req = normalize(
            SEND,
            BODY | {"message": message, "reply_broadcast": True, "bold_headings": True},
        )
        grant = {"id": "example", "digest": digest(req, {}), "profile": PROFILE}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a = Flow()
            a.match = False
            self.assertEqual(execute(req, grant, root, root, a)["status"], "unknown")
            self.assertEqual(a.taps, 1)
            self.assertEqual(execute(req, grant, root, root, a)["status"], "unknown")
            a.match = True
            a.reconcile = lambda req, p: a.readback()
            a.pane = "latest"
            self.assertTrue(reconcile(req, grant, root, root, a)["broadcast_confirmed"])
            self.assertTrue(execute(req, grant, root, root, a)["broadcast_confirmed"])
            self.assertEqual(a.taps, 1)


class ParentScan(unittest.TestCase):
    def test_skip_verified_thread_permalink_only(self):
        from waydroid_slack_mcp.android import Channel

        a = Channel()
        a.p = PROFILE
        a.req = {"thread_ts": BODY["thread_ts"]}
        a.anchor_pages = Mock(
            return_value=[
                (
                    [],
                    n(
                        "messages_list",
                        children=[
                            n(
                                "message_layout",
                                children=[n("name", "Me"), n("msg_text", text)],
                            )
                            for text in ("root", "reply")
                        ],
                    ),
                )
            ]
        )
        a.size = (780, 838)
        base = "https://test.slack.com/archives/C12345678/p"

        def link(text):
            return a.message_ts(
                base
                + (
                    "1700000000000001"
                    if text == "root"
                    else "1700000000000002?thread_ts=1700000000.000001&cid=C12345678"
                )
            )

        a.link = link
        a.resolve_parent()
        self.assertEqual(a.p["anchor"], "root")
        with self.assertRaises(ValueError):
            a.message_ts(
                base + "1700000000000002?thread_ts=1700000000.000001&cid=C99999999"
            )
