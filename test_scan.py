import unittest
from unittest.mock import Mock, patch
from test_channel import n
from waydroid_slack_mcp import reader, server
from waydroid_slack_mcp.android import Channel, walk


def screen(text, title="demo", thread=False):
    listing = n("replies_list" if thread else "messages_list", children=[
        n("message_layout", children=[n("msg_text", text), n("name", "Alex")])
    ])
    listing["rect"].update(height=400, width=300, y=40)
    for node in walk(listing["children"]):
        node["rect"]["y"] = 60
    bar = n("toolbar_subtitle", "#" + title) if thread else n(
        "toolbar_compose", children=[n("title", title)])
    return list(walk([bar, listing, n("message_input_field", "draft")]))


@patch("time.sleep")
class Scan(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.adb = Mock()

    def test_past_first_screen(self, sleep):
        for thread in (True, False):
            self.device.view = Mock(side_effect=[screen(t, thread=thread)
                                                 for t in ("recent", "Older", "Older")])
            r = reader.scan(self.device, "demo", 4, "old", "Alex", thread)
            self.assertEqual(r["pages"], [[], [{"text": "Older", "author": "Alex"}]])
            self.assertFalse(r["complete"])
            self.assertEqual(r["stop"], "repeated_view")

    def test_target_changed(self, sleep):
        self.device.view = Mock(side_effect=[screen("one"), screen("two", "wrong")])
        with self.assertRaises(ValueError):
            reader.scan(self.device, "demo", 2)
        self.device.adb.assert_called_once()

    def test_short_view(self, sleep):
        nodes = screen("one")
        nodes[2]["rect"]["height"] = 50
        self.device.view = Mock(return_value=nodes)
        with self.assertRaises(ValueError):
            reader.scan(self.device, "demo", 2)
        self.device.adb.assert_not_called()

    def test_limit(self, sleep):
        self.device.view = Mock(side_effect=[screen("one"), screen("two")])
        r = reader.scan(self.device, "demo", 2, "draft")
        self.assertEqual(r["pages"], [[], []])
        self.assertEqual(r["stop"], "limit")
        self.device.adb.assert_called_once()

    def test_off_by_default(self, sleep):
        for name in ("slack_scan_channel", "slack_scan_thread"):
            self.assertNotIn(name, server.schemas)
            self.assertEqual(server.dispatch(name, {})["status"], "unavailable")

class NativeBeginning(unittest.TestCase):
    def test_header_required(self):
        ui = Channel()
        ui.size = (780,838)
        ui.adb = Mock()
        phrase = "This is the very beginning of the demo channel."
        for kind, expected in (("exact",True),("body",False),("wrong",False),("partial",False)):
            nodes = screen(phrase)
            listing = next(x for x in nodes if x.get("identifier") == "com.Slack:id/messages_list")
            header = n("header_container",children=[
                n("channel_name","other" if kind=="wrong" else "demo"),
                n("description","Created earlier. "+phrase)])
            for node in walk([header]):
                node["rect"]["y"] = 45
            if kind=="partial":
                header["children"].pop()
            if kind!="body":
                listing["children"].insert(0,header)
            ui.view = Mock(return_value=nodes)
            result = reader.scan(ui,"demo",1)
            self.assertEqual(result["stop"]=="channel_beginning",expected)
            self.assertFalse(result["complete"])
        ui.adb.assert_not_called()

class ThreadBeginning(unittest.TestCase):
    def test_verified_parent_only(self):
        ui = Channel()
        ui.size = (780,838)
        nodes = screen("parent",thread=True)
        listing = next(x for x in nodes if x.get("identifier")=="com.Slack:id/replies_list")
        listing["children"][0]["identifier"]="com.Slack:id/message_details_layout"
        ui.view = Mock(return_value=nodes)
        ui.tap = Mock()
        ui.adb = Mock()
        url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        ui.copy_message_url = Mock(return_value=url)
        def scan(target, **kw):
            return reader.scan(ui,"demo",3,thread=True,target=target,include_parent=True,**kw)
        with self.assertRaises(ValueError):
            scan(None)
        with self.assertRaises(ValueError):
            scan(url,allowed={"1700000000.123456":"0"*64})
        ui.tap.assert_not_called()
        with self.assertRaises(ValueError):
            scan(url[:-1]+"7")
        result=scan(url)
        self.assertEqual(result["parent"]["ts"],"1700000000.123456")
        self.assertEqual(result["stop"],"thread_parent")
        self.assertEqual(result["pages"],[[]])
        self.assertFalse(result["complete"])
        ui.adb.assert_not_called()

    @patch("time.sleep")
    def test_forward_from_verified_root(self, sleep):
        ui = Channel()
        ui.size = (780,838)
        ui.tap = Mock()
        ui.adb = Mock()
        url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        def run():
            return reader.scan(ui,"demo",3,thread=True,target=url,include_parent=True,direction="newer")
        ui.view = Mock(return_value=screen("reply",thread=True))
        ui.copy_message_url = Mock(return_value=url)
        with self.assertRaises(ValueError):
            run()
        ui.adb.assert_not_called()
        first = screen("parent",thread=True)
        layout = next(x for x in first if x.get("identifier")=="com.Slack:id/message_layout")
        layout["identifier"]="com.Slack:id/message_details_layout"
        layout["rect"]["height"]=370
        middle = screen("parent",thread=True)
        mid = next(x for x in middle if x.get("identifier")=="com.Slack:id/message_layout")
        mid["identifier"]="com.Slack:id/message_details_layout"
        mid["rect"]["height"]=370
        mid["children"].pop()
        reply=screen("reply",thread=True)
        ui.view = Mock(side_effect=lambda:[first,middle,reply][ui.adb.call_count])
        ui.copy_message_url = Mock(side_effect=[url,url[:-1]+"7?thread_ts=1700000000.123456&cid=C12345678"])
        result=run()
        self.assertEqual(result["pages"][-1][0]["thread_ts"],result["parent"]["ts"])
        self.assertEqual(ui.adb.call_count,2)
        ui.adb.assert_called_with("shell","input swipe 151 340 151 140 500")

    def test_forward_requires_parent_before_device_access(self):
        name = "slack_scan_thread"
        with patch.dict(server.SCAN_TITLES, {name:"demo"}), patch.dict(server.schemas, {name:{"type":"object"}}), patch.object(reader,"read") as read:
            result = server.dispatch(name, {"pages":1,"include_links":True,"direction":"newer"})
            read.assert_not_called()
            self.assertEqual(result["reason"],"invalid_scan_options")

    @patch("time.sleep")
    def test_resume_across_parent_only_screen(self, sleep):
        ui = Channel()
        ui.size = (780,838)
        ui.tap = Mock()
        ui.adb = Mock()
        root = screen("root", thread=True)
        row = next(n for n in root if n.get("identifier") == "com.Slack:id/message_layout")
        row["identifier"] = "com.Slack:id/message_details_layout"
        row["rect"]["height"] = 370
        url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        ui.copy_message_url = Mock(return_value=url)
        ui.view = Mock(side_effect=lambda: screen("reply", thread=True) if ui.adb.called else root)

        def run(cursor=None):
            return reader.scan(ui, "demo", 1, thread=True, target=url, include_parent=True,
                               direction="newer", cursor=cursor)
        row["children"].pop()
        with self.assertRaises(ValueError):
            run()
        row["children"].append(n("name","Alex"))
        row["children"][-1]["rect"]["y"] = 80
        token = run()["next_cursor"]
        self.assertTrue(token)
        row["children"].pop()
        ui.copy_message_url.return_value = url[:-1]+"8"
        with self.assertRaises(ValueError):
            run(token)
        ui.adb.assert_not_called()
        ui.copy_message_url.side_effect = [url,url[:-1]+"7?thread_ts=1700000000.123456&cid=C12345678"]
        result = run(token)
        self.assertNotIn("parent",result)
        self.assertEqual(result["pages"][0][0]["ts"],"1700000000.123457")
        self.assertFalse(result["complete"])
        ui.adb.assert_called_once()

    @patch("time.sleep")
    def test_forward_coverage_uses_native_footer_before_filtering(self, sleep):
        ui = Channel()
        ui.size = (780,838)
        ui.tap = Mock()
        url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        root = screen("2 replies", thread=True)
        row = control_root = next(x for x in root if x.get("identifier")=="com.Slack:id/message_layout")
        row["identifier"] = "com.Slack:id/message_details_layout"
        reply = screen("reply", thread=True)
        def run():
            ui.adb = Mock()
            ui.view = Mock(side_effect=lambda: reply if ui.adb.called else root)
            ui.copy_message_url = Mock(side_effect=[url,url[:-1]+"7?thread_ts=1700000000.123456&cid=C12345678"])
            return reader.scan(ui,"demo",2,query="absent",thread=True,target=url,
                               include_parent=True,direction="newer")
        self.assertEqual(run()["reply_coverage"]["status"], "unknown")
        footer = n("msg_details_footer_thread_info_label", "2 replies")
        footer["rect"]["y"] = 100
        control_root["children"].append(footer)
        result = run()
        self.assertEqual(result["pages"], [[], []])
        self.assertEqual(result["reply_coverage"], {"visible_total":2,"verified":1,"status":"partial"})
        footer["text"] = "1 reply"
        result = run()
        self.assertEqual(result["reply_coverage"]["status"],"count_matched")
        self.assertFalse(result["complete"])

    @patch("time.sleep")
    def test_extended_forward_budget_stops_at_native_count(self, sleep):
        ui = Channel()
        ui.size = (780,838)
        ui.tap = Mock()
        ui.adb = Mock()
        url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        root = screen("root",thread=True)
        row = next(x for x in root if x.get("identifier")=="com.Slack:id/message_layout")
        row["identifier"]="com.Slack:id/message_details_layout"
        row["rect"]["height"]=370
        footer = n("msg_details_footer_thread_info_label","2 replies")
        footer["rect"]["y"]=80
        row["children"].append(footer)
        def view():
            if ui.adb.call_count < 7:
                return root
            return screen("identical",thread=True)
        ui.view = Mock(side_effect=view)
        ui.copy_message_url = Mock(side_effect=[url]+[
            url[:-1]+i+"?thread_ts=1700000000.123456&cid=C12345678" for i in "778"])
        opts = dict(thread=True,target=url,include_parent=True,direction="newer")
        for bad in (dict(direction="older"),dict(allowed={}),dict(thread=False)):
            with self.assertRaises(ValueError):
                reader.scan(ui,"demo",16,**(opts|bad))
        with self.assertRaises(ValueError):
            reader.scan(ui,"demo",17,**opts)
        ui.view.assert_not_called()
        result = reader.scan(ui,"demo",16,**opts)
        self.assertEqual(result["stop"],"reply_count_matched")
        self.assertTrue(result["next_cursor"])
        self.assertEqual(result["reply_coverage"]["verified"],2)
        self.assertEqual(sum(map(len,result["pages"])),2)
        self.assertEqual(ui.adb.call_count,9)
        self.assertFalse(result["complete"])


class SearchStart(unittest.TestCase):
    def setUp(self):
        self.profile = dict(channel="demo", workspace="Example")
        self.link = "https://example.slack.com/archives/C12345678"
        self.open = self.enterContext(patch.object(reader, "open_device"))
        self.verify = self.enterContext(patch.object(reader, "verified_channel_details"))
        self.scan = self.enterContext(patch.object(reader, "scan"))

    def read(self, **kwargs):
        return reader.read("demo", "", target=self.link, limit=1,
                           channel_search=self.profile, **kwargs)

    def test_reject_before_device(self):
        for opts in ({"thread": True}, {"cursor":"a"*64}, {"allowed":{}}):
            with self.assertRaises(ValueError):
                self.read(**opts)
        self.profile["channel"] = "other"
        with self.assertRaises(ValueError):
            self.read()
        self.open.assert_not_called()

    def test_wrong_link(self):
        self.verify.return_value = {"channel_link": self.link[:-1]+"9"}
        with self.assertRaises(ValueError):
            self.read()
        self.scan.assert_not_called()

    def test_same_device(self):
        self.verify.return_value = {"channel_link": self.link}
        self.assertIs(self.read(), self.scan.return_value)
        self.open.assert_called_once()
        self.verify.assert_called_once_with(self.open.return_value, self.profile,
                                            self.link, from_search=True)
        self.assertIs(self.scan.call_args.args[0], self.open.return_value)
        self.assertNotIn("channel_search", self.scan.call_args.kwargs)

    def test_home_display_does_not_replace_details_identity(self):
        self.verify.return_value = {"channel_link": self.link}
        with patch.object(reader,"channel_search_from_home") as start:
            self.read(home_workspace="Home label")
            start.assert_called_once_with(self.open.return_value,"Home label","demo")
            self.verify.assert_called_once_with(self.open.return_value,self.profile,self.link,from_search=True)
            self.assertNotIn("home_workspace",self.scan.call_args.kwargs)

    def test_home_thread(self):
        target=self.link+"/p1700000000000001"
        opener=dict(author="Me",sha256="a"*64)
        opts=dict(thread=True,limit=1,target=target,opener=opener,channel_search=self.profile,
                  home_workspace="Home",include_parent=True,direction="newer")
        for changed in (dict(cursor="a"*64),dict(opener=opener|{"peer_workspace":"Example"}),
                        dict(opener=None),dict(allowed={}),dict(direction="older"),dict(include_parent=False)):
            with self.assertRaises(ValueError):
                reader.read("demo","",**(opts|changed))
        self.open.assert_not_called()
        with patch.object(reader,"channel_search_from_home") as start, patch.object(reader,"open_scan_thread") as locate:
            self.verify.return_value={"channel_link":self.link+"9"}
            with self.assertRaises(ValueError):
                reader.read("demo","",**opts)
            locate.assert_not_called()
            self.scan.assert_not_called()
            self.verify.return_value={"channel_link":self.link}
            reader.read("demo","",**opts)
            start.assert_called_with(self.open.return_value,"Home","demo")
            locate.assert_called_once_with(self.open.return_value,"demo",target,opener)
            self.assertEqual(self.scan.call_args.kwargs["root_pin"],opener)

    def test_thread_search(self):
        target = self.link + "/p1700000000000001"
        opener = dict(author="Me", sha256="a"*64)
        opts = dict(thread=True, limit=2, channel_search=self.profile, opener=opener,
                    direction="newer", include_parent=True, target=target)
        for change in ({"opener":None}, {"opener":{"author":"Me"}},
                       {"cursor":"a"*64}, {"target":target+"?other=1"},
                       {"direction":"older"}, {"include_parent":False}):
            with self.assertRaises(ValueError):
                reader.read("demo", "", **(opts | change))
        self.open.assert_not_called()
        with patch.object(reader, "open_scan_thread") as locate:
            self.verify.return_value = {"channel_link": self.link+"9"}
            with self.assertRaises(ValueError):
                reader.read("demo", "", **opts)
            locate.assert_not_called()
            self.scan.assert_not_called()
            self.verify.return_value = {"channel_link": self.link}
            reader.read("demo", "", **opts)
            self.verify.assert_called_with(self.open.return_value, self.profile,
                                           self.link, from_search=True)
            locate.assert_called_once_with(self.open.return_value, "demo", target, opener)
            self.assertEqual(self.scan.call_args.args[6], target)


class PinnedRoot(unittest.TestCase):
    def setUp(self):
        from hashlib import sha256
        self.enterContext(patch("time.sleep"))
        self.ui = Channel()
        self.ui.size = (780, 838)
        self.ui.adb = Mock()
        self.ui.tap = Mock()
        self.target = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        self.ui.copy_message_url = Mock(return_value=self.target)
        self.enterContext(patch.object(reader, "open_device", return_value=self.ui))
        self.enterContext(patch.object(reader, "open_scan_thread"))
        self.profile = {"author":"Alex", "sha256":sha256(b"parent").hexdigest()}

    def frame(self, text="parent", author="Alex"):
        nodes = screen(text, thread=True)
        root = next(n for n in nodes if n.get("identifier") == "com.Slack:id/message_layout")
        root["identifier"] = "com.Slack:id/message_details_layout"
        if author is None:
            root["children"].pop()
        else:
            root["children"][1]["text"] = author
        return nodes

    def read(self, pages=1):
        return reader.read("demo", "", thread=True, limit=pages, target=self.target,
                           direction="newer", include_parent=True, opener=self.profile)

    def test_replaced_before_read(self):
        for frame in (self.frame("edited"), self.frame(author="Other")):
            self.ui.view = Mock(return_value=frame)
            with self.assertRaises(ValueError):
                self.read()
        self.ui.copy_message_url.assert_not_called()

    def test_changed_mid_scan(self):
        self.ui.view = Mock(side_effect=lambda: self.frame("edited" if self.ui.adb.called else "parent"))
        with self.assertRaises(ValueError):
            self.read(2)

    def test_same_body_clipped_author(self):
        self.ui.view = Mock(side_effect=lambda: self.frame(author=None if self.ui.adb.called else "Alex"))
        self.assertEqual(self.read(2)["parent"]["author"], "Alex")
