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


class CreateMenu(unittest.TestCase):
    def test_native_menu_only(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        device = Channel()
        device.size = (780, 838)
        device.tap = device.fill = device.adb = Mock()
        def row(*labels):
            fields = [dict(n("", text), type="android.widget.TextView") for text in labels]
            return dict(n("", children=fields), type="android.view.View", clickable=True)
        todo = row("Add to-do", "Create a task")
        channel = row("Channel", "Organize teams and work")
        message = row("Message")
        def inspect(*items):
            menu = dict(n("", children=list(items)), type="android.view.View", clickable=True)
            root = dict(n("content", children=[menu]), identifier="android:id/content")
            device.view = Mock(return_value=list(walk([root])))
            return reader.check_layout(device, "create-menu", None)
        self.assertEqual(inspect(todo, channel, message),
                         dict(status="matched", layout="create-menu",
                              visible_actions=["add_todo","channel","message"]))
        for rows in ((todo, channel, channel, message), (todo, dict(channel, enabled=False), message),
                     (todo, row("Channel","Other"), message), (todo, n("msg_text","Channel"), message)):
            with self.assertRaises(ValueError):
                inspect(*rows)
        device.tap.assert_not_called()


class CreateWorkspace(unittest.TestCase):
    def test_workspace_gate(self):
        device = Channel()
        device.size = (780, 838)
        device.unlocked = Mock()
        device.foreground = Mock(return_value="com.Slack")
        device.tap = device.fill = device.adb = Mock()

        def node(key, text="", children=None, **kwargs):
            return {"resource-id":"com.Slack:id/"+key, "text":text, "visible":True,
                    "rect":dict(x=10,y=100,width=200,height=40), "children":children or [], **kwargs}

        def inspect(names, states, expected=None):
            rows = [node("title","Workspace")]
            for name, state in zip(names, states):
                radio = node("accessory_radio_button",checkable=True,checked=state)
                radio["class"] = "android.widget.RadioButton"
                rows.append(node("",children=[node("workspace_name",name), radio]))
            toolbar = node("toolbar",children=[node("","Create a channel"),node("","Next")])
            raw = {"hierarchy":[node("container",children=[toolbar,node("list",children=rows)])]}
            device.cli = Mock(return_value={"rawData":json.dumps(raw)})
            return reader.check_layout(device, "create-workspace", expected)

        names = ["First", "Second"]
        result = inspect(names, [True, False], "First")
        self.assertTrue(result["expected_selected"])
        self.assertEqual(result["visible_workspaces"], 2)
        self.assertNotIn("First", str(result))
        self.assertIsNone(inspect(names,[True,False])["expected_selected"])
        for states in ([False, False], [True, True], [True, None], [False, True]):
            with self.assertRaises(ValueError):
                inspect(names,states,"First")
        with self.assertRaises(ValueError):
            inspect(["First","First"],[True,False],"First")
        for ambiguous in ("FIRST", "First ", "Ｆirst", "Fi\u2060rst"):
            with self.subTest(ambiguous=ambiguous), self.assertRaises(ValueError):
                inspect(["First",ambiguous],[True,False],"First")
        with self.assertRaises(ValueError):
            inspect(["FIRST","Other"],[True,False],"First")
        device.tap.assert_not_called()

    def test_selection_changed_after_toolbar_lookup(self):
        from test_channel import n
        for inspect_only in (True, False):
            with self.subTest(inspect_only=inspect_only):
                d = Channel()
                d.size = (780,838)
                d.tap = Mock()
                d.fill = Mock()
                nxt = dict(n("","Next"), clickable=True, enabled=True)
                d.view = Mock(return_value=[n("toolbar",children=[nxt])])
                def layout(device,kind,config):
                    if kind != "create-workspace" or d.view.called:
                        raise ValueError()
                    return {"expected_selected":True}
                with patch.object(reader,"check_layout",side_effect=layout), self.assertRaises(ValueError):
                    reader._channel_form(d,dict(workspace="First",name="fixture",is_private=True),
                                         inspect_only=inspect_only)
                d.tap.assert_not_called()
                d.fill.assert_not_called()


class ComposeSurface(unittest.TestCase):
    def test_new_message(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        d = Channel()
        d.size = (780, 838)
        d.tap = d.fill = d.adb = Mock()
        to = dict(n("multi_select_view"), label="Recipient field", type="android.widget.EditText", focused=True)
        editor = dict(n("message_input_field"), type="android.widget.MultiAutoCompleteTextView")
        send = dict(n("", "Send"), type="android.widget.Button", enabled=False, clickable=True)
        bottom = n("advanced_message_bottom_bar", children=[send])
        root = n("ami_parent_container", children=[n("multi_select_dest_label","To:"), to, bottom, editor])
        d.view = lambda: list(walk([root]))
        result = reader.check_layout(d,"new-message",None)
        self.assertEqual(result, {"status":"matched","layout":"new-message",
                                  "recipient_focused":True, "send_enabled":False})
        for node, attribute, value in ((to,"text","someone"), (editor,"text","private"),
                                       (editor,"focused",True), (send,"enabled",True),
                                       (send,"enabled",None), (to,"focused",False)):
            original = node.get(attribute)
            node[attribute] = value
            with self.assertRaises(ValueError):
                reader.check_layout(d,"new-message",None)
            node[attribute] = original
        d.tap.assert_not_called()

    def test_empty_channel_name_form(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        d = Channel()
        d.size = (780, 838)
        d.tap = d.fill = d.adb = Mock()
        hint = dict(n("", "Channel name"), type="android.view.View")
        field = dict(n("",children=[hint]),type="android.widget.EditText",clickable=True)
        title = n("","Create a channel")
        button = dict(n("", "Next"), enabled=False, clickable=True)
        root = n("container", children=[title,n("","Name"),field,button])
        d.view = lambda: list(walk([root]))
        inspect = lambda: reader.check_layout(d,"create-name",None)
        self.assertEqual(inspect(),dict(status="matched",layout="create-name",
                                       name_empty=True,next_enabled=False))
        for node,key,value in ((field,"text","pending"),(hint,"text","Other"),
                               (title,"text","Other"),(button,"enabled",None),
                               (button,"enabled",True),(field,"clickable",False)):
            old = node[key]
            node[key] = value
            with self.assertRaises(ValueError):
                inspect()
            node[key] = old
        root["children"].append(field)
        with self.assertRaises(ValueError):
            inspect()
        d.tap.assert_not_called()

    def test_channel_visibility_preflight(self):
        d = Channel()
        d.size = (780,838)
        d.unlocked = Mock()
        d.foreground = Mock(return_value="com.Slack")
        d.tap = d.fill = d.adb = Mock()
        def node(text="", children=(), **fields):
            return dict(text=text, visible=True, enabled=True, children=list(children),
                        rect=dict(x=1,y=2,width=100,height=30)) | fields
        public = node(children=[node("Public - anyone")],checkable=True,checked=True)
        private = node(children=[node("Private - restricted")],checkable=True,checked=False)
        create = node("Create",clickable=True)
        bar = node(children=[node("Create a channel"),node(**{"content-desc":"demo"}),create])
        root = node(children=[node("Visibility"),public,private,bar],
                    **{"resource-id":"com.Slack:id/container"})
        def check(name="demo",secret=False):
            d.cli = Mock(return_value={"rawData":json.dumps({"hierarchy":[root]})})
            return reader.check_layout(d,"create-visibility",dict(name=name,is_private=secret))
        self.assertEqual(check()["is_private"],False)
        for name,private_mode in (("other",False),("demo",True)):
            with self.assertRaises(ValueError):
                check(name,private_mode)
        for item,key,value in ((public,"checked",False),(private,"checked",True),
                               (private,"checked",None),(create,"enabled",False)):
            old=item[key]
            item[key]=value
            with self.assertRaises(ValueError):
                check()
            item[key]=old
        public["checked"],private["checked"]=False,True
        self.assertTrue(check(secret=True)["is_private"])
        bar["children"][1]["content-desc"]="demo, private"
        self.assertTrue(check(secret=True)["is_private"])
        with self.assertRaises(ValueError):
            check("other",True)
        public["checked"],private["checked"]=True,False
        with self.assertRaises(ValueError):
            check()
        d.tap.assert_not_called()
