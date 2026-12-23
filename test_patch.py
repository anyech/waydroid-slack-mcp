import unittest
from unittest.mock import Mock, patch
import importlib.util
import os
from waydroid_slack_mcp import server as original
spec = importlib.util.spec_from_file_location("waydroid_slack_mcp.enabled_server",original.__file__)
server = importlib.util.module_from_spec(spec)
with patch.dict(os.environ, WAYDROID_SLACK_MUTATIONS="1"):
    spec.loader.exec_module(server)
from waydroid_slack_mcp import mutation as m
from waydroid_slack_mcp.core import digest, execute, reconcile
from test_core import Fixture

BASE = dict(channel_id="C12345678", ts="1700000002.000001", thread_ts="1700000000.000001",
            expected_text="Alpha link\nBeta @Alex", attachment_names=["note.html"])
EDIT = dict(BASE, replacements=[dict(old="Alpha",new="First"),dict(old="Beta",new="Second")])
DELETE = dict(BASE, delete_filename="note.html", delete_slack_file=True)


class Mutation(Fixture):
    def test_normalization(self):
        req = server.normalize(server.EDIT, EDIT)
        self.assertEqual(req["text"], "First link\nSecond @Alex")
        self.assertEqual(server.normalize(server.CHECK,EDIT),req)
        drop = server.normalize(m.DELETE, DELETE)
        self.assertEqual(server.normalize(server.CHECK,DELETE),drop)
        self.assertNotEqual(digest(req,{}),digest(drop,{}))
        for bad in (dict(EDIT,message="replace"),dict(EDIT,thread_ts=BASE["ts"]),
                    dict(EDIT,expected_text="Alpha Alpha Beta"),dict(EDIT,expected_text="@x Alpha Beta"),
                    dict(EDIT,replacements=[dict(old="Alpha",new="x; id")]),dict(EDIT,**DELETE)):
            with self.assertRaises(ValueError):
                server.normalize(server.EDIT,bad)
        for bad in (dict(DELETE, delete_slack_file=False),dict(DELETE,delete_filename="other.html"),
                    dict(DELETE,attachment_names=["note.html","note.html"])):
            with self.assertRaises(ValueError):
                server.normalize(m.DELETE,bad)

    def test_unknown_and_check(self):
        req = server.normalize(m.DELETE, DELETE)
        self.grant["digest"] = digest(req,{})
        self.ui.verify = Mock(return_value=False)
        for _ in range(2):
            self.assertEqual(execute(req,self.grant,self.root,self.root,self.ui)["status"],"unknown")
        self.assertEqual(self.ui.calls.count("tap"),1)
        self.ui.receipt = dict(message_ts=req["ts"],permalink="https://demo.slack.com/archives/C12345678/p1700000002000001?thread_ts=1700000000.000001&cid=C12345678")
        self.assertEqual(reconcile(req,self.grant,self.root,self.root,self.ui)["status"],"confirmed")
        self.assertEqual(self.ui.calls.count("tap"),1)

    def test_patch_engine(self):
        import shlex
        d = m.Mutation()
        d.req = m.normalize(EDIT)
        state = [BASE["expected_text"],0]
        def command(shell, cmd):
            words = shlex.split(cmd)
            if words[1]=="keycombination":
                state[1]=0
            elif words[1]=="keyevent":
                for key in words[2:]:
                    if key=="22":
                        state[1]+=1
                    else:
                        self.assertEqual(key,"67")
                        pos=state[1]
                        state[0]=state[0][:pos-1]+state[0][pos:]
                        state[1]-=1
            else:
                self.assertEqual(words[1],"text")
                pos=state[1]
                state[0]=state[0][:pos]+words[2].replace("%s"," ")+state[0][pos:]
        d.adb=command
        d.editor=lambda expected:self.assertEqual(expected,state[0])
        d.patch_text()
        self.assertEqual(state[0], "First link\nSecond @Alex")

    def test_wrong_thread(self):
        d=m.Mutation()
        d.p=dict(host="demo.slack.com")
        d.req=m.normalize(EDIT)
        d.card=Mock(return_value=([],{"rect":{}}, "replies_list"))
        d.press_message=Mock()
        d.copy_message_url=Mock(return_value="https://demo.slack.com/archives/C12345678/p1700000002000001?thread_ts=1700000000.000002&cid=C12345678")
        d.wait_clipboard=Mock()
        with self.assertRaises(ValueError):
            d.attest_card(False)
        d.wait_clipboard.assert_not_called()

    def test_delete_dialog(self):
        from test_channel import n
        d=m.Mutation()
        d.size=(780,838)
        d.req=m.normalize(DELETE)
        d.deadline=None
        menu=[n("title","note.html"),dict(n("action","Delete file"),ref="item",clickable=True)]
        menu=[n("design_bottom_sheet",children=menu)]
        for name in ("not-note.html","note.html.exe","note.html"):
            dialog=[n("prompt",f"Delete {name}?"),dict(n("ok_button","Delete"),ref="ok",clickable=True)]
            d.view=Mock(side_effect=[menu,menu,dialog,dialog])
            d.tap=Mock()
            if name=="note.html":
                d.submit()
                self.assertEqual(d.tap.call_count,2)
            else:
                with self.assertRaises(ValueError):
                    d.submit()
                self.assertEqual(d.tap.call_count,1)

    def test_digest_and_no_approval(self):
        drop=m.normalize(DELETE)
        for req in (dict(DELETE,thread_ts="1700000000.000002"),
                    dict(DELETE,expected_text="other")):
            self.assertNotEqual(digest(drop,{}),digest(m.normalize(req),{}))
        with patch.object(server,"load_grant",return_value=None), patch.object(m,"Mutation") as ui:
            for name,args in ((m.DELETE,DELETE),(server.EDIT,EDIT)):
                self.assertEqual(server.dispatch(name,args)["reason"],"approval_required")
            ui.assert_not_called()

    def test_basic_cjk_prefix(self):
        req = dict(EDIT, expected_text="合成样本 abc123\n附件",replacements=[{"old":"abc123","new":"xyz123"}])
        self.assertEqual(m.plan(req)[0],"合成样本 xyz123\n附件")
        for prefix in ("👋","@Alice","e\u0301"):
            with self.assertRaises(ValueError):
                m.plan(dict(req,expected_text=prefix+req["expected_text"]))

    def test_native_menu_parent(self):
        from test_channel import n
        item = n("title", "Edit message")
        button = dict(n("row", children=[item]), clickable=True)
        self.assertIs(m.action([button,item], "Edit message"), button)
        with self.assertRaises(ValueError):
            m.action([button,dict(button),item], "Edit message")

    def test_menu_action_cannot_impersonate_filename(self):
        from test_channel import n
        d=m.Mutation()
        d.size=(780,838)
        d.req=m.normalize(DELETE)
        d.deadline=None
        fake=n("container",children=[n("title","note.html")])
        menu=[n("design_bottom_sheet",children=[n("title","other.html"),fake,
              dict(n("action","Delete file"),ref="item",clickable=True)])]
        d.view=Mock(return_value=menu)
        d.tap=Mock()
        with self.assertRaises(ValueError):
            d.submit()
        d.tap.assert_not_called()

    def test_disabled_restricted_and_cross_operation(self):
        with patch.object(original, "MUTATIONS", False), patch.object(m, "Mutation") as ui:
            for tool, args in ((original.EDIT, EDIT), (m.DELETE, DELETE)):
                with self.assertRaises(ValueError):
                    original.normalize(tool, args)
            ui.assert_not_called()
        with patch.object(server, "PINNED_ROWS", "restricted"), patch.object(server, "load_grant") as load:
            for tool, args in ((server.EDIT, EDIT), (m.DELETE, DELETE), (server.CHECK, DELETE)):
                self.assertEqual(server.dispatch(tool, args)["reason"], "scan_only")
            load.assert_not_called()
        for tool,args in ((server.SEND, EDIT), (server.EDIT, DELETE), (m.DELETE, EDIT),
                          (server.EDIT, dict(BASE, message="rewrite")), (server.CHECK, dict(EDIT, **DELETE))):
            with self.assertRaises(ValueError):
                server.normalize(tool,args)

    def test_wrong_approval_never_prepares(self):
        self.grant["digest"] = digest(m.normalize(EDIT), {})
        self.assertEqual(execute(m.normalize(DELETE), self.grant, self.root, self.root, self.ui)["reason"],
                         "approval_mismatch")
        self.assertEqual(self.ui.calls, [])

    def test_reject_unrelated_delete_evidence(self):
        from test_channel import n
        d = m.Mutation()
        d.size = (780,838)
        d.req = m.normalize(DELETE)
        d.deadline = None
        ok = dict(n("ok_button","Delete"), ref="ok", clickable=True)
        for fields in (
            [n("msg_text","Delete note.html?"), n("prompt","Delete other.html?")],
            [n("prompt","Delete draft note.html?")],
            [n("prompt","Delete note.html and other.txt?")],
            [n("prompt","Delete note.html or note.html?")],
            [n("message_input_field","Delete note.html?")],
            [n("prompt","This file was deleted: note.html")],
        ):
            with self.subTest(fields=fields):
                d.view = Mock(return_value=[*fields,ok])
                d.tap = Mock()
                with self.assertRaises(ValueError):
                    d.checked_tap(d.confirm_button, final=True)
                d.tap.assert_not_called()

    def test_native_delete_panel(self):
        from test_channel import n
        d=m.Mutation()
        d.size=(780,838)
        d.req=m.normalize(DELETE)
        ok=dict(n("ok_button","Delete"),ref="ok",clickable=True)
        cancel=dict(n("cancel_button","Cancel"),ref="cancel",clickable=True)
        title=n("title","Delete file")
        prompt=n("text","Are you sure you want to delete note.html?")
        def panel(*children):
            return list(m.walk([n("custom",children=list(children))]))
        for u in (panel(title,prompt,cancel)+[ok],panel(title,prompt,ok),
                  panel(title,prompt,cancel,ok,ok),panel(n("title","Delete message"),prompt,cancel,ok),
                  panel(title,n("text","Are you sure you want to delete draft note.html?"),cancel,ok),
                  panel(title,prompt,cancel,dict(ok,enabled=False))):
            d.view=Mock(return_value=u)
            with self.assertRaises(ValueError):
                d.confirm_button()
        d.view=Mock(return_value=panel(title,prompt,cancel,ok))
        self.assertIs(d.confirm_button(),ok)

    def test_ambiguous_edit_suffix(self):
        for old,new in (("Note","Note (edited)"),("Note (edited)","Note")):
            with self.assertRaises(ValueError):
                m.plan(dict(EDIT,expected_text=old,replacements=[dict(old=old,new=new)]))

    def test_status_prevents_card_attestation(self):
        from test_channel import n
        from waydroid_slack_mcp.android import walk
        d=m.Mutation()
        d.size=(780,838)
        d.p={"author":"Alex"}
        d.empty=Mock()
        d.header=Mock()
        for op in (EDIT,DELETE):
            d.req=m.normalize(op)
            d.req.pop("thread_ts")
            for state in ("Pending","Sending","Failed","Retry"):
                file=n("file_name","note.html") if op is EDIT else n("notice","This file was deleted.")
                row=n("message_layout",children=[n("name","Alex"),n("msg_text",d.req["text"]),file,n("status",state)])
                d.view=Mock(return_value=list(walk([n("messages_list",children=[row])])))
                with self.subTest(state=state,operation=d.req["operation"]), self.assertRaises(ValueError):
                    d.card(True)

    def test_missing_expiry_never_connects(self):
        for args in (EDIT, DELETE):
            request = m.normalize(args)
            ui = m.Mutation()
            ui.bind_target = Mock(side_effect=ValueError)
            result = execute(request, dict(self.grant,digest=digest(request,{})),
                             self.root,self.root,ui)
            self.assertEqual(result["reason"],"approval_expiry_required")
            ui.bind_target.assert_not_called()

    def test_expiry_during_last_target_check(self):
        from test_channel import n
        for args in (EDIT, DELETE):
            ui = m.Mutation()
            ui.req = m.normalize(args)
            ui.size = (780,838)
            ui.deadline = 110
            node = dict(n("ok_button","Delete" if args is DELETE else "Save changes"),
                        clickable=True,ref="@e7")
            ui.cli = Mock()
            now = [100]
            def refresh(*args):
                now[0] = 111
                return "@e7"
            ui.check_tap_target = Mock(side_effect=refresh)
            with patch("time.time",side_effect=lambda:now[0]), patch("time.sleep"):
                with self.assertRaises(ValueError):
                    ui.checked_tap(lambda:node,final=True)
            ui.cli.assert_not_called()

    def test_expired_during_cursor_motion(self):
        ui = m.Mutation()
        ui.req = m.normalize(EDIT)
        ui.deadline = 110
        now = [100]
        ui.editor = Mock()
        ui.adb = Mock(side_effect=lambda *args: now.__setitem__(0,111))
        with patch("time.time",side_effect=lambda:now[0]):
            with self.assertRaises(ValueError):
                ui.patch_text()
        ui.adb.assert_called_once_with("shell","input keycombination 113 122")

    def test_delete_id_is_approval_bound(self):
        args = dict(DELETE, delete_file_id="F12345678")
        req = server.normalize(m.DELETE,args)
        self.assertEqual(req,server.normalize(server.CHECK,args))
        for other in (DELETE,dict(args,delete_file_id="F12345679")):
            self.assertNotEqual(digest(req,{}),digest(server.normalize(m.DELETE,other),{}))
        for bad in ("","U12345678","F12345678\n","F12345678/x"):
            with self.assertRaises(ValueError):
                server.normalize(m.DELETE,dict(args,delete_file_id=bad))

    def test_delete_id_before_reopening_menu(self):
        from test_channel import n
        link = "https://demo.slack.com/files/U12345678/F12345678/note.html"
        for case in ("ok","wrong_id","host","name","changed","clipboard"):
            with self.subTest(case=case):
                ui = m.Mutation()
                req = m.normalize(dict(DELETE,delete_file_id="F12345678"))
                ui.deadline=4102444800
                ui.size=(780,838)
                ui.req,ui.p=req,dict(host="demo.slack.com")
                ui.bind_target=Mock()
                file=dict(n("file_preview_view",children=[n("file_name","note.html")]),ref="@e1")
                row=n("message_layout",children=[file])
                first=([],row,"replies_list",{"permalink":"original"})
                ui.attest_card=Mock(side_effect=[first,([],dict(row,text="other"),*first[2:]) if case=="changed" else first])
                ui.card=Mock(return_value=first[:3])
                ui.tap=Mock()
                title=n("title","note.html")
                copy=dict(n("title","Copy link"),clickable=True,ref="@e2")
                sheet=n("design_bottom_sheet",children=[title,copy])
                ui.view=Mock(return_value=[sheet,title,copy])
                copied={"wrong_id":link.replace("F12345678","F12345679"),
                        "host":link.replace("demo","other"),"name":link+"x"}.get(case,link)
                ui.copy_link=Mock(return_value=copied)
                ui.wait_clipboard=Mock()
                clip=["new" if case=="clipboard" else copied]
                def cli(*args):
                    if args[2]=="set":
                        clip[0]=args[3]
                    return {"text":clip[0]}
                ui.cli=cli
                if case in ("ok","clipboard"):
                    self.assertTrue(ui.prepare(req,ui.p,{}))
                    self.assertEqual(ui.tap.call_count,2)
                else:
                    with self.assertRaises(ValueError):
                        ui.prepare(req,ui.p,{})
                    ui.tap.assert_called_once_with(file,True)
                ui.copy_link.assert_called_once_with(copy)
                self.assertTrue(all(c.args==(file,True) for c in ui.tap.call_args_list))
                if case=="clipboard":
                    self.assertEqual(clip[0],"new")
                if case=="ok":
                    self.assertFalse(clip[0].strip())

    def test_short_attachment_post_uses_verified_time(self):
        from copy import deepcopy
        from test_link_press import node
        for case in ("ok","duplicate","moved","overlap"):
            with self.subTest(case=case):
                ui=m.Mutation()
                ui.size=(780,838)
                ui.req=m.normalize(DELETE)
                ui.req.pop("thread_ts")
                ui.p=dict(host="demo.slack.com")
                author=node("name",81,319,97,27,"Me")
                clock=dict(node("message_time",188,321,70,23,"10:00"),ref="@e9")
                header=node("header_container",81,319,182,27,children=[author,clock])
                if case=="duplicate":
                    header["children"].append(deepcopy(clock))
                if case=="overlap":
                    author["rect"]["width"]=170
                row=node("message_layout",0,314,780,143,children=[
                    node("icon",18,324,45,45), header, node("msg_text",81,346,681,24,"note"),
                    node("file_preview_view",81,370,681,78)])
                nodes=[node("messages_list",0,95,780,619,children=[row])]
                ui.card=Mock(return_value=(nodes,row,"messages_list"))
                fresh=deepcopy(nodes)
                if case=="moved":
                    fresh[0]["children"][0]["rect"]["y"]+=1
                ui.view=Mock(return_value=fresh)
                ui.adb,ui.tap,ui.wait_clipboard=Mock(),Mock(),Mock()
                ui.copy_message_url=Mock(return_value="https://demo.slack.com/archives/C12345678/p1700000002000001")
                if case=="ok":
                    self.assertEqual(ui.attest_card(False)[3]["message_ts"],DELETE["ts"])
                    ui.tap.assert_called_once_with(clock,True)
                else:
                    with self.assertRaises(ValueError):
                        ui.attest_card(False)
                    ui.tap.assert_not_called()
                    ui.copy_message_url.assert_not_called()
                ui.adb.assert_not_called()
