import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from waydroid_slack_mcp import core
from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.scheduling import plan, schedule

NOW = 1797829664
AT = 1797829980
REQ = dict(channel_id="C12345678", text="demo", files=[], post_at=AT)


class Schedule(unittest.TestCase):
    def test_time(self):
        self.assertEqual(plan(AT, NOW), ("9", 13, "9:13 PM"))
        for value in (NOW, AT + 1, AT + 86400, True):
            with self.assertRaises(ValueError):
                plan(value, NOW)

    def test_grant(self):
        self.assertNotEqual(core.digest(REQ, {}), core.digest(REQ | {"post_at": AT+60}, {}))
        self.assertNotEqual(core.digest(REQ, {}), core.digest({k:v for k,v in REQ.items() if k!="post_at"}, {}))

    @patch("time.time", return_value=NOW)
    def test_once(self, clock):
        for failure in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                grant = dict(id="one", digest=core.digest(REQ, {}), profile={})
                ui = Mock()
                def attempt(*args):
                    self.assertTrue(list(root.glob("*.pending")))
                    if failure:
                        raise TimeoutError()
                    return True
                with patch("waydroid_slack_mcp.core.schedule", side_effect=attempt) as sched:
                    for _ in range(2):
                        result = core.execute(REQ, grant, root, root, ui)
                        self.assertEqual(result["status"], "schedule_unknown" if failure else "scheduled")
                    sched.assert_called_once()
                    ui.submit.assert_not_called()

    @patch("time.time", return_value=NOW)
    def test_long_press_only(self, clock):
        ui = Mock(spec=Channel)
        ui.adb.return_value = str(NOW)
        ui.view.return_value = []
        with self.assertRaises(ValueError):
            schedule(ui, AT, None)
        ui.tap.assert_called_once_with(ui.ready.return_value, True)

    @patch("time.sleep")
    @patch("time.time", return_value=NOW)
    def test_sheet(self, clock, sleep):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        def node(text, x=0, y=0):
            return {"text": text, "rect": {"x":x,"y":y,"width":20,"height":20}}
        for shown in ("9:13 PM","9:15 PM"):
            ui = Mock(spec=Channel)
            ui.visible.return_value = True
            confirm = node("Schedule message",y=730)
            dial = [node("Select time"), node("Select minutes"), node("0 minutes",522,282),
                    node("15 minutes",636,396), node("20 minutes",620,450), node("OK")]
            ui.view.side_effect = [
                [node(ZONE_LABEL), node("Schedule message"), node("Custom time")],
                [node(ZONE_LABEL), node("Today"), node("10:00 PM")],
                [node("Select time"), node("Select hour"), node("PM")],
                [node("9 o'clock")], dial, dial, dial,
                [node(ZONE_LABEL), node("Today"), node(shown,y=600),node("Schedule message"),confirm],
                [node("Your message will be sent today at 9:13 PM. See all scheduled messages")],
            ]
            if shown=="9:13 PM":
                self.assertTrue(schedule(ui, AT, None))
                self.assertEqual(ui.tap.call_args.args, (confirm,))
            else:
                with self.assertRaises(ValueError):
                    schedule(ui, AT, None)
                self.assertNotIn((confirm,), [c.args for c in ui.tap.call_args_list])

class Delivery(unittest.TestCase):
    def test_delivery_not_booking(self):
        with tempfile.TemporaryDirectory() as tmp, patch("time.time", return_value=NOW) as clock:
            root = Path(tmp)
            grant = dict(id="one", digest=core.digest(REQ, {}), profile={"mode":"channel"})
            ui = Mock()
            with patch("waydroid_slack_mcp.core.schedule", return_value=True):
                self.assertEqual(core.execute(REQ, grant, root, root, ui)["status"], "scheduled")
            def check():
                return core.reconcile(REQ, grant, root, root, ui)
            self.assertEqual(check()["reason"], "not_due")
            ui.reconcile.assert_not_called()
            clock.return_value = AT + 10
            ui.reconcile.return_value = True
            for ts in (AT-1, AT+1):
                ui.receipt = dict(message_ts=f"{ts}.048579", permalink=f"https://demo.slack.com/archives/C12345678/p{ts}048579")
                result = check()
                self.assertEqual(result["status"], "unknown" if ts < AT else "confirmed")
            self.assertEqual(result["delay_us"], 1048579)
            self.assertTrue(check()["replayed"])
            self.assertEqual(ui.reconcile.call_count, 2)
            ui.submit.assert_not_called()

