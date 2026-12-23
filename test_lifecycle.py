import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from test_core import Fixture
from waydroid_slack_mcp import server
from waydroid_slack_mcp.core import execute, locked


class Receipts(Fixture):
    def send(self):
        return execute(self.req, self.grant, self.root, self.root, self.ui)

    def test_unavailable(self):
        with patch.object(server, "load_grant", return_value=None):
            result = server.dispatch(
                server.CHECK, {"channel_id": "C12345678", "message": "check"}
            )
            self.assertEqual(result["status"], "reconcile_unavailable")

    def test_busy(self):
        with locked(self.root):
            self.assertEqual(self.send()["reason"], "device_busy")

    def test_expired(self):
        self.grant["expires_at"] = 1
        self.assertEqual(self.send()["reason"], "approval_expired")
        self.assertFalse(self.ui.calls)

    def test_receipt(self):
        self.ui.receipt = {
            "message_ts": "1700000001.000001",
            "permalink": "https://test.slack.com/archives/C12345678/p1700000001000001",
        }
        for _ in range(2):
            self.assertEqual(self.send()["permalink"], self.ui.receipt["permalink"])
        self.assertEqual(self.ui.calls.count("tap"), 1)


from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel


class Wake(unittest.TestCase):
    def setUp(self):
        self.a = a = Channel()
        a.req = {"channel_id": "C12345678"}
        a.p = {"team": "T12345678", "channel_id": "C12345678", "auto_open": True}
        a.foreground = Mock(return_value="com.android.launcher3")
        a.adb = Mock()
        a.unlocked = Mock()
        a.view = Mock(return_value=[])
        a.header = Mock()
        a.empty = Mock()

    def test_bring_forward(self):
        self.a.ensure_target()
        self.assertIn("team=T12345678&id=C12345678", self.a.adb.call_args.args[1])
        self.a.header.assert_called()

    def test_no_auth_or_other_app(self):
        for app in (
            "com.android.permissioncontroller",
            "com.android.systemui",
            "com.example.editor",
        ):
            self.a.foreground.return_value = app
            with self.assertRaises(ValueError):
                self.a.ensure_target()
        self.a.adb.assert_not_called()

    def test_preserve_draft(self):
        self.a.foreground.return_value = "com.Slack"
        self.a.empty.side_effect = ValueError()
        with self.assertRaises(ValueError):
            self.a.ensure_target()
        self.a.adb.assert_not_called()

    def test_no_implicit_navigation(self):
        self.a.p.pop("auto_open")
        self.a.ensure_target()
        self.a.adb.assert_not_called()

    def test_health_background(self):
        self.a.connect = Mock()
        result = self.a.health()
        self.assertEqual(result["reason"], "slack_background")
        self.a.adb.assert_not_called()


class Bootstrap(unittest.TestCase):
    def test_offline_doctor(self):
        from waydroid_slack_mcp import runtime_support as rt

        with patch("shutil.which", return_value=None), patch("subprocess.run") as run:
            self.assertIn("waydroid", rt.doctor()["missing"])
            run.assert_not_called()

    def test_units(self):
        from waydroid_slack_mcp import runtime_support as rt

        units = rt.units()
        self.assertIn("--backend=headless", units["slack-mcp-display.service"])
        self.assertIn("WAYLAND_DISPLAY=wayland-mcp", units["slack-mcp-session.service"])
        self.assertNotIn("sudo", "".join(units.values()))

    def test_active_session_not_replaced(self):
        from waydroid_slack_mcp import runtime_support as rt

        run = Mock(return_value="Session: RUNNING")
        rt.ensure_session(run)
        run.assert_called_once_with("waydroid", "status")


class Timing(Fixture):
    def test_timings(self):
        result = execute(self.req, self.grant, self.root, self.root, self.ui)
        self.assertEqual(set(result["timing_ms"]), {"prepare", "submit", "verify"})

    @patch("time.sleep")
    def test_overlay(self, sleep):
        a = Channel()
        a.adb = Mock(
            side_effect=[
                "Window #0 ClipboardOverlay",
                "Window #0 com.Slack",
                "Window #0 com.Slack",
            ]
        )
        a.wait_clipboard()
        self.assertLess(sum(x.args[0] for x in sleep.call_args_list), 2)
        a.adb = Mock(return_value="Window #0 clipboardoverlay")
        with self.assertRaises(ValueError):
            a.wait_clipboard()


