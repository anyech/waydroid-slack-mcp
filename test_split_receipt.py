import unittest
from unittest.mock import Mock, patch
import test_channel as fixtures
from test_channel import n

class SplitReceipt(unittest.TestCase):
    @patch("time.sleep")
    def test_split_receipt(self, sleep):
        for case in ("ok","wrong_author","draft","wrong_parent","stuck"):
            with self.subTest(case=case):
                f=fixtures.ChannelTests()
                f.setUp()
                d,reply,row,menu=f.snippet_case()
                d.by_timestamp=True
                d.thread_bound=d.req["thread_ts"]
                d.hide_keyboard=d.wait_clipboard=Mock()
                d.reopen=Mock(side_effect=AssertionError("left thread"))
                rect=dict(x=0,y=95,width=780,height=524)
                reply[1]["rect"]=rect
                clipped=n("message_details_layout")
                clipped["rect"]=dict(rect,height=104)
                reply.append(clipped)
                card=n("message_details_layout",children=[
                    n("name","Other" if case=="wrong_author" else "Peer"),
                    n("msg_text","question")])
                card["rect"]=dict(rect,height=262)
                top=[n("toolbar_subtitle",d.subtitle()),dict(n("replies_list",children=[card]),rect=rect),
                     n("message_input_field","draft" if case=="draft" else ""),card]
                def link(nodes):
                    d.parent(nodes)
                    return "wrong" if case=="wrong_parent" else d.thread_bound
                d.thread_link=Mock(side_effect=link)
                frames=[reply,top,top,reply,menu,reply,reply,reply]
                if case=="stuck":
                    frames=[reply]*8
                d.view=Mock(side_effect=lambda:list(frames.pop(0)))
                if case=="ok":
                    self.assertTrue(d.verify())
                    self.assertEqual(d.receipt["message_ts"],"1700000000.000003")
                    self.assertEqual(d.adb.call_count,2)
                else:
                    with self.assertRaises(ValueError):
                        d.verify()
                    d.copy_message_url.assert_not_called()
                    d.cleanup.assert_not_called()
                    if case=="draft":
                        d.thread_link.assert_not_called()
