import unittest
from unittest.mock import Mock
from waydroid_slack_mcp.android import Channel


class ReplyPreflight(unittest.TestCase):
    def test_attachment_reply_requires_editor_before_connect(self):
        req = dict(channel_id="C12345678", thread_ts="1700000000.000001",
                   text="example", files=["report.html"])
        for ids in (None, {}, {"editor": None}, {"editor": 1}, {"editor": ""}):
            with self.subTest(ids=ids):
                d = Channel()
                d.connect = Mock(side_effect=AssertionError("device touched"))
                profile = dict(channel_id=req["channel_id"], auto_open=True)
                if ids is not None:
                    profile["ids"] = ids
                with self.assertRaises(ValueError):
                    d.prepare(req, profile, {"report.html": b"test"})
                self.assertEqual(d.issue, "reply_editor_not_configured")
                d.connect.assert_not_called()
