import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk

class Details(unittest.TestCase):
    def setUp(self):
        self.ui = Channel()
        self.ui.size = (780,838)
        self.profile = {"workspace":"Example","channel":"demo"}
        self.desc = n("channel_description","Add topic or description")
        self.root = n("channel_details_container_motion_layout",children=[
            n("channel_name"," \u2060demo"),n("workspace_name","Example"),self.desc])
        self.root["rect"].update(width=600,height=600)
        self.ui.view = Mock(side_effect=lambda: list(walk([self.root])))

    def test_placeholder_and_text(self):
        result = reader.channel_details(self.ui,self.profile)
        self.assertIsNone(result["description"])
        self.assertFalse(result["complete"])
        self.desc["text"]="Example description"
        self.assertEqual(reader.channel_details(self.ui,self.profile)["description"],self.desc["text"])

    def test_wrong_or_obscured(self):
        for k in self.profile:
            with self.assertRaises(ValueError):
                reader.channel_details(self.ui,self.profile | {k:"other"})
        self.desc["rect"]["y"]=700
        with self.assertRaises(ValueError):
            reader.channel_details(self.ui,self.profile)

    def test_background_copy(self):
        self.ui.view.side_effect=lambda:list(walk([self.root,self.root]))
        with self.assertRaises(ValueError):
            reader.channel_details(self.ui,self.profile)

    def test_verified_channel_link(self):
        link = "https://demo.slack.com/archives/C12345678"
        sheet = [n("item", s) for s in ("#demo", "Messages", "Members", "Settings & details", "Open more actions")]
        menu = [n("item", s) for s in ("Channel details", "Copy channel link")]
        self.ui.tap = Mock()
        self.ui.copy_link = Mock(return_value=link)
        def run(url):
            self.ui.copy_link.return_value = url
            self.ui.view = Mock(side_effect=[sheet, menu, sheet, list(walk([self.root]))])
            return reader.verified_channel_details(self.ui, self.profile, link)
        for wrong in (link[:-1]+"9",link.replace("demo.", "other."),link+"/p1700000000123456"):
            with self.assertRaises(ValueError):
                run(wrong)
            self.assertEqual(self.ui.view.call_count,2)
        self.assertEqual(run(link)["channel_id"],"C12345678")
        with self.assertRaises(ValueError):
            reader.verified_channel_details(self.ui, self.profile, link+"?invite=1")

    def test_sheet_member_count_requires_two_stable_sources(self):
        def row(title, value):
            parent = n("group",children=[n("text",title),n("text",value)])
            parent.update(type="android.view.View",clickable=True)
            for child in parent["children"]:
                child.update(type="android.widget.TextView")
            return parent
        def sheet(a,b):
            return list(walk([row("#demo",a),row("Members",b),row("Pins","5")])) + [
                n("item",s) for s in ("Messages","Settings & details","Open more actions")]
        link="https://demo.slack.com/archives/C12345678"
        self.ui.tap=Mock()
        self.ui.copy_link=Mock(return_value=link)
        def run(before,after):
            menu=[n("item","Channel details"),n("item","Copy channel link")]
            self.ui.view=Mock(side_effect=[before,menu,after,list(walk([self.root]))])
            return reader.verified_channel_details(self.ui,self.profile,link)["displayed_member_count"]
        self.assertEqual(run(sheet("1 member","1"),sheet("1 member","1")),1)
        self.assertEqual(run(sheet("12 members","12"),sheet("12 members","12")),12)
        self.assertIsNone(run(sheet("1 member","1"),sheet("2 members","2")))
        for a,b in (("1 member","2"),("12 members",""),("1K members","1000"),("0 members","0")):
            self.assertIsNone(run(sheet(a,b),sheet(a,b)))

    def test_native_canvas_evidence(self):
        def row(name, shown=None):
            title = dict(n("title",shown or name),type="android.widget.TextView")
            group = dict(n("group","Canvas. "+name,[title]),type="android.view.View")
            return dict(n("entry",children=[group]),type="android.view.View",clickable=True)
        def state(*rows):
            return reader.canvas_tab_state(self.ui,list(walk(rows)))
        self.assertEqual(state(row("Untitled","Untitled\n")),"present")
        self.assertEqual(state(row("Add canvas")),"add_label")
        self.assertIsNone(state(row("Untitled","Different")))
        self.assertIsNone(state(row("First"),row("Second")))
        self.assertIsNone(state(n("msg_text","Canvas. Untitled")))
        self.assertIsNone(state(dict(row("Untitled"),enabled=False)))