class SelfSchedule(unittest.TestCase):
    def test_self_only(self):
        from waydroid_slack_mcp import server as s
        from waydroid_slack_mcp.android import SelfDM
        args = dict(channel_id="D12345678", message="demo", post_at=AT)
        def dispatch(name, mode):
            with patch.object(s, "load_grant", return_value={"profile":{"mode":mode}}), \
                 patch.object(s, "execute") as send, patch.object(s, "reconcile") as check:
                result = s.dispatch(name, args)
                if mode != "self_dm":
                    send.assert_not_called()
                    check.assert_not_called()
                    self.assertEqual(result["reason"], "uncalibrated_target")
                else:
                    call = send if name == s.SCHEDULE else check
                    call.assert_called_once()
                    self.assertIs(type(call.call_args.args[-1]), SelfDM)
                    self.assertEqual(call.call_args.args[0], REQ | {"channel_id":args["channel_id"]})
        with patch.dict(s.schemas, {s.SCHEDULE:s.SCHEDULE_SCHEMA}), patch.object(s,"SCHEDULES",True):
            for name in (s.SCHEDULE, s.CHECK):
                dispatch(name, "channel")
                dispatch(name, "self_dm")

class DeliveryBoundary(unittest.TestCase):
    def test_exact_due_instant(self):
        with tempfile.TemporaryDirectory() as tmp, patch("time.time", return_value=NOW) as clock:
            root = Path(tmp)
            grant = dict(id="boundary", digest=core.digest(REQ, {}), profile={"mode":"channel"})
            ui = Channel()
            ui.p = {"anchor_ts": f"{NOW}.000000"}
            with patch.object(ui, "prepare", return_value=True), patch.object(core, "schedule", return_value=True):
                self.assertEqual(core.execute(REQ, grant, root, root, ui)["status"], "scheduled")
            clock.return_value = AT + 5
            def readback(*args):
                ui.fresh(ts)
                ui.receipt = dict(message_ts=ts, permalink="https://demo.slack.com/archives/C12345678/p"+ts.replace(".", ""))
                return True
            with patch.object(ui, "reconcile", side_effect=readback):
                ts = f"{AT-1}.999999"
                self.assertEqual(core.reconcile(REQ, grant, root, root, ui)["status"], "unknown")
                ts = f"{AT}.000000"
                result = core.reconcile(REQ, grant, root, root, ui)
                self.assertEqual(result["status"], "confirmed")
                self.assertEqual(result["delay_us"], 0)

class ScheduleZones(unittest.TestCase):
    def test_same_instant_and_local_date(self):
        for zone, display in (("America/New_York","12:13 AM"), ("America/Chicago","11:13 PM"),
                              ("America/Denver","10:13 PM"), ("America/Los_Angeles","9:13 PM")):
            self.assertEqual(plan(AT,NOW,zone)[2],display)
        with self.assertRaises(ValueError):
            plan(AT,NOW-1200,"America/New_York")
        self.assertEqual(plan(AT,NOW-1200)[2],"9:13 PM")

    def test_eastern_fall_back(self):
        from datetime import datetime
        for offset in ("-04:00","-05:00"):
            stamp = int(datetime.fromisoformat("2026-11-01T01:30:00"+offset).timestamp())
            with self.assertRaises(ValueError):
                plan(stamp,stamp-600,"America/New_York")

    @patch("time.time", return_value=NOW)
    def test_unsupported_zone_before_prepare(self, clock):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ui = Mock()
            grant = dict(id="bad-zone",digest=core.digest(REQ,{}),profile={"schedule_timezone":"EST"})
            result = core.execute(REQ,grant,root,root,ui)
            ui.prepare.assert_not_called()
            self.assertEqual(result["reason"],"unsupported_schedule_time")

    @patch("time.time", return_value=NOW)
    def test_wrong_sheet_zone_stops_before_custom(self, clock):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        ui = Mock(spec=Channel)
        ui.view.return_value = [{"text":text} for text in (ZONE_LABEL,"Schedule message","Custom time")]
        with self.assertRaises(ValueError):
            schedule(ui,AT,None,"America/New_York")
        ui.tap.assert_called_once_with(ui.ready.return_value,True)

    @patch("time.sleep")
    @patch("time.time", return_value=NOW)
    def test_eastern_sheet_and_zone_change(self, clock, sleep):
        def node(text, y=0):
            return dict(text=text,rect=dict(x=0,y=y,width=20,height=20))
        eastern = "All times in Eastern Time (US and Canada)"
        for final in (eastern, "All times in Pacific Time (US and Canada)"):
            ui = Mock(spec=Channel)
            ui.visible.return_value = True
            confirm = node("Schedule message",730)
            dial = [node("Select time"),node("Select minutes"),node("OK")]
            ui.view.side_effect = [
                [node(eastern),node("Schedule message"),node("Custom time")],
                [node(eastern),node("Today"),node("1:00 AM")],
                [node("Select time"),node("Select hour"),node("AM")],
                [node("12 o'clock")],dial,
                [node(final),node("Today"),node("12:13 AM",600),confirm],
                [node("Your message will be sent today at 12:13 AM. See all scheduled messages")],
            ]
            with patch("waydroid_slack_mcp.scheduling.set_minute",return_value=dial):
                if final == eastern:
                    self.assertTrue(schedule(ui,AT,None,"America/New_York"))
                    self.assertEqual(ui.tap.call_args.args,(confirm,))
                else:
                    with self.assertRaises(ValueError):
                        schedule(ui,AT,None,"America/New_York")
                    self.assertNotIn((confirm,),[c.args for c in ui.tap.call_args_list])
