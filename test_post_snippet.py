import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp.android import Channel,walk


class PostSnippet(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.p = {"author":"Me"}
        self.ui.req = {"text":"fixture","files":["sample.txt"]}
        self.body = n("msg_text","fixture")
        self.preview = n("snippet_preview_view")
        self.row = n("message_layout",children=[n("name","Me"),self.body,self.preview])
        self.nodes = list(walk([self.row]))
        self.ui.tap = Mock()
        self.ui.back = Mock()
        self.ui.row = Mock(return_value=self.row)
        self.ui.view = Mock(return_value=[n("title","sample.txt"),n("title","Copy link")])

    def test_message_link_avoids_preview(self):
        self.ui.press_message = Mock()
        self.ui.copy_timestamp = Mock()
        self.ui.link("fixture")
        self.assertIs(self.ui.press_message.call_args.args[0],self.body)

    def test_post_file_menu(self):
        self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)
        self.ui.tap.assert_called_once_with(self.preview,True)
        self.ui.back.assert_called_once()
        self.ui.req["files"]=["other.txt"]
        with self.assertRaises(ValueError):
            self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)
        self.ui.req["files"]=["sample.txt"]
        self.row["children"].append(n("snippet_preview_view"))
        with self.assertRaises(ValueError):
            self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)

    def test_inline_png(self):
        self.ui.req["files"]=["image.png"]
        self.preview.update(identifier="com.Slack:id/file_frame_layout",clickable=True,
                            text="Open image: image.png.",children=[n("image_preview_view",children=[n("image_preview")])])
        self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)
        self.preview["text"]="Open image: image.png.exe."
        with self.assertRaises(ValueError):
            self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)
        self.preview.update(text="Open image: image.png.",children=[])
        with self.assertRaises(ValueError):
            self.ui.delivered(self.nodes,"fixture",channel_view=self.nodes)
