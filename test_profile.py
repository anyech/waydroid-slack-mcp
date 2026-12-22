import unittest
from unittest.mock import Mock
from test_channel import n
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel, walk


class Profile(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780, 838)
        self.device.tap = self.device.fill = self.device.adb = Mock()
        self.fields = [n("profile_name", "Example"), n("profile_title", "Developer"),
                       n("profile_presence_text", "Active")]
        self.header = n("profile_header_holder", children=self.fields)
        self.root = [n("toolbar", children=[n("title","Profile")]),
                     n("profile_recyclerView", children=[self.header, n("title","private")])]
        self.device.view = lambda: list(walk(self.root))

    def tearDown(self):
        self.device.tap.assert_not_called()

    def test_only_header(self):
        result = reader.visible_profile(self.device, "Example")
        self.assertEqual(result["title"], "Developer")
        self.assertEqual(result["presence_text"], "Active")
        self.assertIsNone(result["user_id"])
        self.assertFalse(result["complete"])
        self.assertNotIn("private", str(result))

    def test_refuse(self):
        with self.assertRaises(ValueError):
            reader.visible_profile(self.device, "Wrong")
        self.fields.append(n("profile_name", "Example"))
        with self.assertRaises(ValueError):
            reader.visible_profile(self.device, "Example")
        self.fields.pop()
        self.root.append(n("message_input_field"))
        with self.assertRaises(ValueError):
            reader.visible_profile(self.device, "Example")

    def test_hidden_fields(self):
        self.fields[1]["rect"]["x"] = 801
        self.fields.pop()
        result = reader.visible_profile(self.device, "Example")
        self.assertIsNone(result["title"])
        self.assertIsNone(result["presence_text"])


class Suggestion(unittest.TestCase):
    def test_exact_handle(self):
        device = Channel()
        device.size = (780, 838)
        device.tap = device.fill = Mock()
        field = dict(n("nav_search_text_input", "alice"), focused=True,
                     type="android.widget.MultiAutoCompleteTextView")
        tab = n("nav_search_bar", children=[field])
        row = n("sk_list_user_view", children=[n("text_primary", "Alice"),
                                               n("text_secondary", "∙ @alice")])
        listing = n("recyclerview", children=[row])
        device.view = lambda: list(walk([tab, listing]))
        result = reader.user_suggestion(device, "alice")
        self.assertEqual(result["display_name"], "Alice")
        self.assertIsNone(result["user_id"])
        self.assertFalse(result["complete"])
        for rows in ([row, row], [n("container", children=[row])], [],
                     [n("sk_list_user_view", children=[n("text_primary", "Alice"),
                                                        n("text_secondary", "∙ @alice2")])]):
            listing["children"] = rows
            with self.assertRaises(ValueError):
                reader.user_suggestion(device, "alice")
        listing["children"] = [row]
        field["text"] = "bob"
        with self.assertRaises(ValueError):
            reader.user_suggestion(device, "alice")
        device.tap.assert_not_called()


class ChannelSuggestions(unittest.TestCase):
    def test_prefix_only(self):
        device = Channel()
        device.size = (780, 838)
        device.tap = device.fill = Mock()
        field = dict(n("nav_search_text_input", "demo-"), focused=True,
                     type="android.widget.MultiAutoCompleteTextView")
        bar = n("nav_search_bar", children=[field])
        def row(name):
            return dict(n("", children=[n("channel_icon"), n("channel_name", name)]),
                        type="android.view.ViewGroup", clickable=True)
        clipped = row("demo-hidden")
        clipped["rect"]["x"] = -10
        listing = n("recyclerview", children=[
            row("demo-\u200bblue"), row("demo-blue"), row("other"), clipped,
            n("container", children=[n("title", "demo-fake")]),
            n("sk_list_user_view", children=[n("text_primary", "demo-alice")])])
        device.view = lambda: list(walk([bar, listing]))
        result = reader.channel_suggestions(device, "demo-")
        self.assertEqual(result["names"], ["demo-blue", "demo-blue"])
        self.assertFalse(result["complete"])
        with self.assertRaises(ValueError):
            reader.channel_suggestions(device, "demo")
        listing["children"] = [row("other")]
        with self.assertRaises(ValueError):
            reader.channel_suggestions(device, "demo-")
        device.tap.assert_not_called()


