import unittest
from unittest.mock import Mock, patch

from waydroid_slack_mcp.android import Channel


def node(key, x, y, w, h, text="", children=()):
    return dict(identifier="com.Slack:id/" + key, text=text, children=list(children),
                rect=dict(x=x, y=y, width=w, height=h))


@patch("time.sleep")
class LinkPress(unittest.TestCase):
    def test_scan_skips_only_unpressable_geometry(self, _):
        d = self.d
        d.p = {"author": "Me", "channel": "general"}
        d.view.return_value.append(node("toolbar_compose",0,30,780,60,children=[node("title",20,40,130,25,"general")]))
        d.req = {}
        self.row["children"].append(node("name", 81, 120, 120, 22, "Me"))
        short = node("message_layout", 0, 387, 780, 62, children=[
            node("name",81,392,97,27,"Me"),
            node("msg_text",81,419,681,25,"short"),
            node("avatar",18,397,45,45)])
        self.box["children"].append(short)
        d.copy_timestamp = Mock(return_value="1700000000.000001")
        def find():
            return d.find_post([(d.view(), self.box)], "1700000000.000001", "Me")
        self.assertEqual(find(), self.body["text"])
        d.adb.assert_called_once_with("shell", "input swipe 40 235 40 235 700")
        d.copy_timestamp.assert_called_once_with(True)
        d.adb.reset_mock()
        self.box["children"] = [short]
        with self.assertRaises(ValueError):
            find()
        self.assertEqual(d.issue, "message_margin_unavailable")
        d.adb.assert_not_called()

    def test_scan_stops_after_menu_failure(self, _):
        self.d.p = {"author": "Me"}
        self.row["children"].append(node("name", 81, 120, 120, 22, "Me"))
        self.d.link = Mock(side_effect=ValueError("menu"))
        with self.assertRaisesRegex(ValueError, "menu"):
            self.d.find_post([(self.d.view(),self.box)] * 2, "1700000000.000001", "Me")
        self.d.link.assert_called_once()

    def setUp(self):
        self.d = Channel()
        self.d.size = (780, 838)
        self.d.unlocked = Mock()
        self.d.foreground = Mock(return_value="com.Slack")
        self.d.adb = Mock()
        self.d.tap = Mock()
        self.body = node("msg_text", 81, 180, 681, 110, "Update\nhttps://example.org/" + "a"*160)
        self.row = node("message_layout", 0, 110, 780, 200, children=[self.body])
        self.box = node("messages_list", 0, 95, 780, 619, children=[self.row])
        self.d.view = Mock(return_value=[self.box, self.row, self.body])

    def press(self):
        self.d.press_message(self.row, self.d.view(), "messages_list")

    def test_link_dominated_row(self, _):
        self.press()
        self.d.tap.assert_not_called()
        self.d.adb.assert_called_once_with("shell", "input swipe 40 235 40 235 700")

    def test_blocked_margin(self, _):
        self.row["children"].append(node("avatar", 10, 180, 62, 110))
        with self.assertRaises(ValueError):
            self.press()
        self.d.tap.assert_not_called()
        self.d.adb.assert_not_called()
        self.assertEqual(self.d.issue, "message_margin_unavailable")

    def test_thread_header_gap(self, _):
        self.body["rect"].update(x=18, width=744)
        self.row["identifier"] = "com.Slack:id/message_details_layout"
        self.row["children"].append(node("message_time",81,139,627,23))
        self.box["identifier"] = "com.Slack:id/replies_list"
        self.d.press_message(self.body, self.d.view(), "replies_list")
        self.d.tap.assert_not_called()
        self.d.adb.assert_called_once_with("shell", "input swipe 390 171 390 171 700")

    def test_left_slack(self, _):
        self.d.foreground.side_effect = ["com.Slack", "browser"]
        with self.assertRaises(ValueError):
            self.press()
        self.assertEqual(self.d.issue, "message_menu_left_slack")
        self.d.adb.assert_called_once()

    def test_row_moved(self, _):
        self.d.view.side_effect = [[self.box, self.row, self.body], []]
        with self.assertRaises(ValueError):
            self.press()
        self.d.adb.assert_not_called()
        self.d.tap.assert_not_called()

    def test_menu_missing(self, _):
        self.d.view.return_value = [node("webview", 0, 100, 780, 600)]
        with self.assertRaises(ValueError):
            self.d.copy_message_url(True)
        self.assertEqual(self.d.issue, "message_menu_unverified")
        self.d.tap.assert_not_called()

    def test_hidden_url_targets(self, _):
        for text in ("Update\nexample.org/deploy/" + "a"*130, "Ticket-1234", "release details"):
            self.body["text"] = text
            self.d.adb.reset_mock()
            self.press()
            self.d.tap.assert_not_called()
            self.d.adb.assert_called_once_with("shell", "input swipe 40 235 40 235 700")

    def test_short_label_uses_side_not_body(self, _):
        self.body["text"] = "Details"
        self.body["rect"].update(height=25)
        self.press()
        self.d.tap.assert_not_called()
        self.d.adb.assert_called_once_with("shell", "input swipe 40 192 40 192 700")

    def test_avatar_blocks_middle_not_bottom(self, _):
        self.row["rect"].update(y=428, height=132)
        self.body["rect"].update(y=460, height=52)
        avatar = node("avatar_view", 18, 438, 45, 45)
        self.row["children"].extend([
            node("icon", 18, 438, 45, 45, children=[avatar]),
            node("message_header", 81, 433, 200, 27),
            node("message_time", 216, 435, 60, 23),
            node("footer_container", 81, 521, 681, 27),
        ])
        self.press()
        self.d.adb.assert_called_once_with("shell", "input swipe 40 502 40 502 700")
        self.d.tap.assert_not_called()

    def test_short_broadcast_reply(self, _):
        self.row["rect"].update(y=560, height=145)
        self.body["rect"].update(y=643, height=25)
        self.row["children"].extend([
            node("avatar_view", 18, 570, 45, 45),
            node("broadcast_root_message_preview", 81, 600, 681, 35),
        ])
        self.press()
        self.d.adb.assert_called_once_with("shell", "input swipe 40 655 40 655 700")

    def test_narrow_sliver_is_not_a_safe_target(self, _):
        self.row["children"].extend([
            node("avatar", 18, 175, 45, 45),
            node("badge", 18, 242, 45, 50),
        ])
        with self.assertRaises(ValueError):
            self.press()
        self.d.adb.assert_not_called()

    def thread_layout(self):
        self.box.update(identifier="com.Slack:id/replies_list")
        self.body["rect"].update(x=18,y=176,width=744,height=52)
        self.row.update(identifier="com.Slack:id/message_details_layout", children=[
            node("icon",18,113,45,45), node("name",81,113,97,22),
            node("message_time",81,136,627,23), node("save",726,95,54,54),
            node("message_details_content",0,176,780,54,children=[self.body]),
            node("reactions_layout",18,248,744,37,children=[node("add_new_reaction",18,248,51,37)]),
            node("message_details_thread_actions_bar",0,303,780,54)])
        self.row["rect"].update(y=95,height=262)

    def test_thread_below_body(self, _):
        self.thread_layout()
        self.d.press_message(self.body,self.d.view(),"replies_list")
        self.d.adb.assert_called_once_with("shell","input swipe 390 239 390 239 700")
        self.d.tap.assert_not_called()

    def test_thread_no_gap(self, _):
        for obstruction in (node("overlay",350,231,80,16),node("another",350,246,80,8)):
            self.thread_layout()
            self.row["children"].append(obstruction)
            with self.assertRaises(ValueError):
                self.d.press_message(self.body,self.d.view(),"replies_list")
            self.assertEqual(self.d.issue,"thread_margin_unavailable")
            self.d.adb.assert_not_called()


