import unittest
from unittest.mock import Mock,patch
from waydroid_slack_mcp.android import Channel, SLACK


def button(ref, caption, x):
    return {"ref":ref, "type":"android.view.View", "clickable":True,
            "rect":dict(x=x,y=730,width=54,height=54),
            "children":[{"type":"android.view.View","label":caption}]}


@patch("time.sleep")
class TapIdentity(unittest.TestCase):
    def setUp(self):
        self.ui=Channel()
        self.ui.unlocked=Mock()
        self.ui.foreground=Mock(return_value=SLACK)
        self.old=button("@e18","More actions",717)

    def screen(self,*nodes):
        self.ui.cli=Mock(return_value={"elements":list(nodes)})

    def test_inserted_webview_lines_reassign_old_ref(self,sleep):
        self.screen(button("@e18","Clear to-do",245),button("@e23","More actions",717))
        with self.assertRaises(ValueError):
            self.ui.tap(self.old)
        self.ui.cli.assert_called_once_with("dump","ui")

    def test_changed_or_ambiguous(self,sleep):
        for nodes in ([],[self.old,self.old],[button("@e18","Clear to-do",717)],
                      [button("@e18","More actions",245)],[self.old|{"enabled":False}]):
            self.screen(*nodes)
            with self.assertRaises(ValueError):
                self.ui.tap(self.old,True)
            self.ui.cli.assert_called_once_with("dump","ui")

    def test_foreground_switch(self,sleep):
        self.screen(self.old)
        self.ui.foreground.side_effect=[SLACK,"other"]
        with self.assertRaises(ValueError):
            self.ui.tap(self.old)
        self.ui.cli.assert_called_once_with("dump","ui")

    def test_unchanged(self,sleep):
        for long,verb in ((False,"tap"),(True,"longpress")):
            self.screen(button("@e18","More actions",717))
            self.ui.tap(self.old,long)
            self.assertEqual([c.args for c in self.ui.cli.call_args_list],
                             [("dump","ui"),("io",verb,"@e18")])


@patch("time.sleep")
class MentionIdentity(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.prefix = "Hello "
        self.row = {"identifier":"com.Slack:id/sk_list_user_view","clickable":True,
                    "rect":dict(x=0,y=220,width=780,height=50),
                    "children":[{"identifier":"com.Slack:id/text_primary","text":"Alex"},
                                {"identifier":"com.Slack:id/text_secondary","text":"alex1"}]}
        self.ui.mention_row = Mock(return_value=self.row)
        self.ui.foreground = Mock(return_value=SLACK)
        self.ui.editor = Mock(return_value={"focused":True})
        self.ui.adb = Mock()

    def choose(self, rows):
        self.ui.cli = Mock(return_value={"elements":rows})
        self.ui.insert_mention("alex1",{"name":"Alex"})

    def test_changed_candidate(self,sleep):
        moved = self.row | {"rect":dict(self.row["rect"],y=290)}
        other = self.row | {"children":[self.row["children"][0],
                    {"identifier":"com.Slack:id/text_secondary","text":"alex2"}]}
        for rows in ([],[moved],[other],[self.row,self.row],[self.row|{"enabled":False}]):
            with self.assertRaises(ValueError):
                self.choose(rows)
        self.ui.adb.assert_not_called()

    def test_lost_focus(self,sleep):
        self.ui.editor.return_value = {"focused":False}
        with self.assertRaises(ValueError):
            self.choose([self.row])
        self.ui.adb.assert_not_called()

    def test_stable_candidate(self,sleep):
        self.choose([self.row])
        self.ui.editor.assert_called_once_with("Hello @alex1")
        self.ui.cli.assert_called_once_with("dump","ui","--full")
        self.ui.adb.assert_called_once_with("shell","input tap 390 245")
