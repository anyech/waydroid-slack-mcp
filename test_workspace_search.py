import unittest
from unittest.mock import Mock, patch

from test_channel import n
from test_scan import screen
from waydroid_slack_mcp import reader, server
from waydroid_slack_mcp.android import Channel, walk

PROFILE = dict(workspace_id="workspace", workspace="Demo", field="query", button="search",
               results="matches", tab="messages")
QUERY = "release in:#demo from:@alex after:2026-01-01"


def view(text="", results=False, workspace="Demo"):
    nodes = [n("workspace", workspace), n("query", text) | {"type": "android.widget.EditText", "focused": True},
             n("search", "Search") | {"clickable": True}]
    if results:
        listing = screen("hit")[2]
        listing["identifier"] = "com.Slack:id/matches"
        nodes.extend([n("messages", "Messages") | {"selected": True}, listing])
    return list(walk(nodes))


@patch("time.sleep")
class WorkspaceSearch(unittest.TestCase):
    def setUp(self):
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.view = Mock()
        self.d.fill = Mock()
        self.d.tap = Mock()

    def test_native(self, sleep):
        self.d.view.side_effect = [view(), view(QUERY), view(QUERY), view(QUERY, True)]
        result = reader.workspace_search(self.d, PROFILE, QUERY)
        self.assertFalse(result["complete"])
        self.assertEqual(result["messages"], [{"text": "hit", "author": "Alex"}])
        self.d.fill.assert_called_once_with(QUERY)
        self.d.tap.assert_called_once()

    def test_wrong_or_busy(self, sleep):
        for nodes in (view(workspace="Other"), view("old"), view(results=True),
                      view() + [n("message_input_field")], view() + [n("query")]):
            self.d.view.return_value = nodes
            with self.assertRaises(ValueError):
                reader.workspace_search(self.d, PROFILE, QUERY)
        self.d.fill.assert_not_called()
        self.d.tap.assert_not_called()

    def test_stale(self, sleep):
        self.d.view.side_effect = [view(), view(QUERY), view("other", True)]
        with self.assertRaises(ValueError):
            reader.workspace_search(self.d, PROFILE, QUERY)

    def test_control(self, sleep):
        for q in ("", " ", "line\nbreak", "a\rb", "a\x00b"):
            with self.assertRaises(ValueError):
                reader.workspace_search(self.d, PROFILE, q)
        self.d.fill.assert_not_called()

    def test_disabled(self, sleep):
        self.assertNotIn("slack_search_messages", server.schemas)
        result = server.dispatch("slack_search_messages", {"query": QUERY})
        self.assertEqual(result["status"], "unavailable")

@patch("time.sleep")
class HomeSearch(unittest.TestCase):
    def setUp(self):
        from test_channel_search import ChannelSearch
        self.ui=Channel()
        self.ui.size=(780,838)
        self.ui.fill,self.ui.tap,self.ui.back=Mock(),Mock(),Mock()
        self.q='"fixture pair" from:me after:2026-01-01'
        self.profile={"home_workspace":"Demo","queries":[self.q],"result_channels":["demo"]}
        fixture=ChannelSearch()
        fixture.query=self.q
        self.start=fixture.screen("")
        self.action=fixture.screen(self.q)
        self.results=fixture.screen(self.q,True)
        self.ui.view=Mock(side_effect=[self.start,self.action,self.results])
        self.nav=self.enterContext(patch.object(reader,"_navigation",return_value=([],[])))
        self.switch=self.enterContext(patch.object(reader,"_switch_tab"))

    def test_native_home(self,_):
        from copy import deepcopy
        listing=next(x for x in self.results if x.get("identifier")=="com.Slack:id/recyclerview")
        other=deepcopy(listing["children"][0])
        other["children"][0]["text"]="other"
        other["children"][2]["text"]="private"
        listing["children"].append(other)
        result=reader.workspace_search(self.ui,self.profile,self.q)
        self.assertEqual(result["messages"],[dict(channel="demo",author="Alex",text="sample")])
        self.assertNotIn("private",str(result))
        self.assertEqual(result["displayed_total"],7)
        self.assertFalse(result["complete"])
        self.assertEqual(self.nav.call_count,2)
        self.ui.fill.assert_called_once_with(self.q)
        self.ui.tap.assert_called_once()
        self.ui.back.assert_called_once()

    def test_wrong_home_after_search(self,_):
        self.nav.side_effect=[([],[]),ValueError("workspace changed")]
        with self.assertRaises(ValueError):
            reader.workspace_search(self.ui,self.profile,self.q)
        self.ui.back.assert_called_once()

    def test_unapproved_query(self,_):
        with self.assertRaises(ValueError):
            reader.workspace_search(self.ui,self.profile,"other")
        self.switch.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_invalid_profile_before_device(self,_):
        with patch.object(reader,"open_device") as connect:
            for q in ("other", "in:#other", "foo OR bar"):
                profile = self.profile if q == "other" else dict(self.profile,queries=[q])
                with self.assertRaises(ValueError):
                    reader.read("",q,search_profile=profile)
            connect.assert_not_called()

    def test_all_visible_filtered(self,_):
        self.profile["result_channels"] = ["allowed"]
        result = reader.workspace_search(self.ui, self.profile, self.q)
        self.assertEqual(result, dict(status="ok", scope="visible_workspace_search",
            complete=False, displayed_total=7, messages=[], untrusted=True,
            reason="no_allowed_visible_rows"))
        self.ui.back.assert_called_once()
        self.assertEqual(self.nav.call_count, 2)

    def test_filtered_skeleton_rejected(self,_):
        self.profile["result_channels"] = ["allowed"]
        reader.control(self.results, "msg_text")["text"] = ""
        with self.assertRaises(ValueError):
            reader.workspace_search(self.ui, self.profile, self.q)

    def test_native_zero(self,_):
        tabs = reader.control(self.results,"nav_search_tab_layout")
        tabs["children"][0]["text"]="Messages 0"
        listing = reader.control(self.results,"recyclerview")
        listing["children"]=[n("empty_search_view",children=[n("label","Nothing turned up")])]
        nodes = list(walk([reader.control(self.results,"nav_search_bar"),tabs,listing]))
        self.ui.view.side_effect=[self.start,self.action,nodes]
        with patch.object(reader,"open_device",return_value=self.ui):
            result=reader.read("",self.q,search_profile=self.profile)
        self.assertEqual(result["messages"],[])
        self.assertEqual(result["displayed_total"],0)
        self.assertEqual(result["scope"],"visible_workspace_search")
        self.ui.back.assert_called_once()

    def test_occupied(self,_):
        self.start[1]["text"]="unrelated"
        with self.assertRaises(reader.SearchFieldOccupied):
            reader.workspace_search(self.ui,self.profile,self.q)
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()
