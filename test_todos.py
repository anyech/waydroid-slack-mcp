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


class LinkedTodo(unittest.TestCase):
    def test_exact_reply(self):
        root = "https://demo.slack.com/archives/C12345678/p1700000000000001"
        reply = "https://demo.slack.com/archives/C12345678/p1700000001000002?thread_ts=1700000000.000001&cid=C12345678"
        for url, stamp in ((root,"1700000000.000001"),(reply,"1700000001.000002")):
            result = preview("create", {"permalink":url}, TZ)
            self.assertEqual(result, {"channel_id":"C12345678","message_ts":stamp,
                                      "expected_host":"demo.slack.com"})

    def test_conflicting_or_invalid_source(self):
        url = "https://demo.slack.com/archives/C12345678/p1700000001000002?thread_ts=1700000000.000001&cid=C12345678"
        for packet in ({"permalink":url,"message_ts":"1700000000.000001"},
                       {"permalink":url,"channel_id":"C99999999"},
                       {"permalink":url.replace("cid=C12345678","cid=C99999999")},
                       {"permalink":url.replace("thread_ts=1700","thread_ts=1900")},
                       {"permalink":url.replace("https:", "http:")},
                       {"permalink":url+"&other=1"},
                       {"permalink":"https://demo.slack.com/files/U12345678/F12345678/test.txt"}):
            with self.assertRaises(ValueError):
                preview("create", packet, TZ)

    def test_reply_link_still_rejected_for_post_and_edit(self):
        from waydroid_slack_mcp import server
        url = "https://demo.slack.com/archives/C12345678/p1700000001000002?thread_ts=1700000000.000001&cid=C12345678"
        for tool, field in ((server.SEND,"permalink"), (server.EDIT,"edit_permalink")):
            args = {"channel_id":"C12345678","message":"example",field:url}
            with self.assertRaises(ValueError):
                server.normalize(tool,args)