class Extras(unittest.TestCase):
    base: ClassVar = {"channel_id": "C12345678", "message": "review"}
    url = "https://test.slack.com/archives/C12345678/p1700000000000001"

    def test_permalink(self):
        args = self.base | {"permalink": self.url}
        self.assertEqual(
            server.normalize(server.SEND, args)["thread_ts"], "1700000000.000001"
        )
        self.assertEqual(
            server.normalize(server.EDIT, self.base | {"edit_permalink": self.url})[
                "ts"
            ],
            "1700000000.000001",
        )
        for bad in (
            self.url.replace("C1", "C2"),
            self.url + "?thread_ts=123",
            self.url.replace(".slack.com", ".slack.com.invalid"),
        ):
            with self.assertRaises(ValueError):
                server.normalize(server.SEND, self.base | {"permalink": bad})

    def test_multi(self):
        from waydroid_slack_mcp.core import attachments

        files = ["one.pdf", "two.md", "three.txt", "four.png"]
        with tempfile.TemporaryDirectory() as tmp:
            for name in files:
                (Path(tmp) / name).write_bytes(b"test")
            self.assertEqual(list(attachments(Path(tmp), files)), files)
            self.assertEqual(
                server.normalize(server.SEND, self.base | {"files": files})["files"],
                files,
            )
            with self.assertRaises(ValueError):
                server.normalize(server.SEND, self.base | {"files": files[:1] * 2})
        self.assertEqual(
            Channel().chips(
                [{"text": "File, one.pdf, pdf"}, {"text": "Remove one.pdf"}]
            ),
            ["one.pdf"],
        )


class Actions(unittest.TestCase):
    def test_expiry_at_tap(self):
        a = Channel()
        a.ready = Mock(return_value={"ref": "a"})
        a.tap = Mock()
        a.deadline = 1
        with self.assertRaises(ValueError):
            a.submit()
        a.tap.assert_not_called()

    def test_rich_edit(self):
        args = {
            "channel_id": "C12345678",
            "ts": "1700000000.000001",
            "message": "<https://example.org|Example>",
            "native": True,
        }
        self.assertEqual(
            server.normalize(server.EDIT, args), server.normalize(server.CHECK, args)
        )
        with self.assertRaises(ValueError):
            server.normalize(server.EDIT, args | {"files": ["a.html"]})

    def test_reaction(self):
        args = {"channel_id": "C12345678", "ts": "1700000000.000001", "emoji": "thanks"}
        req = server.normalize("slack_add_reaction", args)
        self.assertEqual(req, server.normalize(server.CHECK, args))
        a = Channel()
        a.req = req
        a.size = (780, 838)
        row = {
            "text": "thanks emoji, 2 reactions",
            "rect": {"x": 20, "y": 20, "width": 24, "height": 28},
            "clickable": True,
            "selected": False,
        }
        self.assertEqual(a.reaction_chip(row, False), row)
        for bad in (
            row | {"selected": True},
            row | {"selected": None},
            row | {"text": "other emoji, 2 reactions"},
        ):
            with self.assertRaises(ValueError):
                a.reaction_chip(bad, False)


class ComposeEdit(unittest.TestCase):
    def test_compose_edit(self):
        a = Channel()
        a.req = server.normalize(
            server.EDIT,
            {
                "channel_id": "C12345678",
                "ts": "1700000000.000001",
                "message": "<https://example.org|Example>",
                "native": True,
            },
        )
        a.p = {"replace_plain": True}
        a.editor = Mock(return_value={"focused": True})
        a.view = Mock(return_value=[])
        a.insert_link = Mock()
        a.delete_space = Mock()
        a.compose()
        a.insert_link.assert_called_once_with(
            "Example", "https://example.org", "Example "
        )
        a.p = {}
        with self.assertRaises(ValueError):
            a.compose()


class History(unittest.TestCase):
    def test_history_is_not_a_draft(self):
        from waydroid_slack_mcp.android import walk

        history = {
            "identifier": "com.Slack:id/message_layout",
            "children": [
                {
                    "identifier": "com.Slack:id/file_preview_view",
                    "text": "File, previous.html, html",
                }
            ],
        }
        u = list(walk([history]))
        self.assertEqual(Channel().chips(u), [])
        self.assertEqual(
            Channel().chips(
                u + [{"text": "File, new.pdf, pdf"}, {"text": "Remove new.pdf"}]
            ),
            ["new.pdf"],
        )