class ThreadProbe(unittest.TestCase):
    def test_verify_thread_without_sending(self):
        import io
        import json
        import tempfile
        from pathlib import Path
        from waydroid_slack_mcp import server

        ts = "1700000000.000001"
        packet = {"verify_thread": True, "profile": {
            "mode": "channel", "channel_id": "C12345678", "auto_open": True, "anchor_ts": ts}}
        for actual in (ts, "1700000000.000002"):
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.object(server, "STATE", Path(tmp)),
                patch.object(server, "Channel") as factory,
                patch("sys.argv", ["server.py", "--locate-anchor"]),
                patch("sys.stdin", io.StringIO(json.dumps(packet))),
                patch("sys.stdout", new_callable=io.StringIO) as out,
            ):
                ui = factory.return_value
                ui.req = {}
                ui.observed_url = "fixture"
                ui.thread_link.return_value = actual
                if actual == ts:
                    server.main()
                    self.assertTrue(json.loads(out.getvalue())["thread_verified"])
                    ui.header.assert_called_once()
                else:
                    with self.assertRaises(SystemExit):
                        server.main()
                ui.open_thread.assert_called_once_with(readback=True)
                ui.fill.assert_not_called()
                ui.prepare.assert_not_called()
                ui.submit.assert_not_called()


