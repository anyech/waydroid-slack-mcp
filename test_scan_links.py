import unittest
from unittest.mock import Mock, patch

from test_scan import screen
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel

BASE = "https://demo.slack.com/archives/C12345678"
ROOT = "1700000000.000001"
A = BASE + "/p1700000000000002"
B = BASE + "/p1700000000000003"
QUERY = "?thread_ts=" + ROOT + "&cid=C12345678"


@patch("time.sleep")
class Links(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.adb = Mock()
        self.device.tap = Mock()
        self.device.view = Mock(return_value=screen("same"))
        self.device.copy_message_url = Mock()

    def scan(self, links, thread=False):
        self.device.copy_message_url.side_effect = links
        if thread:
            self.device.view.return_value = screen("same", thread=True)
        return reader.scan(self.device, "demo", len(links), thread=thread,
                           target=BASE + ("/p1700000000000001" if thread else ""))

    def test_reusable_search_evidence(self, sleep):
        import hashlib
        body = "标题\n 引用行\n"
        self.device.view.return_value = screen(body)
        result = self.scan([A, B, B])
        pins = [row["known_message"] for page in result["pages"] for row in page]
        self.assertEqual(pins, [
            {"permalink":url, "body_sha256":hashlib.sha256(body.encode()).hexdigest()}
            for url in (A, B)])
        reply = self.scan([A + QUERY], True)["pages"][0][0]
        self.assertEqual(reply["known_message"]["permalink"], A + QUERY)
        plain = reader.scan(self.device, "demo", 1, thread=True)
        self.assertNotIn("known_message", plain["pages"][0][0])

    def test_identical_text(self, sleep):
        result = self.scan([A, B, B])
        self.assertEqual([p[0]["ts"] for p in result["pages"]],
                         ["1700000000.000002", "1700000000.000003"])
        self.assertFalse(result["complete"])
        self.assertFalse(result["overlap_possible"])

    def test_thread(self, sleep):
        row = self.scan([A + QUERY], True)["pages"][0][0]
        self.assertEqual(row["thread_ts"], ROOT)
        self.assertEqual(row["permalink"], A + QUERY)
        self.assertNotIn("broadcast", row)

    def test_broadcast(self, sleep):
        row = self.scan([A + QUERY])["pages"][0][0]
        self.assertTrue(row["broadcast"])
        self.assertEqual(row["thread_ts"], ROOT)

    def test_overlap(self, sleep):
        from copy import deepcopy
        nodes = screen("same")
        listing = nodes[2]
        another = deepcopy(listing["children"][0])
        for node in [another, *another["children"]]:
            node["rect"]["y"] += 40
        listing["children"].append(another)
        self.device.view.return_value = nodes
        self.device.copy_message_url.side_effect = [A, B, B, BASE + "/p1700000000000004"]
        result = reader.scan(self.device, "demo", 2, target=BASE)
        self.assertEqual([len(p) for p in result["pages"]], [2, 1])
        self.assertEqual(result["pages"][1][0]["ts"], "1700000000.000004")

    def test_mismatch(self, sleep):
        for url in (A, A + QUERY.replace(ROOT, "1700000000.000010"),
                    A.replace("demo.", "other.") + QUERY,
                    A.replace("C12345678", "C87654321") + QUERY):
            with self.assertRaises(ValueError):
                self.scan([url], True)

    def test_changed_screen(self, sleep):
        self.device.view.side_effect = [screen("one"), screen("changed")]
        with self.assertRaises(ValueError):
            self.scan([A])

    def test_no_clipboard_by_default(self, sleep):
        reader.scan(self.device, "demo", 1)
        self.device.tap.assert_not_called()
        self.device.copy_message_url.assert_not_called()

    def test_directional_overlap_before_filters(self, sleep):
        listing = {"rect": {"x": 0, "y": 40, "width": 300, "height": 400}}
        for older, newer, gap in [
            ("123", "234", False),
            ("123", "123", False),
            ("123", "345", False),
            ("123", "45", True),
            ("123", "324", True),
            ("123", "134", True),
            ("123", "2341", True),
            ("234", "123", True),
        ]:
            for forward in (True, False):
                with self.subTest(older=older, newer=newer, forward=forward):
                    pair = (older, newer) if forward else (newer, older)
                    pages = iter((listing, [{"ts": x, "text": x} for x in ids]) for ids in pair)
                    extra, data, _ = reader._paginate(self.device, lambda: next(pages),
                        lambda row: False, [], 2, None, "ts", reverse=forward)
                    self.assertFalse(any(data))
                    self.assertEqual(extra["gap_detected"], gap)

    def test_long_body_uses_clear_row_margin(self, sleep):
        from test_channel import n
        self.device.unlocked = Mock()
        self.device.foreground = Mock(return_value="com.Slack")
        nodes = screen("long")
        nodes[2]["rect"]["x"] = 0
        row = nodes[2]["children"][0]
        body = row["children"][0]
        row["rect"].update(x=0,width=300,height=300)
        body["rect"].update(x=80,width=200,height=280)
        self.device.view.return_value = nodes
        self.scan([A])
        self.device.adb.assert_called_once_with("shell","input swipe 40 200 40 200 700")
        self.device.tap.assert_not_called()
        avatar = n("avatar")
        avatar["rect"].update(x=20,y=180,width=45,height=45)
        row["children"].append(avatar)
        self.scan([A])
        self.device.adb.assert_called_once()
        self.device.tap.assert_called_once_with(body,True)

    def test_backward_join_requires_verified_parent_bridge(self, sleep):
        from copy import deepcopy
        root_url = BASE + "/p1700000000000001"
        root = screen("root", thread=True)
        listing = next(x for x in root if x.get("identifier")=="com.Slack:id/replies_list")
        row = listing["children"][0]
        row["identifier"]="com.Slack:id/message_details_layout"
        row["children"].pop()
        both = deepcopy(root)
        next(x for x in both if x.get("identifier")=="com.Slack:id/replies_list")["children"].append(
            next(x for x in screen("reply",thread=True) if x.get("identifier")=="com.Slack:id/message_layout"))
        def run(start, url):
            self.device.adb.reset_mock()
            self.device.view.side_effect = lambda: root if self.device.adb.called else start
            self.device.copy_message_url.side_effect = [A + QUERY, url]
            return reader.scan(self.device, "demo", 2, thread=True, target=root_url, include_parent=True)
        self.assertTrue(run(screen("reply", thread=True), root_url)["gap_detected"])
        result = run(both, root_url)
        self.assertFalse(result["gap_detected"])
        self.assertNotIn("parent",result)
        self.assertFalse(result["complete"])
        with self.assertRaises(ValueError):
            run(both, B)

    def test_link_scan_preserves_bound_navigation_profile(self, sleep):
        original = {"host":"demo.slack.com","channel_id":"C12345678","channel":"demo"}
        self.device.p = original
        self.scan([A])
        self.assertIs(self.device.p, original)
        with self.assertRaises(ValueError):
            self.scan([A.replace("demo.", "other.")])
        self.assertIs(self.device.p, original)

    def test_multiple_attachment_targets(self, sleep):
        targets=[dict(channel="demo",author="Alex",filename="same.pdf",permalink=p) for p in (B,A)]
        def identify(device, item):
            return dict(item,file_id="F12345678" if item["permalink"]==A else "F12345679",text="private")
        self.device.copy_message_url.side_effect=[A,B]
        with patch.object(reader,"file_identity",side_effect=identify):
            result=reader.scan(self.device,"demo",2,target=BASE,file_profile=targets)
        self.assertEqual([p[0]["attachment"] for p in result["pages"]],[
            dict(filename="same.pdf",file_id="F12345678"),dict(filename="same.pdf",file_id="F12345679")])
        self.assertNotIn("private",str(result))

    def test_multiple_attachment_targets_invalid(self,sleep):
        connection=self.enterContext(patch.object(reader,"open_device",side_effect=AssertionError("device opened")))
        p=dict(channel="demo",author="Alex",filename="same.pdf",permalink=A)
        for profiles in ([],[p,p],[p,dict(p,permalink=B,channel="other")],
                         [p,dict(p,permalink=B.replace("demo.","other."))],[p,dict(p,permalink=B+"?x")]):
            with self.assertRaises(ValueError):
                reader.read("demo","",limit=1,target=BASE,file_profile=profiles)

    def test_same_post_files(self,sleep):
        targets=[dict(channel="demo",author="Alex",filename=f,permalink=A) for f in ("a.pdf","b.html")]
        self.device.copy_message_url.return_value=A
        def scan():
            return reader.scan(self.device,"demo",1,target=BASE,file_profile=targets)["pages"][0][0]
        values=[dict(t,file_id="F1234567"+str(i)) for i,t in enumerate(targets)]
        with patch.object(reader,"file_identity",side_effect=values):
            row=scan()
        self.assertEqual(row["attachments"],[dict(filename=t["filename"],file_id=t["file_id"]) for t in values])
        self.assertNotIn("attachment",row)
        with patch.object(reader,"file_identity",side_effect=[values[0],dict(values[1],file_id=values[0]["file_id"])]):
            with self.assertRaises(ValueError):
                scan()
        with patch.object(reader,"file_identity",side_effect=values+[values[0],dict(values[1],file_id="F99999999")]):
            with self.assertRaises(ValueError):
                reader.scan(self.device,"demo",2,target=BASE,file_profile=targets)
        for group in ([targets[0],dict(targets[1],author="Other")],
                      [dict(targets[0],filename=f"{i}.pdf") for i in range(5)]):
            with self.assertRaises(ValueError):
                reader.scan_file_targets(group,"demo",BASE,False,None)

    def test_same_post_sibling_replaced_during_lookup(self,sleep):
        from test_channel import n
        from copy import deepcopy
        targets=[dict(channel="demo",author="Alex",filename=f,permalink=A) for f in ("a.pdf","b.html")]
        nodes=screen("same")
        nodes[2]["children"][0]["children"].extend([n("file_name",t["filename"]) for t in targets])
        self.device.view.return_value=nodes
        self.device.copy_message_url.return_value=A
        def identify(device,item):
            if item["filename"]=="b.html":
                changed=deepcopy(nodes)
                changed[2]["children"][0]["children"][-2]["text"]="other.pdf"
                device.view.return_value=changed
            return dict(item,file_id="F12345678" if item["filename"]=="a.pdf" else "F12345679")
        with patch.object(reader,"file_identity",side_effect=identify), self.assertRaises(ValueError):
            reader.scan(self.device,"demo",1,target=BASE,file_profile=targets)

    def test_thread_file_binding(self, sleep):
        root=BASE+"/p1700000000000001"
        item=dict(channel="demo",author="Alex",filename="demo.html",permalink=A+QUERY)
        self.device.view.return_value=screen("same",thread=True)
        self.device.copy_message_url.return_value=A+QUERY
        info=dict(item,file_id="F12345678",text="private")
        with patch.object(reader,"file_identity",return_value=info) as lookup:
            result=reader.scan(self.device,"demo",1,thread=True,target=root,file_profile=[item])
            row=result["pages"][0][0]
            self.assertEqual(row["thread_ts"],ROOT)
            self.assertEqual(row["attachment"],{"filename":"demo.html","file_id":"F12345678"})
            self.assertNotIn("private",str(result))
            lookup.assert_called_once_with(self.device,item)
            lookup.reset_mock()
            self.device.copy_message_url.return_value=B+QUERY
            reader.scan(self.device,"demo",1,thread=True,target=root,file_profile=[item])
            lookup.assert_not_called()
        with patch.object(reader,"open_device") as connect:
            for url in (A,root+QUERY,A+QUERY.replace(ROOT,"1699999999.123456"),
                        A+QUERY[:-1]+"9",A.replace("demo.","other.")+QUERY):
                with self.assertRaises(ValueError):
                    reader.read("demo","",thread=True,limit=1,target=root,file_profile=[dict(item,permalink=url)])
            connect.assert_not_called()

    def test_file_binding(self, sleep):
        profile = dict(channel="demo",author="Alex",filename="demo.txt",permalink=A,
                       file_text_id="F12345678",file_todo_id="F12345678")
        self.device.copy_message_url.return_value = A
        result = dict(filename="demo.txt",file_id="F12345678",permalink=A,text="hidden",todo_action="add")
        with patch.object(reader,"file_identity",return_value=result) as lookup:
            def scan(**kwargs):
                return reader.scan(self.device,"demo",1,target=BASE,file_profile=profile,**kwargs)["pages"][0]
            self.assertEqual(scan(query="absent"),[])
            self.device.copy_message_url.return_value = B
            self.assertNotIn("attachment",scan()[0])
            with self.assertRaises(ValueError):
                scan(allowed={ROOT:"0"*64})
            lookup.assert_not_called()
            self.device.copy_message_url.return_value = A
            self.assertEqual(scan()[0]["attachment"],dict(filename="demo.txt",file_id="F12345678"))
            self.assertEqual(set(lookup.call_args.args[1]),{"channel","author","filename","permalink"})
            result["file_id"]="F12345679"
            with self.assertRaises(ValueError):
                scan()

    def test_parent_link_avoids_rich_text_center(self, sleep):
        from test_channel import n
        d=self.device
        nodes=screen("linked")
        box=nodes[2]
        box["rect"]["x"]=0
        row=box["children"][0]
        row["rect"].update(x=0,width=300,height=300)
        body=row["children"][0]
        body["rect"].update(x=80,width=200,height=280)
        d.view.return_value=nodes
        d.row=Mock(return_value=row)
        d.copy_timestamp=Mock(return_value=ROOT)
        d.unlocked=Mock()
        d.foreground=Mock(return_value="com.Slack")
        self.assertEqual(d.link("linked"),ROOT)
        d.adb.assert_called_once_with("shell","input swipe 40 200 40 200 700")
        avatar=n("avatar")
        avatar["rect"].update(x=20,y=180,width=45,height=45)
        row["children"].append(avatar)
        with self.assertRaises(ValueError):
            d.link("linked")
        d.adb.assert_called_once()
        d.tap.assert_not_called()

    def test_open_thread_avoids_rich_center(self, sleep):
        from test_channel import n
        for readback in (True, False):
            d=self.device
            d.p={"anchor":"linked","anchor_author":"Alex"}
            d.by_timestamp=True
            d.unlocked=Mock()
            d.foreground=Mock(return_value="com.Slack")
            nodes=screen("linked")
            nodes[2]["rect"]["x"]=0
            row=nodes[2]["children"][0]
            row["rect"].update(x=0,width=300,height=300)
            row["children"][0]["rect"].update(x=80,width=200,height=280)
            d.row=Mock(return_value=row)
            d.view.return_value=nodes
            d.adb.reset_mock()
            with self.assertRaises(ValueError):
                d.open_thread(readback=readback)
            d.tap.assert_not_called()
            d.adb.assert_called_once_with("shell","input swipe 40 200 40 200 700")

    def test_chronological_index_keeps_scan_order(self, sleep):
        from copy import deepcopy
        nodes = screen("same")
        other = deepcopy(nodes[2]["children"][0])
        for node in [other, *other["children"]]:
            node["rect"]["y"] += 40
        nodes[2]["children"].append(other)
        self.device.view.return_value = nodes
        c = BASE + "/p1700000000000004"
        self.device.copy_message_url.side_effect = [B,c,A,B]
        result = reader.scan(self.device,"demo",2,target=BASE)
        self.assertEqual(result["chronological_index"],[[1,0],[0,0],[0,1]])
        self.assertEqual(result["pages"][0][0]["permalink"],B)
        self.assertFalse(result["gap_detected"])
        self.assertFalse(result["complete"])
        self.assertNotIn("chronological_index",reader.scan(self.device,"demo",1))

    def test_timeline_does_not_mask_gaps(self, sleep):
        result=self.scan([B+QUERY,A+QUERY],thread=True)
        self.assertEqual(result["chronological_index"],[[1,0],[0,0]])
        self.assertTrue(result["gap_detected"])

    def test_timeline_after_empty_page(self, sleep):
        self.device.copy_message_url.side_effect=[B,A]
        result=reader.scan(self.device,"demo",2,target=BASE,latest="1700000000.000003")
        self.assertEqual(result["pages"][0],[])
        self.assertEqual(result["chronological_index"],[[1,0]])


@patch("time.sleep")
class OverlapEvidence(unittest.TestCase):
    def scan(self, authors, urls, author=""):
        device = Channel()
        device.size = (780, 838)
        device.adb = device.tap = Mock()
        device.copy_message_url = Mock(side_effect=urls)
        def frame(name):
            nodes = screen("same")
            children = nodes[2]["children"][0]["children"]
            if name is None:
                children.pop()
            else:
                children[1]["text"] = name
            return nodes
        device.view = Mock(side_effect=[frame(name) for name in authors for _ in range(2)])
        return reader.scan(device, "demo", len(urls), target=BASE, author=author)

    def test_late_author_match(self, sleep):
        result = self.scan([None,"Alex"], [A,A], "Alex")
        self.assertEqual(result["chronological_index"], [[1,0]])
        self.assertEqual(result["pages"][1][0]["author"], "Alex")

    def test_clipped_author_does_not_duplicate(self, sleep):
        for authors in ([None,"Alex"], ["Alex",None]):
            result = self.scan(authors, [A,A])
            self.assertEqual(result["chronological_index"], [[0,0]])

    def test_conflicting_visible_authors(self, sleep):
        with self.assertRaises(ValueError):
            self.scan(["Alex","Sam"], [A,A], "Alex")

    def test_conflicting_thread_origin(self, sleep):
        with self.assertRaises(ValueError):
            self.scan(["Alex","Alex"], [A+QUERY,A])

    def test_resume_after_clipped_author(self, sleep):
        listing = screen("same")[2]
        hidden = {"text":"same", "ts":ROOT, "author":None}
        visible = dict(hidden, author="Alex", attachment={"file_id":"F11111111"})
        pages = iter([(listing,[hidden]),(listing,[visible])])
        cursor = reader.page_checkpoint([], [hidden])
        _, batches, _ = reader._paginate(Mock(),lambda:next(pages),
            lambda row:row["author"]=="Alex", [], 1, cursor, "ts", swipe=Mock())
        self.assertEqual(batches, [[visible]])

    def test_attachment_conflict(self, sleep):
        listing = screen("same")[2]
        pages = iter((listing,[{"text":"same","ts":ROOT,"attachment":{"file_id":fid}}])
                     for fid in ("F11111111","F22222222"))
        with self.assertRaises(ValueError):
            reader._paginate(Mock(),lambda:next(pages),lambda _:True,[],2,None,"ts",swipe=Mock())
