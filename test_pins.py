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

    def test_pin_menu_margin_and_ownership(self):
        from unittest.mock import Mock
        from test_link_press import node
        for case in ("pin","unpin","verify","blocked","not_owner"):
            with self.subTest(case=case), patch("time.sleep"):
                d = PinChannel()
                d.size = (780,838)
                d.foreground = Mock(return_value="com.Slack")
                d.unlocked = Mock()
                d.adb, d.tap, d.back = Mock(), Mock(), Mock()
                parts = [node("msg_text",81,180,681,110,"Example link title")]
                if case=="blocked":
                    parts.append(node("avatar",10,180,62,110))
                row = node("message_layout",0,110,780,200,children=parts)
                nodes = [node("messages_list",0,95,780,619,children=[row])]
                d.target = Mock(return_value=(nodes,row,case=="unpin"))
                d.req = dict(ARGS,pinned=case not in ("verify","unpin"))
                more = node("title",80,160,200,35,"More actions")
                menu = [more,dict(text="Copy link to message")]
                if case!="not_owner":
                    menu.append(dict(text="Edit message"))
                sheet = [more,node("close",5,100,40,40,"Close sheet"),node("title",80,290,300,35,
                          "Unpin from conversation" if case=="unpin" else "Pin to conversation")]
                d.view = Mock(side_effect=[nodes,[],menu,sheet,sheet])
                if case in ("blocked","not_owner"):
                    with self.assertRaises(ValueError):
                        d.prepare(d.req,{}, {})
                    d.tap.assert_not_called()
                else:
                    if case=="verify":
                        self.assertTrue(d.reconcile(d.req,{}))
                        d.back.assert_called_once()
                    else:
                        self.assertTrue(d.prepare(d.req,{},{}))
                    d.tap.assert_called_once_with(more)
                if case=="blocked":
                    d.adb.assert_not_called()
                else:
                    d.adb.assert_called_once_with("shell","input swipe 40 235 40 235 700")

    def test_pin_requires_inverse_action_without_toggling(self):
        from unittest.mock import Mock
        for actions in (["Pin to conversation"], ["Unpin from conversation"]*2,
                        ["Unpin from conversation"], []):
            with self.subTest(actions=actions):
                ui = PinChannel()
                ui.req = ARGS
                ui.p = {}
                ui.target = Mock(return_value=([], {}, True))
                ui.open_actions = Mock()
                ui.visible = Mock(return_value=True)
                ui.view = Mock(return_value=[dict(text=t) for t in ["Close sheet","More actions",*actions]])
                ui.tap, ui.back = Mock(), Mock()
                with patch("time.sleep"):
                    if actions == ["Unpin from conversation"]:
                        self.assertTrue(ui.verify())
                    else:
                        with self.assertRaises(ValueError):
                            ui.verify()
                ui.open_actions.assert_called_once_with([], {})
                ui.back.assert_called_once()
                ui.tap.assert_not_called()

    def test_conflicting_badge_keeps_pending_until_observation(self):
        from unittest.mock import Mock
        with patch.dict(server.schemas,{server.PIN:server.PIN_SCHEMA}), tempfile.TemporaryDirectory() as tmp, patch("time.sleep"):
            root = Path(tmp)
            req = server.normalize(server.PIN,ARGS)
            grant = dict(id="fixture",profile={},digest=core.digest(req,{}))
            ui = PinChannel()
            ui.req, ui.p = req, {}
            ui.prepare = Mock(return_value=True)
            ui.submit = Mock()
            ui.target = Mock(return_value=([],{},True))
            ui.open_actions, ui.back = Mock(), Mock()
            ui.visible = Mock(return_value=True)
            ui.receipt = dict(message_ts=ARGS["ts"],permalink="https://demo.slack.com/archives/C12345678/p1700000000123456")
            menu = [dict(text=t) for t in ("Close sheet","More actions","Pin to conversation")]
            ui.view = Mock(return_value=menu)
            def execute():
                return core.execute(req,grant,root,root,ui)
            self.assertEqual(execute()["status"],"unknown")
            self.assertFalse(list(root.glob("*.done")))
            self.assertEqual(execute()["status"],"unknown")
            menu[-1]["text"]="Unpin from conversation"
            result = core.reconcile(req,grant,root,root,ui)
            self.assertEqual(result["status"],"confirmed")
            self.assertEqual(result["evidence"],"native_ui_reconcile")
            self.assertTrue(execute()["replayed"])
            ui.submit.assert_called_once()
            ui.prepare.assert_called_once()
            self.assertEqual(ui.open_actions.call_count,2)

    def test_pin_time_target_is_bound_to_header(self):
        from copy import deepcopy
        from unittest.mock import Mock
        from test_link_press import node
        for case in ("ok","duplicate","overlap","clickable","moved","changed","clipped"):
            with self.subTest(case=case), patch("time.sleep"):
                d=PinChannel()
                d.size=(780,838)
                d.req = dict(ARGS,pinned=False)
                d.tap,d.adb=Mock(),Mock()
                d.unlocked=Mock()
                d.foreground=Mock(return_value="com.Slack")
                author=node("name",81,389,97,27,"Me")
                clock=dict(node("message_time",188,391,70,23,"11:00"),ref="@e15")
                fields=[author,clock]
                if case=="duplicate":
                    fields.append(deepcopy(clock))
                if case=="clickable":
                    clock["clickable"]=True
                if case=="overlap":
                    author["rect"]["width"]=180
                header=node("header_container",81,389,182,27,children=fields)
                row=node("message_layout",0,384,780,116,children=[
                    node("icon",18,394,45,45),header,node("msg_text",81,416,681,79,"post")])
                listing=node("messages_list",0,395 if case=="clipped" else 95,780,400,children=[row])
                current=deepcopy(listing)
                if case=="moved":
                    current["children"][0]["children"][1]["children"][1]["rect"]["x"]+=1
                if case=="changed":
                    current["children"][0]["children"][2]["text"]="different"
                d.view=Mock(return_value=[current])
                if case=="ok":
                    d.press_parent([listing],row)
                    d.tap.assert_called_once_with(clock,True)
                else:
                    with self.assertRaises(ValueError):
                        d.press_parent([listing],row)
                    d.tap.assert_not_called()
                d.adb.assert_not_called()