class QuerySuggestions(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch("time.sleep"))
        self.d = Channel()
        self.d.size = (780, 838)
        self.field = dict(n("nav_search_text_input", ""), focused=True,
                          type="android.widget.MultiAutoCompleteTextView")
        self.roots = [n("nav_search_bar", children=[self.field]),
                      n("recyclerview", children=[n("sk_list_user_view", children=[
                          n("text_primary", "Alice"), n("text_secondary", "∙ @alice")])])]
        self.d.view = lambda: list(walk(self.roots))
        self.d.fill = Mock(side_effect=lambda s: self.field.update(text=s))
        self.d.tap = self.d.adb = Mock()

    def tearDown(self):
        self.d.tap.assert_not_called()

    def test_query(self):
        result = reader.query_suggestions(self.d, "alice", "user")
        self.assertEqual(result["display_name"], "Alice")
        self.assertEqual([c.args[0] for c in self.d.fill.call_args_list], ["alice", ""])
        self.assertEqual(self.field["text"], "")

    def test_wrong_focus_or_query(self):
        for changed in (dict(text="existing"), dict(text="", focused=False)):
            self.field.update(changed)
            with self.assertRaises(ValueError):
                reader.query_suggestions(self.d, "alice", "user")
        self.field["focused"] = True
        self.roots.append(n("message_input_field"))
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "alice", "user")
        self.d.fill.assert_not_called()

    def test_concurrent_change(self):
        self.d.fill.side_effect = lambda s: self.field.update(text="other")
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "alice", "user")
        self.d.fill.assert_called_once_with("alice")

    def test_no_match_cleans_only_own_query(self):
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "bob", "user")
        self.assertEqual(self.field["text"], "")
        self.assertEqual(self.d.fill.call_count, 2)

    def test_people_prefix(self):
        def row(name, detail):
            return n("sk_list_user_view", children=[n("text_primary", name),
                                                    n("text_secondary", detail)])
        self.roots[1]["children"] = [
            row("Alison", "∙ @alice"), n("sk_list_user_view"), row("Alison", "private detail"),
            row("Other", "∙ @ali2"), row("Other", "∙ @notali"),
            n("container", children=[n("title", "Ali")])]
        result = reader.query_suggestions(self.d, "ali", "people")
        self.assertEqual([item["handle"] for item in result["people"]], ["alice", None, "ali2"])
        self.assertTrue(all(item["user_id"] is None for item in result["people"]))
        self.assertFalse(result["complete"])
        self.assertNotIn("private detail", str(result))
        self.assertEqual(self.field["text"], "")

    def test_people_invalid(self):
        for token in ("", "alice OR bob", "from:alice", "alice\n"):
            with self.assertRaises(ValueError):
                reader.query_suggestions(self.d, token, "people")
        self.d.fill.assert_not_called()

    def test_name_token_prefix(self):
        def row(name, handle):
            return n("sk_list_user_view", children=[
                n("text_primary", name), n("text_secondary", "∙ @" + handle)])
        self.roots[1]["children"] = [
            row("Ada Rivers (you)", "ada"), row("Sam River", "sam"),
            row("Alex Driver", "driver"), row("Only Account", "river")]
        result = reader.query_suggestions(self.d, "riv", "name")
        self.assertEqual([r["handle"] for r in result["people"]], ["ada", "sam"])
        self.assertEqual(self.field["text"], "")
        old = reader.query_suggestions(self.d, "riv", "people")
        self.assertEqual([r["handle"] for r in old["people"]], ["river"])
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "you", "name")
        self.assertEqual(self.field["text"], "")

    def test_name_reject_filters(self):
        for q in ("OR", "name:me", "two terms", "u\nv", "@user"):
            with self.assertRaises(ValueError):
                reader.query_suggestions(self.d, q, "name")
        self.d.fill.assert_not_called()
