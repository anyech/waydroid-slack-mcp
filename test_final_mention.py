import unittest
from unittest.mock import Mock, patch
from waydroid_slack_mcp.android import Channel


@patch("time.sleep")
class FinalMention(unittest.TestCase):
    def setUp(self):
        d = self.d = Channel()
        d.prefix = "cc "
        d.req = dict(text="cc @alex1", thread_ts="1700000000.000001")
        d.thread_bound = d.req["thread_ts"]
        d.size = (780, 838)
        d.parent_complete = Mock(return_value=False)
        d.foreground = Mock(return_value="com.Slack")
        d.action = Mock()
        d.hide_keyboard = Mock(side_effect=AssertionError("dismissed picker"))
        self.field = dict(identifier="com.Slack:id/message_input_field", text="cc @", focused=True)
        self.nodes = [dict(identifier="com.Slack:id/replies_list", rect=dict(height=94)), self.field]
        d.view = Mock(return_value=self.nodes)
        def field(nodes):
            d.check_reply_editor(nodes)
            return self.field
        d.field = field
        def adb(_, command):
            if command == "input text alex1":
                self.field["text"] = d.req["text"]
        d.adb = Mock(side_effect=adb)
        row = dict(identifier="com.Slack:id/sk_list_user_view", clickable=True,
                   rect=dict(x=0,y=220,width=780,height=50), children=[
                       dict(identifier="com.Slack:id/text_primary",text="Alex"),
                       dict(identifier="com.Slack:id/text_secondary",text="alex1")])
        d.cli = Mock(return_value={"elements":[row]})

    def test_selected_then_recheck(self, _):
        d = self.d
        d.insert_mention("alex1", {"name":"Alex"})
        d.adb.assert_called_with("shell", "input tap 390 245")
        self.assertEqual(d.cli.call_count, 2)
        d.hide_keyboard.assert_not_called()
        self.assert_recheck()

    def assert_recheck(self):
        d = self.d
        d.hide_keyboard = Mock()
        d.reveal_parent = Mock(side_effect=ValueError("wrong parent"))
        with self.assertRaisesRegex(ValueError, "wrong parent"):
            d.check_reply_editor(self.nodes)
        d.hide_keyboard.assert_called_once()

    def test_focus_lost_before_selection(self, _):
        d = self.d
        def lose_focus(*args):
            self.field["focused"] = False
            return d.cli.return_value
        d.cli.side_effect = lose_focus
        with self.assertRaises(ValueError):
            d.insert_mention("alex1", {"name":"Alex"})
        d.adb.assert_called_once_with("shell", "input text alex1")
        self.assert_recheck()

    def test_wrong_thread(self, _):
        self.d.thread_bound = "different"
        with self.assertRaises(ValueError):
            self.d.insert_mention("alex1", {"name":"Alex"})
        self.d.adb.assert_not_called()
