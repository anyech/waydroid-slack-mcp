import unittest
from unittest.mock import Mock
from test_channel import n
from test_scan import screen
from waydroid_slack_mcp import reader
from waydroid_slack_mcp.android import Channel


class FileIdentity(unittest.TestCase):
    def setUp(self):
        self.device = Channel()
        self.device.size = (780,838)
        self.device.tap = Mock()
        self.post = "https://demo.slack.com/archives/C12345678/p1700000000123456"
        self.url = "https://demo.slack.com/files/W12345678/F12345678/note.txt"
        self.profile = dict(channel="demo", author="Alex", filename="note.txt", permalink=self.post)
        self.nodes = screen("sample")
        self.row = self.nodes[2]["children"][0]
        self.snippet = n("snippet_preview_view")
        self.snippet["rect"]["y"] = 80
        self.row["children"].append(self.snippet)
        self.menu = [n("title","note.txt"),n("title","Copy link")]
        self.device.copy_message_url = Mock(side_effect=[self.post,self.post])
        self.device.copy_link = Mock(return_value=self.url)

    def read(self):
        self.device.view = Mock(side_effect=[self.nodes,self.nodes,self.menu,self.nodes])
        return reader.file_identity(self.device,self.profile)

    def test_verified(self):
        result = self.read()
        self.assertEqual(result["file_id"],"F12345678")
        self.assertEqual(result["file_link"],self.url)
        self.assertNotIn("sample",str(result))
        self.assertEqual(self.device.copy_message_url.call_count,2)

    def test_moved(self):
        self.device.copy_message_url.side_effect = [self.post,self.post[:-1]+"7"]
        with self.assertRaises(ValueError):
            self.read()

    def test_wrong_parent(self):
        self.device.copy_message_url.side_effect = [self.post[:-1]+"7"]
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_link.assert_not_called()

    def test_wrong_file_link(self):
        for link in (self.url+"?x=1", self.url.replace("demo.","other."),
                     self.url.replace("note","wrong"),self.post):
            self.device.copy_message_url.side_effect = [self.post,self.post]
            self.device.copy_link.return_value = link
            with self.assertRaises(ValueError):
                self.read()

    def test_multiple(self):
        self.row["children"].append(self.snippet)
        with self.assertRaises(ValueError):
            self.read()
        self.device.tap.assert_not_called()

    def add_text(self):
        text = n("snippet_preview_text","alpha\nbeta\n")
        text["rect"]["y"] = 80
        self.snippet["children"] = [text]

    def test_text_only_with_pinned_file_id(self):
        self.add_text()
        self.assertNotIn("text",self.read())
        self.device.copy_message_url.side_effect = [self.post,self.post]
        self.profile["file_text_id"] = "F12345678"
        result = self.read()
        self.assertEqual(result["text"],"alpha\nbeta\n")
        self.assertFalse(result["complete"])

    def test_reject_other_file_id(self):
        self.add_text()
        self.profile["file_text_id"] = "F99999999"
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_link.assert_called_once()

    def test_changed_text_after_link(self):
        import copy
        self.add_text()
        changed = copy.deepcopy(self.nodes)
        changed[2]["children"][0]["children"][-1]["children"][0]["text"] = "different"
        self.profile["file_text_id"] = "F12345678"
        self.device.view = Mock(side_effect=[self.nodes,self.nodes,self.menu,changed])
        with self.assertRaises(ValueError):
            reader.file_identity(self.device,self.profile)
        self.device.copy_link.assert_called_once()

    def clipboard(self, current):
        def cli(*args):
            nonlocal current
            if args[:3] == ("io","clipboard","set"):
                current = args[3]
            return {"text":current}
        self.device.cli = Mock(side_effect=cli)

    def test_clear_only_owned_link(self):
        for current in (self.post, "new clipboard contents"):
            self.device.copy_message_url.side_effect = None
            def copy(own):
                self.device.observed_url = self.post
                return self.post
            self.device.copy_message_url.side_effect = copy
            self.clipboard(current)
            self.read()
            self.assertFalse(getattr(self.device,"observed_url",None))
            sets = [c.args for c in self.device.cli.call_args_list if "set" in c.args]
            self.assertEqual(len(sets),int(current == self.post))

    def test_wrong_id_clears_file_link(self):
        self.profile["file_text_id"] = "F99999999"
        self.add_text()
        def copy(item):
            self.device.observed_url = self.url
            return self.url
        self.device.copy_link.side_effect = copy
        self.clipboard(self.url)
        with self.assertRaises(ValueError):
            self.read()
        self.assertFalse(getattr(self.device,"observed_url",None))
        self.assertTrue(any("set" in c.args for c in self.device.cli.call_args_list))

    def test_text_is_untrusted(self):
        self.add_text()
        self.profile["file_text_id"] = "F12345678"
        self.assertIs(self.read()["untrusted"], True)

    def test_clear_not_applied(self):
        def copy(own):
            self.device.observed_url = self.post
            return self.post
        self.device.copy_message_url.side_effect = copy
        self.device.cli = Mock(return_value={"text":self.post})
        with self.assertRaises(ValueError):
            self.read()
        self.assertIsNone(self.device.observed_url)

    def test_todo_private_by_default(self):
        self.menu.append(n("title","Clear to-do"))
        self.assertNotIn("todo_action",self.read())

    def test_todo_action_requires_matching_file(self):
        self.profile["file_todo_id"] = "F12345678"
        self.menu.append(n("title","Clear to-do"))
        result = self.read()
        self.assertEqual(result["todo_action"],"clear")
        self.assertNotIn("text",result)
        self.assertTrue(all(call.args[1] is True for call in self.device.tap.call_args_list))
        self.device.copy_link.assert_called_once_with(self.menu[1])

    def test_todo_ambiguous_is_unknown(self):
        self.profile["file_todo_id"] = "F12345678"
        for labels in (["To-dos"],[],["Clear to-do","Add to to-dos"]):
            self.menu = self.menu[:2] + [n("title",s) for s in labels]
            self.device.copy_message_url.side_effect = [self.post,self.post]
            self.assertIsNone(self.read()["todo_action"])

    def test_todo_wrong_id(self):
        self.profile["file_todo_id"] = "F99999999"
        self.menu.append(n("title","Clear to-do"))
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_link.assert_called_once()

    def named_card(self, name="note.html"):
        self.profile["filename"]=name
        self.row["rect"].update(height=130,width=280)
        self.snippet["identifier"]="com.Slack:id/file_preview_view"
        self.snippet["rect"].update(height=60,width=230)
        field=n("file_name",name)
        field["rect"]["y"]=90
        self.snippet["children"]=[field]
        self.menu=[n("title",name),n("title","Copy link")]
        self.device.copy_link.return_value=self.url.replace("note.txt",name)
        self.device.press_card_menu=Mock()
        return field

    def test_named_attachment_metadata_only(self):
        for ext in ("html","md","pdf","png"):
            with self.subTest(ext=ext):
                self.named_card("note."+ext)
                self.device.copy_message_url.side_effect=[self.post,self.post]
                self.device.tap.reset_mock()
                result=self.read()
                self.assertEqual(result["file_id"],"F12345678")
                self.assertEqual(result["filename"],"note."+ext)
                self.assertNotIn("text",result)
                self.device.tap.assert_called_once_with(self.snippet,True)
                self.assertEqual(self.device.press_card_menu.call_count,2)

    def test_named_card_rejects_ambiguous_or_clipped(self):
        import copy
        for case in ("duplicate","wrong","outside","text","missing"):
            with self.subTest(case=case):
                field=self.named_card()
                self.row["children"]=self.row["children"][:2]+[self.snippet]
                self.profile.pop("file_text_id",None)
                if case=="duplicate":
                    self.row["children"].append(copy.deepcopy(self.snippet))
                if case=="wrong":
                    field["text"]="other.html"
                if case=="outside":
                    field["rect"]["y"]=150
                if case=="text":
                    self.profile["file_text_id"]="F12345678"
                if case=="missing":
                    self.snippet["children"]=[]
                with self.assertRaises(ValueError):
                    self.read()
                self.device.tap.assert_not_called()
                self.device.copy_message_url.assert_not_called()

    def test_named_card_replaced_after_copy(self):
        self.named_card()
        self.device.copy_message_url.side_effect=[self.post,self.post[:-1]+"9"]
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_link.assert_called_once()

    def test_named_reply_bound_to_parent(self):
        target=self.post+"?thread_ts=1700000000.000001&cid=C12345678"
        self.named_card()
        self.nodes[0]=n("toolbar_subtitle","#demo")
        self.nodes[2]["identifier"]="com.Slack:id/replies_list"
        self.profile["permalink"]=target
        self.device.copy_message_url.side_effect=[target,target]
        result=self.read()
        self.assertEqual(result["scope"],"visible_reply_file")
        self.assertEqual(result["permalink"],target)
        self.assertEqual(self.device.press_card_menu.call_args.args[-1],"replies_list")
        self.device.copy_link.reset_mock()
        self.device.copy_message_url.side_effect=[target.replace("000001&","000002&")]
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_link.assert_not_called()
        for bad in (target.replace("000001&","123456&"),target[:-1]+"9",target.replace("000001&","999999&")):
            self.profile["permalink"]=bad
            self.device.press_card_menu.reset_mock()
            with self.assertRaises(ValueError):
                self.read()
            self.device.press_card_menu.assert_not_called()

    def test_markdown_inline_preview(self):
        self.profile["filename"]="note.md"
        self.menu[0]["text"]="note.md"
        self.device.copy_link.return_value=self.url.replace(".txt",".md")
        self.device.press_card_menu=Mock()
        result=self.read()
        self.assertEqual(result["file_id"],"F12345678")
        self.assertNotIn("text",result)
        self.assertEqual(self.device.press_card_menu.call_count,2)
        self.device.copy_message_url.side_effect=[self.post,self.post]
        self.menu[0]["text"]="wrong.md"
        with self.assertRaises(ValueError):
            self.read()

    def test_png_image_frame(self):
        self.named_card("note.png")
        self.snippet.update(identifier="com.Slack:id/file_frame_layout",clickable=True,
                            text="Open image: note.png.",children=[n("image_preview_view",children=[n("image_preview")])])
        self.assertEqual(self.read()["file_id"],"F12345678")
        self.snippet["text"]="Open image: note.png.exe."
        self.device.copy_message_url.reset_mock()
        with self.assertRaises(ValueError):
            self.read()
        self.device.copy_message_url.assert_not_called()

    def test_named_sibling_selection(self):
        from copy import deepcopy
        self.named_card()
        other=deepcopy(self.snippet)
        other["children"][0]["text"]="other.pdf"
        other["rect"]["y"]=141
        other["rect"]["height"]=30
        other["children"][0]["rect"]["y"]=145
        self.row["children"].insert(2,other)
        self.assertEqual(self.read()["filename"],"note.html")
        self.device.tap.assert_called_once_with(self.snippet,True)
        self.device.tap.reset_mock()
        other["children"][0]["text"]="note.html"
        with self.assertRaises(ValueError):
            self.read()
        self.device.tap.assert_not_called()
