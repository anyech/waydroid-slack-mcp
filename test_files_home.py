import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


class FilesHome(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.tap = self.ui.adb = self.ui.fill = Mock()
        self.root = dict(n(""),identifier="android:id/content")
        self.ui.view = lambda:list(walk([self.root]))

    def tearDown(self):
        self.ui.tap.assert_not_called()

    def test_typed_rows_only(self):
        def field(text,y,kind="TextView",children=None):
            item=dict(n("",text,children),type=("android.view." if kind=="View" else "android.widget.")+kind)
            item["rect"]["y"]=y
            return item
        def card(kind,title,y):
            return dict(field("",y,"View",[field(kind,y,"View"),field(title,y),
                          field("Private metadata",y)]),clickable=True)
        recent=dict(field("",152,"View",[field("Recently viewed",152)]),clickable=True)
        self.root["children"]=[field("Files",50),recent,card("Canvas","A",201),
                               card("List","B",282),card("PDF","List",360),
                               card("Canvas","clipped",828)]
        result=reader.check_layout(self.ui,"files-home",None)
        self.assertEqual(result,dict(status="matched",layout="files-home",visible_lists=1,
                                     visible_canvases=1,complete=False))
        recent["children"][0]["text"]="Other"
        with self.assertRaises(ValueError):
            reader.check_layout(self.ui,"files-home",None)
