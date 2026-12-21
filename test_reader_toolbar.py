import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp.android import Channel, walk
from waydroid_slack_mcp.reader import channel_list


class Toolbar(unittest.TestCase):
    def test_untagged(self):
        device = Channel()
        device.size = (780, 838)
        bar = n("bar", children=[n("icon","Private"), n("title","demo-\u200btest"), n("count","1 member")])
        bar.update(identifier=None, type="android.view.View")
        listing = n("messages_list", children=[n("msg_text","other")])
        listing["rect"]["y"] = 100
        root = n("root", children=[bar, listing])
        root["identifier"] = "android:id/content"
        device.view = Mock(return_value=list(walk([root])))
        self.assertIs(channel_list(device, "demo-test"), listing)
        for wrong in ("other", "Private", "1 member"):
            with self.assertRaises(ValueError):
                channel_list(device, wrong)
        bar["rect"]["y"] = 100
        with self.assertRaises(ValueError):
            channel_list(device, "demo-test")
