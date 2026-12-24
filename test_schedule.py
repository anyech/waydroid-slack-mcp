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

    def test_calendar_day_not_elapsed_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from waydroid_slack_mcp.scheduling import ZONE_NAMES
        for zone in ZONE_NAMES:
            def stamp(month, day, hour, minute):
                return int(datetime(2026, month, day, hour, minute,
                                    tzinfo=ZoneInfo(zone)).timestamp())
            with self.subTest(zone=zone):
                start = stamp(11, 1, 0, 5)
                late = stamp(11, 1, 23, 55)
                self.assertGreater(late - start, 86400)
                self.assertEqual(plan(late, start, zone), ("11", 55, "11:55 PM"))
                spring = stamp(3, 8, 0, 5)
                midnight = stamp(3, 9, 0, 0)
                self.assertLess(midnight - spring, 86400)
                with self.assertRaises(ValueError):
                    plan(midnight, spring, zone)
                with self.assertRaises(ValueError):
                    plan(stamp(11, 2, 0, 0), late, zone)


class Tomorrow(unittest.TestCase):
    def test_scope(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        def stamp(day, hour):
            return int(datetime(2026, 12, day, hour, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())
        now = stamp(22, 1)
        target = stamp(23, 21)
        with self.assertRaises(ValueError):
            plan(target, now)
        self.assertEqual(plan(target, now, allow_tomorrow=True), ("9", 0, "9:00 PM"))
        for at, start in [(stamp(24, 1), now), (stamp(31, 23)+3600, stamp(31, 22))]:
            with self.assertRaises(ValueError):
                plan(at, start, allow_tomorrow=True)

    @patch("time.time", return_value=NOW)
    def test_calendar_and_final_day(self, clock):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        from datetime import datetime
        from zoneinfo import ZoneInfo
        day = datetime.fromtimestamp(AT+86400, ZoneInfo("America/Los_Angeles"))
        def node(text, y=0):
            return dict(text=text, clickable=True, rect=dict(x=0,y=y,width=20,height=20))
        for final in ("Today","Tomorrow"):
            ui = Mock(spec=Channel)
            ui.visible.return_value = True
            confirm = node("Schedule message",730)
            dial = [node("Select time"), node("Select minutes"), node("OK")]
            ui.view.side_effect = [
                [node(ZONE_LABEL), node("Schedule message"), node("Custom time")],
                [node(ZONE_LABEL), node("Today"), node("10:00 PM")],
                [node("Select date"),node(day.strftime("%A, %B %-d, %Y"))],
                [node("Select date"),node(day.strftime("%b %-d, %Y")),node("OK")],
                [node(ZONE_LABEL),node("Tomorrow"),node("10:00 PM")],
                [node("Select time"),node("Select hour"),node("PM")],
                [node("9 o'clock")],dial,
                [node(ZONE_LABEL),node(final),node("9:13 PM",600),node("Schedule message"),confirm],
                [node("Your message will be sent tomorrow at 9:13 PM. See all scheduled messages")]]
            with patch("waydroid_slack_mcp.scheduling.set_minute",return_value=dial):
                if final == "Tomorrow":
                    self.assertTrue(schedule(ui,AT+86400,None,allow_tomorrow=True))
                    self.assertEqual(ui.tap.call_args.args,(confirm,))
                else:
                    with self.assertRaises(ValueError):
                        schedule(ui,AT+86400,None,allow_tomorrow=True)
                    self.assertNotIn((confirm,),[c.args for c in ui.tap.call_args_list])

    def test_midnight_during_preparation(self):
        ui = Mock(spec=Channel)
        with patch("time.time", side_effect=[NOW, NOW, NOW+14400]):
            with self.assertRaises(ValueError):
                schedule(ui, AT+86400, None, allow_tomorrow=True)
        ui.tap.assert_not_called()

    def test_wrong_calendar_date(self):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        ui = Mock(spec=Channel)
        ui.visible.return_value = True
        def item(text):
            return dict(text=text, clickable=True)
        ui.view.side_effect = [
            [item(ZONE_LABEL), item("Schedule message"), item("Custom time")],
            [item(ZONE_LABEL), item("Today")],
            [item("Select date"), item("Wednesday, December 23, 2026")]]
        with patch("time.time", return_value=NOW), self.assertRaises(ValueError):
            schedule(ui, AT+86400, None, allow_tomorrow=True)
        self.assertEqual(ui.tap.call_count, 3)


class BookingWindow(unittest.TestCase):
    def test_window_expires_while_composing(self):
        with tempfile.TemporaryDirectory() as tmp, patch("time.time", return_value=NOW) as clock:
            root = Path(tmp)
            grant = dict(id="slow-compose", digest=core.digest(REQ, {}), profile={})
            ui = Mock()

            def prepare(*args):
                clock.return_value = AT - 59
                return True

            ui.prepare.side_effect = prepare
            outcome = core.execute(REQ, grant, root, root, ui)
            self.assertEqual(outcome, {"status": "not_submitted",
                                       "reason": "schedule_window_elapsed_check_draft"})
            self.assertFalse(list(root.glob("*.pending")))
            ui.tap.assert_not_called()
            ui.submit.assert_not_called()

    def test_timeout_on_first_long_press_remains_pending(self):
        with tempfile.TemporaryDirectory() as tmp, patch("time.time", return_value=NOW):
            root = Path(tmp)
            grant = dict(id="long-press", digest=core.digest(REQ, {}), profile={})
            ui = Mock()
            ui.tap.side_effect = TimeoutError()
            for _ in range(2):
                self.assertEqual(core.execute(REQ, grant, root, root, ui)["status"], "schedule_unknown")
            ui.tap.assert_called_once_with(ui.ready.return_value, True)
            self.assertEqual(len(list(root.glob("*.pending"))), 1)
            ui.submit.assert_not_called()


class DeliveryIdentity(unittest.TestCase):
    def test_conflicting_links_are_not_delivery_proof(self):
        import json
        ts = f"{AT}.000001"
        base = f"https://demo.slack.com/archives/C12345678/p{AT}000001"
        for replay in (False, True):
            for url in (base.replace("demo.", "wrong."), base.replace("C12345678", "C87654321"),
                        base[:-1]+"2", base+f"?thread_ts={NOW}.000000&cid=C12345678",
                        "not-a-link"):
                with self.subTest(replay=replay, url=url), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    grant = dict(id="identity", digest=core.digest(REQ, {}),
                                 profile={"mode":"channel", "host":"demo.slack.com"})
                    token = core.sha(grant["id"].encode())
                    for suffix in (".pending", ".done"):
                        (root / (token + suffix)).write_text(grant["digest"])
                    receipt = dict(message_ts=ts, permalink=url, digest=grant["digest"])
                    path = root / (token + ".receipt")
                    ui = Mock(receipt=receipt)
                    ui.reconcile.return_value = True
                    if replay:
                        path.write_text(json.dumps(receipt))
                    with patch("time.time", return_value=AT+10):
                        result = core.reconcile(REQ, grant, root, root, ui)
                    self.assertEqual(result["status"], "unknown")
                    self.assertNotIn("permalink", result)
                    self.assertEqual(path.exists(), replay)
                    self.assertEqual(ui.reconcile.call_count, int(not replay))
                    ui.submit.assert_not_called()

class ScheduledReplay(unittest.TestCase):
    def test_replay_requires_consistent_recorded_evidence(self):
        import json
        with tempfile.TemporaryDirectory() as tmp, patch("time.time", return_value=AT+10):
            root = Path(tmp)
            grant = dict(id="delivery", digest=core.digest(REQ, {}),
                         profile={"mode":"channel", "host":"demo.slack.com"})
            token = core.sha(grant["id"].encode())
            for suffix in (".pending",".done"):
                (root / (token+suffix)).write_text(grant["digest"])
            path = root / (token+".receipt")
            ui = Mock(receipt=dict(message_ts=f"{AT}.000001",
                permalink=f"https://demo.slack.com/archives/C12345678/p{AT}000001"))
            ui.reconcile.return_value = True
            def check():
                return core.reconcile(REQ,grant,root,root,ui)
            self.assertEqual(check()["evidence"], "native_ui_reconcile")
            original = json.loads(path.read_text())
            for change in (dict(status="unknown"),dict(post_at=AT+60),dict(delay_us=0),
                           dict(delay_us=True),dict(evidence="native_schedule_banner")):
                with self.subTest(change=change):
                    raw = json.dumps(original | change)
                    path.write_text(raw)
                    result = check()
                    self.assertEqual(result["status"],"unknown")
                    self.assertNotIn("permalink",result)
                    self.assertEqual(path.read_text(),raw)
            path.write_text(json.dumps(original))
            replay = check()
            self.assertTrue(replay["replayed"])
            self.assertNotIn("evidence",replay)
            self.assertEqual(replay["recorded_evidence"],"native_ui_reconcile")
            ui.reconcile.assert_called_once()
            ui.submit.assert_not_called()

class FinalScheduleFrame(unittest.TestCase):
    @patch("time.time", return_value=NOW)
    def test_unchanged_button_requires_unchanged_schedule(self, clock):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        def node(text, y=60):
            return dict(text=text, rect=dict(x=10,y=y,width=180,height=40))
        for case in ("same","day","time","zone","duplicate"):
            with self.subTest(case=case):
                ui = Channel()
                ui.size = (780,838)
                ui.unlocked = ui.header = ui.empty = Mock()
                ui.foreground = Mock(return_value="com.Slack")
                ui.ready = Mock(return_value=node("Send"))
                ui._dispatch_tap = Mock()
                button = dict(node("Schedule message",720),ref="@e17")
                sheet = [node(ZONE_LABEL),node("Today"),node("9:13 PM",600),button]
                final = list(sheet)
                if case=="day":
                    final[1]=node("Tomorrow")
                if case=="time":
                    final[2]=node("9:14 PM",600)
                if case=="zone":
                    final[0]=node("All times in Eastern Time (US and Canada)")
                if case=="duplicate":
                    final.append(node("9:14 PM",650))
                ui.cli = Mock(return_value={"elements":final})
                ui.view = Mock(side_effect=[
                    [node(ZONE_LABEL),node("Schedule message"),node("Custom time")],
                    [node(ZONE_LABEL),node("Today"),node("10:00 PM")],
                    [node("Select time"),node("Select hour"),node("PM")],
                    [node("9 o'clock")],[node("Select time"),node("Select minutes"),node("OK")],
                    sheet,[node("Your message will be sent today at 9:13 PM. See all scheduled messages")]])
                dispatch = ui.tap
                ui.tap = lambda n,*args: dispatch(n) if n is button else None
                with patch("waydroid_slack_mcp.scheduling.set_minute",side_effect=lambda ui,nodes,m:nodes):
                    if case=="same":
                        self.assertTrue(schedule(ui,AT,None))
                        ui._dispatch_tap.assert_called_once_with("@e17",False)
                    else:
                        with self.assertRaises(ValueError):
                            schedule(ui,AT,None)
                        ui._dispatch_tap.assert_not_called()
                self.assertIsNone(getattr(ui,"_schedule_frame",None))

class MonthBoundary(unittest.TestCase):
    @staticmethod
    def stamp(date):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return int(datetime.fromisoformat(date).replace(tzinfo=ZoneInfo("America/Los_Angeles")).timestamp())

    def test_opt_in_and_local_date(self):
        for today, tomorrow in (("2026-12-31","2027-01-01"), ("2028-02-29","2028-03-01"),
                                ("2027-02-28","2027-03-01")):
            now, target = self.stamp(today+"T22:00"), self.stamp(tomorrow+"T09:00")
            with self.assertRaises(ValueError):
                plan(target,now,allow_next_month=True)
            with self.assertRaises(ValueError):
                plan(target+86400,now,allow_tomorrow=True,allow_next_month=True)
            self.assertEqual(plan(target,now,allow_tomorrow=True,allow_next_month=True),
                             ("9",0,"9:00 AM"))

    def test_profile_gate_before_prepare(self):
        now = self.stamp("2026-12-31T22:00")
        req = dict(REQ,post_at=self.stamp("2027-01-01T09:00"))
        for flag in (False,1,True):
            with tempfile.TemporaryDirectory() as tmp, patch("time.time",return_value=now), \
                    patch.object(core,"schedule",return_value=True) as booked:
                ui = Mock()
                grant = dict(id="test",digest=core.digest(req,{}),
                             profile=dict(schedule_tomorrow=True,schedule_next_month=flag))
                result = core.execute(req,grant,Path(tmp),Path(tmp),ui)
                if flag is True:
                    self.assertEqual(result["status"],"scheduled")
                    self.assertIs(booked.call_args.kwargs["allow_next_month"],True)
                else:
                    self.assertEqual(result["reason"],"unsupported_schedule_time")
                    ui.prepare.assert_not_called()

    def test_next_month_once_and_verify_year(self):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        def node(text,y=60):
            return dict(text=text,clickable=True,rect=dict(x=0,y=y,width=80,height=30))
        for case in ("valid","wrong_year","wrong_month","disabled","ambiguous"):
            with self.subTest(case=case), patch("time.time",return_value=self.stamp("2026-12-31T22:00")):
                ui=Mock(spec=Channel)
                ui.visible.return_value=True
                arrow=dict(node("Next month"),enabled=case!="disabled")
                initial=[node("Select date"),node("December 2026"),arrow]
                if case=="ambiguous":
                    initial.append(node("Next month"))
                choice=node("Friday, January 1, 2027")
                confirm=node("Schedule message",720)
                ui.view.side_effect=[
                    [node(ZONE_LABEL),node("Schedule message"),node("Custom time")],
                    [node(ZONE_LABEL),node("Today"),node("10:00 PM")],
                    initial,
                    [node("Select date"),node("February 2027" if case=="wrong_month" else "January 2027"),choice],
                    [node("Select date"),node("Jan 1, 2026" if case=="wrong_year" else "Jan 1, 2027"),node("OK")],
                    [node(ZONE_LABEL),node("Tomorrow"),node("10:00 PM")],
                    [node("Select time"),node("Select hour"),node("AM")],
                    [node("9 o'clock")],[node("Select minutes"),node("Select time"),node("0 minutes")],
                    [node("Select time"),node("OK")],
                    [node(ZONE_LABEL),node("Tomorrow"),node("9:00 AM"),confirm],
                    [node("Your message will be sent tomorrow at 9:00 AM. See all scheduled messages")]]
                def run():
                    return schedule(ui,self.stamp("2027-01-01T09:00"),None,
                                    allow_tomorrow=True,allow_next_month=True)
                if case=="valid":
                    self.assertTrue(run())
                else:
                    with self.assertRaises(ValueError):
                        run()
                taps=[c.args[0] for c in ui.tap.call_args_list]
                self.assertEqual(taps.count(arrow),int(case not in ("ambiguous","disabled")))
                self.assertEqual(taps.count(confirm),int(case=="valid"))

class CalendarArrow(unittest.TestCase):
    def test_native_icon_parent(self):
        from waydroid_slack_mcp.scheduling import next_month_button
        ui=Mock(spec=Channel)
        ui.visible.return_value=True
        icon=dict(text="Change to next month",type="android.view.View")
        parent=dict(type="android.view.View",clickable=True,children=[icon])
        self.assertIs(next_month_button(ui,[parent,icon]),parent)
        for nodes in ([icon],[parent,icon,dict(text="Next month",clickable=True)],
                      [dict(parent,enabled=False),icon],[dict(parent,children=[icon,{}]),icon]):
            with self.assertRaises(ValueError):
                next_month_button(ui,nodes)

class SelectedScheduleDate(unittest.TestCase):
    def test_absolute_label_requires_calendar_confirmation(self):
        from datetime import date
        from waydroid_slack_mcp.scheduling import selected_day
        ui = Mock(spec=Channel)
        ui.visible.return_value = True
        target = date(2027,1,1)
        def check(*labels, verified=False):
            nodes = [dict(text=text) for text in ("Tomorrow at 9:00 AM","Custom time",*labels)]
            return selected_day(ui,nodes,"Tomorrow",target,verified)["text"]
        self.assertEqual(check("Tomorrow",verified=True),"Tomorrow")
        self.assertEqual(check("Fri, Jan 1",verified=True),"Fri, Jan 1")
        for labels in ((),("Thu, Jan 1",),("Fri, Jan 2",),("Today","Fri, Jan 1"),
                       ("Tomorrow","Fri, Jan 1"),("Tomorrow","Sat, Jan 2")):
            with self.subTest(labels=labels),self.assertRaises(ValueError):
                check(*labels,verified=True)
        with self.assertRaises(ValueError):
            check("Fri, Jan 1")

class CalendarPreflight(unittest.TestCase):
    def test_future_month_and_wrong_year(self):
        from datetime import date
        from waydroid_slack_mcp.scheduling import select_date, ZONE_LABEL
        def node(text):
            return dict(text=text, clickable=True)
        for case in ("ok","wrong_year","wrong_day","wrong_zone","other_choice"):
            with self.subTest(case=case):
                ui=Mock(spec=Channel)
                ui.visible.return_value=True
                arrow=node("Next month")
                ok=node("OK")
                confirm=node("Schedule message")
                ui.view.side_effect=[
                    [node("Select date"),node("December 2026"),arrow],
                    [node("Select date"),node("January 2027"),node("Friday, January 1, 2027")],
                    [node("Select date"),node("Jan 1, 2026" if case=="wrong_year" else "Jan 1, 2027"),ok],
                    [node("Other" if case=="wrong_zone" else ZONE_LABEL),
                     node("Fri, Jan 2" if case=="wrong_day" else "Fri, Jan 1"),
                     node("Tomorrow" if case=="other_choice" else "Tomorrow at 9:00 AM"),confirm]]
                def run():
                    return select_date(ui,date(2026,12,23),date(2027,1,1),ZONE_LABEL,lambda:None)
                if case=="ok":
                    self.assertEqual(run()[1],"Fri, Jan 1")
                else:
                    with self.assertRaises(ValueError):
                        run()
                taps=[c.args[0] for c in ui.tap.call_args_list]
                self.assertNotIn(confirm,taps)
                self.assertEqual(taps.count(ok),int(case!="wrong_year"))

    def test_date_range_before_gesture(self):
        from datetime import date
        from waydroid_slack_mcp.scheduling import select_date, ZONE_LABEL
        ui=Mock(spec=Channel)
        for target in (date(2026,12,23),date(2026,12,22),date(2027,2,1),date(2027,12,24)):
            with self.assertRaises(ValueError):
                select_date(ui,date(2026,12,23),target,ZONE_LABEL,lambda:None)
        ui.view.assert_not_called()
        ui.tap.assert_not_called()

class FutureTimePreflight(unittest.TestCase):
    def test_reject_mismatched_date_or_fold(self):
        from datetime import date
        from waydroid_slack_mcp.scheduling import preflight_clock, DEFAULT_ZONE
        stamp=MonthBoundary.stamp("2027-01-01T09:00")
        self.assertEqual(preflight_clock(date(2027,1,1),DEFAULT_ZONE,stamp),("9",0,"9:00 AM"))
        for when in (stamp+1,stamp-86400,True,None):
            with self.assertRaises(ValueError):
                preflight_clock(date(2027,1,1),DEFAULT_ZONE,when)
        fold=MonthBoundary.stamp("2027-11-07T01:30")
        for when in (fold,fold+3600):
            with self.assertRaises(ValueError):
                preflight_clock(date(2027,11,7),DEFAULT_ZONE,when)

    def test_confirmation_is_observed_not_pressed(self):
        from datetime import date
        from waydroid_slack_mcp.scheduling import preflight_date, ZONE_LABEL, DEFAULT_ZONE
        def node(text,y=60):
            return dict(text=text,clickable=True,rect=dict(x=0,y=y,width=80,height=30))
        for observed in ("9:00 AM","9:01 AM"):
            with self.subTest(observed=observed),patch("waydroid_slack_mcp.scheduling.datetime",wraps=__import__("datetime").datetime) as dt:
                dt.now.return_value=__import__("datetime").datetime(2026,12,23,10)
                ui=Mock(spec=Channel)
                ui.visible.return_value=True
                confirm=node("Schedule message",720)
                ui.view.side_effect=[
                    [node(ZONE_LABEL),node("Custom time"),node("Today"),confirm],
                    [node("Select date"),node("December 2026"),node("Next month")],
                    [node("Select date"),node("January 2027"),node("Friday, January 1, 2027")],
                    [node("Select date"),node("Jan 1, 2027"),node("OK")],
                    [node(ZONE_LABEL),node("Fri, Jan 1"),node("10:00 PM")],
                    [node("Select time"),node("Select hour"),node("AM")],
                    [node("9 o'clock")],[node("Select minutes"),node("0 minutes")],
                    [node("Select time"),node("OK")],
                    [node(ZONE_LABEL),node("Fri, Jan 1"),node(observed),confirm]]
                def run():
                    return preflight_date(ui,date(2026,12,23),date(2027,1,1),DEFAULT_ZONE,
                                          post_at=MonthBoundary.stamp("2027-01-01T09:00"))
                if observed=="9:00 AM":
                    result=run()
                    self.assertTrue(result["time_verified"])
                    self.assertFalse(result["submitted"])
                else:
                    with self.assertRaises(ValueError):
                        run()
                self.assertNotIn(confirm,[call.args[0] for call in ui.tap.call_args_list])
                ui.submit.assert_not_called()

class DatedBooking(unittest.TestCase):
    def test_pinned_calendar_range(self):
        now = MonthBoundary.stamp("2026-12-23T12:00")
        at = MonthBoundary.stamp("2027-01-01T09:15")
        self.assertEqual(plan(at,now,calendar_date="2027-01-01",allow_next_month=True),
                         ("9",15,"9:15 AM"))
        self.assertEqual(plan(MonthBoundary.stamp("2026-12-26T09:15"),now,
                              calendar_date="2026-12-26"),("9",15,"9:15 AM"))
        for date, rollover in (("2027-01-01",False),("2027-01-02",True),(True,True),(None,True)):
            with self.assertRaises(ValueError):
                plan(at,now,calendar_date=date,allow_next_month=rollover)
        for date in ("2026-12-24","2027-02-01","2027-12-24"):
            with self.assertRaises(ValueError):
                plan(MonthBoundary.stamp(date+"T09:15"),now,calendar_date=date,allow_next_month=True)

    def test_dated_sheet_and_missing_banner(self):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        now = MonthBoundary.stamp("2026-12-23T12:00")
        req = dict(REQ,post_at=MonthBoundary.stamp("2027-01-01T09:15"))
        def node(text,y=60):
            return dict(text=text,clickable=True,rect=dict(x=0,y=y,width=80,height=30))
        for case in ("valid","wrong_pin","wrong_day","wrong_banner","missing","body"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp, patch("time.time",return_value=now):
                ui = Mock(spec=Channel)
                ui.prepare.return_value=True
                ui.visible.return_value=True
                confirm=node("Schedule message",720)
                banner="Your message will be sent on Fri, Jan 1 at 9:15 AM. See all scheduled messages"
                if case=="wrong_banner":
                    banner=banner.replace("Fri, Jan 1","Sat, Jan 2")
                ui.view.side_effect=[
                    [node(ZONE_LABEL),node("Schedule message"),node("Custom time")],
                    [node(ZONE_LABEL),node("Today"),node("10:00 PM")],
                    [node("Select date"),node("December 2026"),node("Next month")],
                    [node("Select date"),node("January 2027"),node("Friday, January 1, 2027")],
                    [node("Select date"),node("Jan 1, 2027"),node("OK")],
                    [node(ZONE_LABEL),node("Fri, Jan 1"),node("10:00 PM")],
                    [node("Select time"),node("Select hour"),node("AM")],
                    [node("9 o'clock")],[node("Select minutes"),node("15 minutes")],
                    [node("Select time"),node("OK")],
                    [node(ZONE_LABEL),node("Tomorrow" if case=="wrong_day" else "Fri, Jan 1"),
                     node("9:15 AM",600),confirm],
                    [] if case=="missing" else [dict(node(banner),identifier="com.Slack:id/msg_text")] if case=="body" else [node(banner)]]
                root=Path(tmp)
                grant=dict(id="one",digest=core.digest(req,{}),profile=dict(
                    schedule_date="2027-01-02" if case=="wrong_pin" else "2027-01-01",
                    schedule_next_month=True))
                for _ in range(2):
                    result=core.execute(req,grant,root,root,ui)
                    self.assertEqual(result["status"],"not_submitted" if case=="wrong_pin" else
                                     "scheduled" if case=="valid" else "schedule_unknown")
                if case=="wrong_pin":
                    ui.prepare.assert_not_called()
                self.assertEqual(sum(c.args[0] is confirm for c in ui.tap.call_args_list),
                                 int(case not in ("wrong_day","wrong_pin")))
                ui.submit.assert_not_called()

class BookingBanner(unittest.TestCase):
    @patch("time.time", return_value=NOW)
    def test_untrusted_labels_cannot_complete_booking(self, clock):
        from waydroid_slack_mcp.scheduling import ZONE_LABEL
        def node(text, y=40, **extra):
            return dict(text=text,rect=dict(x=0,y=y,width=80,height=30),**extra)
        for tomorrow in (False,True):
            day="Tomorrow" if tomorrow else "Today"
            for case in ("body","list","card","hidden","valid"):
                with self.subTest(day=day,case=case), tempfile.TemporaryDirectory() as tmp:
                    root=Path(tmp)
                    req=dict(REQ,post_at=AT+86400*tomorrow)
                    grant=dict(id="trial",digest=core.digest(req,{}),profile=dict(schedule_tomorrow=True))
                    banner=node(f"Your message will be sent {day.lower()} at 9:13 PM. See all scheduled messages")
                    nodes=[banner]
                    if case=="body":
                        banner["identifier"]="com.Slack:id/msg_text"
                    if case in ("list","card"):
                        key="messages_list" if case=="list" else "message_layout"
                        nodes.insert(0,dict(identifier="com.Slack:id/"+key,children=[banner]))
                    ui=Mock(spec=Channel)
                    ui.prepare.return_value=True
                    ui.visible.side_effect=lambda n: n is not banner or case!="hidden"
                    confirm=node("Schedule message",720)
                    sheet=[node(ZONE_LABEL),node("Today"),node("10:00 PM")]
                    ui.view.side_effect=[[node(ZONE_LABEL),node("Schedule message"),node("Custom time")],
                        sheet,[node(ZONE_LABEL),node(day),node("9:13 PM",600),confirm],nodes]
                    with patch("waydroid_slack_mcp.scheduling.select_date",return_value=(sheet,day)), \
                         patch("waydroid_slack_mcp.scheduling.select_clock",return_value=lambda frame:confirm):
                        for _ in range(2):
                            result=core.execute(req,grant,root,root,ui)
                            self.assertEqual(result["status"],"scheduled" if case=="valid" else "schedule_unknown")
                    self.assertEqual(sum(c.args[0] is confirm for c in ui.tap.call_args_list),1)
                    self.assertEqual(bool(list(root.glob("*.done"))),case=="valid")
                    self.assertTrue(list(root.glob("*.pending")))
