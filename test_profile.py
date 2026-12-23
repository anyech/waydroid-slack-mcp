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


    def test_work_email_pin(self):
        import hashlib
        email="alex@example.org"
        digest=hashlib.sha256(email.encode()).hexdigest()
        heading=n("profile_section_heading_container",children=[n("heading_text_view","Contact Information")])
        entry=n("container",children=[n("title",email),n("subtitle","Work")])
        rows=self.root[1]["children"]
        rows.extend([heading,entry])
        def read(pin=digest):
            return reader.visible_profile(self.device,"Example",email_pin=pin)
        result=read()
        self.assertTrue(result["work_email_verified"])
        self.assertNotIn(email,str(result))
        self.assertNotIn(digest,str(result))
        self.assertNotIn("work_email_verified",reader.visible_profile(self.device,"Example"))
        with self.assertRaises(ValueError):
            read("0"*64)
        rows.append(entry)
        with self.assertRaises(ValueError):
            read()
        rows.pop()
        entry["children"][1]["text"]="Personal"
        with self.assertRaises(ValueError):
            read()
        entry["children"][1]["text"]="Work"
        heading["children"][0]["text"]="Other"
        with self.assertRaises(ValueError):
            read()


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

    def candidate_frames(self, frames):
        from unittest.mock import patch
        original = reader.autocomplete_list
        remaining = iter(frames)
        def next_frame(*args, **kwargs):
            listing = original(*args, **kwargs)
            listing["children"] = [
                n("sk_list_user_view", children=[n("text_primary", "Alice"),
                  n("text_secondary", "∙ @" + handle)]) for handle in next(remaining)]
            return listing
        self.enterContext(patch.object(reader, "autocomplete_list", next_frame))

    def test_wait_for_late_namesake(self):
        self.candidate_frames([["alice"], ["alice","ali2"], ["alice","ali2"]])
        result = reader.query_suggestions(self.d, "ali", "people")
        self.assertEqual([p["handle"] for p in result["people"]], ["alice","ali2"])
        self.assertEqual(self.d.fill.call_count, 2)

    def test_late_duplicate_cannot_prove_unique_handle(self):
        self.candidate_frames([["alice"]] + [["alice","alice"]] * 5)
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "alice", "user")
        self.assertEqual(self.field["text"], "")

    def test_unstable_match_not_accepted(self):
        self.candidate_frames([["ali1"], ["ali2"]] * 3)
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "ali", "people")
        self.assertEqual(self.field["text"], "")

    def test_interrupted_match_not_accepted(self):
        self.candidate_frames([["ali1"], []] * 3)
        with self.assertRaises(ValueError):
            reader.query_suggestions(self.d, "ali", "people")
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

    def test_full_name_preserves_namesakes(self):
        def row(name,handle):
            return n("sk_list_user_view",children=[n("text_primary",name),n("text_secondary","∙ @"+handle)])
        self.roots[1]["children"]=[row("Ada Rivers","one"),row("Ada Rivers Jr","two"),
                                   row("Ada Rivers (you)","three"),row("Sam Rivers","ada")]
        result=reader.query_suggestions(self.d,"Ada Rivers","full_name")
        self.assertEqual([x["handle"] for x in result["people"]],["one","three"])
        self.assertTrue(all(x["user_id"] is None for x in result["people"]))
        self.assertFalse(result["complete"])
        self.assertEqual(self.field["text"],"")
        self.roots[1]["children"]=[row("李 明","four")]
        self.assertEqual(reader.query_suggestions(self.d,"李 明","full_name")["people"][0]["handle"],"four")

    def test_full_name_reject_before_navigation(self):
        for token in ("alex OR bob","Ada  Rivers","Ada\nRivers","Ada from:me","A"*81,"@Ada Rivers"):
            with self.assertRaises(ValueError):
                reader.query_from_home(self.d,"Demo",token,"full_name")
        self.d.fill.assert_not_called()
        self.d.adb.assert_not_called()

    def test_name_reject_filters(self):
        for q in ("OR", "name:me", "two terms", "u\nv", "@user"):
            with self.assertRaises(ValueError):
                reader.query_suggestions(self.d, q, "name")
        self.d.fill.assert_not_called()


