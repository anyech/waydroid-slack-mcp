import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp.android import Channel, walk


class DraftView(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.req = dict(channel_id="C12345678", text="draft", stage_draft=True)
        self.p = dict(channel_id=self.req["channel_id"], anchor_ts="1700000000.000001",
                      author="Alex", anchor_author="Alex", channel="demo")
        self.ui.connect = Mock(side_effect=AssertionError("connected"))
        self.ui.adb = Mock()
        self.ui.back = Mock()

    def test_author_required(self):
        self.p.pop("anchor_author")
        with self.assertRaises(ValueError):
            self.ui.bind(self.req, self.p)
        self.ui.connect.assert_not_called()
        self.assertEqual(self.ui.issue, "anchor_author_required")

    def test_current_view(self):
        u = list(walk([n("toolbar_compose", children=[n("title", "demo")]),
                       n("messages_list", children=[n("message_layout", children=[
                           n("name", "Alex"), n("msg_text", "post")])])]))
        self.ui.size = (780, 838)
        def bind(req, p):
            self.ui.req, self.ui.p = req, p
        self.ui.bind = bind
        self.ui.view = Mock(side_effect=[[{"identifier":"android:id/suggestionWindowContainer"}], u, u])
        self.ui.field = Mock(return_value={"text":"draft"})
        self.ui.link = Mock(return_value=self.p["anchor_ts"])
        self.assertTrue(self.ui.check_draft(self.req, self.p))
        self.ui.link.assert_called_once_with("post")
        self.ui.back.assert_called_once()
        self.ui.adb.assert_not_called()

    def test_popup_stays(self):
        self.ui.view = Mock(return_value=[{"identifier":"android:id/suggestionWindowContainer"}])
        with self.assertRaises(ValueError):
            self.ui.composer_view()
        self.ui.back.assert_called_once()
