import unittest
from unittest.mock import Mock, patch
import test_channel as tc
from waydroid_slack_mcp.android import Channel


class Locate(unittest.TestCase):
    def setUp(self):
        self.f = tc.ChannelTests()
        self.f.setUp()
        self.a = a = self.f.history()
        del a.p["anchor"]
        del a.req["thread_ts"]
        a.req["text"] = "test"
        self.enterContext(patch("time.sleep"))

    def test_history(self):
        a = self.a
        first = self.f.page()
        first[1]["children"][0]["children"][1]["text"] = "Other"
        a.view = lambda: self.f.page("question") if a.adb.called else first
        a.attest()
        a.link.assert_called_once_with("question")
        self.assertEqual(a.p["anchor"], "question")

    def test_old_timestamp(self):
        a = self.a
        a.view = lambda: self.f.page()
        a.link.return_value = "1700000000.100000"
        with self.assertRaises(ValueError):
            a.attest()
        a.adb.assert_called_once()

    def test_hidden_author(self):
        a = self.a
        page = self.f.page()
        page[1]["children"][0]["children"][1]["rect"]["y"] = -50
        a.view = lambda: page
        with self.assertRaises(ValueError):
            a.attest()
        a.link.assert_not_called()

    def test_busy(self):
        a = self.a
        a.view = lambda: self.f.page(draft="mine")
        with self.assertRaises(ValueError):
            a.attest()
        a.link.assert_not_called()
        a.adb.assert_not_called()


class Candidates(unittest.TestCase):
    def setUp(self):
        a = self.a = Channel()
        a.req = {}
        a.size = (780, 838)
        a.p = {}
        a.solo_channel = Mock(return_value=True)
        a.header = a.empty = Mock()
        a.view = Mock(return_value=[])
        a.field = Mock(side_effect=lambda u: {"text": self.text, "focused": True})
        self.text = ""
        a.fill = Mock(side_effect=lambda s: setattr(self, "text", s))
        a.tap = Mock()
        a.submit = Mock()

        def query(handle):
            self.text = "@" + handle
            return "Alex"

        a.probe_name = Mock(side_effect=query)

    def test_clean(self):
        a = self.a
        result = a.calibrate({"U12345678": "alex"})
        self.assertEqual(result["U12345678"], {"name": "Alex", "handle": "alex"})
        self.assertEqual(self.text, "")
        a.submit.assert_not_called()
        a.tap.assert_not_called()

    def test_preserve(self):
        a = self.a

        def race(handle):
            self.text = "unrelated"
            raise ValueError()

        a.probe_name.side_effect = race
        with self.assertRaises(ValueError):
            a.calibrate({"U12345678": "alex"})
        a.fill.assert_not_called()

    def test_no_group(self):
        self.a.solo_channel.return_value = False
        with self.assertRaises(ValueError):
            self.a.calibrate({"U12345678": "alex"})
        self.a.probe_name.assert_not_called()

    def test_ambiguous(self):
        n = tc.n
        row = n(
            "sk_list_user_view",
            children=[n("text_primary", "Alex"), n("text_secondary", "alex")],
        ) | {"clickable": True}
        self.assertIs(self.a.candidate([row], None, "alex"), row)
        with self.assertRaises(ValueError):
            self.a.candidate([row, row], None, "alex")
        with self.assertRaises(ValueError):
            self.a.candidate([row], "A different person", "alex")

    def test_probe_failure_cleanup(self):
        def missing(handle):
            self.text = "@" + handle
            raise ValueError()

        self.a.probe_name.side_effect = missing
        with self.assertRaises(ValueError):
            self.a.calibrate({"U12345678": "alex"})
        self.assertEqual(self.text, "")
        self.a.submit.assert_not_called()


