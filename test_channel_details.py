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

    def test_discover_channel_id(self):
        sheet = [n("item", s) for s in ("#demo", "Messages", "Members", "Settings & details", "Open more actions")]
        menu = [n("item", s) for s in ("Channel details", "Copy channel link")]
        link = "https://demo.slack.com/archives/C12345678"
        def run(first, second, **kwargs):
            self.ui.tap = Mock()
            self.ui.copy_link = Mock(side_effect=[first, second])
            self.ui.view = Mock(side_effect=[sheet, menu, sheet, menu, sheet, list(walk([self.root]))])
            return reader.verified_channel_details(self.ui, self.profile, None,
                                                   discover_host="demo.slack.com", **kwargs)
        for wrong in (link.replace("demo.", "other."), link+"/p1700000000000001",
                      link+"?invite=1", link.replace("/C", "/D"), link.replace(".com/", ".com.evil/")):
            with self.assertRaises(ValueError):
                run(wrong, wrong)
            self.assertEqual(self.ui.copy_link.call_count, 1)
        with self.assertRaises(ValueError):
            run(link, link[:-1]+"9")
        result = run(link, link)
        self.assertEqual(result["channel_id"], "C12345678")
        self.assertEqual(result["channel_link"], link)
        self.assertEqual(self.ui.copy_link.call_count, 2)
        self.profile["workspace"] = "Other"
        with self.assertRaises(ValueError):
            run(link, link)

    def channel_page(self):
        title = n("title", "demo")
        bar = dict(n("toolbar_compose", children=[title]), clickable=True)
        listing = n("messages_list")
        listing["rect"].update(y=100, height=500)
        self.ui.tap = Mock()
        return [bar, listing, n("message_input_field")]

    def test_open_channel_safely(self):
        for reason in ("wrong", "draft", "thread", "disabled", "overlap"):
            nodes = self.channel_page()
            if reason == "wrong":
                nodes[0]["children"][0]["text"] = "other"
            elif reason == "draft":
                nodes[-1]["text"] = "draft"
            elif reason == "thread":
                nodes.append(n("replies_list"))
            elif reason == "disabled":
                nodes[0]["clickable"] = False
            else:
                nodes[0]["rect"]["y"] = 100
            self.ui.view = Mock(return_value=nodes)
            with self.assertRaises(ValueError):
                reader.open_details_panel(self.ui, "demo")
            self.ui.tap.assert_not_called()

    def test_open_and_restore(self):
        nodes = self.channel_page()
        self.ui.view = Mock(return_value=nodes)
        reader.open_details_panel(self.ui, "demo")
        self.ui.tap.assert_called_once_with(nodes[0])
        self.ui.back = Mock()
        reader.restore_details_channel(self.ui, "demo")
        self.ui.back.assert_called_once()
        self.ui.tap.assert_called_once()

