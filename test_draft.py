import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from waydroid_slack_mcp import core, server

REQ = {"channel_id":"C12345678", "text":"approved", "files":[], "stage_draft":True}


class Draft(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ui = Mock()
        self.grant = {"id":"one", "digest":core.digest(REQ, {}), "profile":{}}

    def run_request(self, req=REQ):
        return core.execute(req, self.grant, self.root, self.root, self.ui)

    def test_distinct(self):
        send = server.normalize(server.SEND, {"channel_id":"C12345678","message":"approved"})
        self.assertEqual(self.run_request(send)["reason"], "approval_mismatch")
        self.ui.prepare.assert_not_called()

    def test_no_submit(self):
        self.ui.prepare.side_effect = lambda *a: self.ui.reserve_draft() or True
        self.assertEqual(self.run_request()["status"], "draft_staged")
        self.assertTrue(self.run_request()["replayed"])
        self.ui.prepare.assert_called_once()
        self.ui.submit.assert_not_called()

    def test_timeout(self):
        def timeout(*a):
            self.ui.reserve_draft()
            raise TimeoutError()
        self.ui.prepare.side_effect = timeout
        for _ in range(2):
            self.assertEqual(self.run_request()["status"], "draft_unknown")
        self.ui.prepare.assert_called_once()
        self.ui.submit.assert_not_called()

    def test_existing_draft(self):
        self.ui.prepare.side_effect = ValueError()
        self.assertEqual(self.run_request()["status"], "not_submitted")
        self.assertFalse(list(self.root.glob("*.pending")))
        self.ui.submit.assert_not_called()

    def test_off(self):
        self.assertNotIn("slack_stage_draft", server.schemas)