@patch("time.sleep")
class RefreshedReply(unittest.TestCase):
    def test_new_snapshot(self, _):
        from copy import deepcopy

        for change in ("unchanged", "moved", "duplicate"):
            fixture = LinkPress()
            fixture.setUp()
            d = fixture.d
            fixture.box["identifier"] = "com.Slack:id/replies_list"
            fresh = deepcopy(fixture.box)
            if change == "moved":
                fresh["children"][0]["children"][0]["rect"]["y"] += 2
            if change == "duplicate":
                fresh["children"].append(deepcopy(fresh["children"][0]))
            d.view.return_value = [fresh]
            d.copy_message_url = Mock(return_value="verified")
            d.verify_reply_url = Mock()
            d.thread_context = Mock()
            if change == "unchanged":
                d.reply_evidence(fixture.body)
                d.verify_reply_url.assert_called_once_with("verified")
                d.adb.assert_called_once()
            else:
                with self.assertRaises(ValueError):
                    d.reply_evidence(fixture.body)
                d.adb.assert_not_called()

    def test_late_menu(self, _):
        d = Channel()
        d.view = Mock(side_effect=[[], [{"text":"Copy link to message"},{"text":"Edit message"}]])
        d.tap = Mock()
        d.cli = Mock(side_effect=[{}, {"text":"marker"}, {"text":"verified"}])
        with patch("os.urandom") as marker:
            marker.return_value.hex.return_value = "marker"
            self.assertEqual(d.copy_message_url(True), "verified")
        d.tap.assert_called_once()


class NativeParentMenu(unittest.TestCase):
    def test_parent_scope(self):
        from copy import deepcopy

        for mode in ("ok", "duplicate", "missing", "moved"):
            d = Channel()
            d.size = (780, 838)
            d.p = {"author": "Me", "anchor_author": "Me"}
            d.parent = Mock()
            d.tap = Mock()
            d.press_message = Mock()
            d.copy_timestamp = Mock(return_value="1700000000.000001")
            button = dict(node("overflow_actions_icon", 726, 303, 54, 54), clickable=True)
            buttons = {"duplicate": [button, button], "missing": []}.get(mode, [button])
            bar = node("message_details_thread_actions_bar", 0, 303, 780, 54, children=buttons)
            parent = node("message_details_layout", 0, 95, 780, 262, children=[
                node("msg_text", 18, 176, 744, 52, "details"), bar])
            nodes = [parent, deepcopy(button)]
            current = deepcopy(nodes)
            if mode == "moved":
                current[0]["rect"]["y"] += 10
            d.view = Mock(return_value=current)
            if mode == "ok":
                self.assertEqual(d.thread_link(nodes), "1700000000.000001")
                d.tap.assert_called_once_with(button)
                d.copy_timestamp.assert_called_once_with(True)
            else:
                with self.assertRaises(ValueError):
                    d.thread_link(nodes)
                d.tap.assert_not_called()
            d.press_message.assert_not_called()

    @patch("time.sleep")
    def test_clipped_parent(self, _):
        def frame(top, text="question"):
            children = [node("msg_text", 18, 176 if top else 95, 744, 538 if top else 200, text)]
            if top:
                children.append(node("name",81,113,97,22,"Peer"))
            else:
                button = dict(node("overflow_actions_icon",726,303,54,54),clickable=True)
                children.append(node("message_details_thread_actions_bar",0,303,780,54,children=[button]))
            parent = node("message_details_layout",0,95,780,619 if top else 262,children=children)
            return [node("toolbar_subtitle",0,30,780,30,"#demo"),
                    node("replies_list",0,95,780,619,children=[parent]),parent,
                    node("message_input_field",0,724,780,53)]
        for mode in ("ok","body","thread","draft","author"):
            d = Channel()
            d.size = (780,838)
            d.p = dict(author="Me",anchor_author="Peer",channel="demo",anchor="question")
            d.tap = Mock()
            d.foreground = Mock(return_value="com.Slack")
            d.unlocked = Mock()
            d.adb = Mock(return_value="")
            d.copy_timestamp = Mock(return_value="1700000000.000001")
            last = frame(False, "other" if mode=="body" else "question")
            if mode=="thread":
                last[0]["text"] = "#wrong"
            if mode=="draft":
                last[-1]["text"] = "draft"
            if mode=="author":
                last[2]["children"].append(node("name",81,113,97,22,"Other"))
            d.view = Mock(return_value=last)
            if mode=="ok":
                self.assertEqual(d.thread_link(frame(True)), "1700000000.000001")
                d.tap.assert_called_once()
                d.copy_timestamp.assert_called_once_with(False)
            else:
                with self.assertRaises(ValueError):
                    d.thread_link(frame(True))
                d.tap.assert_not_called()

