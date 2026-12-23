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

    def test_home_loading_blocks_navigation(self):
        from unittest.mock import patch
        from waydroid_slack_mcp import server
        spinner=node(kind="android.widget.ProgressBar")
        section=node(children=[node(),node(children=[spinner])])
        self.d.view=Mock(return_value=self.header)
        self.d.cli=Mock(return_value={"rawData":json.dumps({"hierarchy":self.header+[section]})})
        with patch.object(server,"locked"), patch.object(reader,"open_device",return_value=self.d), \
             patch.dict(server.schemas,{server.QUERY_HINTS:{}}), patch.object(server,"QUERY_HOME","Example"), \
             patch.dict(server.QUERY_TARGETS,{"channel":"demo"}):
            result=server.dispatch(server.QUERY_HINTS,{"kind":"channel","from_home":True})
            self.assertEqual(result,{"status":"unavailable","reason":"home_loading"})
            with patch.object(server,"QUERY_HOME","Other"):
                result=server.dispatch(server.QUERY_HINTS,{"kind":"channel","from_home":True})
                self.assertEqual(result["reason"],"screen_unverified")
        self.d.view.assert_not_called()
        self.d.fill.assert_not_called()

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

class DirectoryNavigation(unittest.TestCase):
    def test_roundtrip(self):
        from unittest.mock import patch
        for case in ("ok","blocked","changed","occupied"):
            with self.subTest(case=case):
                d=Mock()
                d.size=(780,838)
                d.foreground.return_value=SLACK
                tabs=[node(t,y=740) for t in ("Home","DMs","Search")]
                d.view.return_value=tabs
                d.visible.return_value=True
                def page(which,workspace):
                    items=[node(desc="Workspace menu"),node(workspace,kind="android.widget.TextView")]
                    items.extend(dict(node(y=710,children=[tab]),selected=tab["text"]==which) for tab in tabs)
                    return {"rawData":json.dumps({"hierarchy":items})}
                d.cli.side_effect=[page("Home","Example"),page("Search","Example"),
                                   page("Home","Other" if case=="changed" else "Example")]
                d.adb.side_effect=["mInputShown=false","mInputShown=true" if case=="blocked" else "mInputShown=false"]
                with patch.object(reader,"query_suggestions",return_value={"status":"ok"}) as query, \
                     patch.object(reader,"autocomplete_start") as field:
                    if case=="occupied":
                        field.side_effect=reader.SearchFieldOccupied()
                    if case=="ok":
                        self.assertEqual(reader.query_from_home(d,"Example","demo","channel"),{"status":"ok"})
                    else:
                        with self.assertRaises(ValueError):
                            reader.query_from_home(d,"Example","demo","channel")
                    if case=="occupied":
                        query.assert_not_called()
                    self.assertEqual(d.tap.call_count,1 if case in ("blocked","occupied") else 2)
                    d.fill.assert_not_called()

    def test_no_match_restores_only_verified_empty_search(self):
        from unittest.mock import patch
        for changed in (False, True):
            with self.subTest(changed=changed):
                d=Mock()
                d.size=(780,838)
                tabs=[node(t,y=740) for t in ("Home","DMs","Search")]
                d.view.return_value=tabs
                d.visible.return_value=True
                d.adb.return_value="mInputShown=false"
                error=reader.SearchFieldOccupied if changed else reader.SuggestionsUnverified
                fields=[None,reader.SearchFieldOccupied()] if changed else [None,None,None]
                with patch.object(reader,"_navigation",return_value=([],tabs)), \
                     patch.object(reader,"autocomplete_start",side_effect=fields), \
                     patch.object(reader,"query_suggestions",side_effect=reader.SuggestionsUnverified):
                    with self.assertRaises(error):
                        reader.query_from_home(d,"Demo","fixture","channel")
                self.assertEqual(d.tap.call_count,1 if changed else 2)
                if changed:
                    d.hide_keyboard.assert_not_called()
                d.fill.assert_not_called()

    def test_channel_search_start(self):
        from unittest.mock import patch
        for case in ("empty","retained","occupied","workspace"):
            with self.subTest(case=case):
                d=Mock()
                d.size=(780,838)
                tabs=[node(t,y=740) for t in ("Home","DMs","Search")]
                d.view.return_value=tabs
                d.visible.return_value=True
                d.adb.return_value="mInputShown=false"
                with patch.object(reader,"_navigation",return_value=([],tabs)) as nav, \
                     patch.object(reader,"autocomplete_start") as field:
                    if case=="workspace":
                        nav.side_effect=ValueError()
                    elif case=="occupied":
                        field.side_effect=reader.SearchFieldOccupied()
                    else:
                        field.return_value=([],dict(text="demo" if case=="retained" else "",focused=True))
                    if case in ("workspace","occupied"):
                        with self.assertRaises(ValueError):
                            reader.channel_search_from_home(d,"Demo","demo")
                    else:
                        reader.channel_search_from_home(d,"Demo","demo")
                        field.assert_called_once_with(d,focus=True,reuse="demo")
                    self.assertEqual(d.tap.call_count,0 if case=="workspace" else 1)
                    d.fill.assert_not_called()
