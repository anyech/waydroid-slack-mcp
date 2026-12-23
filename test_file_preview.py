import unittest
from unittest.mock import Mock, patch
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk
from test_channel import n


def view(text, x, y, width=25):
    node = n("text",text)
    node.update(type="android.widget.TextView",rect=dict(x=x,y=y,width=width,height=15))
    return node


@patch("time.sleep")
class FilePreview(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.tap, self.ui.back = Mock(), Mock()
        self.profile = dict(channel="demo", filename="note.txt", author="Alex")
        field = n("nav_search_text_input","in:#demo example")
        field["type"] = "android.widget.MultiAutoCompleteTextView"
        tab = n("tab","Files 1")
        tab["selected"] = True
        self.row = n("row","File, note.txt, Alex, Today")
        self.row.update(type="android.view.View",clickable=True)
        self.panel = n("compose_view",children=[self.row])
        self.results = list(walk([n("nav_search_bar",children=[field]),
            n("nav_search_tab_layout",children=[tab]),n("pager",children=[self.panel])]))
        self.web = n("web",children=[view("1",10,110),view("alpha",50,110,300),
                  view("2",10,125),view("beta",50,125,300),view("3",10,140)])
        self.web.update(type="android.webkit.WebView",rect=dict(x=0,y=100,width=600,height=500))
        self.preview = [view("Close",10,40),view("Alex",80,40),view("note.txt",80,65),self.web]
        self.ui.view = Mock(side_effect=[self.results,self.preview,self.results])

    def read(self):
        return reader.file_preview(self.ui,self.profile,"example")

    def test_visible_lines(self,sleep):
        result = self.read()
        self.assertEqual(result["text"],"alpha\nbeta\n")
        self.assertFalse(result["complete"])
        self.ui.back.assert_called_once()

    def test_ambiguous(self,sleep):
        self.panel["children"].append(self.row)
        with self.assertRaises(ValueError):
            self.read()
        self.ui.tap.assert_not_called()

    def test_wrong_header(self,sleep):
        self.preview[1]["text"]="Other"
        with self.assertRaises(ValueError):
            self.read()

    def test_missing_line(self,sleep):
        self.web["children"][2]["text"]="4"
        with self.assertRaises(ValueError):
            self.read()

    def test_changed_results(self,sleep):
        self.ui.view = Mock(side_effect=[self.results,self.preview,[]])
        with self.assertRaises(ValueError):
            self.read()

    def test_wait_for_render(self,sleep):
        loading = self.preview[:-1] + [self.web | {"children":[]}]
        self.ui.view = Mock(side_effect=[self.results,loading,self.preview,self.results])
        self.assertEqual(self.read()["text"],"alpha\nbeta\n")
        self.ui.tap.assert_called_once()

    def test_full_file_date(self,sleep):
        self.row["text"]="File, note.txt, Alex, Dec 21, 2026"
        result=self.read()
        self.assertEqual(result["displayed_date"],"Dec 21, 2026")
        self.ui.tap.assert_called_once_with(self.row)
