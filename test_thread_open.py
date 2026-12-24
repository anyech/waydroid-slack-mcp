import unittest
from unittest.mock import Mock,patch
from waydroid_slack_mcp import reader,server
from waydroid_slack_mcp.android import Channel
from test_scan import screen
from test_channel import n
from hashlib import sha256

URL="https://demo.slack.com/archives/C12345678/p1700000000000001"
PROFILE={"author":"Alex","sha256":sha256(b"root").hexdigest()}

class OpenThread(unittest.TestCase):
    def device(self):
        d=Channel()
        d.size=(780,838)
        d.header=d.hide_keyboard=d.empty=d.wait_clipboard=Mock()
        d.view=Mock(return_value=[])
        d.solo_channel=Mock(return_value=True)
        d.open_thread=Mock()
        d.link=Mock(return_value="1700000000.000001")
        d.anchor_pages=Mock(return_value=[([],screen("unrelated")[2]),([],screen("root")[2])])
        return d

    def test_narrow(self):
        d=self.device()
        reader.open_scan_thread(d,"demo",URL,PROFILE)
        d.link.assert_called_once_with("root")
        d.open_thread.assert_called_once_with(readback=True)

    def test_mismatch(self):
        for mode in ("multi","digest","wrong_ts","draft"):
            d=self.device()
            if mode=="multi":d.solo_channel.return_value=False
            if mode=="wrong_ts":d.link.return_value="1700000000.000002"
            if mode=="draft":d.empty=Mock(side_effect=ValueError)
            with self.assertRaises(ValueError):
                reader.open_scan_thread(d,"demo",URL,PROFILE if mode!="digest" else PROFILE|{"sha256":"a"*64})
            d.open_thread.assert_not_called()
            if mode!="wrong_ts":d.link.assert_not_called()

    def test_clipped_parent_never_uses_center(self):
        d=self.device()
        d.unlocked=Mock()
        d.foreground=Mock(return_value="com.Slack")
        d.adb=Mock()
        d.tap=Mock()
        d.scan_parent_margin=True
        nodes=screen("root")
        box=nodes[2]
        box["rect"]["x"]=0
        row=box["children"][0]
        row["rect"].update(x=0,width=300,height=184)
        row["children"][0]["rect"].update(x=80,width=200,height=184)
        with patch("time.sleep"):
            d.press_parent(nodes,row)
        d.tap.assert_not_called()
        d.adb.assert_called_once()

    def test_dispatch_rejects_resume_or_missing_proofs(self):
        name="slack_scan_thread"
        args=dict(pages=1,open_from_channel=True,include_parent=True,include_links=True,direction="newer")
        with patch.dict(server.schemas,{name:{"type":"object"}}),patch.object(reader,"read") as read:
            for change in ({"cursor":"a"*64},{"include_links":False},{"include_parent":False},{"direction":"older"}):
                self.assertEqual(server.dispatch(name,args|change)["reason"],"invalid_scan_options")
            read.assert_not_called()


