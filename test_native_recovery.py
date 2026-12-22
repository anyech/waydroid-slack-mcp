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


class ReceiptIdentity(Fixture):
    def setUp(self):
        super().setUp()
        self.grant["profile"]["host"] = "demo.slack.com"
        self.key = self.root / sha(self.grant["id"].encode())
        self.link = ("https://demo.slack.com/archives/C12345678/p1700000001000001"
                     "?thread_ts=1700000000.123456&cid=C12345678")
        self.valid = dict(message_ts="1700000001.000001", permalink=self.link)

    def test_replay_refuses_conflicting_or_broken_evidence(self):
        from waydroid_slack_mcp.core import execute
        self.ui.receipt = self.valid
        self.assertEqual(self.call(), "confirmed")
        path = self.key.with_suffix(".receipt")
        original = path.read_text()
        saved = json.loads(original)
        for change in ({"digest":"wrong"}, {"broadcast_confirmed":True},
                       {"message_ts":"1700000002.000001"},
                       {"permalink":self.link.replace("demo.", "other.")},
                       {"permalink":self.link.replace("C12345678","C12345679")},
                       {"permalink":self.link.replace("123456&","123457&")},
                       {"permalink":self.link.split("?")[0]}, None):
            path.write_text(json.dumps(saved | change) if change else "{")
            for action in (execute, reconcile):
                with self.subTest(action=action.__name__, change=change):
                    result = action(self.req,self.grant,self.root,self.root,self.ui)
                    self.assertEqual(result, {"status":"unknown","reason":"receipt_conflict"})
        path.write_text(original)
        self.assertEqual(self.call(), "confirmed")
        self.assertEqual(self.ui.calls.count("tap"), 1)
        self.assertFalse(any(call[0]=="reconcile" for call in self.ui.calls))

    def test_conflict_before_commit_retains_pending(self):
        self.ui.receipt = self.valid | {"permalink": self.link.replace("123456&","123457&")}
        self.assertEqual(self.call(), "unknown")
        self.assertTrue(self.key.with_suffix(".pending").exists())
        for suffix in (".done",".receipt"):
            self.assertFalse(self.key.with_suffix(suffix).exists())
        self.ui.receipt = self.valid
        self.assertEqual(reconcile(self.req,self.grant,self.root,self.root,self.ui)["status"],"confirmed")
        self.assertEqual(self.ui.calls.count("tap"), 1)
