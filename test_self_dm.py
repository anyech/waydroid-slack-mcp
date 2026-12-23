import unittest

from waydroid_slack_mcp.android import Android


class SelfTest(unittest.TestCase):
    def test_link(self):
        a = Android()
        a.p = {"host": "test.enterprise.slack.com", "channel_id": "D12345678"}
        url = "https://test.enterprise.slack.com/archives/D12345678/p1700000000123456"
        self.assertEqual(a.message_ts(url), "1700000000.123456")
        for bad in (
            url.replace("test", "other"),
            url.replace("D1", "D2"),
            url + "0",
            url + "?x",
        ):
            with self.assertRaises(ValueError):
                a.message_ts(bad)

    def test_offscreen(self):
        a = Android()
        a.size = (780, 838)
        self.assertFalse(
            a.visible({"rect": {"x": 865, "y": 10, "width": 85, "height": 23}})
        )
        self.assertTrue(
            a.visible({"rect": {"x": 65, "y": 10, "width": 85, "height": 23}})
        )

    def test_broadcast(self):
        a = Android()
        for flag in (True, None, 0):
            with self.assertRaises(ValueError):
                a.unchecked({"checkable": True, "checked": flag})
        a.unchecked({"checkable": True, "checked": False})

    def test_keyboard(self):
        from unittest.mock import Mock

        from waydroid_slack_mcp.android import SelfDM

        a = SelfDM()
        a.adb = Mock(side_effect=["mInputShown=true", "mInputShown=false"])
        a.back = Mock()
        a.hide_keyboard()
        a.back.assert_called_once()

    def test_chip(self):
        from waydroid_slack_mcp.android import SelfDM

        a = SelfDM()
        self.assertEqual(
            a.chips([{"label": "File, demo.html, html"}, {"label": "Remove file"}]),
            ["demo.html"],
        )
        with self.assertRaises(ValueError):
            a.chips([{"label": "Remove file"}])

    def test_thread_link(self):
        a = Android()
        a.p = {"host": "test.enterprise.slack.com", "channel_id": "D12345678"}
        url = "https://test.enterprise.slack.com/archives/D12345678/p1700000000123456?thread_ts=1700000000.123456&cid=D12345678"
        self.assertEqual(a.message_ts(url), "1700000000.123456")
        for bad in (
            url.replace("cid=D1", "cid=D2"),
            url.replace(".123456", ".123457"),
            url + "&x=1",
        ):
            with self.assertRaises(ValueError):
                a.message_ts(bad)

class UntaggedSelfHeader(unittest.TestCase):
    def test_title_only_above_list(self):
        from waydroid_slack_mcp.android import SelfDM
        ui = SelfDM()
        ui.size = (780, 838)
        ui.p = {"author": "Alex"}
        rect = dict(x=64, y=37, width=652, height=54)
        title = dict(type="android.widget.TextView", text="Alex (you)", rect=rect.copy())
        bar = dict(type="android.view.View", rect=rect, children=[{}, title, {}])
        root = dict(identifier="android:id/content", children=[bar])
        listing = dict(identifier="com.Slack:id/messages_list", rect=dict(y=95))
        ui.header([root, listing])
        title["text"] = "Alex"
        with self.assertRaises(ValueError):
            ui.header([root, listing])
        title["text"] = "Alex (you)"
        rect["y"] = 101
        with self.assertRaises(ValueError):
            ui.header([root, listing])

class PhotoDraft(unittest.TestCase):
    def test_png_card(self):
        from waydroid_slack_mcp.android import SelfDM
        d=SelfDM()
        photo=dict(label="Photo preview test.png",type="android.view.View",clickable=True)
        remove=dict(label="Remove photo",type="android.widget.Button",clickable=True)
        self.assertEqual(d.chips([photo,remove]),["test.png"])
        for bad in ([photo],[photo,dict(remove,label="Remove file")],
                    [dict(photo,type="android.widget.TextView"),remove],
                    [dict(photo,label="Photo preview other.pdf"),remove]):
            with self.assertRaises(ValueError):
                d.chips(bad)
