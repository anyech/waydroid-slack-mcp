import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel

POPUP = [{"identifier": "android:id/suggestionWindowContainer"}]


class Recovery(unittest.TestCase):
    def setUp(self):
        self.d = Channel()
        self.d.back = Mock()
        self.d.tap = Mock()
        self.d.view = Mock()
        self.d.hide_keyboard = Mock()

    def test_refocus(self):
        self.d.view.side_effect = [POPUP, [{"text": "ticket"}]]
        self.d.field = lambda nodes: nodes[0]
        self.assertEqual(self.d.editor("ticket")["text"], "ticket")
        self.d.back.assert_called_once()
        self.d.tap.assert_not_called()

    def test_stuck(self):
        self.d.view.return_value = POPUP
        with self.assertRaises(ValueError):
            self.d.editor("ticket")
        self.d.back.assert_called_once()

    def test_calibration(self):
        sub = {"identifier":"com.Slack:id/toolbar_subtitle","text":"#demo"}
        nodes = [sub, {"identifier":"com.Slack:id/replies_list"}]
        self.d.p = {"channel":"demo"}
        self.d.visible = Mock(return_value=True)
        self.d.empty = Mock(side_effect=ValueError)
        self.d.view.return_value = nodes
        with self.assertRaises(ValueError):
            self.d.calibration_start()
        self.d.back.assert_not_called()
        self.d.empty = Mock()
        self.d.header = Mock()
        self.d.view.side_effect = [nodes, []]
        self.d.calibration_start()
        self.d.back.assert_called_once()
        self.d.header.assert_called_once()

    def test_short_view(self):
        self.d.thread_context = self.d.empty = Mock()
        self.d.req = {"text":"reply"}
        def page(height, rows):
            return [{"identifier":"com.Slack:id/replies_list","children":rows,
                     "rect":{"x":0,"y":0,"width":400,"height":height}}]
        self.d.visible = Mock(return_value=True)
        after = page(450, [{"identifier":"com.Slack:id/message_layout","children":[
            {"identifier":"com.Slack:id/msg_text","text":"reply"},
            {"identifier":"com.Slack:id/name","text":"Me"}]}])
        self.d.view.return_value = after
        self.assertEqual(self.d.reveal_long_message(page(80, []), True), after)
        self.d.hide_keyboard.assert_called_once()

    def test_different_thread(self):
        self.d.p = {"channel": "demo"}
        self.d.visible = Mock(return_value=True)
        self.d.view.return_value = [
            {"identifier": "com.Slack:id/toolbar_subtitle", "text": "#other"},
            {"identifier": "com.Slack:id/replies_list"},
        ]
        with self.assertRaises(ValueError):
            self.d.calibration_start()
        self.d.back.assert_not_called()

    def test_changed_draft(self):
        self.d.view.side_effect = [POPUP, [{"text": "other"}]]
        self.d.field = lambda nodes: nodes[0]
        with self.assertRaises(ValueError):
            self.d.editor("ticket")
        self.d.tap.assert_not_called()
