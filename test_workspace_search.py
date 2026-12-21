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
