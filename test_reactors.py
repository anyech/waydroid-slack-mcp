import unittest

from test_channel import n
from waydroid_slack_mcp.android import Channel, walk
from waydroid_slack_mcp.reader import visible_reactors


class Reactors(unittest.TestCase):
    def test_identity_and_count(self):
        ui = Channel()
        ui.size = (780,838)
        actor = n("sk_list_user_view", children=[n("text_primary","Demo"),n("text_secondary","demo")])
        sheet = n("design_bottom_sheet",children=[
            n("emoji_container"), n("reaction_count","1"),
            n("view_pager",children=[n("emoji_name",":wave:"),n("recycler_view",children=[actor])])])
        nodes = list(walk([sheet]))
        self.assertEqual(visible_reactors(ui,nodes,"wave",1),[dict(name="Demo",handle="demo",id=None)])
        for emoji, count in (("other",1),("wave",2)):
            with self.assertRaises(ValueError):
                visible_reactors(ui,nodes,emoji,count)

    def test_separate_grant(self):
        from unittest.mock import patch
        from waydroid_slack_mcp import server as s
        args = dict(channel_id="C12345678", ts="1700000000.123456", emoji="white_check_mark")
        with patch.dict(s.schemas, {s.REACTORS:s.schemas[s.REACT]}):
            grant = dict(id="read",profile=dict(mode="channel"),digest=s.digest(s.normalize(s.REACT,args),{}))
            self.assertNotEqual(grant["digest"],s.digest(s.normalize(s.REACTORS,args),{}))
            with patch.object(s,"load_grant",return_value=grant),patch.object(s,"PinChannel") as target:
                self.assertEqual(s.dispatch(s.REACTORS,args)["reason"],"approval_mismatch")
                target.assert_not_called()

    def test_overlay_blocks_longpress(self):
        from unittest.mock import Mock
        from waydroid_slack_mcp import reader
        ui = Mock()
        ui.wait_clipboard.side_effect = ValueError()
        with self.assertRaises(ValueError):
            reader.reactor_details(ui, "wave")
        ui.tap.assert_not_called()

    def test_changed_count_discards_actors(self):
        from unittest.mock import Mock, patch
        from waydroid_slack_mcp import reader
        ui = Mock()
        ui.p = {"anchor":"demo"}
        ui.deadline = None
        def view(count):
            chip = dict(n("chip",f"wave emoji, {count} reactions"), clickable=True)
            return [n("messages_list",children=[chip])]
        before, after = view(2), view(3)
        ui.view.side_effect = [before,[n("design_bottom_sheet")],after]
        ui.row.side_effect = [before[0],after[0]]
        with patch.object(reader,"reaction_counts",side_effect=[
                [{"name":"wave","count":2}],[{"name":"wave","count":3}]]), \
             patch.object(reader,"visible_reactors",return_value=[{"name":"Demo"}]):
            with self.assertRaises(ValueError):
                reader.reactor_details(ui,"wave")
        ui.tap.assert_called_once_with(before[0]["children"][0],True)
        ui.back.assert_called_once()

    def test_multiple_equal_counts_require_selected_emoji(self):
        ui = Channel()
        ui.size = (780,838)
        selected = dict(n("emoji_container",". 1 person reacted with eyes"), selected=True)
        count = dict(n("reaction_count","1"),selected=True)
        title = n("emoji_name",":eyes:")
        actor = n("sk_list_user_view",children=[n("text_primary","A"),n("text_secondary","a")])
        sheet = n("design_bottom_sheet",children=[
            n("sliding_tabs",children=[n("emoji_container",". 1 person reacted with wave"),
                n("reaction_count","1"), selected,count]),
            title,n("recycler_view",children=[actor])])
        nodes = list(walk([sheet]))
        self.assertEqual(visible_reactors(ui,nodes,"eyes",1)[0]["handle"],"a")
        title["text"] = ":wave:"
        with self.assertRaises(ValueError):
            visible_reactors(ui,nodes,"wave",1)
        title["text"] = ":eyes:"
        count["selected"] = False
        with self.assertRaises(ValueError):
            visible_reactors(ui,nodes,"eyes",1)

    def test_batch_requires_exact_grant(self):
        from unittest.mock import patch
        from waydroid_slack_mcp import server as s
        args = dict(channel_id="C12345678", ts="1700000000.123456", emoji="eyes")
        with patch.dict(s.schemas, {s.REACTORS:s.REACTORS_SCHEMA}):
            grant = dict(id="read",profile=dict(mode="channel"),digest=s.digest(s.normalize(s.REACTORS,args),{}))
            for invalid in (["eyes"],["tada","tada"],[],["bad name"]):
                with self.assertRaises(ValueError):
                    s.normalize(s.REACTORS,args | {"additional_emojis":invalid})
            batch = args | {"additional_emojis":["tada"]}
            with self.assertRaises(ValueError):
                s.normalize(s.REACT,batch)
            with patch.object(s,"load_grant",return_value=grant),patch.object(s,"PinChannel") as target:
                self.assertEqual(s.dispatch(s.REACTORS,batch)["reason"],"approval_mismatch")
                target.assert_not_called()

    def test_batch_one_longpress(self):
        from unittest.mock import Mock, patch
        from waydroid_slack_mcp import reader
        for changed in (False,True):
            ui = Mock()
            ui.p = {"anchor":"demo"}
            ui.req = {"ts":"1700000000.123456"}
            ui.link.return_value = ui.req["ts"]
            ui.receipt = {"message_ts":ui.req["ts"]}
            ui.deadline = None
            chip = dict(n("chip","eyes emoji, 1 reaction"),clickable=True)
            listing = n("messages_list",children=[chip])
            ui.row.return_value = listing
            tabs = [dict(n("tab",children=[n("emoji_container",reader.actor_tab_label(k,1))]),
                         clickable=True,selected=k=="eyes") for k in ("eyes","tada")]
            sheet = list(walk([n("design_bottom_sheet",children=[n("sliding_tabs",children=tabs)])]))
            ui.view.side_effect = [[listing],sheet,sheet,[listing]]
            counts = [{"name":"eyes","count":1},{"name":"tada","count":1}]
            after = [counts[0],{"name":"tada","count":2}] if changed else counts
            with patch.object(reader,"reaction_counts",side_effect=[counts,after]), \
                 patch.object(reader,"visible_reactors",side_effect=[[{"name":"A"}],[{"name":"B"}]]):
                if changed:
                    with self.assertRaises(ValueError):
                        reader.reactor_details(ui,"eyes",["tada"])
                else:
                    result = reader.reactor_details(ui,"eyes",["tada"])
                    self.assertEqual([(x["emoji"],x["visible_actors"][0]["name"]) for x in result["reactions"]],
                                     [("eyes","A"),("tada","B")])
                    self.assertFalse(result["complete"])
            self.assertEqual([c.args for c in ui.tap.call_args_list],[(chip,True),(tabs[1],)])
            ui.back.assert_called_once()