@patch("time.sleep")
class PlainChannelEdit(unittest.TestCase):
    def test_editor_requires_safe_margin_and_real_menu(self, _):
        for case in ("ready", "delayed", "blocked", "label_only"):
            with self.subTest(case=case):
                fixture = LinkPress()
                fixture.setUp()
                d = fixture.d
                if case == "blocked":
                    fixture.row["children"].append(node("avatar",10,180,62,110))
                fixture.row["children"].append(node("name",81,120,120,22,"Me"))
                d.p = dict(anchor=fixture.body["text"],author="Me")
                d.req = dict(ts="1700000000.000001",text="replacement")
                d.bind = d.attest = d.empty = d.header = d.ready = Mock()
                d.chips = Mock(return_value=[])
                d.row = Mock(return_value=fixture.row)
                edit = dict(node("title",80,220,200,32,"Edit message"),clickable=True)
                copy = node("title",80,270,200,32,"Copy link to message")
                nodes = d.view.return_value
                menu = [edit] if case=="label_only" else [edit,copy]
                d.view.side_effect = [nodes,nodes,nodes]+([[]] if case=="delayed" else [])+[menu]*8
                d.field = Mock(side_effect=[dict(text="")]+[dict(text=d.p["anchor"],focused=True)]*2)
                d.fill = Mock()
                if case in ("ready","delayed"):
                    self.assertTrue(d.prepare(d.req,d.p,{}))
                    d.tap.assert_called_once_with(edit)
                    d.fill.assert_called_once_with("replacement")
                else:
                    with self.assertRaises(ValueError):
                        d.prepare(d.req,d.p,{})
                    d.tap.assert_not_called()
                    d.fill.assert_not_called()
                if case=="blocked":
                    d.adb.assert_not_called()
                else:
                    d.adb.assert_called_once_with("shell","input swipe 40 235 40 235 700")

class ProfileInsteadOfMenu(unittest.TestCase):
    def test_profile_blocks_stale_actions(self):
        from waydroid_slack_mcp.core import verification_detail
        d = Channel()
        d.foreground = Mock(return_value="com.Slack")
        d.view = Mock(return_value=[{"identifier":"com.Slack:id/profile_recyclerView"},
                                    {"text":"Copy link to message"},{"text":"Edit message"}])
        d.tap = d.back = d.copy_link = Mock()
        with self.assertRaises(ValueError):
            d.copy_message_url(True)
        self.assertEqual(d.issue,"message_menu_opened_profile")
        self.assertEqual(verification_detail(d),{"verify_stage":"message_menu_opened_profile"})
        d.view.assert_called_once()
        d.tap.assert_not_called()
