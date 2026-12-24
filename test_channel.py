import unittest
from unittest.mock import Mock

from waydroid_slack_mcp.android import Channel, SelfDM


def n(key, text="", children=None):
    return {
        "identifier": "com.Slack:id/" + key,
        "text": text,
        "children": children or [],
        "rect": {"x": 1, "y": 1, "width": 20, "height": 10},
    }


class ChannelTests(unittest.TestCase):
    def test_remote_jump_rechecks_target(self):
        from unittest.mock import patch
        with patch("time.sleep"):
            a = self.distant()
            a.link.side_effect = [a.p["witness_ts"], "1700000000.000099"]
            with self.assertRaises(ValueError):
                a.attest()
            self.assertNotIn("anchor", a.p)
            a = self.distant()
            view = a.view
            a.view = lambda: view() + [view()[-1]]
            with self.assertRaises(ValueError):
                a.attest()
            a.tap.assert_not_called()

    def distant(self, jump=True):
        a = self.peer()
        del a.anchor_pages
        a.p.update(witness_ts="1699999999.000000", peer_from_latest=True)
        a.link.side_effect = [a.p["witness_ts"], a.p["anchor_ts"]]*3
        a.pos = 14
        a.unlocked = Mock()
        a.foreground = Mock(return_value="com.Slack")
        def view():
            who, body = {14:("Me","mine"), 1:("Other","question")}.get(a.pos,("Third",str(a.pos)))
            listing = n("messages_list",children=[n("message_layout",children=[
                n("name",who), n("msg_text",body)])])
            listing["rect"] = dict(x=0,y=95,width=780,height=619)
            nodes = [n("toolbar_compose",children=[n("title","general")]),
                     n("message_input_field"),listing]
            if jump and a.pos > 3:
                nodes.append(dict(n("advanced_message_return_to_recent_view",
                    children=[n("label","Jump to most recent message")]),clickable=True))
            return nodes
        def swipe(_, command):
            fields = command.split()
            a.pos += 1 if int(fields[5]) > int(fields[3]) else -1
        a.view = view
        a.tap = Mock(side_effect=lambda node:setattr(a,"pos",0))
        a.adb = Mock(side_effect=swipe)
        return a

    def test_remote_parent_independent_latest(self):
        from unittest.mock import patch
        a = self.distant()
        with patch("time.sleep"):
            a.resolve_parent(history=True)
        self.assertEqual(a.pos,1)
        self.assertEqual(a.p["anchor"],"question")
        a.tap.assert_called_once()
        self.assertEqual(a.link.call_count,2)

    def test_remote_parent_no_jump(self):
        from unittest.mock import patch
        with patch("time.sleep"):
            a = self.distant(False)
            with self.assertRaises(ValueError):
                a.attest()
            self.assertEqual(a.adb.call_count,8)
            a = self.distant(False)
            a.p["peer_pages"] = 16
            a.attest()
            self.assertEqual(a.pos,1)
            a.attest()
            self.assertEqual(a.pos,1)
            self.assertEqual(a.link.call_count,4)

    def test_remote_invalid_options(self):
        for opts in ({"peer_pages":True},{"peer_pages":49},{"peer_pages":0},{"peer_from_latest":1}):
            a = self.distant()
            a.p.update(opts)
            with self.assertRaises(ValueError):
                a.check_witness_ts(a.p["anchor_ts"])
            a.link.assert_not_called()

    def test_reply_card_changed_at_link(self):
        from copy import deepcopy
        for timing in ("before", "after"):
            for change in ("file", "author", "failed", "duplicate"):
                with self.subTest(timing=timing, change=change):
                    a = self.history()
                    a.req["files"] = ["report.html"]
                    row = n("message_layout", children=[
                        n("msg_text", "answer"), n("name", "Me"), n("file_name", "report.html")])
                    page = [n("toolbar_subtitle", a.subtitle()), n("replies_list", children=[row]),
                            n("message_input_field")]
                    changed = deepcopy(page)
                    parts = changed[1]["children"][0]["children"]
                    if change == "file":
                        parts[2]["text"] = "other.html"
                    elif change == "author":
                        parts[1]["text"] = "Other"
                    elif change == "duplicate":
                        changed[1]["children"].append(deepcopy(row))
                    else:
                        parts.append(n("status", "failed"))
                    a.view = Mock(side_effect=[changed if timing == "before" else page, changed])
                    a.cleanup = Mock()
                    a.press_message = Mock()
                    a.copy_message_url = Mock(return_value=(
                        "https://test.slack.com/archives/C12345678/p1700000000000003"
                        "?thread_ts=1700000000.000001&cid=C12345678"))
                    with self.assertRaises(ValueError):
                        a.confirm_reply(page)
                    if timing == "before":
                        a.press_message.assert_not_called()
                    a.cleanup.assert_not_called()
                    self.assertFalse(getattr(a, "receipt", None))

    def snippet_case(self):
        a = self.history()
        a.req["files"] = ["report.html"]
        a.p["anchor_author"] = "Peer"
        preview = n("snippet_preview_view", children=[
            n("snippet_preview_text", "failed retry pending sent using")])
        row = n("message_layout", children=[n("msg_text", "answer"), n("name", "Me"), preview])
        listing = n("replies_list", children=[
            n("msg_details_footer_thread_info_label", "12 replies"),
            n("message_layout", children=[n("msg_text", "old"), n("name", "Peer")]), row])
        screen = [n("toolbar_subtitle", a.subtitle()), listing, n("message_input_field")]
        menu = [n("title", "report.html"), n("action", "Copy link")]
        a.view = Mock(side_effect=[menu, screen, screen, screen])
        a.back = Mock()
        a.cleanup = Mock()
        a.press_message = Mock()
        a.copy_message_url = Mock(return_value=(
            "https://test.slack.com/archives/C12345678/p1700000000000003"
            "?thread_ts=1700000000.000001&cid=C12345678"))
        return a, screen, row, menu

    def test_same_card_snippet(self):
        a, screen, row, _ = self.snippet_case()
        self.assertTrue(a.confirm_reply(screen))
        a.tap.assert_called_once_with(row["children"][2], True)
        a.copy_message_url.assert_called_once_with(True)
        self.assertEqual(a.receipt["message_ts"], "1700000000.000003")

    def test_snippet_negative(self):
        for problem in ("status", "filename", "duplicate", "parent", "replaced", "other_row"):
            with self.subTest(problem=problem):
                self.setUp()
                a, screen, row, menu = self.snippet_case()
                if problem == "status":
                    row["children"].append(n("status", "failed"))
                elif problem == "filename":
                    menu[0]["text"] = "wrong.html"
                elif problem == "duplicate":
                    row["children"].append(n("snippet_preview_view"))
                elif problem == "replaced":
                    from copy import deepcopy
                    changed = deepcopy(screen)
                    changed[1]["children"][2]["children"][1]["text"] = "Other"
                    a.view = Mock(side_effect=[menu, changed])
                elif problem == "parent":
                    a.copy_message_url.return_value = a.copy_message_url.return_value.replace(
                        "000001&", "000009&")
                else:
                    screen[1]["children"][1]["children"].append(row["children"].pop())
                    a.view = Mock(return_value=screen)
                with self.assertRaises(ValueError):
                    a.confirm_reply(screen)
                a.cleanup.assert_not_called()

    def test_delayed_reply_attachment(self):
        a = self.history()
        a.req["files"] = ["report.html"]
        a.cleanup = Mock()
        a.reply_evidence = Mock()

        def thread(*files):
            row = n("message_layout", children=[
                n("msg_text", "answer"), n("name", "Me"),
                *(n("file_name", f) for f in files),
            ])
            return [n("toolbar_subtitle", a.subtitle()),
                    n("replies_list", children=[row]), n("message_input_field")]

        a.view = Mock(return_value=thread("report.html"))
        self.assertTrue(a.confirm_reply(thread()))
        a.view.assert_called_once()
        a.reply_evidence.assert_called_once()
        a.tap.assert_not_called()

        a.view.reset_mock()
        a.reply_evidence.reset_mock()
        with self.assertRaises(ValueError):
            a.confirm_reply(thread("other.html"))
        a.view.assert_not_called()
        a.reply_evidence.assert_not_called()

        a.view.return_value = thread()
        with self.assertRaises(ValueError):
            a.confirm_reply(thread())
        self.assertEqual(a.view.call_count, 5)
        a.reply_evidence.assert_not_called()
        a.cleanup.assert_called_once()
        a.tap.assert_not_called()

    def test_peer_reentry_direction(self):
        from unittest.mock import patch

        for start in (0, 2):
            with self.subTest(start=start), patch("time.sleep"):
                a = self.peer()
                del a.anchor_pages
                # Latest, editable witness, peer's parent (newest first).
                posts = [("Third", "recent"), ("Me", "mine"), ("Other", "question")]
                position = [start]
                a.by_timestamp = True
                a.p["anchor"] = "question"

                def view():
                    author, text = posts[position[0]]
                    listing = n("messages_list", children=[
                        n("message_layout", children=[n("name", author), n("msg_text", text)])
                    ])
                    listing["rect"] = dict(x=0, y=95, width=780, height=619)
                    return [n("toolbar_compose", children=[n("title", "general")]),
                            n("message_input_field"), listing]

                def swipe(shell, command):
                    self.assertEqual(shell, "shell")
                    fields = command.split()
                    self.assertEqual(fields[:2], ["input", "swipe"])
                    step = 1 if int(fields[5]) > int(fields[3]) else -1
                    position[0] = min(2, max(0, position[0] + step))

                a.view = view
                a.unlocked = Mock()
                a.foreground = Mock(return_value="com.Slack")
                a.adb = swipe
                a.attest()
                self.assertEqual(position[0], 2)
                self.assertEqual(a.link.call_count, 2)

    def peer(self):
        a = Channel()
        a.size = self.a.size
        a.p = self.a.p.copy()
        a.req = self.a.req.copy()
        a.p.update(auto_open=True)
        a.wait_clipboard = Mock()
        del a.p["anchor"], a.p["witness"]
        def page(author, body):
            return [], n("messages_list", children=[
                n("message_layout", children=[n("name",author), n("msg_text",body)])])
        a.anchor_pages = Mock(side_effect=[
            [page("Me","mine")], [page("Other","question")]])
        a.link = Mock(side_effect=[a.p["witness_ts"], a.p["anchor_ts"]])
        return a

    def test_private_group_condition(self):
        a = self.a
        a.p.update(private=True, require_private_group=True)
        def screen(*labels):
            return [n("toolbar_compose", children=[n("title","general")] +
                    [n("label", text) for text in labels])]
        a.header(screen("Private", "2 members • 3 tabs"))
        a.header(screen("Private", "1,021 members"))
        for labels in [("Private","1 member"), ("Public","2 members"),
                       ("Private","1 member","3 members"), ("Private","2 members pending"),
                       ("Private","0 members"), ("Private",)]:
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                a.header(screen(*labels))
        a.view = Mock(return_value=screen("Private", "1 member"))
        a.row = Mock(side_effect=AssertionError("must not target the row"))
        with self.assertRaises(ValueError):
            a.open_thread()
        a.row.assert_not_called()

    def test_private_group_invalid_configuration(self):
        a = self.a
        a.connect = Mock(side_effect=AssertionError("must not connect"))
        for private, flag in [(False,True),(True,"true"),(True,1),(True,None)]:
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                a.bind(a.req, dict(a.p, private=private, require_private_group=flag))
        a.connect.assert_not_called()

    def test_peer_separate_pages(self):
        a = self.peer()
        a.attest()
        self.assertEqual(a.p["anchor"], "question")
        self.assertEqual(a.link.call_args_list[0].args, ("mine",))
        self.assertEqual(a.link.call_args_list[1].args, ("question","Other"))

    def test_peer_older_witness(self):
        a = self.peer()
        a.p["witness_ts"] = "1699999999.000000"
        a.link.side_effect = [a.p["witness_ts"], a.p["anchor_ts"]]
        a.resolve_parent(history=True)
        self.assertTrue(a.anchor_pages.call_args.kwargs["newer"])

    def test_peer_no_authority(self):
        for bad in ("", "bad", self.a.p["anchor_ts"]):
            a = self.peer()
            a.p["witness_ts"] = bad
            with self.assertRaises(ValueError):
                a.attest()
            a.link.assert_not_called()

    def test_peer_invalid_evidence(self):
        for stamps in (["1700000000.000003"], ["1700000000.000002","1700000000.000004"]):
            a = self.peer()
            a.link.side_effect = stamps
            with self.assertRaises(ValueError):
                a.attest()
            self.assertNotIn("anchor",a.p)

    def setUp(self):
        self.a = Channel()
        self.a.size = (780, 838)
        self.a.p = {
            "channel_id": "C12345678",
            "host": "test.slack.com",
            "channel": "general",
            "author": "Me",
            "anchor": "question",
            "anchor_author": "Other",
            "anchor_ts": "1700000000.000001",
            "witness": "mine",
            "witness_ts": "1700000000.000002",
        }
        self.a.req = {
            "channel_id": "C12345678",
            "thread_ts": "1700000000.000001",
            "text": "answer",
            "files": ["a.html"],
        }

    def test_link(self):
        url = "https://test.slack.com/archives/C12345678/p1700000000000001"
        self.assertEqual(self.a.message_ts(url), self.a.p["anchor_ts"])
        for bad in (url.replace("C1", "C2"), url.replace("test", "other")):
            with self.assertRaises(ValueError):
                self.a.message_ts(bad)

    def test_header(self):
        bar = n("toolbar_compose", children=[n("title", "general")])
        self.a.header([bar])
        with self.assertRaises(ValueError):
            self.a.header([n("title", "general"), n("toolbar_compose")])

    def test_authority(self):
        a = self.a
        a.link = Mock(side_effect=[a.p["witness_ts"], a.p["anchor_ts"]])
        a.attest()
        self.assertEqual(a.link.call_count, 2)
        a.link = Mock(return_value=a.p["anchor_ts"])
        with self.assertRaises(ValueError):
            a.attest()
        a.req["ts"] = a.req.pop("thread_ts")
        with self.assertRaises(ValueError):
            a.attest()

    def test_parent(self):
        a = self.a
        u = [
            n("toolbar_subtitle", "#general"),
            n(
                "message_details_layout",
                children=[n("name", "Other"), n("msg_text", "question")],
            ),
        ]
        a.parent(u)
        a.p["anchor"] = "wrong"
        with self.assertRaises(ValueError):
            a.parent(u)

    def test_delivery(self):
        a = self.a
        row = n(
            "message_layout",
            children=[
                n("msg_text", "answer"),
                n("name", "Me"),
                n("file_name", "a.html"),
            ],
        )
        a.delivered([row])
        for bad in (
            [row, row],
            [n("message_layout", children=row["children"][:-1])],
            [n("message_layout", children=row["children"] + [n("status", "Failed")])],
        ):
            with self.assertRaises(ValueError):
                a.delivered(bad)
        a.req["text"] = "pending test"
        row["children"][0]["text"] = "pending test"
        a.delivered([row])

    def test_no_draft(self):
        a = SelfDM()
        with self.assertRaises(ValueError):
            a.empty([n("message_input_field", "draft")])

    def test_edit_with_attachment(self):
        self.a.req = {"ts": self.a.p["anchor_ts"], "channel_id": self.a.p["channel_id"]}
        self.a.p["anchor_author"] = "Me"
        row = n(
            "message_layout",
            children=[
                n("name", "Me"),
                n("msg_text", "question"),
                n("file_name", "a.html"),
            ],
        )
        with self.assertRaises(ValueError):
            self.a.editable(row)
        row["children"].pop()
        self.a.editable(row)

    def test_duplicate_navigation(self):
        with self.assertRaises(ValueError):
            self.a.destination([n("title", "general"), n("title", "general")])
        self.assertEqual(self.a.destination([n("title", "general")])["text"], "general")

    def test_foreign_channel_id(self):
        self.a.req["channel_id"] = "D12345678"
        self.a.connect = Mock()
        self.a.adb = Mock(return_value="Physical size: 780x838")
        with self.assertRaises(ValueError):
            self.a.bind(self.a.req, self.a.p)

    def test_fresh_permalink(self):
        a = self.a
        a.started_us = 1700000000000004
        for old in ("1700000000.000002", "1700000000.000004"):
            with self.assertRaises(ValueError):
                a.fresh(old)
        a.fresh("1700000000.000005")
        a.started_us = None
        with self.assertRaises(ValueError):
            a.fresh("1700000000.000005")

    def test_reply_must_match_parent(self):
        url = "https://test.slack.com/archives/C12345678/p1700000000000005"
        parent = self.a.req["thread_ts"]
        query = "?thread_ts=" + parent + "&cid=C12345678"
        self.assertEqual(self.a.message_ts(url + query, parent), "1700000000.000005")
        for bad in (url, url + query.replace(".000001", ".000002")):
            with self.assertRaises(ValueError):
                self.a.message_ts(bad, parent)

    def test_status_words_in_attachment(self):
        self.a.req["files"] = ["retry.html"]
        self.a.delivered(
            [
                n(
                    "message_layout",
                    children=[
                        n("msg_text", "answer"),
                        n("name", "Me"),
                        n("file_name", "retry.html"),
                    ],
                )
            ]
        )

    def test_ignore_message_not_broadcast_control(self):
        a = self.a
        a.header = Mock()
        nodes = [n("msg_text", "Remove this and also send")]
        a.identity(nodes, False)
        self.assertEqual(a.chips(nodes), [])
        with self.assertRaises(ValueError):
            a.identity(nodes + [n("broadcast_checkbox")], False)

    def test_keyboard_before_back(self):
        a = self.a
        a.bind = a.empty = a.parent = a.header = Mock()
        a.view = Mock(side_effect=[[n("message_details_layout")], []])
        events = []
        a.hide_keyboard = lambda: events.append("hide")
        a.back = lambda: events.append("back")
        a.readback = lambda: True
        self.assertTrue(a.reconcile(a.req, a.p))
        self.assertEqual(events, ["hide", "back"])

    def test_edit_requires_clean_delivery_row(self):
        a = self.a
        a.req = {"ts": a.p["anchor_ts"], "text": "new", "files": []}
        a.link = Mock(return_value=a.req["ts"])
        a.observed_url = "https://test.slack.com/archives/C12345678/p1700000000000001"
        a.field = Mock(return_value={"text": ""})
        a.cleanup = Mock()
        parts = [n("name", "Me"), n("msg_text", "new (edited)")]
        a.view = Mock(
            return_value=[
                n("messages_list", children=[n("message_layout", children=parts)])
            ]
        )
        self.assertTrue(a.readback())
        for status in ("Sending", "Failed", "Retry", "Pending"):
            parts.append(n("status", status))
            with self.assertRaises(ValueError):
                a.readback()
            parts.pop()

    def history(self):
        a = self.a
        a.p.update(
            channel="demo-room_one",
            team="T12345678",
            auto_open=True,
            private=True,
            anchor_author="Me",
        )
        a.req["files"] = []
        a.size = (780, 838)
        a.foreground = Mock(return_value="com.Slack")
        a.unlocked = Mock()
        a.adb = Mock()
        a.link = Mock(return_value=a.p["anchor_ts"])
        a.tap = Mock()
        a.native_since = 1700000000000002
        return a

    def page(self, text="later", draft=""):
        row = n(
            "message_layout",
            children=[
                n("msg_text", text),
                n("name", "Me"),
                n("replies_count", "3 replies"),
            ],
        )
        listing = n("messages_list", children=[row])
        listing["rect"] = dict(x=0, y=100, width=780, height=560)
        return [
            n("toolbar_compose", children=[n("title", "demo-\u200broom_\u200bone")]),
            listing,
            n("message_input_field", draft),
        ]

    def test_history_title(self):
        a = self.history()
        a.header(self.page())
        for title in ("demo-room_two", "dem\u200bo-room_one", "demo_room_one"):
            with self.assertRaises(ValueError):
                a.header([n("toolbar_compose", children=[n("title", title)])])

    def test_history_seek(self):
        a = self.history()
        a.view = lambda: self.page("question" if a.adb.called else "later")
        a.attest()
        a.adb.assert_called_once()
        a.link.assert_called_once_with("question", None)

    def test_history_fail_closed(self):
        for page in (self.page(draft="busy"), self.page(), self.page("question")):
            a = self.history()
            a.view = lambda page=page: page
            if page[1]["children"][0]["children"][0]["text"] == "question":
                a.link.return_value = "1700000000.000099"
            with self.assertRaises(ValueError):
                a.attest()
            self.assertLessEqual(a.adb.call_count, 1)
            a.tap.assert_not_called()

    def test_history_reply_only(self):
        a = self.history()
        row = n("message_layout", children=[n("msg_text", "answer"), n("name", "Me")])
        thread = [
            n("toolbar_subtitle", a.subtitle()),
            n("replies_list", children=[row]),
            n("message_input_field"),
        ]
        a.view = Mock(return_value=thread)
        a.bind = Mock()
        a.hide_keyboard = Mock()
        a.cleanup = Mock()
        a.reply_evidence = Mock()
        a.reopen = Mock()
        a.attest = Mock()
        a.open_thread = Mock()
        self.assertTrue(a.reconcile(a.req, a.p))
        a.reopen.assert_called_once()
        a.attest.assert_called_once()
        a.open_thread.assert_called_once_with(readback=True)
        a.reply_evidence.assert_called_once_with(row["children"][0])

    def test_history_existing_replies(self):
        a = self.history()
        page = self.page("question")
        thread = [
            n("toolbar_subtitle", a.subtitle()),
            n(
                "message_details_layout",
                children=[n("name", "Me"), n("msg_text", "question")],
            ),
            n("message_input_field"),
            n("broadcast_checkbox", a.broadcast_label()),
        ]
        a.view = lambda: thread if a.tap.called else page
        a.broadcast = Mock()
        a.thread_link = Mock(return_value="1700000000.000099")
        with self.assertRaises(ValueError):
            a.open_thread()
        a.broadcast.assert_not_called()
        a.tap.reset_mock()
        a.thread_link.return_value = a.req["thread_ts"]
        a.open_thread()
        a.tap.assert_called_once_with(page[1]["children"][0]["children"][2])
        a.broadcast.assert_called_once()

    def test_history_wrong_thread(self):
        a = self.history()
        sub = n("toolbar_subtitle", "Message in  demo-\u200broom_one")
        u = [sub, n("replies_list"), n("message_input_field", "draft")]
        with self.assertRaises(ValueError):
            a.exit_same_channel_thread(u)
        a.tap.assert_not_called()
        u[-1]["text"] = ""
        self.assertTrue(a.exit_same_channel_thread(u))
        a.tap.assert_called_once_with(sub)
        sub["text"] += "x"
        self.assertFalse(a.exit_same_channel_thread(u))

    def test_history_duplicate_parent(self):
        a = self.history()
        page = self.page("question")
        page[1]["children"] *= 2
        a.view = lambda: page
        with self.assertRaises(ValueError):
            a.attest()
        a.link.assert_not_called()
        a.tap.assert_not_called()

    def test_history_reply_link(self):
        a = self.history()
        url = "https://test.slack.com/archives/C12345678/p1700000000000003?thread_ts=1700000000.000001&cid=C12345678"
        for bad in (
            url.replace("001&", "002&"),
            url.replace("C1", "C2"),
            url.replace("003?", "002?"),
            url.replace("test.", "other."),
        ):
            with self.assertRaises(ValueError):
                a.verify_reply_url(bad)
        a.verify_reply_url(url)
        self.assertEqual(a.receipt["permalink"], url)

    def test_history_clipped_parent(self):
        a = self.history()
        msg = n("msg_text", "question")
        card = n("message_details_layout", children=[msg])
        listing = n("replies_list", children=[card])
        listing["rect"].update(width=780, height=134, x=0, y=95)
        u = [
            n("toolbar_subtitle", a.subtitle()),
            listing,
            card,
            n("message_input_field"),
        ]
        a.view = lambda: u
        a.adb.side_effect = lambda *_: card["children"].append(n("name", "Me"))
        a.reveal_parent(u)
        a.parent(u)
        a.adb.assert_called_once()
        msg["text"] = "similar"
        with self.assertRaises(ValueError):
            a.reveal_parent(u)
        a.adb.assert_called_once()

    def test_history_tiny_editor(self):
        a = self.history()
        a.thread_bound = a.req["thread_ts"]
        sub = n("toolbar_subtitle", a.subtitle())
        editor = n("message_input_field", "answer")
        listing = n("replies_list")
        listing["rect"].update(height=77)
        card = n(
            "message_details_layout",
            children=[n("msg_text", "question"), n("name", "Me")],
        )
        expanded = [sub, listing, editor]
        collapsed = [sub, card, editor]
        a.hide_keyboard = Mock()
        a.broadcast = Mock()
        a.view = Mock(side_effect=[collapsed, expanded])
        a.identity(list(expanded), True)
        a.tap.assert_called_once_with(editor)
        a.broadcast.assert_called_once()
        for wrong in (
            [sub, card, n("message_input_field", "other")],
            [sub, listing, editor],
        ):
            a.view = Mock(return_value=wrong)
            with self.assertRaises(ValueError):
                a.identity(list(expanded), True)
        a.view = Mock(
            side_effect=[collapsed, [sub, listing, n("message_input_field", "other")]]
        )
        with self.assertRaises(ValueError):
            a.identity(list(expanded), True)
        a.view = Mock(side_effect=[collapsed, expanded])
        a.broadcast = Mock(side_effect=ValueError())
        with self.assertRaises(ValueError):
            a.identity(list(expanded), True)

        popup = {"identifier": "android:id/suggestionWindowContainer"}
        a.broadcast = Mock()
        a.back = Mock()
        a.view = Mock(side_effect=[collapsed, [popup], expanded])
        a.identity(list(expanded), True)
        a.back.assert_called_once()

    def test_history_duplicate_binding(self):
        a = self.history()
        a.req.update(native="<@U12345678|alex> <@U12345679|alex>", text="@alex @alex")
        a.p["members"] = {
            k: {"name": "Alex", "handle": "alex"} for k in ("U12345678", "U12345679")
        }
        a.editor = Mock(side_effect=AssertionError("must reject before composition"))
        with self.assertRaises(ValueError):
            a.compose()

    def test_history_delayed_reply(self):
        a = self.history()

        def thread(*texts):
            rows = [
                n("message_layout", children=[n("msg_text", text), n("name", "Me")])
                for text in texts
            ]
            return [
                n("toolbar_subtitle", a.subtitle()),
                n("replies_list", children=rows),
                n("message_input_field"),
            ]

        a.cleanup = Mock()
        a.reply_evidence = Mock()
        a.view = Mock(return_value=thread("earlier", "answer"))
        self.assertTrue(a.confirm_reply(thread("earlier")))
        a.view.assert_called_once()
        a.reply_evidence.assert_called_once()
        a.view.reset_mock()
        with self.assertRaises(ValueError):
            a.confirm_reply(thread("answer", "answer"))
        a.view.assert_not_called()
        a.tap.assert_not_called()


