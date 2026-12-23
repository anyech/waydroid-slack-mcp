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

class ReadbackEvidence(unittest.TestCase):
    def setUp(self):
        from waydroid_slack_mcp.android import Channel
        self.enterContext(patch("time.sleep"))
        d=self.d=Channel()
        d.req=dict(text="fixture",files=[])
        d.p=dict(author="Me",anchor_ts="1700000000.000001")
        d.started_us=1700000000000001
        d.header=d.empty=d.thread_context=Mock()
        d.field=Mock(return_value={"text":""})
        d.size=(780,838)
        d.press_parent=Mock()
        d.copy_timestamp=Mock(return_value="1700000000.000002")
        d.observed_url="https://demo.slack.com/archives/C12345678/p1700000000000002"
        d.cleanup=Mock()
        d.latest_controls=Mock(return_value=[])
        self.card=n("message_layout",children=[n("name","Me"),n("msg_text","fixture")])
        self.page=[n("messages_list",children=[self.card])]
        self.empty=[n("messages_list")]

    def test_refresh_between_visible_and_link(self):
        d=self.d
        d.view=Mock(side_effect=[self.page,self.empty,self.page,self.page,self.page])
        self.assertTrue(d.readback())
        d.press_parent.assert_called_once()
        d.copy_timestamp.assert_called_once_with(True)

    def test_absence_and_ambiguity_are_distinct(self):
        from waydroid_slack_mcp.core import verification_detail
        for thread in (False,True):
            for count in (0,2):
                with self.subTest(thread=thread,count=count):
                    d=self.d
                    d.view=Mock(return_value=[n("replies_list" if thread else "messages_list",
                                               children=[self.card]*count)])
                    with self.assertRaises(ValueError):
                        if thread:
                            d.confirm_reply(d.view())
                        else:
                            d.readback()
                    expected=("reply" if thread else "post")+("_ambiguous" if count else "_not_visible")
                    self.assertEqual(verification_detail(d),{"verify_stage":expected})
                    d.press_parent.assert_not_called()
                    d.copy_timestamp.assert_not_called()

    def test_refresh_does_not_continue_after_context_change(self):
        d=self.d
        for attr in ("empty","header"):
            with self.subTest(attr=attr):
                d.view=Mock(side_effect=[self.empty,self.page])
                d.verify_stage="post_link"
                with patch.object(d,attr,side_effect=[None,ValueError("changed")]):
                    with self.assertRaisesRegex(ValueError,"changed"):
                        d.link("fixture")
                d.press_parent.assert_not_called()
                d.copy_timestamp.assert_not_called()

    def test_refresh_does_not_retry_menu_failure(self):
        d=self.d
        d.view=Mock(side_effect=[self.page,self.empty,self.page])
        d.copy_timestamp.side_effect=ValueError("menu")
        with self.assertRaisesRegex(ValueError,"menu"):
            d.readback()
        d.press_parent.assert_called_once()
        d.copy_timestamp.assert_called_once()

    def test_native_display_differences_are_hints_not_receipts(self):
        from waydroid_slack_mcp.core import verification_detail
        d=self.d
        d.p["members"]={"U12345678":{"handle":"alex","name":"Alex Example"}}
        d.req=dict(text="Hi @alex\nOpen report",files=[],
                   native="Hi <@U12345678|alex>\nOpen <https://example.org/test|report>")
        for thread in (True,False):
            for text,hint in (("Hi @Alex Example\nOpen report","mention_display"),
                              ("Hi @alex\nOpen https://example.org/test","link_display"),
                              ("Hi @alex\r\nOpen report","line_endings"),
                              ("Hi @alex\nOpen other",None)):
                with self.subTest(thread=thread,hint=hint):
                    self.card["children"][1]["text"]=text
                    d.view=Mock(return_value=[n("replies_list" if thread else "messages_list",children=[self.card])])
                    with self.assertRaises(ValueError):
                        if thread:
                            d.confirm_reply(d.view())
                        else:
                            d.readback()
                    expected={"verify_stage":("reply" if thread else "post")+"_not_visible"}
                    if hint:
                        expected["display_hint"]=hint
                    self.assertEqual(verification_detail(d),expected)
                    self.assertIsNone(getattr(d,"receipt",None))
                    d.press_parent.assert_not_called()
                    d.copy_timestamp.assert_not_called()

    def test_hint_requires_one_matching_author(self):
        from waydroid_slack_mcp.core import verification_detail
        d=self.d
        d.req=dict(text="Hi\nthere",files=[])
        self.card["children"][1]["text"]="Hi\r\nthere"
        for author,count in (("Me",2),("Other",1)):
            self.card["children"][0]["text"]=author
            d.view=Mock(return_value=[n("replies_list",children=[self.card]*count)])
            with self.assertRaises(ValueError):
                d.confirm_reply(d.view())
            self.assertEqual(verification_detail(d),{"verify_stage":"reply_not_visible"})

    def test_hint_is_allowlisted_and_only_for_absence(self):
        from waydroid_slack_mcp.core import verification_detail
        self.d.verify_stage="post_not_visible"
        self.d.display_hint="private fixture"
        self.assertEqual(verification_detail(self.d),{"verify_stage":"post_not_visible"})
        self.d.display_hint="link_display"
        self.d.verify_stage="reply_link"
        self.assertEqual(verification_detail(self.d),{"verify_stage":"reply_link"})
