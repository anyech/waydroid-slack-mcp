import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from test_draft import REQ
from waydroid_slack_mcp import core
from waydroid_slack_mcp.android import Channel


class CheckDraft(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.ui = Mock()
        self.grant = dict(id="trial", digest=core.digest(REQ, {}), profile={})
        self.path = self.root / (core.sha(b"trial") + ".pending")

    def check(self):
        return core.reconcile(REQ, self.grant, self.root, self.root, self.ui)

    def tearDown(self):
        self.ui.submit.assert_not_called()
        self.ui.prepare.assert_not_called()
        self.ui.reconcile.assert_not_called()

    def test_success(self):
        self.path.write_text(self.grant["digest"])
        self.ui.check_draft.return_value = True
        self.assertEqual(self.check()["status"], "draft_staged")
        self.assertTrue(self.check()["replayed"])
        self.ui.check_draft.assert_called_once()

    def test_fresh_observation_preserves_original_record(self):
        self.path.write_text(self.grant["digest"])
        done = self.path.with_suffix(".done")
        done.write_text(self.grant["digest"])
        before = done.stat().st_mtime_ns
        self.ui.check_draft.side_effect = [False, True]
        def observe():
            return core.reconcile(REQ, self.grant, self.root, self.root, self.ui, fresh_draft=True)
        self.assertEqual(observe()["status"], "draft_unknown")
        self.assertTrue(self.check()["replayed"])
        self.assertEqual(observe(), dict(status="draft_staged", evidence="composer_recheck"))
        self.assertEqual(self.ui.check_draft.call_count, 2)
        self.assertEqual(done.stat().st_mtime_ns, before)

    def test_fresh_conflict(self):
        self.path.write_text(self.grant["digest"])
        self.path.with_suffix(".done").write_text("different")
        result = core.reconcile(REQ, self.grant, self.root, self.root, self.ui, fresh_draft=True)
        self.assertEqual(result["status"], "draft_unknown")
        self.ui.check_draft.assert_not_called()

    def test_unverified(self):
        self.path.write_text(self.grant["digest"])
        self.ui.check_draft.return_value = False
        self.assertEqual(self.check()["status"], "draft_unknown")
        self.assertFalse(self.path.with_suffix(".done").exists())

    def test_missing(self):
        self.assertEqual(self.check()["status"], "reconcile_unavailable")
        self.grant["digest"] = "mismatch"
        self.assertEqual(self.check()["reason"], "approval_mismatch")
        self.ui.check_draft.assert_not_called()

    def test_identity(self):
        ui = Channel()
        ui.bind = Mock()
        ui.view = Mock(return_value=[])
        ui.identity = Mock()
        ui.field = Mock(return_value={"text":REQ["text"]})
        ui.chips = Mock(return_value=[])
        ui.link = Mock(return_value="1700000000.000001")
        ui.thread_link = Mock(return_value="1700000000.000002")
        profile = dict(anchor="demo", anchor_ts="1700000000.000001", start_session=True)
        self.assertTrue(ui.check_draft(REQ, profile))
        self.assertFalse(ui.bind.call_args.args[1]["start_session"])
        with self.assertRaises(ValueError):
            ui.check_draft(REQ | {"thread_ts":profile["anchor_ts"]}, profile)
        ui.field.side_effect = [{"text":"approved"}, {"text":"changed"}]
        with self.assertRaises(ValueError):
            ui.check_draft(REQ, profile)

class CollapsedThreadDraft(unittest.TestCase):
    def test_only_readback_can_use_collapsed_composer(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        ui = Channel()
        ui.size = (780,838)
        ui.req = dict(REQ, thread_ts="1700000000.000001")
        ui.p = dict(channel="demo", private=True, anchor_author="Alex", anchor="post",
                    ids={"editor":"com.Slack:id/message_input_field"})
        ui.bind = Mock()
        ui.thread_link = Mock(return_value=ui.req["thread_ts"])
        editor = dict(n("message_input_field",ui.req["text"]),type="android.widget.EditText")
        parent = n("message_details_layout",children=[n("name","Alex"),n("msg_text","post")])
        nodes = list(walk([n("toolbar_subtitle",ui.subtitle()),n("replies_list",children=[parent]),editor]))
        for item in nodes:
            item.setdefault("type","android.view.View")
        ui.view = Mock(return_value=nodes)
        self.assertTrue(ui.check_draft(ui.req,ui.p))
        with self.assertRaises(ValueError):
            ui.field(nodes)
        for bad in (dict(editor),n("broadcast_checkbox","wrong")):
            ui.view.return_value = nodes+[bad]
            with self.assertRaises(ValueError):
                ui.check_draft(ui.req,ui.p)
        ui.view.return_value = nodes
        editor["text"] += "x"
        with self.assertRaises(ValueError):
            ui.check_draft(ui.req,ui.p)
        ui.thread_link.assert_called_once()