class ColdLayoutTests(unittest.TestCase):
    def test_private_title_without_resource_id(self):
        a = Channel()
        a.size = (780, 838)
        a.p = dict(channel="general", private=True)
        bar = n(
            "unused",
            children=[
                n("icon", "Private"),
                n("title", "general"),
                n("count", "1 member • 3 tabs"),
            ],
        )
        bar.update(identifier=None, type="android.view.View")
        root = dict(identifier="android:id/content", children=[bar])
        messages = n("messages_list")
        messages["rect"]["y"] = 96
        u = [root, bar, messages]
        a.header(u)
        for i in range(3):
            child = bar["children"][i]
            old = child["text"]
            child["text"] = "wrong"
            with self.assertRaises(ValueError):
                a.header(u)
            child["text"] = old
        messages["rect"]["y"] = 1
        with self.assertRaises(ValueError):
            a.header(u)

    def test_home_only(self):
        a = Channel()
        a.p = dict(auto_open=True)
        a.foreground = lambda: "com.Slack"
        a.unlocked = Mock()
        a.open_channel = Mock()
        home = [n("nav", x) for x in ("Home", "Activity", "DMs", "Search", "Threads")]
        for extra in [
            dict(type="android.widget.EditText"),
            n("message_input_field", "draft"),
        ]:
            a.view = Mock(return_value=home + [extra])
            with self.assertRaises(ValueError):
                a.ensure_target()
            a.open_channel.assert_not_called()
        a.view = Mock(side_effect=[home, [n("message_input_field")]])
        a.ensure_target()
        a.open_channel.assert_called_once()