class Cold(unittest.TestCase):
    @patch("time.sleep")
    def test_boot(self, sleep):
        a = Channel()
        a.serial = "192.168.1.2:5555"
        a.adb = Mock(side_effect=["0", "1"])
        with patch(
            "waydroid_slack_mcp.android.command",
            side_effect=[
                a.serial + "\toffline",
                a.serial + "\tdevice",
                a.serial + "\tdevice",
            ],
        ):
            a.await_boot()
        self.assertEqual(a.adb.call_count, 2)
        with patch(
            "waydroid_slack_mcp.android.command",
            return_value=a.serial + "\tunauthorized",
        ) as cmd:
            with self.assertRaises(ValueError):
                a.await_boot()
            cmd.assert_called_once()


class Pager(unittest.TestCase):
    def test_hidden_destination_only(self):
        a = Channel()
        a.p = {"channel": "my_test"}
        a.size = (780, 838)
        a.adb = Mock()
        a.foreground = Mock(return_value="com.Slack")
        a.unlocked = Mock()
        nodes = [
            {
                "identifier": "com.Slack:id/view_pager",
                "rect": {"width": 780, "height": 838},
            },
            {"identifier": "com.Slack:id/home_index_nav_home_shroud"},
            {"text": "my_\u200btest", "rect": {"x": 888, "y": 42}},
        ]
        self.assertFalse(a.reveal_target(nodes[:-1]))
        a.adb.assert_not_called()
        self.assertTrue(a.reveal_target(nodes))
        a.adb.assert_called_once()


class FirstReaction(unittest.TestCase):
    def test_quick(self):
        a = Channel()
        a.req = {"emoji": "white_check_mark"}
        a.p = {
            "first_reaction": True,
            "private": True,
            "author": "Me",
            "anchor_author": "Me",
        }
        a.size = (780, 838)
        row = {"children": []}
        bar = {
            "identifier": "com.Slack:id/toolbar_compose",
            "children": [{"text": "1 member • 3 tabs"}],
        }
        a.allow_first([bar], row)
        with self.assertRaises(ValueError):
            a.allow_first([bar], {"children": [{"text": "eyes emoji, 1 reaction"}]})
        bar["children"][0]["text"] = "2 members • 3 tabs"
        with self.assertRaises(ValueError):
            a.allow_first([bar], row)


class Split(unittest.TestCase):
    def test_unique(self):
        from test_channel import n

        a = Channel()
        a.req = {"files": ["a.txt", "b.txt"], "text": "body"}
        row = n(
            "message_layout",
            children=[n("msg_text", "body"), n("snippet_preview_view")],
        )
        second = n("message_layout", children=[n("snippet_preview_view")])
        info = n("msg_details_footer_thread_info_label", "1 reply")
        rs = n(
            "replies_list",
            children=[n("message_details_layout", children=[info]), row, second],
        )
        self.assertEqual(a.single_reply_rows(rs), [row, second])
        info["text"] = "2 replies"
        with self.assertRaises(ValueError):
            a.single_reply_rows(rs)
        info["text"] = "1 reply"
        second["children"].append(n("msg_text", "unrelated"))
        with self.assertRaises(ValueError):
            a.single_reply_rows(rs)


