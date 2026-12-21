import unittest
from unittest.mock import Mock

from test_channel import n
from test_scan import screen
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


def chip(name="eyes", count="2", shown="2"):
    return n("chip", f"{name} emoji, {count} reactions",
             [n("reaction_count", shown)])


class Reactions(unittest.TestCase):
    def read(self, chips, **kwargs):
        nodes = screen("eyes emoji, 99 reactions")
        row = nodes[2]["children"][0]
        if chips:
            layout = n("reactions_layout", children=chips)
            for item in walk([layout]):
                item["rect"]["y"] = 80
            row["children"].append(layout)
        d = Channel()
        d.size = (780, 838)
        d.view = Mock(return_value=nodes)
        d.adb = Mock()
        d.tap = Mock()
        result = reader.scan(d, "demo", 1, **kwargs)
        d.adb.assert_not_called()
        d.tap.assert_not_called()
        self.assertFalse(result["complete"])
        return result["pages"][0][0]

    def test_counts(self):
        row = self.read([chip(), chip("+1", "3", "3")], include_reactions=True)
        self.assertEqual(row["visible_reactions"], [
            {"name": "eyes", "count": 2}, {"name": "+1", "count": 3}])

    def test_uncertain(self):
        for chips in ([], [chip(shown="1")], [chip(), chip()], [n("unknown")]):
            with self.subTest(chips=chips):
                self.assertIsNone(self.read(chips, include_reactions=True)["visible_reactions"])

    def test_no_opt_in(self):
        self.assertNotIn("visible_reactions", self.read([chip()]))
