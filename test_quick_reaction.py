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
