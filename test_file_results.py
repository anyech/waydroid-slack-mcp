import unittest
from unittest.mock import Mock

from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


def screen(*labels, total=None):
    field = n("nav_search_text_input","in:#demo sample")
    field["type"] = "android.widget.MultiAutoCompleteTextView"
    tab = n("tab",f"Files {len(labels) if total is None else total}")
    tab["selected"] = True
    rows = [n("row",text) for text in labels]
    for row in rows:
        row.update(type="android.view.View",clickable=True)
    if not labels or total == 0:
        rows.append(n("empty","Nothing turned up"))
    panel = n("compose_view",children=rows)
    return list(walk([n("nav_search_bar",children=[field]),
        n("nav_search_tab_layout",children=[tab]),n("pager",children=[panel])]))


class FileResults(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.ui.tap = Mock()
        self.ui.adb = Mock()

    def read(self,nodes):
        self.ui.view = Mock(return_value=nodes)
        return reader.visible_files(self.ui,"demo","sample")

    def test_repeated_names_are_not_ids(self):
        row = "File, sample.txt, Alex, Today"
        result = self.read(screen(row,row))
        self.assertEqual(result["files"],[dict(filename="sample.txt",author="Alex",displayed_date="Today")]*2)
        self.assertFalse(result["complete"])
        self.ui.tap.assert_not_called()
        self.ui.adb.assert_not_called()

    def test_clipped_row(self):
        nodes = screen("File, sample.txt, Alex, Today","File, other.txt, Bob, Yesterday")
        next(x for x in nodes if x.get("clickable"))["rect"]["y"] = 100
        result = self.read(nodes)
        self.assertEqual(result["displayed_total"],2)
        self.assertEqual([x["author"] for x in result["files"]],["Bob"])

    def test_ambiguous_or_missing(self):
        for nodes in (screen("File, a, b.txt, Alex, Today"),screen("Other"),screen("File, a.txt, Alex, Today",total=0)):
            with self.assertRaises(ValueError):
                self.read(nodes)
        self.assertEqual(self.read(screen())["files"],[])

    def test_wrong_query(self):
        nodes = screen("File, sample.txt, Alex, Today")
        nodes[1]["text"]="in:#other sample"
        with self.assertRaises(ValueError):
            self.read(nodes)

    def test_paged_files_preserve_overlap(self):
        from unittest.mock import patch
        def page(a,b,total=3):
            nodes = screen(*[f"File, {name}.txt, Alex, Today" for name in (a,b)],total=total)
            for x in nodes:
                if x.get("identifier") in ("com.Slack:id/pager","com.Slack:id/compose_view"):
                    x["rect"].update(width=500,height=500)
            return nodes
        self.ui.view = Mock(side_effect=[page("a","b"),page("b","c")])
        with patch("time.sleep"):
            result = reader.visible_files(self.ui,"demo","sample",pages=2)
        self.assertEqual([[x["filename"] for x in p] for p in result["pages"]],
                         [["a.txt","b.txt"],["b.txt","c.txt"]])
        self.assertFalse(result["complete"])
        self.ui.adb.assert_called_once_with("shell","input swipe 251 376 251 126 500")
        self.ui.tap.assert_not_called()
        changed = page("b","c")
        changed[1]["text"]="in:#other sample"
        for bad in (changed,page("b","c",4)):
            self.ui.view = Mock(side_effect=[page("a","b"),bad])
            with patch("time.sleep"), self.assertRaises(ValueError):
                reader.visible_files(self.ui,"demo","sample",pages=2)

    def test_file_scan_stops_without_swiping(self):
        for nodes in (screen(),screen("File, sample.txt, Alex, Today")):
            self.ui.view = Mock(return_value=nodes)
            result = reader.visible_files(self.ui,"demo","sample",pages=8)
            self.assertEqual(len(result["pages"]),1)
            self.assertFalse(result["complete"])
        self.ui.adb.assert_not_called()
        self.ui.tap.assert_not_called()
        for invalid in (True,0,9):
            with self.assertRaises(ValueError):
                reader.visible_files(self.ui,"demo","sample",pages=invalid)

    def test_full_file_date(self):
        row="File, sample.txt, Alex, "
        result=self.read(screen(row+"Dec 21, 2026",row+"Yesterday"))
        self.assertEqual([item["displayed_date"] for item in result["files"]],["Dec 21, 2026","Yesterday"])
        for suffix in ("Feb 29, 2025","Dec 32, 2026","Dec 21","Dec 21, 26","other, Dec 21, 2026","Yesterday, 2026"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                self.read(screen(row+suffix))
        self.ui.tap.assert_not_called()

    def test_canvas_mixed_page_and_no_extra_swipe(self):
        canvas="Canvas, hidden-title, hidden-author, Today"
        file="File, sample.txt, Alex, Yesterday"
        result=self.read(screen(canvas,file))
        self.assertEqual(result["visible_canvas_count"],1)
        self.assertEqual(result["displayed_total"],2)
        self.assertEqual(len(result["files"]),1)
        self.assertNotIn("hidden",str(result))
        result=reader.visible_files(self.ui,"demo","sample",pages=8)
        self.assertEqual(result["visible_canvas_counts"],[1])
        self.assertEqual(len(result["pages"]),1)
        self.ui.adb.assert_not_called()
        self.ui.tap.assert_not_called()
        result=self.read(screen(canvas))
        self.assertEqual(result["files"],[])
        self.assertEqual(result["visible_canvas_count"],1)
        self.assertFalse(result["complete"])
        with self.assertRaises(ValueError):
            self.read(screen(canvas,file,total=1))
        clipped=screen(canvas,file)
        next(n for n in clipped if n.get("text")==canvas)["rect"]["y"]=100
        self.assertEqual(self.read(clipped)["visible_canvas_count"],0)
