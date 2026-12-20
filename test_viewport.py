import unittest
from unittest.mock import Mock, patch
import test_channel as tc
from test_channel import n


class Viewport(unittest.TestCase):
    def setUp(self):
        f = tc.ChannelTests()
        f.setUp()
        self.a = a = f.history()
        a.p.pop("team")
        a.p.pop("anchor")
        a.hide_keyboard = Mock()
        a.back = Mock()
        self.page = f.page("question")
        self.enterContext(patch("time.sleep"))

    def test_clipped(self):
        a = self.a
        thread = [
            n("toolbar_subtitle", a.subtitle()),
            n("replies_list"),
            n("message_input_field"),
        ]
        a.view = Mock(side_effect=[thread, self.page])
        a.reopen()
        a.back.assert_called_once()
        a.tap.assert_not_called()

    def test_no_team_stays(self):
        a = self.a
        a.req.pop("thread_ts")
        a.view = Mock(return_value=self.page)
        a.reopen()
        a.back.assert_not_called()

    def test_tall(self):
        a = self.a

        def page():
            row = self.page[1]["children"][0]
            row["children"][0]["rect"]["height"] = 550
            row["children"][1]["rect"]["y"] = -40 if a.adb.call_count < 2 else 120
            return self.page

        a.view = page
        a.attest()
        self.assertEqual(a.adb.call_count, 2)
        a.link.assert_called_once_with("question")

    def test_wrong_channel(self):
        a = self.a
        a.view = Mock(return_value=[])
        with self.assertRaises(ValueError):
            a.reopen()
        self.assertEqual(a.issue, "target_not_verified")
        a.back.assert_not_called()

    def test_main(self):
        a = self.a
        a.req = {"text": "question", "files": []}
        a.view = Mock(return_value=self.page)
        a.reveal_long_message = Mock()
        a.link.side_effect = ValueError()
        with self.assertRaises(ValueError):
            a.readback()
        a.reveal_long_message.assert_called_once_with(self.page, False)

    def test_locate_error(self):
        import io, json, tempfile
        from waydroid_slack_mcp import server
        from pathlib import Path

        packet = {
            "profile": {
                "mode": "channel",
                "auto_open": True,
                "channel_id": "C12345678",
                "anchor_ts": "1700000000.000001",
            }
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(server, "STATE", Path(tmp)),
            patch.object(server, "Channel") as factory,
            patch("sys.argv", ["server.py", "--locate-anchor"]),
            patch("sys.stdin", io.StringIO(json.dumps(packet))),
        ):
            a = factory.return_value
            a.issue = "parent_not_visible"
            a.resolve_parent.side_effect = ValueError("sensitive example")
            with self.assertRaises(SystemExit) as ex:
                server.main()
            a.hide_keyboard.assert_called_once()
            self.assertEqual(
                json.loads(str(ex.exception)),
                {"status": "unavailable", "reason": "parent_not_visible"},
            )

    def test_main_delayed_exact(self):
        a = self.a
        a.req = {"text": "long body", "files": []}
        latest = tc.ChannelTests.page(self, "long body")
        a.view = Mock(side_effect=[self.page, latest])
        self.assertIs(a.reveal_long_message(self.page, False), latest)
        a.tap.assert_not_called()
        a.adb.assert_not_called()

    def test_latest_control_only(self):
        a = self.a
        a.req = {"text": "long body", "files": []}
        latest = tc.ChannelTests.page(self, "long body")
        action = n("jump", "Jump to most recent message") | {"clickable": True}
        decoy = n("msg_text", "Jump to most recent message") | {"clickable": True}
        self.page.extend([action, decoy])
        a.view = Mock(side_effect=[self.page, latest])
        self.assertIs(a.reveal_long_message(self.page, False), latest)
        a.tap.assert_called_once_with(action)

    def test_wrong_channel_after_wait(self):
        a = self.a
        a.req = {"text": "long body", "files": []}
        a.view = Mock(return_value=[])
        with self.assertRaises(ValueError):
            a.reveal_long_message(self.page, False)
        a.tap.assert_not_called()

    def test_broadcast_below_parent(self):
        a = self.a
        a.req.update(reply_broadcast=True, files=[])
        latest = tc.ChannelTests.page(self, "answer")
        a.view = lambda: latest if a.adb.call_count >= 2 else self.page
        self.assertIs(a.reveal_long_message(self.page, False), latest)
        self.assertEqual(a.adb.call_count, 2)
        a.tap.assert_not_called()

    def test_missing_broadcast_bounded(self):
        a = self.a
        a.req.update(reply_broadcast=True, files=[])
        a.view = Mock(return_value=self.page)
        with self.assertRaises(ValueError):
            a.reveal_long_message(self.page, False)
        self.assertLessEqual(a.adb.call_count, 14)
        a.tap.assert_not_called()