class Operator(unittest.TestCase):
    def test_cli(self):
        import io, json, tempfile
        from waydroid_slack_mcp import server
        from pathlib import Path

        packet = {
            "profile": {
                "mode": "channel",
                "private": True,
                "channel_id": "C12345678",
                "auto_open": True,
                "anchor_ts": "1700000000.000001",
            },
            "allow_temporary_input": True,
            "handles": {"U12345678": "alex"},
        }
        for arg in ("--calibrate-members", "--locate-anchor"):
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.object(server, "STATE", Path(tmp)),
                patch.object(server, "Channel") as factory,
                patch("sys.argv", ["server.py", arg]),
                patch("sys.stdin", io.StringIO(json.dumps(packet))),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                device = factory.return_value
                device.observed_url = "test"
                device.calibrate.return_value = {
                    "U12345678": {"name": "Alex", "handle": "alex"}
                }
                server.main()
                result = json.loads(out.getvalue())
                self.assertNotIn("anchor", result)
                self.assertEqual("members" in result, arg == "--calibrate-members")
                device.resolve_parent.assert_called_once()
                device.submit.assert_not_called()
                device.prepare.assert_not_called()
                device.ensure_target.assert_not_called()

    def test_witness_before_connect(self):
        target = "1700000000.000001"
        for stamp in (None, "broken", target, 123):
            for extra in ({}, {"thread_ts": target}):
                a = Channel()
                a.connect = Mock(side_effect=AssertionError("device touched"))
                p = dict(channel_id="C12345678", author="Me", anchor_author="Peer",
                         anchor_ts=target, auto_open=True, witness_ts=stamp)
                with self.assertRaises(ValueError):
                    a.bind(dict(channel_id=p["channel_id"], **extra), p)
                self.assertEqual(a.issue, "witness_ts_required")
                a.connect.assert_not_called()

    def test_witness_not_visible_cli(self):
        import io, json, tempfile
        from pathlib import Path
        from waydroid_slack_mcp import server

        packet = {"profile": dict(mode="channel", channel_id="C12345678",
                  auto_open=True, author="Me", anchor_author="Peer",
                  anchor_ts="1700000000.000001", witness_ts="1700000000.000002")}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(server, "STATE", Path(tmp)),
            patch.object(server, "Channel") as factory,
            patch("sys.argv", ["server.py", "--locate-anchor"]),
            patch("sys.stdin", io.StringIO(json.dumps(packet))),
            self.assertRaises(SystemExit) as exit_info,
        ):
            a = factory.return_value
            a.issue = "witness_not_visible"
            a.resolve_parent.side_effect = ValueError("private text")
            server.main()
        self.assertEqual(json.loads(exit_info.exception.code),
                         {"status": "unavailable", "reason": "witness_not_visible"})


class SearchReply(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.req = dict(channel_id="C12345678", thread_ts="1700000000.000001")
        self.ui.p = dict(channel_id="C12345678", anchor_ts=self.ui.req["thread_ts"],
                         host="example.slack.com", channel="demo", author="Me",
                         anchor_author="Other", auto_open=True, search_workspace="Example")
        self.ui.view = Mock(return_value=[tc.n("nav_search_text_input")])
        self.route = self.enterContext(patch("waydroid_slack_mcp.reader.verified_channel_details"))
        self.route.return_value = {"channel_id": "C12345678"}
        self.ui.wait_clipboard = Mock()

    def test_pinned_target(self):
        self.ui.search_reply_channel()
        self.route.assert_called_once_with(self.ui, {"workspace":"Example", "channel":"demo"},
                                           "https://example.slack.com/archives/C12345678",
                                           from_search=True)

    def test_wrong_thread_or_mode(self):
        for extra in ({"thread_ts":"1700000000.000002"}, {"stage_draft": True},
                      {"ts":"1700000000.000001"}, {"thread_ts":None}):
            self.ui.req = dict(channel_id="C12345678", thread_ts="1700000000.000001") | extra
            with self.assertRaises(ValueError):
                self.ui.search_reply_channel()
        self.route.assert_not_called()

    def test_mismatch_before_composition(self):
        self.route.return_value = {"channel_id": "C99999999"}
        self.ui.bind = Mock()
        self.ui.hide_keyboard = self.ui.header = self.ui.empty = Mock()
        self.ui.foreground = Mock(return_value="com.Slack")
        self.ui.attest = Mock(side_effect=AssertionError("must not compose"))
        with self.assertRaises(ValueError):
            self.ui.prepare(self.ui.req, self.ui.p, {})
        self.ui.attest.assert_not_called()

    def test_no_approval_no_search(self):
        from waydroid_slack_mcp import server
        with patch.object(server, "load_grant", return_value=None):
            result = server.dispatch(server.SEND, dict(channel_id="C12345678",
                thread_ts="1700000000.000001", message="sample"))
        self.assertEqual(result["reason"], "approval_required")
        self.route.assert_not_called()
