import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp import reader, server
from waydroid_slack_mcp.android import Channel, walk


class Parity(unittest.TestCase):
    def test_preview(self):
        args = dict(
            channel_id="C12345678",
            thread_ts="1700000000.123456",
            message="*Title*\n<@U12345678|alex> <https://example.org|Example>",
            native=True,
            bold_headings=True,
            reply_broadcast=True,
        )
        result = server.preview(args)
        self.assertEqual(result["text"], "Title\n@alex Example")
        self.assertTrue(result["reply_broadcast"])
        self.assertEqual(result["mentions"], ["U12345678"])
        self.assertNotIn("digest", result)
        with self.assertRaises(ValueError):
            server.preview(args | {"channel_id": "D12345678"})

    def test_thread(self):
        a = Channel()
        a.size = (780, 838)

        def row(text):
            return n(
                "message_layout", children=[n("msg_text", text), n("name", "Alex")]
            )

        clipped = row("hidden")
        clipped["rect"]["y"] = -1
        nodes = [
            n("toolbar_subtitle", "#demo"),
            n("message_input_field", "draft"),
            n("message_details_layout", children=[n("msg_text", "parent")]),
            n("replies_list", children=[row("Hello"), clipped, row("OK")]),
        ]
        a.view = Mock(return_value=list(walk(nodes)))
        self.assertEqual(
            reader.thread_rows(a, "demo", "hello", "Alex"),
            [{"text": "Hello", "author": "Alex"}],
        )
        self.assertEqual(reader.thread_rows(a, "demo", "", "Bob"), [])
        nodes[0]["text"] = "#wrong"
        with self.assertRaises(ValueError):
            reader.thread_rows(a, "demo", "", "")
