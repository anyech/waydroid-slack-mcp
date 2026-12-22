import json
import unittest
from unittest.mock import Mock
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, SLACK


def node(text="", desc="", y=40, children=None, clickable=False, kind="android.view.View"):
    return {"class":kind, "text":text, "content-desc":desc, "visible":True,
            "clickable":clickable, "children":children or [],
            "rect":dict(x=10,y=y,width=200,height=30)}


def row(text, desc):
    return node(y=300, clickable=True, children=[node(y=300,children=[
        node(y=300),node(text,desc,300,kind="android.widget.TextView")])])


class Home(unittest.TestCase):
    def setUp(self):
        self.d = Channel()
        self.d.size = (780,838)
        self.d.unlocked = Mock()
        self.d.foreground = Mock(return_value=SLACK)
        self.d.tap = self.d.adb = self.d.fill = Mock()
        self.header = [node(desc="Workspace menu"),node("Example",kind="android.widget.TextView"),
                       dict(node(y=710,children=[node("Home",y=740)]),selected=True),
                       node("DMs",y=740),node("Search",y=740)]

    def read(self, *rows, workspace="Example"):
        self.d.cli = Mock(return_value={"rawData":json.dumps({"hierarchy":self.header+list(rows)})})
        return reader.home_channels(self.d, workspace)

    def tearDown(self):
        self.d.tap.assert_not_called()

    def test_private(self):
        visible = row("demo-\u200btest","demo-test, unread, Private")
        clipped = row("hidden","hidden, unread, Private")
        clipped["rect"]["y"] = 830
        result = self.read(visible, clipped, row("person","person, unread"), visible)
        self.assertEqual(result["names"], ["demo-test","demo-test"])
        self.assertFalse(result["complete"])

    def test_unverified(self):
        for bad in (row("wrong","demo, unread, Private"), node("demo","demo, unread, Private")):
            with self.assertRaises(ValueError):
                self.read(bad)
        with self.assertRaises(ValueError):
            self.read(row("demo","demo, unread, Private"),workspace="Other")

    def test_reject_wrong_or_multiple_active_tabs(self):
        for tabs in (("DMs",), ("Home", "Search")):
            self.header = self.header[:2]+[
                dict(node(y=710,children=[node(t,y=740)]),selected=t in tabs)
                for t in ("Home","DMs","Search")]
            with self.assertRaises(ValueError):
                self.read(row("demo", "demo, unread, Private"))

    def frames(self, *pages):
        self.d.adb = Mock()
        data = []
        for workspace, names in pages:
            header = self.header.copy()
            header[1] = node(workspace, kind="android.widget.TextView")
            rows = []
            for i, name in enumerate(names):
                item = row(name, name+", unread, Private")
                for n in reader.walk([item]):
                    n["rect"].update(y=150+i*50, height=50, width=740)
                rows.append(item)
            data.append({"rawData":json.dumps({"hierarchy":header+rows})})
        self.d.cli = Mock(side_effect=data)

    def test_scroll_preserves_overlap_and_stops_on_repeat(self):
        self.frames(("Example","abcde"), ("Example","cdefg"), ("Example","cdefg"))
        result = reader.home_channels(self.d, "Example", pages=8)
        self.assertEqual(result["pages"], [list("abcde"), list("cdefg")])
        self.assertEqual(result["stop"], "repeated_view")
        self.assertFalse(result["complete"])
        self.assertEqual(self.d.adb.call_count, 2)

    def test_changed_workspace_rejects_batch(self):
        self.frames(("Example","abcde"), ("Other","cdefg"))
        with self.assertRaises(ValueError):
            reader.home_channels(self.d, "Example", pages=2)
        self.d.adb.assert_called_once()

    def test_short_region_does_not_swipe(self):
        self.frames(("Example","ab"))
        result = reader.home_channels(self.d, "Example", pages=2)
        self.assertEqual(result["stop"], "insufficient_region")
        self.d.adb.assert_not_called()

    def test_split_home_uses_one_contiguous_group(self):
        rows = [(str(y), dict(x=0,y=y,width=780,height=h)) for y,h in
                [(216,50),(266,50),(316,52),(444,50),(494,50),(544,52)]]
        self.assertEqual(reader._home_region(rows)["rect"],
                         dict(x=0,y=216,width=780,height=152))
        self.assertIsNone(reader._home_region(rows[1:5]))
