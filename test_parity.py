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


class Clipboard(unittest.TestCase):
    def test_async_copy(self):
        from unittest.mock import patch
        from waydroid_slack_mcp.android import Channel

        a = Channel()
        a.view = Mock(
            return_value=[n("menu", "Edit message"), n("copy", "Copy link to message")]
        )
        a.tap = Mock()
        url = "https://test.slack.com/archives/C12345678/p1700000000000001"
        with patch("os.urandom", return_value=b"m"), patch("time.sleep"):
            a.cli = Mock(
                side_effect=[{}, {"text": "6d"}, {"text": "6d"}, {"text": url}]
            )
            self.assertEqual(a.copy_message_url(True), url)
            a.tap.assert_called_once()
            a.cli = Mock(return_value={"text": "6d"})
            with self.assertRaises(ValueError):
                a.copy_message_url(True)
            self.assertLessEqual(a.cli.call_count, 10)


class Bounds(unittest.TestCase):
    def test_covered(self):
        device = Channel()
        device.size = (780, 838)
        row = n("message_layout", children=[n("msg_text", "match")])
        listing = n("replies_list", children=[row])
        listing["rect"]["y"] = 100
        self.assertEqual(reader.extract(device, listing, "match", ""), [])
        row["rect"]["y"] = 100
        self.assertEqual(reader.extract(device, listing, "match", ""), [])
        row["children"][0]["rect"]["y"] = 100
        self.assertEqual(len(reader.extract(device, listing, "match", "")), 1)