class Transport(unittest.TestCase):
    ip = "192.168.240.9"
    serial = ip + ":5555"
    status = (
        "Session: RUNNING\nContainer: RUNNING\nIP address: "
        + ip
        + "\nWayland display: wayland-mcp\n"
    )

    def setUp(self):
        self.ui = Channel()
        self.ui.reserve_repair = Mock()
        self.ui.unlocked = Mock()
        self.ui.adb = Mock(return_value="1")
        self.state = ""
        self.failed = True
        self.stops = 0
        self.calls = []
        self.profile = {"recover": self.serial, "boot": True, "repair": True}
        self.enterContext(patch("time.sleep"))
        self.enterContext(patch(Channel.__module__ + ".command", self.run_cmd))

    def run_cmd(self, *cmd):
        self.calls.append(cmd)
        if cmd == ("waydroid", "status"):
            return self.status
        if cmd == ("adb", "devices"):
            return self.serial + "\t" + self.state if self.state else ""
        if cmd == ("adb", "connect", self.serial):
            attempts = self.calls.count(cmd)
            if getattr(self, "recover_at", 0) == attempts:
                self.state = "device"
                return "connected"
            if hasattr(self, "error"):
                raise self.error
            return getattr(self, "result", "No route to host")
        if cmd[:2] == ("ip", "route"):
            return self.ip + " dev waydroid0 src 192.168.240.1"
        if cmd[:3] == ("ip", "-j", "neigh"):
            import json

            return json.dumps(
                [{"dst": self.ip, "state": ["FAILED" if self.failed else "STALE"]}]
            )
        if cmd[:3] == ("systemctl", "--user", "is-active"):
            return "active"
        if cmd == ("waydroid", "session", "stop"):
            self.stops += 1
            self.status = "Session: STOPPED"
            return ""
        if cmd[:3] == ("systemctl", "--user", "restart"):
            self.status = (
                Transport.status.replace(self.ip, "192.168.240.8")
                if hasattr(self, "changed")
                else Transport.status
            )
            self.state = "" if hasattr(self, "recover_at") else "device"
            return ""
        raise AssertionError(cmd)

    def test_health_only_observes(self):
        self.assertEqual(self.ui.health()["reason"], "waydroid_link_failed")
        self.assertEqual([c[0] for c in self.calls], ["waydroid", "adb", "ip"])

    def test_rebuild_once(self):
        self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 1)
        self.ui.unlocked.assert_called_once()

    def test_no_rebuild_without_evidence(self):
        for state, failed, enabled in [
            ("unauthorized", True, True),
            ("offline", False, True),
            ("", True, False),
        ]:
            self.state, self.failed = state, failed
            with self.assertRaises(ValueError):
                self.ui.connect(**(self.profile | {"repair": enabled}))
            self.assertEqual(self.stops, 0)

    def test_never_restart_other_session(self):
        self.status = self.status.replace("wayland-mcp", "wayland-user")
        with self.assertRaises(ValueError):
            self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 0)

    def test_no_route_nonzero(self):
        import subprocess

        self.error = subprocess.CalledProcessError(
            1, ["adb"], output=b"No route to host"
        )
        self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 1)

    def test_stale_failure_not_enough(self):
        for result in ("failed to authenticate", "Connection refused", "connected"):
            self.result = result
            with self.assertRaises(ValueError):
                self.ui.connect(**self.profile)
            self.assertEqual(self.stops, 0)

    def test_wrong_ip_after_restart(self):
        self.changed = True
        with self.assertRaises(ValueError):
            self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 1)
        self.ui.unlocked.assert_not_called()

    def test_reconcile_never_rebuilds(self):
        p = {
            "channel_id": "C12345678",
            "repair_session": True,
            "start_session": True,
            "reconnect_serial": self.serial,
        }
        with self.assertRaises(ValueError):
            self.ui.reconcile({"channel_id": p["channel_id"]}, p)
        self.assertEqual(self.stops, 0)

    def test_transient_loss(self):
        self.recover_at = 2
        self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 0)

    def test_delayed_adb(self):
        self.recover_at = 4
        self.ui.connect(**self.profile)
        self.assertEqual(self.stops, 1)
        self.ui.reserve_repair.assert_called_once()

    def test_wrong_serial_already_online(self):
        self.state = "device"
        with self.assertRaises(ValueError):
            self.ui.connect(**(self.profile | {"recover": "192.168.240.3:5555"}))
        self.ui.unlocked.assert_not_called()


