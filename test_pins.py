import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from waydroid_slack_mcp import core, server
from waydroid_slack_mcp.pins import PinChannel

ARGS = dict(channel_id="C12345678", ts="1700000000.123456", pinned=True)


class Pins(unittest.TestCase):
    def test_pin_once(self):
        with patch.dict(server.schemas, {server.PIN:server.PIN_SCHEMA}), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            req = server.normalize(server.PIN, ARGS)
            inverse = server.normalize(server.PIN, dict(ARGS, pinned=False))
            self.assertEqual(server.normalize(server.CHECK, ARGS), req)
            self.assertNotEqual(core.digest(req, {}), core.digest(inverse, {}))
            grant = dict(id="p", profile={}, digest=core.digest(req, {}))
            ui = PinChannel()
            with patch.object(ui, "prepare", return_value=True), patch.object(ui, "submit") as tap, patch.object(ui, "verify", return_value=False):
                self.assertEqual(core.execute(inverse, grant, root, root, ui)["reason"],"approval_mismatch")
                for _ in range(2):
                    self.assertEqual(core.execute(req, grant, root, root, ui)["status"],"unknown")
                tap.assert_called_once()

    def test_wrong_action(self):
        ui = PinChannel()
        ui.req = ARGS
        ui.deadline = None
        with patch.object(ui, "view", return_value=[{"text":"Unpin from conversation"}]), patch.object(ui,"tap") as tap:
            with self.assertRaises(ValueError):
                ui.submit()
            tap.assert_not_called()

    def test_unpin_without_emptying_other_pins(self):
        ui = PinChannel()
        ui.req = dict(ARGS, pinned=False)
        with patch.object(ui, "target", return_value=([], {}, False)), \
             patch.object(ui, "pins", return_value=(["other"], False)) as listing, \
             patch.object(ui, "open_actions", create=True), patch.object(ui, "back") as back, \
             patch.object(ui, "visible", return_value=True), patch.object(ui, "tap") as tap, \
             patch.object(ui, "view") as view:
            view.return_value = [{"text":t} for t in ("Close sheet","More actions","Pin to conversation")]
            self.assertTrue(ui.reconcile(ui.req, {}))
            view.return_value[-1]["text"] = "Unpin from conversation"
            with self.assertRaises(ValueError):
                ui.reconcile(ui.req, {})
            self.assertEqual(back.call_count, 2)
            tap.assert_not_called()
            listing.assert_not_called()

    def test_stale_preview_withheld(self):
        args = {k: ARGS[k] for k in ("channel_id", "ts")}
        with patch.dict(server.schemas, {server.PINS:server.schema(server.PIN_FIELDS, ["channel_id","ts"])}), tempfile.TemporaryDirectory() as tmp:
            req = server.normalize(server.PINS, args)
            grant = dict(id="read", profile=dict(mode="channel", anchor="old"), digest=core.digest(req, {}))
            with patch.object(server, "STATE", Path(tmp)), patch.object(server, "load_grant", return_value=grant), patch.object(PinChannel,"target",return_value=([],{},False)), patch.object(PinChannel,"pins",return_value=(["old"],False)):
                self.assertEqual(server.dispatch(server.PINS, args), {"status":"unavailable","reason":"pin_state_conflict"})

    def test_return_by_tab_not_back_stack(self):
        ui = PinChannel()
        ui.p = {"channel":"demo"}
        def labels(*texts):
            return [dict(text=t) for t in texts]
        details = labels("#demo","1 member","Members","Pins","Messages")
        page = labels("#demo","Pins")
        page.append(dict(identifier="com.Slack:id/emptyStateSubtitle",
                         text="Long-press on a message to pin it to the channel."))
        with patch.object(ui,"toolbar",return_value=dict(text="toolbar")), patch.object(ui,"tap") as tap, patch.object(ui,"visible",return_value=True), patch.object(ui,"back") as back, patch.object(ui,"header") as header, patch.object(ui,"view",side_effect=[details,page,details,[]]):
            self.assertEqual(ui.pins([]), ([],True))
            back.assert_not_called()
            header.assert_called_once_with([])
            self.assertEqual([c.args[0]["text"] for c in tap.call_args_list],
                             ["toolbar","Pins","#demo","Messages"])

    def test_jump_parent(self):
        ui = PinChannel()
        child = dict(text="Jump to most recent message")
        row = dict(identifier="com.Slack:id/advanced_message_return_to_recent_view",
                   children=[child], clickable=True)
        with patch.object(ui, "visible", return_value=True):
            self.assertEqual(ui.latest_controls([row,child]), [row])
            row["identifier"] = "com.Slack:id/msg_text"
            self.assertEqual(ui.latest_controls([row,child]), [])
