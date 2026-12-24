import json
import unittest
from unittest.mock import Mock

from test_channel import n
from waydroid_slack_mcp.android import Channel


class QuickReaction(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.p = dict(first_reaction=True, private=True, author="Me", anchor_author="Me", anchor="post")
        self.ui.req = dict(emoji="eyes")
        self.ui.tap = Mock()
        self.bar = n("toolbar_compose", children=[n("count","1 member • 3 tabs")])

    def menu(self, visible, raw, selected=False):
        button = n("button",children=[n("label",visible)])
        button["clickable"] = True
        self.ui.view = Mock(return_value=[n("action","Open emoji picker"),n("action","Edit message"),button])
        actual = dict(button,children=[{"content-desc":raw}],enabled=True,checked=False,selected=selected)
        self.ui.cli = Mock(return_value={"rawData":json.dumps({"hierarchy":[actual]})})
        return button

    def test_exact(self):
        for emoji, name in (("eyes","eyes"),("+1","+1"),("tada","tada"),("white_check_mark","white check mark")):
            self.ui.req["emoji"] = emoji
            self.ui.allow_first([self.bar], n("row"))
            button = self.menu(name,name)
            self.assertIs(self.ui.quick_button(),button)
        self.ui.tap.assert_not_called()

    def test_no_substitution(self):
        for args in (("eyes","eyes",True),("eyes","tada"),("white check mark","white check mark")):
            self.menu(*args)
            with self.assertRaises(ValueError):
                self.ui.quick_button()
        self.ui.req["emoji"]="unknown"
        with self.assertRaises(ValueError):
            self.ui.allow_first([self.bar],n("row"))
        self.ui.tap.assert_not_called()

    def test_receipt(self):
        chip = n("chip","eyes emoji, 1 reaction",[n("reaction_count","1")])
        self.ui.row = Mock(return_value=n("row",children=[n("reactions_layout","1 reaction",[chip])]))
        self.ui.empty = Mock()
        self.ui.view = Mock(return_value=[self.bar])
        self.assertIs(self.ui.reaction_target(True),chip)
        self.ui.req["emoji"]="tada"
        with self.assertRaises(ValueError):
            self.ui.reaction_target(True)
        self.ui.tap.assert_not_called()

    def test_plain_solo_header_and_plus_one_receipt(self):
        self.bar["children"][0]["text"] = "1 member"
        self.ui.req["emoji"] = "+1"
        self.ui.allow_first([self.bar], n("row"))
        chip = n("chip","+1 emoji, 1 reaction",[n("reaction_count","1")])
        self.ui.row = Mock(return_value=n("row",children=[n("reactions_layout","1 reaction",[chip])]))
        self.ui.empty = Mock()
        self.ui.view = Mock(return_value=[self.bar])
        self.assertIs(self.ui.reaction_target(True),chip)
        for title in ("11 members", "1 member pending", "1 members"):
            self.bar["children"][0]["text"] = title
            with self.assertRaises(ValueError):
                self.ui.reaction_target(True)
            with self.assertRaises(ValueError):
                self.ui.allow_first([self.bar], n("row"))
        self.ui.tap.assert_not_called()

    def test_readback_requires_own_selected_chip(self):
        self.ui.req["ts"] = "1700000000.123456"
        self.ui.observed_url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        self.ui.attest = Mock()
        self.ui.empty = Mock()
        self.ui.view = Mock(return_value=[self.bar])
        for state in (False, None, 1, True):
            with self.subTest(state=state):
                self.ui.receipt = None
                chip = n("chip","eyes emoji, 1 reaction",[n("reaction_count","1")])
                chip["clickable"] = True
                if state is not None:
                    chip["selected"] = state
                layout = n("reactions_layout","1 reaction",[chip])
                self.ui.row = Mock(return_value=n("row",children=[layout]))
                if state is True:
                    self.assertTrue(self.ui.readback())
                    self.assertEqual(self.ui.receipt["message_ts"],self.ui.req["ts"])
                else:
                    with self.assertRaises(ValueError):
                        self.ui.readback()
                    self.assertIsNone(self.ui.receipt)
        self.ui.tap.assert_not_called()

    def test_first_actor_requires_exact_identity(self):
        from unittest.mock import patch
        self.ui.req["ts"] = "1700000000.123456"
        self.ui.p["first_reaction_handle"] = "demo"
        self.ui.observed_url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        self.ui.attest = Mock()
        self.ui.reaction_target = Mock(return_value={"clickable": True})
        for name, handle, count, ok in (("Me (you)","demo",1,True),("Me","demo",1,False),
                                        ("Me (you)","other",1,False),("Me (you)","demo",2,False)):
            self.ui.receipt = None
            actor = dict(name=name,handle=handle)
            with patch("waydroid_slack_mcp.reader.reactor_details",return_value=dict(
                    count=count,emoji="eyes",visible_actors=[actor])) as inspect:
                if ok:
                    self.assertTrue(self.ui.readback())
                    self.assertEqual(set(self.ui.receipt),{"message_ts","permalink"})
                else:
                    with self.assertRaises(ValueError):
                        self.ui.readback()
                    self.assertIsNone(self.ui.receipt)
                inspect.assert_called_once()

    def test_quick_menu_only_uses_verified_margin_once(self):
        from unittest.mock import patch
        from copy import deepcopy
        from waydroid_slack_mcp.android import walk
        for case in ("safe", "avatar", "moved", "missing_menu"):
            with self.subTest(case=case), patch("time.sleep"):
                d = Channel()
                d.p = self.ui.p
                d.req = self.ui.req
                d.size = self.ui.size
                d.unlocked = d.empty = Mock()
                d.foreground = Mock(return_value="com.Slack")
                d.adb, d.tap = Mock(), Mock()
                def box(key, x, y, w, h, text="", children=()):
                    return dict(n(key,text,list(children)),rect=dict(x=x,y=y,width=w,height=h))
                body = box("msg_text",81,220,670,80,"post")
                avatar = box("icon",18,200,45,120 if case=="avatar" else 45)
                row = box("message_layout",0,190,780,145,children=[avatar,body])
                listing = box("messages_list",0,95,780,619,children=[row])
                current = deepcopy(listing)
                if case=="moved":
                    current["children"][0]["rect"]["y"] += 1
                d.view = Mock(side_effect=[list(walk([self.bar,listing])),list(walk([self.bar,current]))])
                d.row = Mock(return_value=row)
                d.quick_button = Mock(return_value="button")
                if case=="missing_menu":
                    d.quick_button.side_effect=ValueError()
                if case=="safe":
                    self.assertEqual(d.ready(),"button")
                    self.assertEqual(d.ready(),"button")
                else:
                    with self.assertRaises(ValueError):
                        d.ready()
                d.tap.assert_not_called()
                if case in ("safe","missing_menu"):
                    d.adb.assert_called_once()
                else:
                    d.adb.assert_not_called()
                    d.quick_button.assert_not_called()

class FinalReactionFrame(unittest.TestCase):
    def test_unchanged_chip_requires_original_message(self):
        from copy import deepcopy
        from waydroid_slack_mcp.android import walk
        for case in ("same","body","author","detached","selected","channel"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                d.p=dict(channel="demo",anchor_author="Alex",anchor="post",author="Me",
                         ids={"reaction":"com.Slack:id/chip"})
                d.req=dict(emoji="eyes",ts="1700000000.000001")
                d.unlocked=Mock()
                d.foreground=Mock(return_value="com.Slack")
                d._dispatch_tap=Mock()
                chip=dict(n("chip","eyes emoji, 1 reaction"),ref="@e9",clickable=True,selected=False)
                row=n("message_layout",children=[n("name","Alex"),n("msg_text","post"),chip])
                tree=[n("toolbar_compose",children=[n("title","demo")]),
                      n("messages_list",children=[row]),n("message_input_field")]
                d.view=Mock(return_value=list(walk(tree)))
                final=deepcopy(tree)
                parts=final[1]["children"][0]["children"]
                if case=="body":
                    parts[1]["text"]="other"
                elif case=="author":
                    parts[0]["text"]="other"
                elif case=="detached":
                    final.append(parts.pop())
                elif case=="selected":
                    parts[2]["selected"]=True
                elif case=="channel":
                    final[0]["children"][0]["text"]="other"
                d.cli=Mock(return_value={"elements":final})
                if case=="same":
                    d.submit()
                    d._dispatch_tap.assert_called_once_with("@e9",False)
                else:
                    with self.assertRaises(ValueError):
                        d.submit()
                    d._dispatch_tap.assert_not_called()
