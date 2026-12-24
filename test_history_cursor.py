import unittest
from unittest.mock import Mock, patch

from test_scan import screen
from test_scan_links import A, B, BASE, ROOT
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel

C = BASE + "/p1700000000000004"


@patch("time.sleep")
class HistoryCursor(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.view = Mock(return_value=screen("same"))
        self.device.tap = Mock()
        self.device.adb = Mock()
        self.device.copy_message_url = Mock()

    def run_scan(self, links, **filters):
        self.device.copy_message_url.side_effect = links
        return reader.scan(self.device, "demo", 1, target=BASE, **filters)

    def test_resume(self, sleep):
        first = self.run_scan([B])
        second = self.run_scan([B, A], cursor=first["next_cursor"])
        self.assertEqual(second["pages"][0][0]["permalink"], A)
        self.assertTrue(second["gap_detected"])
        self.assertFalse(second["complete"])
        self.device.adb.assert_called_once()

    def test_mismatch_before_swipe(self, sleep):
        token = self.run_scan([B])["next_cursor"]
        for links, args in (([C], {}), ([B], {"query": "changed"}), ([B], {"oldest": ROOT})):
            with self.assertRaises(reader.StaleCursor):
                self.run_scan(links, cursor=token, **args)
        self.device.adb.assert_not_called()

    def test_stuck(self, sleep):
        token = self.run_scan([B])["next_cursor"]
        result = self.run_scan([B, B], cursor=token)
        self.assertEqual(result["pages"], [])
        self.assertEqual(result["stop"], "repeated_view")
        self.assertIsNone(result["next_cursor"])

    def test_bounds(self, sleep):
        stamp = "1700000000.000002"
        self.assertEqual(self.run_scan([A], oldest=stamp)["pages"], [[]])
        self.assertEqual(self.run_scan([A], latest=stamp)["pages"], [[]])
        self.assertTrue(self.run_scan([A], oldest=stamp, inclusive=True)["pages"][0])
        with self.assertRaises(ValueError):
            self.run_scan([A], oldest=stamp, latest=ROOT)

    def test_unlinked(self, sleep):
        with self.assertRaises(ValueError):
            reader.scan(self.device, "demo", 1, oldest=ROOT)
        self.device.view.assert_not_called()

    def test_count_stop_then_immediate_repeat(self, sleep):
        from parity_reads import thread_traversal
        from test_channel import n
        target = BASE + "/p" + ROOT.replace(".", "")
        url = A + "?thread_ts=" + ROOT + "&cid=C12345678"
        first = screen("parent",thread=True)
        card = first[1]["children"][0]
        card["identifier"]="com.Slack:id/message_details_layout"
        footer = n("msg_details_footer_thread_info_label","1 reply")
        footer["rect"]["y"]=80
        card["children"].append(footer)
        reply=screen("reply",thread=True)
        self.device.view.side_effect=lambda:reply if self.device.adb.called else first
        self.device.copy_message_url.side_effect=[target,url,url,url]
        opts=dict(thread=True,target=target,include_parent=True,direction="newer")
        start=reader.scan(self.device,"demo",16,**opts)
        self.assertEqual(start["stop"],"reply_count_matched")
        end=reader.scan(self.device,"demo",1,cursor=start["next_cursor"],**opts)
        self.assertEqual(end["stop"],"repeated_view")
        self.assertFalse(end["complete"])
        self.assertIsNone(end["next_cursor"])
        refs=[dict(status="confirmed",message_ts="1700000000.000002",permalink=url)]
        self.assertEqual(thread_traversal(refs,[start,end]),"no_progress")
        self.assertEqual(thread_traversal(refs,[start,dict(end,resume_cursor="b"*64)]),"chain")
        self.assertEqual(thread_traversal(refs,[dict(start,reply_coverage=None),end]),"coverage_conflict")
        self.assertEqual(self.device.adb.call_count,2)

    def test_forward_stalled_versus_filtered_progress(self, sleep):
        from parity_reads import thread_traversal
        target = BASE + "/p" + ROOT.replace(".", "")
        reply_url = A + "?thread_ts=" + ROOT + "&cid=C12345678"
        first = screen("parent",thread=True)
        first[1]["children"][0]["identifier"]="com.Slack:id/message_details_layout"
        reply=screen("reply",thread=True)
        reply[1]["children"][0]["rect"]["height"]=300
        self.device.view.side_effect=lambda:reply if self.device.adb.called else first
        self.device.copy_message_url.side_effect=[target,reply_url,reply_url,reply_url]
        opts=dict(thread=True,target=target,include_parent=True,direction="newer")
        start=reader.scan(self.device,"demo",2,**opts)
        end=reader.scan(self.device,"demo",1,cursor=start["next_cursor"],**opts)
        self.assertEqual(end["pages"],[[]])
        self.assertEqual(end["stop"],"repeated_view")
        self.assertFalse(end["complete"])
        self.assertEqual(end["continuation_status"],"no_progress")
        refs=[dict(status="confirmed",message_ts="1700000000.000002",permalink=reply_url)]
        self.assertEqual(thread_traversal(refs,[start,end]),"no_progress")
        self.device.adb.reset_mock()
        self.device.copy_message_url.side_effect=[target,reply_url,reply_url,
            B+"?thread_ts="+ROOT+"&cid=C12345678"]
        start=reader.scan(self.device,"demo",2,query="none",**opts)
        changed=reader.scan(self.device,"demo",1,query="none",cursor=start["next_cursor"],**opts)
        self.assertEqual(changed["pages"],[[]])
        self.assertNotEqual(changed.get("continuation_status"),"no_progress")
        self.assertTrue(changed["gap_detected"])

@patch("time.sleep")
class SplitCheckpoint(unittest.TestCase):
    def setUp(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        self.d=Channel()
        self.d.size=(780,838)
        self.d.tap,self.d.adb=Mock(),Mock()
        self.target=BASE+"/p"+ROOT.replace(".","")
        self.d.copy_message_url=Mock(return_value=self.target)
        def content(filename):
            return n("message_details_content",children=[n("file_frame_layout",children=[filename])])
        first=content(n("file_name","one.html"))
        first["children"].append(n("msg_text","root"))
        self.filename=n("file_name","two.html")
        self.button=dict(n("overflow_actions_icon"),clickable=True)
        cards=[n("message_details_layout",children=[n("message_details_header",children=[n("name","Alex")]),first]),
               n("message_details_layout",children=[content(self.filename),n("reactions_layout"),
                    n("message_details_thread_actions_bar",children=[self.button])])]
        for y,card in zip((60,70),cards):
            for part in walk([card]):
                part["rect"]["y"]=y
        nodes=screen("",thread=True)
        nodes[1]["children"]=cards
        self.d.view=Mock(return_value=list(walk(nodes[:2])))
        self.opts=dict(thread=True,include_parent=True,direction="newer",target=self.target)

    def test_pinned_split_checkpoint(self,_):
        from hashlib import sha256
        pin=dict(author="Alex",sha256=sha256(b"root").hexdigest())
        result=reader.scan(self.d,"demo",1,root_pin=pin,**self.opts)
        self.assertEqual(result["parent"]["ts"],ROOT)
        self.assertEqual(result["pages"],[[]])
        self.d.tap.assert_called_once_with(self.button)
        self.assertTrue(result["next_cursor"])
        self.filename["text"]="different.html"
        with self.assertRaises(reader.StaleCursor):
            reader.scan(self.d,"demo",1,cursor=result["next_cursor"],**self.opts)
        self.d.adb.assert_not_called()

    def test_no_second_file_no_tap(self,_):
        self.filename["text"]=""
        with self.assertRaises(ValueError):
            reader.scan(self.d,"demo",1,**self.opts)
        self.d.tap.assert_not_called()
