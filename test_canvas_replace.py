import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from waydroid_slack_mcp import core, reader, server


class Replace(unittest.TestCase):
    def test_fill_once(self):
        for timeout in (True,False):
            with tempfile.TemporaryDirectory() as root:
                state = Path(root)
                req = dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new",files=[])
                grant = dict(id="synthetic",profile={"mode":"canvas"},digest=core.digest(req,{}))
                ui = Mock()
                def prepare(*args):
                    ui.reserve_draft()
                    self.assertTrue(list(state.glob("*.pending")))
                    if timeout:
                        raise TimeoutError()
                    return True
                ui.prepare.side_effect = prepare
                for _ in range(2):
                    result = core.execute(req,grant,state,state,ui)
                    self.assertEqual(result["status"],"canvas_unknown" if timeout else "canvas_observed")
                ui.prepare.assert_called_once()
                ui.submit.assert_not_called()

    def test_guard_before_input(self):
        for changed in ("other","old"):
            d=Mock()
            field={"text":changed,"focused":True}
            ui=reader.CanvasEditor()
            ui.reserve_draft=Mock()
            req=dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new")
            with patch.object(reader,"open_device",return_value=d), patch.object(reader,"visible_canvas",side_effect=[{"text":"old"},{"text":"new"}]), patch.object(reader,"canvas_snapshot",return_value=(None,("heading",changed),field)):
                if changed=="old":
                    self.assertTrue(ui.prepare(req,{},{}))
                    ui.reserve_draft.assert_called_once()
                    d.fill.assert_called_once_with("new")
                else:
                    with self.assertRaises(ValueError):
                        ui.prepare(req,{},{})
                    d.fill.assert_not_called()
                    ui.reserve_draft.assert_not_called()

    def test_approval_binding_and_expiry(self):
        req=dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new",files=[])
        grant=dict(id="fixture",profile={"mode":"canvas","disposable_plain_text":True},digest=core.digest(req,{}))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for changed in (dict(canvas_pin="b"*64),dict(expected_sha256="d"*64),dict(text="other")):
                ui=Mock()
                self.assertEqual(core.execute(req|changed,grant,root,root,ui)["reason"],"approval_mismatch")
                ui.prepare.assert_not_called()
            ui=Mock()
            ui.issue=None
            ui.prepare.side_effect=lambda *_: ui.reserve_draft()
            with patch.object(core,"check_expiry",side_effect=[True,False]):
                self.assertEqual(core.execute(req,grant,root,root,ui)["status"],"not_submitted")
            self.assertFalse(list(root.glob("*.pending")))

    def test_stale_hash_before_focus(self):
        d=Mock()
        with patch.object(reader,"open_device",return_value=d),patch.object(reader,"visible_canvas",return_value={"text":"changed"}):
            with self.assertRaises(ValueError):
                reader.CanvasEditor().prepare(dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new"),{},{})
        d.tap.assert_not_called()
        d.fill.assert_not_called()

    def test_change_during_reservation_never_fills(self):
        for change in ({"focused":False},{"ref":"other"},{"text":"edited"}):
            with self.subTest(change=change):
                d=Mock()
                field={"text":"old","focused":True,"ref":"original"}
                ui=reader.CanvasEditor()
                state=[field]
                ui.reserve_draft=lambda: state.__setitem__(0,field|change)
                def current(device):
                    return None, ("heading",state[0]["text"]),state[0]
                req=dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new")
                with patch.object(reader,"open_device",return_value=d),patch.object(reader,"visible_canvas",return_value={"text":"old"}),patch.object(reader,"canvas_snapshot",side_effect=current),patch.object(reader.time,"sleep"):
                    with self.assertRaises(ValueError):
                        ui.prepare(req,{}, {})
                    d.fill.assert_not_called()

    def test_expired_after_reservation(self):
        device=Mock()
        ui=reader.CanvasEditor()
        ui.deadline=1
        ui.reserve_draft=Mock()
        req=dict(canvas_pin="a"*64,expected_sha256=core.sha(b"old"),text="new")
        snapshot=(None,("heading","old"),{"focused":True,"text":"old"})
        with patch.object(reader,"open_device",return_value=device), patch.object(reader,"visible_canvas",return_value={"text":"old"}), patch.object(reader,"canvas_snapshot",return_value=snapshot):
            with self.assertRaises(ValueError):
                ui.prepare(req,{}, {})
        ui.reserve_draft.assert_called_once()
        device.fill.assert_not_called()
