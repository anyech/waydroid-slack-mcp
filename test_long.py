import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.server import SEND, normalize
from test_channel import n

CID = "C12345678"
TS = "1700000000.000001"


def request(length):
    text = (
        "*Title*\n• first\n    ◦ second\n"
        + " ".join(f"<@U1234567{i}|user{i}>" for i in range(4))
        + "\n"
        + " ".join(f"<https://example.org/{i}|Help {i}>" for i in range(3))
    )
    return {
        "channel_id": CID,
        "native": True,
        "bold_headings": True,
        "message": text.ljust(length, "X"),
    }


class Long(unittest.TestCase):
    def setUp(self):
        a = self.a = Channel()
        a.size = (780, 838)
        a.p = {
            "channel_id": CID,
            "author": "Me",
            "anchor_author": "Me",
            "auto_open": True,
            "team": "T12345678",
        }
        a.req = {"channel_id": CID, "thread_ts": TS}
        a.header = a.empty = Mock()
        self.text = "X" * 2850
        self.body = n("msg_text", self.text)
        self.row = n("message_layout", children=[n("name", "Me"), self.body])
        self.listing = n("messages_list", children=[self.row])
        self.listing["rect"].update(y=100, height=500, width=760)
        for node in (self.row, self.body):
            node["rect"].update(y=-900, height=1400, width=720)
        a.view = Mock(return_value=[self.listing])
        a.tap = Mock()
        a.copy_timestamp = Mock(return_value=TS)
        a.adb = Mock()
        a.foreground = Mock(return_value="com.Slack")
        a.unlocked = Mock()

    def test_heading(self):
        for length in (2850, 3640):
            args = request(length)
            req = normalize(SEND, args)
            self.assertTrue(
                req["text"].startswith("Title\n• first\n    ◦ second\n@user0")
            )
            self.assertIn("Help 2", req["text"])
            del args["bold_headings"]
            self.assertTrue(normalize(SEND, args)["text"].startswith("*Title*"))

    def test_timestamp(self):
        self.a.attest()
        self.assertEqual(self.a.p["anchor"], self.text)
        self.a.copy_timestamp.assert_called()
        self.assertNotIn("swipe 1 1", str(self.a.adb.call_args))

    def test_wrong_timestamp(self):
        self.a.copy_timestamp.return_value = "1700000000.000002"
        with self.assertRaises(ValueError):
            self.a.attest()
        self.assertNotIn("anchor", self.a.p)

    def test_outside(self):
        self.body["rect"]["y"] = -3000
        with self.assertRaises(ValueError):
            self.a.attest()
        self.a.adb.assert_not_called()

    def test_long_readback(self):
        a = self.a
        a.req = {"text": self.text, "files": []}
        a.p["anchor_ts"] = "1699999999.000001"
        a.started_us = a.native_since = 1699999999000001
        a.observed_url = (
            "https://example.slack.com/archives/" + CID + "/p" + TS.replace(".", "")
        )
        a.field = Mock(return_value={"text": ""})
        a.cleanup = Mock()
        self.assertTrue(a.readback())
        self.assertEqual(a.receipt["message_ts"], TS)

    def test_no_bold_proof(self):
        self.a.p["bold_label"] = "Bold"
        self.a.editor = Mock(return_value={"focused": True})
        self.a.prefix = ""
        self.a.append_text = Mock()
        with self.assertRaises(ValueError):
            self.a.insert_heading("Title")
        self.a.append_text.assert_not_called()

    def test_reopen_without_history_scroll(self):
        self.a.attest()
        self.a.seek_parent = Mock(side_effect=AssertionError)
        self.a.attest()
        self.assertEqual(self.a.copy_timestamp.call_count, 2)

    def test_truncated(self):
        self.body["text"] = self.text[:700] + "…"
        with self.assertRaises(ValueError):
            self.a.link(self.text)
        self.a.adb.assert_not_called()

    def test_heading_toggle(self):
        a = self.a
        a.p["bold_label"] = "Bold"
        a.prefix = ""
        a.editor = Mock(return_value={"focused": True})
        a.append_text = Mock()
        a.action = Mock()
        off = n("format", "Bold") | {"clickable": True}
        on = n("format", "Selected, Bold") | {"clickable": True}
        a.view.side_effect = [[], [off], [on], [on], [off]]
        a.insert_heading("Title")
        a.append_text.assert_called_once_with("Title")
        self.assertEqual([c.args[0] for c in a.tap.call_args_list], [off, on])

    def test_long_reply_url(self):
        a = self.a
        a.req = normalize(SEND, request(3640) | {"thread_ts": TS})
        a.started_us = a.native_since = 1700000000000001
        a.p["host"] = "test.slack.com"
        self.body["text"] = a.req["text"]
        self.listing["identifier"] = "com.Slack:id/replies_list"
        a.thread_context = Mock()
        a.cleanup = Mock()
        a.reply_evidence = Mock(
            side_effect=lambda node: a.verify_reply_url(
                f"https://test.slack.com/archives/{CID}/p1700000000000002?thread_ts={TS}&cid={CID}"
            )
        )
        self.assertTrue(a.confirm_reply([self.listing]))
        self.assertEqual(a.receipt["message_ts"], "1700000000.000002")

    def test_reexpand(self):
        a = self.a
        a.parent = Mock()
        a.broadcast = Mock()
        a.back = Mock()
        e = n("message_input_field", "test")
        u = [e]
        a.view = Mock(
            side_effect=[[{"identifier": "android:id/suggestionWindowContainer"}], u]
        )
        a.expand_link_editor(u, "test")
        a.back.assert_called_once()
        a.broadcast.assert_called_once_with(u)
        with self.assertRaises(ValueError):
            a.expand_link_editor(u, "mismatch")

    def test_first(self):
        a = self.a
        a.req = {"channel_id": CID}
        a.p.update(
            first_post=True,
            private=True,
            anchor_ts=TS,
            channel="demo",
            anchor="joined demo",
        )
        a.toolbar = Mock(
            return_value=n(
                "bar",
                children=[
                    n("icon", "Private"),
                    n("title", "demo"),
                    n("members", "1 member"),
                ],
            )
        )
        a.link = Mock(return_value=TS)
        a.attest()
        a.toolbar.return_value["children"][2]["text"] = "2 members"
        with self.assertRaises(ValueError):
            a.attest()

    def grouped(self):
        a = self.a
        a.p.update(private=True, channel="test")
        a.toolbar = Mock(
            return_value=n(
                "bar",
                children=[
                    n("icon", "Private"),
                    n("title", "test"),
                    n("count", "1 member"),
                ],
            )
        )
        self.row["children"] = [self.body]
        return a

    def test_grouped_parent(self):
        a = self.grouped()
        a.attest()
        a.copy_timestamp.assert_called_once_with(True)
        self.assertEqual(a.p["anchor_ts"], TS)
        self.assertIs(a.row(a.view(), self.text, "Me"), self.row)

    def test_grouped_reject(self):
        a = self.grouped()
        a.toolbar.return_value["children"][-1]["text"] = "11 members"
        with self.assertRaises(ValueError):
            a.attest()
        a.copy_timestamp.assert_not_called()
        a.toolbar.return_value["children"][-1]["text"] = "1 member"
        a.copy_timestamp.side_effect = ValueError()
        with self.assertRaises(ValueError):
            a.attest()
        self.assertNotIn("anchor", a.p)

    def test_grouped_readback(self):
        a = self.grouped()
        a.req = dict(text=self.text, files=[])
        a.started_us = a.native_since = 1699999999000000
        a.p["anchor_ts"] = "1699999999.000001"
        a.observed_url = "https://test.slack.com/archives/C12345678/p1700000000000001"
        a.field = Mock(return_value={"text": ""})
        a.cleanup = Mock()
        self.assertTrue(a.readback())
        a.copy_timestamp.assert_called_once_with(True)
