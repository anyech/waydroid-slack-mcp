import hashlib
import unittest
from unittest.mock import Mock
from test_scan import screen
from test_scan_links import A, B, BASE
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel

STAMP = "1700000000.000002"
ALLOW = {STAMP: hashlib.sha256(b"approved").hexdigest()}


class Pinned(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.view = Mock(return_value=screen("approved"))
        self.device.tap = Mock()
        self.device.copy_message_url = Mock(return_value=A)

    def test_match(self):
        result = reader.scan(self.device, "demo", 1, "APPROVED", target=BASE, allowed=ALLOW)
        self.assertEqual(result["pages"][0][0]["ts"], STAMP)

    def test_wrong_stamp(self):
        self.device.copy_message_url.return_value = B
        with self.assertRaises(ValueError):
            reader.scan(self.device, "demo", 1, target=BASE, allowed=ALLOW)

    def test_other_text(self):
        self.device.view.return_value = screen("unrelated")
        result = reader.scan(self.device, "demo", 1, target=BASE, allowed=ALLOW)
        self.assertEqual(result["pages"], [[]])
        self.device.tap.assert_not_called()
        self.device.copy_message_url.assert_not_called()

    def test_invalid_scope(self):
        for target, allowed in ((None, ALLOW), (BASE, {}), (BASE, {STAMP:"bad"})):
            with self.assertRaises(ValueError):
                reader.scan(self.device, "demo", 1, target=target, allowed=allowed)
        self.device.view.assert_not_called()

    def test_mixed_screen(self):
        from copy import deepcopy
        nodes = screen("unrelated")
        listing = nodes[2]
        approved = deepcopy(listing["children"][0])
        approved["children"][0]["text"] = "approved"
        listing["children"].append(approved)
        self.device.view.return_value = nodes
        result = reader.scan(self.device, "demo", 1, target=BASE, allowed=ALLOW)
        self.device.tap.assert_called_once_with(approved["children"][0], True)
        self.assertNotIn("unrelated", str(result))

    def test_long_message_and_filtered_gap(self):
        from unittest.mock import patch
        second = "1700000000.000003"
        allowed = ALLOW | {second: hashlib.sha256(b"newer").hexdigest()}
        self.device.view.side_effect = [
            screen(text) for text in ("newer", "newer", "newer", "newer",
                                      "other", "other", "approved", "approved")]
        self.device.copy_message_url.side_effect = [B, B, A]
        self.device.adb = Mock()
        with patch("time.sleep"):
            result = reader.scan(self.device, "demo", 5, target=BASE, allowed=allowed)
        self.assertEqual([r["ts"] for p in result["pages"] for r in p], [second, STAMP])
        self.assertEqual(self.device.adb.call_count, 4)
        self.assertTrue(result["gap_detected"])
