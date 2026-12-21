import unittest
from unittest.mock import Mock, patch

from test_members import PROFILE, person
from test_channel import n
from waydroid_slack_mcp.android import Channel, walk
from waydroid_slack_mcp import reader, server


def roster(*indices, channel="general"):
    listing = n("member_list", children=[
        person("Alex", f"alex{i}", f"U{i:08d}") for i in indices
    ])
    listing["rect"].update(width=300, height=400, y=40)
    for i, row in enumerate(listing["children"]):
        for child in walk([row]):
            child["rect"]["y"] = 60 + i * 40
    return list(walk([n("workspace_title", "Demo"), n("channel_title", channel),
                      n("heading", "Members"), listing]))


@patch("time.sleep")
class MemberPages(unittest.TestCase):
    def setUp(self):
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.adb = Mock()

    def scan(self, *screens, **kwargs):
        self.d.view = Mock(side_effect=screens)
        return reader.scan_members(self.d, PROFILE, **kwargs)

    def test_overlap(self, sleep):
        r = self.scan(roster(1,2), roster(2,3), limit=2)
        self.assertEqual([m["handle"] for m in r["members"]], ["alex1","alex2","alex3"])
        self.assertFalse(r["gap_detected"])
        self.assertFalse(r["complete"])
        self.d.adb.assert_called_once_with("shell", "input swipe 151 340 151 140 500")

    def test_resume(self, sleep):
        token = self.scan(roster(1,2), limit=1, query="alex3")["next_cursor"]
        result = self.scan(roster(1,2), roster(3), limit=1, query="alex3", cursor=token)
        self.assertTrue(result["gap_detected"])
        self.assertEqual(result["members"][0]["handle"], "alex3")
        with self.assertRaises(reader.StaleCursor):
            self.scan(roster(1,2), limit=1, cursor=token)

    def test_repeat(self, sleep):
        result = self.scan(roster(1), roster(1), limit=3)
        self.assertEqual(result["stop"], "repeated_view")
        self.assertIsNone(result["next_cursor"])

    def test_wrong_channel(self, sleep):
        with self.assertRaises(ValueError):
            self.scan(roster(1), roster(2, channel="other"), limit=2)

    def test_no_ids_or_opt_in(self, sleep):
        self.assertNotIn("slack_scan_members", server.schemas)
        with self.assertRaises(ValueError):
            reader.scan_members(self.d, {k:v for k,v in PROFILE.items() if k!="user_id"}, 2)
        self.d.adb.assert_not_called()
