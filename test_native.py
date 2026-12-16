import unittest
from typing import ClassVar
from unittest.mock import Mock

from waydroid_slack_mcp import server
from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.core import digest


class NativeTests(unittest.TestCase):
    args: ClassVar[dict] = {
        "channel_id": "C12345678",
        "thread_ts": "1700000000.123456",
        "native": True,
        "message": "<@U12345678|alex1> · <https://slack.com/help|Slack Help>",
    }

    def test_binding(self):
        req = server.normalize(server.SEND, self.args)
        self.assertEqual(req, server.normalize(server.CHECK, self.args))
        self.assertEqual(req["text"], "@alex1 · Slack Help")
        for old, new in [("U1", "U2"), ("/help", "/other")]:
            alt = server.normalize(
                server.SEND,
                dict(self.args, message=self.args["message"].replace(old, new)),
            )
            self.assertNotEqual(digest(req, {}), digest(alt, {}))

    def test_reject(self):
        for msg in (
            "<@channel>",
            "<!here>",
            "@Alex",
            "<http://example.org|test>",
            "<https://example.org@other.org|test>",
            "<@U12345678|here>",
            "<https://example.org|@here>",
        ):
            with self.assertRaises(ValueError):
                server.normalize(server.SEND, dict(self.args, message=msg))
        with self.assertRaises(ValueError):
            server.normalize(server.EDIT, dict(self.args, ts=self.args["thread_ts"]))

    def test_picker(self):
        a = Channel()
        a.size = (780, 838)
        row = {
            "identifier": "com.Slack:id/sk_list_user_view",
            "clickable": True,
            "rect": {"x": 0, "y": 229, "width": 780, "height": 50},
            "children": [
                {"identifier": "com.Slack:id/text_primary", "text": "Alex"},
                {"identifier": "com.Slack:id/text_secondary", "text": "alex1"},
            ],
        }
        self.assertIs(a.candidate([row], "Alex", "alex1"), row)
        for rows, name, handle in [
            ([row, row], "Alex", "alex1"),
            ([row], "Other", "alex1"),
            ([row], "Alex", "alex2"),
            ([], "Alex", "alex1"),
        ]:
            with self.assertRaises(ValueError):
                a.candidate(rows, name, handle)

    def test_proof(self):
        a = Channel()
        a.req = server.normalize(server.SEND, self.args)
        field = {"text": a.req["text"]}
        with self.assertRaises(ValueError):
            a.check_native(field)
        a.native_proof = a.req["native"]
        a.check_native(field)
        with self.assertRaises(ValueError):
            a.check_native({"text": "other"})

    def test_broadcast(self):
        a = Channel()
        a.req = server.normalize(server.SEND, self.args)
        a.parent = Mock()
        a.broadcast = Mock(side_effect=ValueError())
        a.view = Mock(return_value=[])
        a.tap = Mock()
        with self.assertRaises(ValueError):
            a.submit()
        a.tap.assert_not_called()
        a.broadcast.assert_called_once()

    def test_private_layout(self):
        from test_channel import n

        a = Channel()
        a.size = (780, 838)
        a.p = {"private": True, "channel": "my_test"}
        a.header([n("toolbar_compose", children=[n("title", "my_\u200btest")])])
        with self.assertRaises(ValueError):
            a.header([n("toolbar_compose", children=[n("title", "my_\u200btest_2")])])
        self.assertEqual(a.subtitle(), "Message in  my_test")
        self.assertEqual(a.broadcast_label(), "Also send to  \u2060my_test")

    def test_native_permalink(self):
        a = Channel()
        a.p = {"host": "test.slack.com", "channel_id": "C12345678"}
        a.req = server.normalize(server.SEND, self.args)
        a.native_since = 1700000001000000
        url = "https://test.slack.com/archives/C12345678/p1700000002000000?thread_ts=1700000000.123456&cid=C12345678"
        a.verify_reply_url(url)
        for bad in (
            url.replace("test.", "other."),
            url.replace("C1", "C2"),
            url.replace("123456&", "123457&"),
            url.replace("002000000", "000000000"),
            url.split("?")[0],
        ):
            with self.assertRaises(ValueError):
                a.verify_reply_url(bad)

    def test_unsupported_order(self):
        for msg in (
            "before<@U12345678|alex1>",
            "<https://slack.com|S> after",
            "<@U12345678|alex1>without space",
        ):
            with self.assertRaises(ValueError):
                server.normalize(server.SEND, dict(self.args, message=msg))
