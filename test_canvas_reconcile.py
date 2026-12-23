import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from waydroid_slack_mcp import core, reader


class CheckCanvas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.req = dict(canvas_pin="a"*64, expected_sha256=core.sha(b"old"), text="new", files=[])
        self.fp = core.digest(self.req, {})
        self.grant = dict(id="synthetic", digest=self.fp, profile={"mode":"canvas","disposable_plain_text":True})
        self.pending = self.root/(core.sha(b"synthetic")+".pending")
        self.done = self.pending.with_suffix(".done")
        self.ui = Mock()

    def check(self):
        return core.reconcile(self.req,self.grant,self.root,self.root,self.ui)

    def test_requires_attempt(self):
        self.assertEqual(self.check()["reason"],"no_pending_submission")
        self.pending.write_text(self.fp)
        self.req["text"]="changed"
        self.assertEqual(self.check()["reason"],"approval_mismatch")
        self.assertFalse(self.ui.mock_calls)

    def test_pending_then_replay(self):
        self.pending.write_text(self.fp)
        self.ui.check_canvas.side_effect = [False, True]
        self.assertEqual(self.check()["status"],"canvas_unknown")
        self.assertFalse(self.done.exists())
        result=self.check()
        self.assertEqual(result,dict(status="canvas_observed",evidence="editor_recheck"))
        self.assertEqual(self.done.read_text(),self.fp)
        self.assertEqual(self.check(),dict(status="canvas_observed",replayed=True))
        self.assertEqual(self.ui.check_canvas.call_count,2)
        self.ui.prepare.assert_not_called()
        self.ui.reconcile.assert_not_called()
        self.ui.submit.assert_not_called()

    def test_no_message_confirmation(self):
        self.pending.write_text(self.fp)
        self.done.write_text(self.fp)
        self.assertEqual(self.check()["status"],"canvas_observed")
        self.assertFalse(self.ui.mock_calls)

    def test_read_only(self):
        device=Mock()
        with patch.object(reader,"open_device",return_value=device), patch.object(reader,"visible_canvas",return_value={"text":"new"}) as inspect:
            self.assertTrue(reader.CanvasEditor().check_canvas(self.req,{"host":"demo.slack.com"}))
            inspect.assert_called_once_with(device,self.req["canvas_pin"],host="demo.slack.com")
            device.fill.assert_not_called()

    def test_fresh_check_does_not_replay_or_rewrite(self):
        def fresh():
            return core.reconcile(self.req,self.grant,self.root,self.root,self.ui,fresh_canvas=True)
        self.assertEqual(fresh()["reason"],"no_pending_submission")
        self.pending.write_text(self.fp)
        self.done.write_text(self.fp)
        before=self.done.stat().st_mtime_ns
        self.ui.check_canvas.side_effect=[False,True]
        self.assertEqual(fresh()["status"],"canvas_unknown")
        self.assertTrue(self.check()["replayed"])
        self.assertEqual(fresh(),dict(status="canvas_observed",evidence="editor_recheck"))
        self.assertEqual(self.done.stat().st_mtime_ns,before)
        self.assertEqual(self.done.read_text(),self.fp)
        self.req["canvas_pin"]="b"*64
        self.assertEqual(fresh()["reason"],"approval_mismatch")
        self.assertEqual(self.ui.check_canvas.call_count,2)
        self.ui.prepare.assert_not_called()
        self.ui.submit.assert_not_called()
