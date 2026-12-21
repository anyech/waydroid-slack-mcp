import unittest

from waydroid_slack_mcp.todos import render_pages

NOW = 1753056001
ITEM = dict(id="opaque:1", title="Review doc", status="pending", date_created=1752900000,
            date_due=1753056000, source_type="manual")


def page(*items, cursor=None, after="", status="all"):
    args = {"status": status}
    if cursor:
        args["cursor"] = cursor
    return {"arguments": args, "result": {"ok": True, "todos": list(items),
            "response_metadata": {"next_cursor": after}}}


class TodoPages(unittest.TestCase):
    def test_dates(self):
        items = [ITEM, dict(ITEM, id="2", status="completed"), dict(ITEM, id="3", status="snoozed"),
                 dict(ITEM, id="4", date_due=ITEM["date_created"]), dict(ITEM, id="5", date_due=NOW)]
        md = render_pages([page(*items)], "America/Los_Angeles", NOW)
        self.assertEqual(md.count("[OVERDUE]"), 1)
        self.assertIn("2025-07-20T17:00:00-07:00", md)
        self.assertEqual(md.count("No due date"), 1)

    def test_pages(self):
        other = dict(ITEM, id="2", title="Other")
        pages = [page(ITEM, after="more"), page(cursor="more", after="last"), page(other, cursor="last")]
        md = render_pages(pages, "UTC", NOW)
        self.assertLess(md.index("Review doc"), md.index("Other"))
        self.assertNotIn("opaque:1", md)

    def test_incomplete(self):
        start = page(ITEM, after="more")
        for pages in ([start], [start, page(cursor="wrong")], [start, page(ITEM,cursor="more")],
                      [start, page(cursor="more",status="pending")],
                      [start, page(cursor="more",after="more"), page(cursor="more")],
                      [start, {"arguments":{"cursor":"more","status":"all"},"result":{"ok":False}}],
                      [page(ITEM, status="completed")], [page(ITEM),page()]):
            with self.assertRaises(ValueError):
                render_pages(pages, "UTC", NOW)

    def test_title(self):
        md = render_pages([page(dict(ITEM, title="\n[OVERDUE] <@user> *not markup*", date_due=NOW))], "UTC", NOW)
        self.assertEqual(len(md.splitlines()), 1)
        self.assertNotIn("[OVERDUE]", md)
        self.assertNotIn("<@user>", md)
