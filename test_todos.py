import unittest
from waydroid_slack_mcp.todos import preview

TZ = "America/Los_Angeles"


class Todo(unittest.TestCase):
    def test_time(self):
        for value in ("2026-09-10 17:00:00", "2026-09-11T00:00:00Z", "2026-09-10T17:00:00-07:00"):
            self.assertEqual(preview("create", {"title":"demo","date_due":value}, TZ)["date_due"], 1789084800)

    def test_date(self):
        self.assertEqual(preview("create", {"title":"demo","date_due":"2026-09-10"}, TZ)["date_due"],
                         preview("create", {"title":"demo","date_due":"2026-09-10T07:00:00Z"}, TZ)["date_due"])

    def test_invalid_time(self):
        for value in (True, 0, 1, 4294967296, 1789084800000, "2026-03-08 02:30:00", "2026-11-01 01:30:00"):
            with self.assertRaises(ValueError):
                preview("create", {"title":"demo","date_due":value}, TZ)

    def test_message(self):
        source = {"channel_id":"C12345678","message_ts":"1700000000.123456"}
        self.assertEqual(preview("create", source | {"title":"ignored"}, TZ), source)
        for args in ({}, {"title":" "}, {"message_ts":source["message_ts"]}, {"token":"no"}):
            with self.assertRaises(ValueError):
                preview("create", args, TZ)

    def test_update(self):
        self.assertEqual(preview("update", {"todo_id":"a","date_due":0}, TZ)["date_due"], 0)
        for args in ({"status":"snoozed"}, {"status":"other"}, {"date_due":False}, {}):
            with self.assertRaises(ValueError):
                preview("update", {"todo_id":"a"} | args, TZ)

    def test_list(self):
        self.assertEqual(preview("list", {}, TZ),
                         dict(status="pending", sort_by="date_due", sort_direction="asc", limit=20))
        for limit in (0, 51, False):
            with self.assertRaises(ValueError):
                preview("list", {"limit":limit}, TZ)

    def test_snooze(self):
        args = dict(todo_id="a", status="snoozed", date_snoozed_until="2026-09-11T00:00:00Z")
        self.assertEqual(preview("update", args, TZ)["date_snoozed_until"], 1789084800)
        self.assertNotIn("date_snoozed_until", preview("update", args | {"status":"completed"}, TZ))
