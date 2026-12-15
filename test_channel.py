import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel, SelfDM


def n(key, text="", children=None):
    return {
        "identifier": "com.Slack:id/" + key,
        "text": text,
        "children": children or [],
        "rect": {"x": 1, "y": 1, "width": 20, "height": 10},
    }


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.a = Channel()
        self.a.size = (780, 838)
        self.a.p = {
            "channel_id": "C12345678",
            "host": "test.slack.com",
            "channel": "general",
            "author": "Me",
            "anchor": "question",
            "anchor_author": "Other",
            "anchor_ts": "1700000000.000001",
            "witness": "mine",
            "witness_ts": "1700000000.000002",
        }
        self.a.req = {
            "channel_id": "C12345678",
            "thread_ts": "1700000000.000001",
            "text": "answer",
            "files": ["a.html"],
        }

    def test_link(self):
        url = "https://test.slack.com/archives/C12345678/p1700000000000001"
        self.assertEqual(self.a.message_ts(url), self.a.p["anchor_ts"])
        for bad in (url.replace("C1", "C2"), url.replace("test", "other")):
            with self.assertRaises(ValueError):
                self.a.message_ts(bad)

    def test_header(self):
        bar = n("toolbar_compose", children=[n("title", "general")])
        self.a.header([bar])
        with self.assertRaises(ValueError):
            self.a.header([n("title", "general"), n("toolbar_compose")])

    def test_authority(self):
        a = self.a
        a.link = Mock(side_effect=[a.p["witness_ts"], a.p["anchor_ts"]])
        a.attest()
        self.assertEqual(a.link.call_count, 2)
        a.link = Mock(return_value=a.p["anchor_ts"])
        with self.assertRaises(ValueError):
            a.attest()
        a.req["ts"] = a.req.pop("thread_ts")
        with self.assertRaises(ValueError):
            a.attest()

    def test_parent(self):
        a = self.a
        u = [
            n("toolbar_subtitle", "#general"),
            n(
                "message_details_layout",
                children=[n("name", "Other"), n("msg_text", "question")],
            ),
        ]
        a.parent(u)
        a.p["anchor"] = "wrong"
        with self.assertRaises(ValueError):
            a.parent(u)

    def test_delivery(self):
        a = self.a
        row = n(
            "message_layout",
            children=[
                n("msg_text", "answer"),
                n("name", "Me"),
                n("file_name", "a.html"),
            ],
        )
        a.delivered([row])
        for bad in (
            [row, row],
            [n("message_layout", children=row["children"][:-1])],
            [n("message_layout", children=row["children"] + [n("status", "Failed")])],
        ):
            with self.assertRaises(ValueError):
                a.delivered(bad)
        a.req["text"] = "pending test"
        row["children"][0]["text"] = "pending test"
        a.delivered([row])

    def test_no_draft(self):
        a = SelfDM()
        with self.assertRaises(ValueError):
            a.empty([n("message_input_field", "draft")])

    def test_edit_with_attachment(self):
        self.a.req = {"ts": self.a.p["anchor_ts"], "channel_id": self.a.p["channel_id"]}
        self.a.p["anchor_author"] = "Me"
        row = n(
            "message_layout",
            children=[
                n("name", "Me"),
                n("msg_text", "question"),
                n("file_name", "a.html"),
            ],
        )
        with self.assertRaises(ValueError):
            self.a.editable(row)
        row["children"].pop()
        self.a.editable(row)

    def test_duplicate_navigation(self):
        with self.assertRaises(ValueError):
            self.a.destination([n("title", "general"), n("title", "general")])
        self.assertEqual(self.a.destination([n("title", "general")])["text"], "general")

    def test_foreign_channel_id(self):
        self.a.req["channel_id"] = "D12345678"
        self.a.connect = Mock()
        self.a.adb = Mock(return_value="Physical size: 780x838")
        with self.assertRaises(ValueError):
            self.a.bind(self.a.req, self.a.p)
