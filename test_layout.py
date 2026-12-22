import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from test_members import PROFILE, view
from test_workspace_search import PROFILE as SEARCH, view as search_view
from test_scan import screen
from waydroid_slack_mcp import reader, server
from waydroid_slack_mcp.android import Channel


class Layout(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.tap = self.device.fill = self.device.adb = self.device.cli = Mock()

    def tearDown(self):
        self.device.tap.assert_not_called()

    def test_members(self):
        self.device.view = Mock(return_value=view())
        result = reader.check_layout(self.device, "members", json.dumps(PROFILE))
        self.assertEqual(result, {"status": "matched", "layout": "members", "rows": 2, "ids": True})
        self.device.view.assert_called_once()

    def test_search(self):
        self.device.view = Mock(return_value=search_view())
        result = reader.check_layout(self.device, "search", json.dumps(SEARCH))
        self.assertEqual(result, {"status": "matched", "layout": "search"})
        self.device.view.return_value = search_view("private query")
        with self.assertRaises(ValueError):
            reader.check_layout(self.device, "search", json.dumps(SEARCH))

    def test_rows(self):
        for kind in ("channel", "thread"):
            self.device.view = Mock(return_value=screen("sensitive", thread=kind == "thread"))
            self.assertEqual(reader.check_layout(self.device, kind, "demo"),
                             {"status": "matched", "layout": kind, "rows": 1})

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "STATE", Path(tmp)), \
                patch.object(server, "MEMBERS_PROFILE", json.dumps(PROFILE)), \
                patch.object(reader, "open_device", side_effect=ValueError("secret")), \
                patch("sys.argv", ["server", "--check-layout", "members"]), \
                redirect_stdout(io.StringIO()) as stdout, self.assertRaises(SystemExit) as exc:
            server.main()
        self.assertEqual(exc.exception.code, 1)
        self.assertEqual(json.loads(stdout.getvalue()), {"status":"unavailable", "reason":"layout_unverified"})

    def test_blank_native_roster_is_not_zero(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        title = n("toolbar", children=[dict(n("title"," \u2060demo"), type="android.widget.TextView")])
        tab = dict(n("tab","All Members"), selected=True)
        search = n("multi_select_view","Search")
        nodes = list(walk([n("channel_member_list_toolbar_container",children=[title,title]),
                           n("channel_member_list_tabs",children=[tab]), search,n("empty_state_view")]))
        self.device.view = Mock(return_value=nodes)
        def check(channel):
            return reader.check_layout(self.device,"members",json.dumps({"channel":channel}))
        self.assertEqual(check("demo"), {"status":"unavailable","reason":"member_rows_not_visible"})
        with self.assertRaises(ValueError):
            check("other")
        tab["selected"] = False
        with self.assertRaises(ValueError):
            check("demo")
        tab["selected"] = True
        search["text"] = "private"
        with self.assertRaises(ValueError):
            check("demo")

    def test_attachment_sheet(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        def entry(title):
            return dict(n("container", children=[n("title", title)]), clickable=True)
        items = [entry("Upload a file"),entry("Recent canvases"),entry("Create a List Item"),entry("private")]
        sheet = n("design_bottom_sheet", children=[n("actions_recycler_view", children=items)])
        self.device.view = Mock(side_effect=lambda:list(walk([sheet])))
        def check():
            return reader.check_layout(self.device,"attachments",None)
        self.assertEqual(check(), {"status":"matched","layout":"attachments",
                                  "visible_actions":["upload_file","recent_canvases","create_list_item"]})
        items[1]["enabled"]=False
        self.assertNotIn("recent_canvases",check()["visible_actions"])
        items.append(entry("Create a List Item"))
        with self.assertRaises(ValueError):
            check()
        self.device.view.side_effect=lambda:[n("msg_text","Create a List Item")]
        with self.assertRaises(ValueError):
            check()

class SearchTabs(unittest.TestCase):
    def test_search_tabs(self):
        from test_channel import n
        device = Channel()
        device.size = (780, 838)
        device.tap = device.fill = device.adb = Mock()
        def tab(title, selected=False):
            child = dict(n("", title), selected=selected, type="android.widget.TextView")
            return dict(n("", title, [child]), type="android.widget.LinearLayout",
                        selected=selected, clickable=not selected)
        def check(*tabs):
            bar = dict(n("nav_search_tab_layout", children=list(tabs)),
                       type="android.widget.HorizontalScrollView")
            device.view = Mock(return_value=[n("msg_text","People 9"), bar])
            return reader.check_layout(device, "search-tabs", None)
        active = tab("Messages 45", True)
        people = tab("People 14")
        self.assertEqual(check(active, people), {"status":"matched", "layout":"search-tabs",
                         "tabs":["Messages","People"], "active":"Messages"})
        for items in ((active, people, people), (active, tab("Channels 1", True)),
                      (people,), (active, dict(people, text="Channels 4"))):
            with self.assertRaises(ValueError):
                check(*items)
        hidden = tab("Channels 7")
        hidden["rect"]["x"] = 900
        self.assertEqual(check(active, hidden)["tabs"], ["Messages"])
        device.tap.assert_not_called()