class RecoveryLedger(Fixture):
    def test_repair_requires_matching_completion(self):
        self.grant["profile"] = {"repair_session":True}
        def prepare(*args):
            self.ui.reserve_repair()
            self.ui.calls.append("rebuild")
            return False
        self.ui.prepare = prepare
        for case in ("empty","both_empty","mismatch","symlink","stamped","legacy"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                state=Path(tmp)
                self.ui.calls.clear()
                expected="a"*64
                pending=state/"other.pending"
                done=state/"other.done"
                pending.write_text({"legacy":expected,"both_empty":""}.get(case,expected+":1700000000123456"))
                if case=="symlink":
                    unrelated=state/"unrelated"
                    unrelated.write_text(expected)
                    done.symlink_to(unrelated)
                else:
                    done.write_text({"empty":"","both_empty":"","mismatch":"b"*64}.get(case,expected))
                result=execute(self.req,self.grant,self.root,state,self.ui)
                if case in ("stamped","legacy"):
                    self.assertEqual(self.ui.calls,["rebuild"])
                else:
                    self.assertEqual(result["reason"],"recovery_pending")
                    self.assertEqual(self.ui.calls,[])
                    self.assertFalse(list(state.glob("*.repair")))

    def test_unresolved_and_repeat(self):
        self.grant["profile"] = {"repair_session": True}

        def prepare(*args):
            self.ui.reserve_repair()
            self.ui.calls.append("rebuild")
            return False

        self.ui.prepare = prepare

        def run():
            return execute(self.req, self.grant, self.root, self.root, self.ui)

        (self.root / "other.pending").write_text("x")
        self.assertEqual(run()["reason"], "recovery_pending")
        (self.root / "other.done").write_text("x")
        run()
        run()
        self.assertEqual(self.ui.calls, ["rebuild"])

class LastFrameExpiry(unittest.TestCase):
    def test_expiry_during_button_refresh(self):
        from waydroid_slack_mcp.pins import PinChannel
        for kind in ("send", "edit", "reaction", "pin", "schedule"):
            with self.subTest(kind=kind), patch("time.time",return_value=1700000000) as clock, patch("time.sleep"):
                d = PinChannel() if kind=="pin" else Channel()
                d.deadline = 1700000001
                button = {"ref":"@e1","text":kind}
                d.ready = d.action = Mock(return_value=button)
                d.view = Mock(return_value=[])
                d.unlocked = Mock()
                d.foreground = Mock(return_value="com.Slack")
                clicks = []
                def cli(*args):
                    if args==("dump","ui"):
                        clock.return_value=d.deadline
                        return {"elements":[button]}
                    clicks.append(args)
                d.cli=cli
                with self.assertRaises(ValueError):
                    if kind=="schedule":
                        from waydroid_slack_mcp.scheduling import schedule
                        schedule(d,1700006400,d.deadline)
                    else:
                        d.submit()
                self.assertEqual(clicks,[])
                d.tap(button)
                self.assertEqual(clicks,[("io","tap","@e1")])

class FinalRefreshLedger(Fixture):
    def test_unissued_gesture_does_not_block_recovery(self):
        from waydroid_slack_mcp.core import digest
        from waydroid_slack_mcp.pins import PinChannel
        for kind in ("send","pin","schedule"):
            for expired in (True,False):
                with self.subTest(kind=kind,expired=expired), tempfile.TemporaryDirectory() as root, \
                     patch("time.time",return_value=1700000000) as clock:
                    state = Path(root)
                    req = dict(self.req,files=[])
                    req.pop("thread_ts")
                    if kind=="schedule":
                        req["post_at"]=1700006400
                    if kind=="pin":
                        req.update(ts="1700000000.123456", pinned=True)
                    grant = dict(self.grant,expires_at=1700000001,digest=digest(req,{}))
                    d = PinChannel() if kind=="pin" else Channel()
                    d.prepare = Mock(return_value=True)
                    d.view = Mock(return_value=[])
                    d.ready = d.action = Mock(return_value={"ref":"@e1"})
                    def refresh(*args):
                        if expired:
                            clock.return_value=grant["expires_at"]
                        return "@e1"
                    d.check_tap_target = Mock(side_effect=refresh)
                    d._dispatch_tap = Mock(side_effect=TimeoutError())
                    def run():
                        return execute(req,grant,self.root,state,d)
                    result=run()
                    if expired:
                        d._dispatch_tap.assert_not_called()
                        self.assertEqual(result["status"],"not_submitted")
                        self.assertFalse(list(state.glob("*.pending")))
                    else:
                        self.assertEqual(result["status"],"schedule_unknown" if kind=="schedule" else "unknown")
                        self.assertTrue(list(state.glob("*.pending")))
                        self.assertEqual(run()["status"],result["status"])
                        d._dispatch_tap.assert_called_once()

    def test_expiry_after_schedule_long_press_retains_reservation(self):
        from waydroid_slack_mcp.android import guarded_tap
        from waydroid_slack_mcp.core import digest
        req = dict(self.req,files=[],post_at=1700006400)
        req.pop("thread_ts")
        grant = dict(self.grant,expires_at=1700000001,digest=digest(req,{}))
        d = Channel()
        d.prepare = Mock(return_value=True)
        d._dispatch_tap = Mock()
        with patch("time.time",return_value=1700000000) as clock:
            def refresh(button, package):
                if button=="confirm":
                    clock.return_value=grant["expires_at"]
                return button
            d.check_tap_target = refresh
            def booking(ui, stamp, deadline, **kwargs):
                guarded_tap(ui,"send",deadline,long=True,first=True)
                guarded_tap(ui,"confirm",deadline)
            with patch("waydroid_slack_mcp.core.schedule",side_effect=booking):
                for _ in range(2):
                    result=execute(req,grant,self.root,self.root,d)
                    self.assertEqual(result["status"],"schedule_unknown")
            self.assertEqual(len(list(self.root.glob("*.pending"))),1)
            d._dispatch_tap.assert_called_once_with("send",True)
