import unittest
from unittest.mock import Mock, patch

from test_scan import screen
from test_scan_links import A, B, BASE, ROOT
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel

C = BASE + "/p1700000000000004"


@patch("time.sleep")
class HistoryCursor(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.view = Mock(return_value=screen("same"))
        self.device.tap = Mock()
        self.device.adb = Mock()
        self.device.copy_message_url = Mock()

    def run_scan(self, links, **filters):
        self.device.copy_message_url.side_effect = links
        return reader.scan(self.device, "demo", 1, target=BASE, **filters)

    def test_resume(self, sleep):
        first = self.run_scan([B])
        second = self.run_scan([B, A], cursor=first["next_cursor"])
        self.assertEqual(second["pages"][0][0]["permalink"], A)
        self.assertTrue(second["gap_detected"])
        self.assertFalse(second["complete"])
        self.device.adb.assert_called_once()

    def test_mismatch_before_swipe(self, sleep):
        token = self.run_scan([B])["next_cursor"]
        for links, args in (([C], {}), ([B], {"query": "changed"}), ([B], {"oldest": ROOT})):
            with self.assertRaises(reader.StaleCursor):
                self.run_scan(links, cursor=token, **args)
        self.device.adb.assert_not_called()

    def test_stuck(self, sleep):
        token = self.run_scan([B])["next_cursor"]
        result = self.run_scan([B, B], cursor=token)
        self.assertEqual(result["pages"], [])
        self.assertEqual(result["stop"], "repeated_view")
        self.assertIsNone(result["next_cursor"])

    def test_bounds(self, sleep):
        stamp = "1700000000.000002"
        self.assertEqual(self.run_scan([A], oldest=stamp)["pages"], [[]])
        self.assertEqual(self.run_scan([A], latest=stamp)["pages"], [[]])
        self.assertTrue(self.run_scan([A], oldest=stamp, inclusive=True)["pages"][0])
        with self.assertRaises(ValueError):
            self.run_scan([A], oldest=stamp, latest=ROOT)

    def test_unlinked(self, sleep):
        with self.assertRaises(ValueError):
            reader.scan(self.device, "demo", 1, oldest=ROOT)
        self.device.view.assert_not_called()