class ShortAttachmentReceipt(unittest.TestCase):
    def test_short_file_caption_uses_timestamp(self):
        d=Channel()
        d.size=(780,838)
        d.tap,d.adb=Mock(),Mock()
        author=node("name",81,279,97,27,"Me")
        clock=dict(node("message_time",188,281,61,23,"12:00"),ref="@e7")
        row=node("message_layout",0,274,780,143,children=[
            node("icon",18,284,45,45),node("header_container",81,279,182,27,children=[author,clock]),
            node("msg_text",81,306,681,25,"test"),node("file_preview_view",81,340,450,73,
                children=[node("file_name",149,354,130,22,"test.pdf")])])
        listing=node("messages_list",0,95,780,619,children=[row])
        d.req=dict(text="test",files=["test.pdf"])
        d.view=Mock(return_value=[listing])
        d.press_parent([listing],row)
        d.tap.assert_called_once_with(clock,True)
        d.adb.assert_not_called()

class FinalCardFrame(unittest.TestCase):
    def test_unchanged_clock_does_not_authorize_a_different_card(self):
        from copy import deepcopy
        for case in ("same","body","author","other_list","duplicate"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                d.unlocked=Mock()
                d.foreground=Mock(return_value="com.Slack")
                d._dispatch_tap=Mock()
                author=node("name",81,389,97,27,"Me")
                clock=dict(node("message_time",188,391,70,23,"11:00"),ref="@e15")
                header=node("header_container",81,389,182,27,children=[author,clock])
                row=node("message_layout",0,384,780,116,children=[
                    header,node("msg_text",81,416,681,79,"post")])
                listing=node("messages_list",0,95,780,619,children=[row])
                final=deepcopy(listing)
                if case=="body":
                    final["children"][0]["children"][1]["text"]="other"
                if case=="author":
                    final["children"][0]["children"][0]["children"][0]["text"]="Other"
                if case=="other_list":
                    final["identifier"]="com.Slack:id/replies_list"
                d.view=Mock(return_value=[deepcopy(listing)])
                elements=[final]
                if case=="duplicate":
                    elements.append(node("messages_list",0,95,780,619))
                d.cli=Mock(return_value={"elements":elements})
                if case=="same":
                    d.press_card_menu(row,[listing],"messages_list")
                    d._dispatch_tap.assert_called_once_with("@e15",True)
                else:
                    with self.assertRaises(ValueError):
                        d.press_card_menu(row,[listing],"messages_list")
                    d._dispatch_tap.assert_not_called()
                self.assertIsNone(getattr(d,"_card_menu_listing",None))
                self.assertEqual(d.cli.call_count,1)

class PeerThreadMenu(unittest.TestCase):
    def test_short_peer_and_witness_never_press_avatar_margin(self):
        for who in ("Other", "Me"):
            for mode in ("valid", "missing", "interactive"):
                with self.subTest(who=who, mode=mode):
                    d = Channel()
                    d.size = (780, 838)
                    d.req = dict(thread_ts="1700000000.000001", files=["test.html"])
                    d.p = dict(author="Me", anchor_author="Other")
                    author = node("name",81,279,97,27,who)
                    clock = dict(node("message_time",188,281,61,23,"12:00"),
                                 ref="@e7", clickable=mode=="interactive")
                    header = node("header_container",81,279,182,27,
                                  children=[author] if mode=="missing" else [author,clock])
                    row = node("message_layout",0,274,780,62,children=[
                        header,node("msg_text",81,306,681,25,"short")])
                    listing = node("messages_list",0,95,780,619,children=[row])
                    d.view = Mock(return_value=[listing])
                    d.tap, d.press_message = Mock(), Mock()
                    if mode == "valid":
                        d.press_parent([listing],row)
                        d.tap.assert_called_once_with(clock,True)
                    else:
                        with self.assertRaises(ValueError):
                            d.press_parent([listing],row)
                        d.tap.assert_not_called()
                    d.press_message.assert_not_called()

@patch("time.sleep")
class ReplyMenu(unittest.TestCase):
    def test_reply_requires_message_menu_through_final_frame(self, sleep):
        for readback in (False, True):
            for case in ("valid", "body", "profile", "missing", "lost", "overlay"):
                with self.subTest(readback=readback, case=case):
                    d = Channel()
                    d.size = (780,838)
                    d.p = dict(anchor="post", author="Me", anchor_author="Other")
                    d.by_timestamp = True
                    d.row = Mock(return_value=node("message_layout",0,50,700,140))
                    d.unlocked = d.press_parent = d.hide_keyboard = Mock()
                    d.foreground = Mock(return_value="com.Slack")
                    d._dispatch_tap = Mock()
                    reply = dict(node("msg_text" if case=="body" else "title",20,100,150,34,"Reply"),ref="@e3")
                    copy = dict(node("title",20,300,270,34,"Copy link to message"),ref="@e6")
                    profile = node("profile_recyclerView",0,60,770,720)
                    menu = [reply,copy]
                    if case=="profile":
                        menu.append(profile)
                    if case=="missing":
                        menu.remove(copy)
                    final = [reply] if case=="lost" else menu+[profile] if case=="overlay" else menu
                    d.view = Mock(return_value=menu)
                    d.cli = Mock(return_value={"elements":final})
                    d.empty = d.thread_context = Mock(side_effect=ValueError("after tap"))
                    with self.assertRaises(ValueError):
                        d.open_thread(readback=readback)
                    if case=="valid":
                        d._dispatch_tap.assert_called_once_with("@e3",False)
                    else:
                        d._dispatch_tap.assert_not_called()

class PeerAttachmentReceipt(unittest.TestCase):
    def test_current_parent(self):
        from unittest.mock import patch
        for stamp in ("1700000000.000001","1700000000.000002"):
            d=Channel()
            d.req=dict(thread_ts="1700000000.000001",files=["a.html"],text="answer")
            d.p=dict(auto_open=True,author="Me",anchor_author="Peer",anchor_ts=d.req["thread_ts"],anchor="question")
            d.thread_bound=d.req["thread_ts"]
            d.reopen=Mock(side_effect=AssertionError("lost verified thread"))
            d.hide_keyboard=d.wait_clipboard=d.empty=d.thread_context=d.parent=Mock()
            d.view=Mock(return_value=[node("replies_list",0,95,780,619)])
            d.thread_link=Mock(return_value=stamp)
            d.confirm_reply=Mock(return_value=True)
            with patch("time.sleep"):
                if stamp==d.thread_bound:
                    self.assertTrue(d.verify())
                    d.confirm_reply.assert_called_once()
                else:
                    with self.assertRaises(ValueError):
                        d.verify()
                    d.confirm_reply.assert_not_called()

    def test_short_reply_clock(self):
        from copy import deepcopy
        for change in (False,True):
            d=Channel()
            d.size=(780,838)
            d.unlocked=Mock()
            d.foreground=Mock(return_value="com.Slack")
            d._dispatch_tap=Mock()
            author=node("name",81,414,97,27,"Me")
            clock=dict(node("message_time",188,416,70,23,"11:00"),ref="@e15")
            header=node("header_container",81,414,182,27,children=[author,clock])
            body=node("msg_text",81,441,681,27,"answer")
            row=node("message_layout",0,409,780,153,children=[
                header,body,node("file_name",81,491,200,22,"a.html")])
            listing=node("replies_list",0,95,780,619,children=[row])
            final=deepcopy(listing)
            if change:
                final["children"][0]["children"][-1]["text"]="other.html"
            d.view=Mock(return_value=[listing])
            d.cli=Mock(return_value={"elements":[final]})
            d.p=dict(author="Me",anchor_author="Peer")
            d.req=dict(files=["a.html"],text="answer")
            d.press_message=Mock(side_effect=AssertionError("unsafe margin"))
            if change:
                with self.assertRaises(ValueError):
                    d.press_reply_evidence(body,[listing])
                d._dispatch_tap.assert_not_called()
            else:
                d.press_reply_evidence(body,[listing])
                d._dispatch_tap.assert_called_once_with("@e15",True)
