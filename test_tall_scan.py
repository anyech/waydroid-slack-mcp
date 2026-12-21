import unittest
from unittest.mock import Mock, patch

from test_scan import screen
from test_scan_links import A, B, BASE, QUERY, ROOT
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel


def tall(text, thread=False):
    nodes = screen(text, thread=thread)
    listing = next(n for n in nodes if n["identifier"].endswith(("/messages_list", "/replies_list")))
    listing["rect"].update(x=0, y=95, height=619, width=780)
    row = listing["children"][0]
    row["rect"].update(y=95, height=610)
    for child in row["children"]:
        child["rect"].update(y=95)
    row["children"][0]["rect"].update(height=605)
    return nodes


@patch("time.sleep")
class TallScan(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.adb = Mock()
        self.device.tap = Mock()

    def test_channel_and_thread(self, sleep):
        for thread in (False, True):
            self.device.adb.reset_mock()
            self.device.view = Mock(side_effect=[tall(s, thread) for s in
                                                ("long", "long", "long", "old") for _ in range(2)])
            urls = [B, B, B, A]
            self.device.copy_message_url = Mock(side_effect=[url + (QUERY if thread else "") for url in urls])
            result = reader.scan(self.device, "demo", 4, thread=thread,
                                 target=BASE + ("/p" + ROOT.replace(".", "") if thread else ""))
            self.assertEqual([r["text"] for p in result["pages"] for r in p], ["long", "old"])
            self.assertEqual(self.device.adb.call_count, 3)
            self.assertFalse(result["complete"])

    def test_plain_no_clipboard(self, sleep):
        self.device.view = Mock(side_effect=[tall(t) for t in ("long", "long", "old")])
        result = reader.scan(self.device, "demo", 3, query="old")
        self.assertEqual(result["pages"][-1][0]["text"], "old")
        self.device.tap.assert_not_called()

    def test_no_cursor_loop(self, sleep):
        self.device.view = Mock(return_value=tall("long"))
        self.device.copy_message_url = Mock(return_value=B)
        first = reader.scan(self.device, "demo", 1, target=BASE)
        result = reader.scan(self.device, "demo", 2, target=BASE, cursor=first["next_cursor"])
        self.assertIsNone(result["next_cursor"])
        self.assertEqual(self.device.adb.call_count, 2)
