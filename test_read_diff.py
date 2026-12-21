import unittest
from unittest.mock import patch

from parity_reads import compare
from waydroid_slack_mcp import reader

ROOT = dict(channel="C1", ts="1700000000.000001", author="U1", text="same")
REPLY = dict(ROOT, ts="1700000001.000001", thread_ts=ROOT["ts"], broadcast=True)
OTHER = dict(ROOT, channel="C2", author="U2")


def page(*rows, cursor=None, after=None):
    return dict(cursor=cursor, next_cursor=after, messages=list(rows))


def capture(*pages):
    return dict(status="ok", complete=True, pages=list(pages))


class ReadDiff(unittest.TestCase):
    def test_search(self):
        ref = capture(page(ROOT, OTHER))
        self.assertEqual(compare(ref, capture(page(ROOT, after="x"), page(cursor="x", after="y"),
                                             page(OTHER, cursor="y"))), "match")
        self.assertEqual(compare(ref, capture(page(ROOT))), "missing")
        self.assertEqual(compare(ref, capture(page(ROOT, OTHER, REPLY))), "unexpected")
        self.assertEqual(compare(ref, capture(page(ROOT, OTHER, ROOT))), "duplicate")
        self.assertEqual(compare(ref, capture(page(OTHER, ROOT))), "order")

    def test_thread(self):
        ref = capture(page(ROOT, REPLY))
        for row in (dict(REPLY, thread_ts="wrong"), dict(REPLY, broadcast=False),
                    dict(REPLY, author="U2"), dict(REPLY, text="truncated")):
            self.assertEqual(compare(ref, capture(page(ROOT, row))), "content")

    def test_pagination(self):
        ref = capture(page(ROOT))
        for pages in ([], [page(ROOT, after="x")], [page(ROOT, cursor="x")],
                      [page(after="x"), page(ROOT, cursor="x", after="x"), page(cursor="x")],
                      [page(ROOT), page()], [page({"text": "same"})]):
            self.assertEqual(compare(ref, capture(*pages)), "invalid_candidate")
            self.assertEqual(compare(capture(*pages), ref), "invalid_reference")

    def test_denial(self):
        denied = dict(status="denied")
        self.assertEqual(compare(denied, denied), "match")
        self.assertEqual(compare(denied, capture(page())), "access")
        self.assertEqual(compare(denied, dict(denied, messages=[ROOT])), "access")
        self.assertEqual(compare(capture(page()), denied), "access")

    @patch.object(reader, "visible", return_value=["same"])
    @patch.object(reader, "Channel")
    def test_actual_reader_reports_partial(self, device, visible):
        device.return_value.adb.return_value = "Physical size: 780x838"
        result = reader.read("demo", "same")
        self.assertEqual(compare(capture(page(ROOT)), result), "partial")