class FocusSuggestions(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch("time.sleep"))
        self.d = Channel()
        self.d.size = (780, 838)
        self.field = dict(n("nav_search_text_input",""), clickable=True,
                          type="android.widget.MultiAutoCompleteTextView")
        bar = n("nav_search_bar", children=[self.field])
        self.roots = [n("find_with_header_container", children=[bar]),
                      n("recyclerview", children=[n("sk_list_user_view", children=[
                          n("text_primary","Alice"), n("text_secondary","∙ @alice")])])]
        self.d.view = lambda: list(walk(self.roots))
        self.d.fill = Mock(side_effect=lambda value:self.field.update(text=value))
        self.d.tap = Mock()

    def query(self):
        return reader.query_suggestions(self.d, "alice", "user", focus=True)

    def test_focus_once(self):
        self.d.tap.side_effect = lambda field:field.update(focused=True)
        self.assertEqual(self.query()["display_name"], "Alice")
        self.d.tap.assert_called_once_with(self.field)
        self.assertEqual(self.field["text"], "")

    def test_no_focus_no_typing(self):
        with self.assertRaises(ValueError):
            self.query()
        self.d.tap.assert_called_once()
        self.d.fill.assert_not_called()

    def test_wrong_surface_or_busy(self):
        for extra in (dict(n("other"), focused=True), n("message_input_field"), n("nav_search_tab_layout")):
            self.roots.append(extra)
            with self.assertRaises(ValueError):
                self.query()
            self.roots.pop()
        self.field["text"] = "other"
        with self.assertRaises(ValueError):
            self.query()
        self.d.tap.assert_not_called()
        self.d.fill.assert_not_called()

    def dispatch_query(self):
        from unittest.mock import patch
        from waydroid_slack_mcp import server as s
        with patch.dict(s.schemas, {s.QUERY_HINTS: {}}), patch.dict(s.QUERY_TARGETS, {"user":"alice"}), \
             patch.object(s, "locked"), patch.object(reader, "open_device", return_value=self.d):
            return s.dispatch(s.QUERY_HINTS, {"kind":"user","focus":True})

    def test_loading_never_taps_or_types(self):
        self.roots[1]["children"] = [n("skeleton_title"), n("skeleton_image")] * 10
        self.assertEqual(self.dispatch_query(),{"status":"unavailable","reason":"search_loading"})
        self.d.tap.assert_not_called()
        self.d.fill.assert_not_called()
        self.field.update(text="other")
        self.assertEqual(self.dispatch_query()["reason"],"search_field_occupied")

    def test_refresh_after_loading(self):
        self.field.update(focused=True)
        original=self.d.view
        loading=list(walk([self.roots[0],n("recyclerview",children=[n("skeleton_title")])]))
        self.d.view=Mock(side_effect=[loading,original()])
        nodes,_=reader.autocomplete_start(self.d)
        self.assertIn(self.roots[1],nodes)
        self.d.fill.assert_not_called()
        self.d.tap.assert_not_called()

    def test_loading_changed_input(self):
        from copy import deepcopy
        self.field.update(focused=True)
        self.roots[1]["children"]=[n("skeleton_image")]
        loading=deepcopy(self.d.view())
        self.field["text"]="other"
        self.d.view=Mock(side_effect=[loading,self.d.view()])
        with self.assertRaises(reader.SearchFieldOccupied):
            reader.autocomplete_start(self.d)
        self.d.fill.assert_not_called()

    def test_existing_query_is_not_an_empty_directory(self):
        self.field.update(text="private input", focused=True)
        self.assertEqual(self.dispatch_query(), {"status":"unavailable","reason":"search_field_occupied"})
        self.d.fill.assert_not_called()
        self.d.tap.assert_not_called()

    def test_unchanged_cleanup_after_no_match(self):
        self.field.update(focused=True)
        self.roots[1]["children"] = []
        self.assertEqual(self.dispatch_query(), {"status":"unavailable","reason":"suggestions_unverified"})
        self.assertEqual(self.field["text"], "")

    def test_not_search_and_concurrent_change_stay_generic(self):
        self.field.update(focused=True, text="private input")
        self.roots.append(n("message_input_field"))
        generic = {"status":"unavailable","reason":"screen_unverified"}
        self.assertEqual(self.dispatch_query(), generic)
        self.d.fill.assert_not_called()
        self.roots.pop()
        self.field["text"] = ""
        self.d.fill.side_effect = lambda _: self.field.update(text="changed")
        self.assertEqual(self.dispatch_query(), generic)
        self.d.fill.assert_called_once_with("alice")

class HomeProfile(unittest.TestCase):
    def test_account_binding(self):
        from unittest.mock import patch
        for case in ("ok","wrong","changed","missing"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                d.tap,d.back=Mock(),Mock()
                home=dict(n("avatar",children=[n("text","User menu for Alex")]),clickable=True)
                account=dict(n("row",children=[n("text","Alex")]),clickable=True)
                menu=[account,n("label","Preferences"),n("label","Set a status")]
                profile=[n("toolbar",children=[n("title","Profile")]),
                         n("profile_recyclerView",children=[n("profile_header_holder",children=[
                             n("profile_name","Alex Example")])])]
                if case!="missing":
                    profile.append(dict(n("button","Edit profile"),clickable=True,type="android.widget.Button"))
                d.view=Mock(side_effect=[[home],menu,list(walk(profile)),[home]])
                nav=Mock(side_effect=[None,ValueError() if case=="changed" else None])
                with patch.object(reader,"_navigation",nav):
                    def read():
                        return reader.profile_from_home(d,"Demo","Other" if case=="wrong" else "Alex","Alex Example")
                    if case=="ok":
                        self.assertEqual(read()["name"],"Alex Example")
                        d.back.assert_called_once()
                    else:
                        with self.assertRaises(ValueError):
                            read()
                self.assertEqual(d.tap.call_count,0 if case=="wrong" else 2)
