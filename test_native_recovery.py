import json
import unittest
from unittest.mock import Mock, patch
from test_core import Fixture
from test_scan import screen
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.core import reconcile, sha


class InterruptedReceipt(Fixture):
    def test_conflict_after_crash(self):
        key = self.root / sha(self.grant["id"].encode())
        key.with_suffix(".pending").write_text(self.grant["digest"])
        old = dict(digest=self.grant["digest"], message_ts="1700000001.000001",
                   permalink="https://demo.slack.com/archives/C12345678/p1700000001000001")
        path = key.with_suffix(".receipt")
        path.write_text(json.dumps(old))
        self.ui.receipt = dict(message_ts="1700000002.000001",
                               permalink="https://demo.slack.com/archives/C12345678/p1700000002000001")
        result = reconcile(self.req, self.grant, self.root, self.root, self.ui)
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(key.with_suffix(".done").exists())
        self.assertEqual(json.loads(path.read_text()), old)
        self.ui.receipt = old
        self.assertEqual(reconcile(self.req, self.grant, self.root, self.root, self.ui)["status"], "confirmed")
        self.assertNotIn("tap", self.ui.calls)


class DelayedViewport(unittest.TestCase):
    @patch("time.sleep")
    def test_one_swipe(self, sleep):
        device = Channel()
        device.size = (780, 838)
        device.adb = Mock()
        device.view = Mock(side_effect=[screen("recent"), screen("recent"), screen("older")])
        result = reader.scan(device, "demo", 2)
        self.assertEqual(result["pages"][-1][0]["text"], "older")
        device.adb.assert_called_once()