class SearchNavigation(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch("time.sleep"))
        self.ui = Channel()
        self.ui.size = (780, 838)
        self.field = dict(n("nav_search_text_input"), type="android.widget.MultiAutoCompleteTextView", focused=True)
        self.row = dict(n("", children=[n("channel_icon"), n("channel_name", "demo-\u200broom")]),
                        type="android.view.ViewGroup", clickable=True)
        self.listing = n("recyclerview", children=[self.row])
        self.bar = n("nav_search_bar", children=[self.field])
        self.ui.view = lambda: list(walk([self.bar, self.listing]))
        self.ui.fill = Mock(side_effect=lambda text: self.field.update(text=text))
        self.ui.tap = Mock()

    def test_unique(self):
        reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_called_once_with(self.row)
        self.ui.fill.assert_called_once_with("demo-room")

    def test_ambiguous(self):
        for rows in ([self.row, self.row], [n("title","demo-room")],
                     [dict(self.row, children=[n("channel_icon"), n("channel_name","demo-room2")])]):
            self.listing["children"] = rows
            with self.assertRaises(ValueError):
                reader.navigate_channel(self.ui, "demo-room")
            self.ui.tap.assert_not_called()
            self.assertEqual(self.field["text"], "")

    def test_existing_search(self):
        self.field["text"] = "existing"
        with self.assertRaises(ValueError):
            reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_moving(self):
        from copy import deepcopy
        moved = deepcopy(self.row)
        moved["rect"]["y"] += 1
        self.listing["rect"]["height"] = 100
        def views():
            result = deepcopy(list(walk([self.bar, self.listing])))
            if self.field["text"]:
                self.listing["children"] = [moved]
            return result
        self.ui.view = views
        with self.assertRaises(ValueError):
            reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_not_called()

    def test_discover_from_search(self):
        from unittest.mock import patch
        profile = {"workspace": "Example", "channel": "demo"}
        url = "https://demo.slack.com/archives/C12345678"
        sheet = [n("item", s) for s in ("#demo", "Messages", "Members", "Settings & details", "Open more actions")]
        menu = [n("item", s) for s in ("Channel details", "Copy channel link")]
        details = n("channel_details_container_motion_layout", children=[
            n("channel_name", "demo"), n("workspace_name", "Example"),
            n("channel_description", "Test")])
        self.ui.copy_link = Mock(return_value=url)
        self.ui.back = Mock()
        channel = Details.channel_page(self)
        self.ui.view = Mock(side_effect=[channel, channel, sheet, menu, sheet, menu,
                                         sheet, list(walk([details])), channel])
        with patch.object(reader, "navigate_channel") as navigate:
            result = reader.verified_channel_details(
                self.ui, profile, None, discover_host="demo.slack.com", from_search=True)
        navigate.assert_called_once_with(self.ui, "demo")
        self.assertEqual(self.ui.copy_link.call_count, 2)
        self.assertEqual(result["channel_id"], "C12345678")
        self.ui.back.assert_called_once()

    def test_invalid_host_before_search(self):
        from unittest.mock import patch
        with patch.object(reader, "navigate_channel") as navigate:
            for host in ("", "demo.slack.com.invalid", "https://demo.slack.com"):
                with self.assertRaises(ValueError):
                    reader.verified_channel_details(self.ui, {"channel": "demo"},
                                                    None, discover_host=host, from_search=True)
            navigate.assert_not_called()

    def test_retained_exact_query(self):
        self.field.update(text="demo-room", focused=False)
        reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_called_once_with(self.row)
        self.ui.fill.assert_not_called()

    def test_retained_query_protections(self):
        self.field.update(text="demo-room", focused=False)
        for extra in (dict(n("another_input"), focused=True), n("nav_search_tab_layout"),
                      n("message_input_field")):
            self.ui.view = lambda: list(walk([self.bar, self.listing, extra]))
            with self.assertRaises(ValueError):
                reader.navigate_channel(self.ui, "demo-room")
        self.ui.view = lambda: list(walk([self.bar, self.listing]))
        self.listing["children"].append(self.row)
        with self.assertRaises(ValueError):
            reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_retained_query_changes(self):
        self.field.update(text="demo-room", focused=False)
        original = self.ui.view
        self.ui.view = Mock(side_effect=original)
        def snapshot():
            if self.ui.view.call_count >= 3:
                self.field["text"] = "changed"
            return original()
        self.ui.view.side_effect = snapshot
        with self.assertRaises(ValueError):
            reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()

    def test_unselectable_namesake_blocks_navigation(self):
        from copy import deepcopy
        clipped = deepcopy(self.row)
        clipped["rect"]["y"] += 1
        for other in (clipped, dict(self.row, enabled=False),
                      dict(self.row, children=[n("channel_name","demo-room")])):
            with self.subTest(other=other):
                self.field.update(text="demo-room", focused=False)
                self.listing["children"] = [self.row, other]
                with self.assertRaises(ValueError):
                    reader.navigate_channel(self.ui, "demo-room")
                self.ui.tap.assert_not_called()
                self.ui.fill.assert_not_called()

    def test_incomplete_different_channel_does_not_block(self):
        self.listing["children"].append(n("channel_name","demo-room2"))
        reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_called_once_with(self.row)

    def test_namesake_appears_on_second_frame(self):
        original = self.ui.view
        self.field.update(text="demo-room", focused=False)
        def snapshot():
            if self.ui.view.call_count == 3:
                self.listing["children"].append(dict(self.row, enabled=False))
            return original()
        self.ui.view = Mock(side_effect=snapshot)
        with self.assertRaises(ValueError):
            reader.navigate_channel(self.ui, "demo-room")
        self.ui.tap.assert_not_called()
        self.ui.fill.assert_not_called()
        self.field.update(focused=True)
        self.assertEqual(reader.channel_suggestions(self.ui, "demo-room")["names"], ["demo-room"])

    def test_preserve_other_query_and_report_occupied(self):
        for focus in (True, False):
            self.field.update(text="demo-room-other", focused=focus)
            with self.assertRaises(reader.SearchFieldOccupied):
                reader.navigate_channel(self.ui, "demo-room")
        self.ui.fill.assert_not_called()
        self.ui.tap.assert_not_called()

    def test_unknown_surface_is_not_reported_as_occupied(self):
        self.field.update(text="existing")
        self.ui.view = lambda: list(walk([self.bar, self.listing, n("message_input_field")]))
        with self.assertRaises(ValueError) as failure:
            reader.navigate_channel(self.ui, "demo-room")
        self.assertNotIsInstance(failure.exception, reader.SearchFieldOccupied)
        self.ui.fill.assert_not_called()
        self.ui.tap.assert_not_called()


class PrivateEvidence(unittest.TestCase):
    def test_visible_private_before_and_after(self):
        device=Channel()
        device.size=(780,838)
        device.tap=Mock()
        def frame(x=1):
            icon=n("icon","Private")
            icon["rect"]["x"]=x
            bar=dict(n("",children=[icon,n("name","demo"),n("count","1 member")]),
                     identifier=None,type="android.view.View",clickable=True)
            root=dict(n("",children=[bar]),identifier="android:id/content")
            listing=n("messages_list")
            listing["rect"]["y"]=96
            return list(walk([root,listing,n("message_input_field")]))
        device.view=Mock(side_effect=[frame(),frame(900),frame()])
        self.assertTrue(reader.open_details_panel(device,"demo"))
        device.back=Mock()
        self.assertIsNone(reader.restore_details_channel(device,"demo"))
        self.assertTrue(reader.restore_details_channel(device,"demo"))