class PeerRead(unittest.TestCase):
    def setUp(self):
        self.profile = PROFILE | {"peer_workspace":"Example"}
        self.d = OpenThread().device()
        self.d.solo_channel.return_value = False
        self.d.submit = self.d.fill = Mock()
        self.d.thread_link = Mock(return_value="1700000000.000001")
        self.d.reveal_parent = Mock()
        self.verify = self.enterContext(patch.object(reader, "verified_channel_details",
            return_value={"channel_link":URL.rsplit("/",1)[0]}))
        self.d.toolbar = Mock(return_value=n("toolbar_compose",children=[
            n("label","Private"), n("title","demo"), n("count","12 members")]))
        self.d.view.return_value = screen("root")
        self.d.anchor_pages.return_value = [(self.d.view.return_value,self.d.view.return_value[2])]

    def tearDown(self):
        self.d.submit.assert_not_called()

    def test_verified_peer(self):
        reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.verify.assert_called_once_with(self.d, {"workspace":"Example","channel":"demo"},
                                            URL.rsplit("/",1)[0], from_channel=True)
        self.d.link.assert_called_once_with("root","Alex")
        self.d.open_thread.assert_called_once_with(readback=True)
        self.d.thread_link.assert_called_once()
        self.assertFalse(self.d.by_timestamp)

    def test_invalid(self):
        for change in ({"peer_workspace":""},{"author":"Other"},{"sha256":"0"*64}):
            with self.assertRaises(ValueError):
                reader.open_scan_thread(self.d,"demo",URL,self.profile|change)
        self.d.link.assert_not_called()
        self.d.open_thread.assert_not_called()

    def test_mismatch(self):
        self.verify.return_value = {"channel_link":URL.rsplit("/",1)[0]+"9"}
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.link.assert_not_called()
        self.verify.return_value = {"channel_link":URL.rsplit("/",1)[0]}
        self.d.link.return_value = "1700000000.000009"
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.open_thread.assert_not_called()

    def test_wrong_thread_after_open(self):
        self.d.thread_link.return_value = "1700000000.000009"
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.thread_link.assert_called_once()

    def test_only_private_group_with_author(self):
        fields = self.d.toolbar.return_value["children"]
        for privacy, count in (("Public","12 members"), ("Private","1 member"),
                               ("Private","12 members")):
            fields[0]["text"], fields[2]["text"] = privacy, count
            if privacy == "Private" and count == "12 members":
                self.d.view.return_value[2]["children"][0]["children"].pop()
            with self.assertRaises(ValueError):
                reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.link.assert_not_called()
        self.d.open_thread.assert_not_called()

    @patch("time.sleep")
    def test_no_replies_never_opens_composer(self, _):
        self.d.open_thread = Channel.open_thread.__get__(self.d)
        self.d.row = Mock(return_value=self.d.view.return_value[2]["children"][0])
        self.d.tap = Mock()
        self.d.press_parent = Mock()
        with self.assertRaises(ValueError):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.tap.assert_not_called()
        self.d.press_parent.assert_not_called()

    def test_blocked_peer_then_verified(self):
        from waydroid_slack_mcp.android import NoSafeMargin
        pages=[screen("unrelated"),screen("root"),screen("root")]
        self.d.anchor_pages.return_value=[(p,p[2]) for p in pages]
        self.d.link.side_effect=[NoSafeMargin("blocked"),"1700000000.000001"]
        reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.assertEqual(self.d.link.call_count,2)
        self.assertTrue(all(c.args==("root","Alex") for c in self.d.link.call_args_list))
        self.d.open_thread.assert_called_once_with(readback=True)

    def test_all_peer_rows_blocked_or_menu_failed(self):
        from waydroid_slack_mcp.android import NoSafeMargin
        self.d.anchor_pages.return_value*=2
        self.d.link.side_effect=NoSafeMargin("blocked")
        with self.assertRaisesRegex(ValueError,"message_margin_unavailable"):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.assertEqual(self.d.link.call_count,2)
        self.d.link.reset_mock()
        self.d.link.side_effect=ValueError("menu")
        with self.assertRaisesRegex(ValueError,"menu"):
            reader.open_scan_thread(self.d,"demo",URL,self.profile)
        self.d.link.assert_called_once()
        self.d.open_thread.assert_not_called()

    def test_peer_short_card_clock(self):
        from test_link_press import node
        d=self.d
        d.link=Channel.link.__get__(d)
        d.tap,d.adb=Mock(),Mock()
        d.copy_timestamp=Mock(return_value="1700000000.000001")
        clock=dict(node("message_time",188,391,70,23,"11:00"),ref="@e15")
        header=node("header_container",81,389,182,27,children=[
            node("name",81,389,97,27,"Alex"),clock])
        row=node("message_layout",0,384,780,62,children=[
            node("icon",18,394,45,45),header,node("msg_text",81,416,681,25,"root")])
        box=node("messages_list",0,95,780,619,children=[row])
        d.view.return_value=[box]
        d.anchor_pages.return_value=[([box],box)]
        reader.open_scan_thread(d,"demo",URL,self.profile)
        d.tap.assert_called_once_with(clock,True)
        d.adb.assert_not_called()
        d.copy_timestamp.assert_called_once_with(False)

    def test_obstruction_reason_at_dispatch(self):
        from waydroid_slack_mcp.android import NoSafeMargin
        tool="slack_scan_thread"
        with patch.dict(server.schemas,{tool:{"type":"object"}}), \
             patch.object(reader,"read",side_effect=NoSafeMargin("private detail")):
            result=server.dispatch(tool,dict(pages=1))
        self.assertEqual(result,dict(status="unavailable",reason="message_margin_unavailable"))