class GroupedTests(unittest.TestCase):
    def test_grouped_self(self):
        a = Channel()
        a.size = (780, 838)
        a.p = dict(author="Me", private=True, channel="test")
        a.req = dict(text="second", files=[])
        bar = n(
            "toolbar_compose",
            children=[
                n("title", "test"),
                n("icon", "Private"),
                n("count", "1 member • 3 tabs"),
            ],
        )
        first = n("message_layout", children=[n("name", "Me")])
        second = n("message_layout", children=[n("msg_text", "second")])
        listing = n("messages_list", children=[first, second])
        u = [bar, listing]
        self.assertIs(a.row(u, "second"), second)
        for item in (first["children"][0], bar["children"][2], bar["children"][1]):
            old = item["text"]
            item["text"] = "Other"
            with self.assertRaises(ValueError):
                a.row(u, "second")
            item["text"] = old
        listing["children"].insert(1, n("divider"))
        with self.assertRaises(ValueError):
            a.row(u, "second")

class EditDisplayCollision(unittest.TestCase):
    def test_unsaved_original_is_not_an_edit_receipt(self):
        for quote in (False, True):
            with self.subTest(quote=quote):
                d = Channel()
                ts = "1700000000.123456"
                old = (" " if quote else "") + "note (edited)"
                req = dict(ts=ts,text="note",files=[])
                if quote:
                    req["native"] = "> note"
                d.req = req
                d.p = dict(anchor=old,author="Me",replace_plain=True)
                d.link = Mock(return_value=ts)
                d.observed_url = "https://demo.slack.com/archives/C12345678/p1700000000123456"
                d.field = Mock(return_value={"text":""})
                d.cleanup = Mock()
                row = n("message_layout",children=[n("name","Me"),n("msg_text",old)])
                d.view = Mock(return_value=[n("messages_list",children=[row])])
                with self.assertRaises(ValueError):
                    d.readback()
                d.link.assert_not_called()
                self.assertIs(d.req,req)
                self.assertFalse(getattr(d,"receipt",None))

    def test_ambiguous_edit_rejected_before_binding(self):
        for old,new in (("note (edited)","note"),("note","note"),("note","note (edited)")):
            with self.subTest(old=old,new=new):
                d = Channel()
                d.bind = Mock(side_effect=AssertionError("device binding attempted"))
                with self.assertRaises(ValueError):
                    d.prepare(dict(ts="1700000000.123456",text=new,files=[]),dict(anchor=old),{})
                d.bind.assert_not_called()
                with self.assertRaises(ValueError):
                    d.reconcile(dict(ts="1700000000.123456",text=new,files=[]),dict(anchor=old))
                d.bind.assert_not_called()