class ThreadDiscovery(unittest.IsolatedAsyncioTestCase):
    async def test_opener_permissions(self):
        import json, sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        base = dict(WAYDROID_SLACK_SCAN_THREAD_TITLE="demo",
                    WAYDROID_SLACK_SCAN_THREAD_LINK_TARGET=URL,
                    WAYDROID_SLACK_DETAILS_LINK=URL.rsplit("/",1)[0],
                    WAYDROID_SLACK_DETAILS_PROFILE=json.dumps(dict(channel="demo",workspace="Example")),
                    WAYDROID_SLACK_NAVIGATE_CHANNEL="1", WAYDROID_SLACK_SCAN_FROM_SEARCH="1",
                    WAYDROID_SLACK_THREAD_HOME_WORKSPACE="Example",WAYDROID_SLACK_GRANT="")
        nav={"from_home","from_search","open_from_channel"}
        for options, expected in ((PROFILE,nav),(PROFILE|{"peer_workspace":"Example"},{"open_from_channel"}),
                                  (PROFILE|{"peer_workspace":""},set()),({"author":"Alex"},set()),
                                  (None,set())):
            with self.subTest(options=options):
                env=base|dict(WAYDROID_SLACK_THREAD_OPENER=json.dumps(options or PROFILE))
                if options is None:
                    env["WAYDROID_SLACK_SCAN_ALLOWLIST"]="{}"
                params=StdioServerParameters(command=sys.executable,args=["-B","-m","waydroid_slack_mcp"],env=env)
                async with stdio_client(params) as streams,ClientSession(*streams) as client:
                    await client.initialize()
                    tool=next(t for t in (await client.list_tools()).tools if t.name=="slack_scan_thread")
                    self.assertEqual(nav.intersection(tool.inputSchema["properties"]),expected)

    def test_invalid_configuration_disables_navigation(self):
        import json
        valid=json.dumps(PROFILE)
        duplicate=valid[:-1]+', "author":"Other"}'
        for value in (duplicate,"null","{",json.dumps(PROFILE|{"author":2}),json.dumps(PROFILE|{"sha256":None})):
            self.assertIsNone(server.configured_thread_opener(value,URL))
        self.assertIsNone(server.configured_thread_opener(valid,URL+"?x"))
        self.assertEqual(server.configured_thread_opener(valid,URL),PROFILE)

class SplitParent(unittest.TestCase):
    def test_two_file_parent(self):
        from waydroid_slack_mcp.android import walk
        from copy import deepcopy
        for case in ("ok","author","body","gap","spacing","missing","reordered","changed"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                d.p=dict(channel="demo",private=True,author="Alex",anchor_author="Alex",anchor="root")
                def content(name):
                    return n("message_details_content",children=[n("file_frame_layout",children=[n("file_name",name)])])
                a=n("message_details_layout",children=[n("message_details_header",children=[n("name","Alex")]),content("a.html")])
                a["children"][1]["children"].append(n("msg_text","root"))
                button=dict(n("overflow_actions_icon"),clickable=True)
                b=n("message_details_layout",children=[content("b.html"),n("reactions_layout"),
                    n("message_details_thread_actions_bar",children=[button])])
                b["rect"]["y"]=21 if case=="spacing" else a["rect"]["y"]+a["rect"]["height"]
                if case=="author": b["children"].append(n("name","Alex"))
                if case=="body": b["children"].append(n("msg_text","root"))
                if case=="missing": b["children"][0]["children"].clear()
                items=[a,b]
                if case=="gap": items.insert(1,n("message_layout"))
                if case=="reordered": items.reverse()
                nodes=list(walk([n("toolbar_subtitle",d.subtitle()),n("replies_list",children=items)]))
                fresh=deepcopy(nodes)
                if case=="changed":
                    next(x for x in fresh if x.get("text")=="b.html")["text"]="c.html"
                d.view=Mock(return_value=fresh)
                d.tap,d.copy_timestamp=Mock(),Mock(return_value="1700000000.000001")
                if case=="ok":
                    self.assertTrue(d.parent_complete(nodes))
                    self.assertEqual(d.thread_link(nodes),"1700000000.000001")
                    d.tap.assert_called_once_with(button)
                else:
                    with self.assertRaises(ValueError):
                        d.thread_link(nodes)
                    d.tap.assert_not_called()
