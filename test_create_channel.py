import io
import json
import unittest
from unittest.mock import patch

from waydroid_slack_mcp import server


class CreateChannelPreview(unittest.TestCase):
    def run_preview(self, raw, expected=None):
        with (patch("sys.argv", ["server", "--preview-channel"]),
              patch("sys.stdin", io.StringIO(raw)),
              patch("sys.stdout", new_callable=io.StringIO) as out,
              patch.object(server.reader, "open_device") as device,
              patch.object(server, "load_grant") as grant):
            if expected:
                with self.assertRaises(SystemExit) as raised:
                    server.main()
                self.assertEqual(raised.exception.code, expected)
                self.assertFalse(out.getvalue())
            else:
                server.main()
                result = json.loads(out.getvalue())
                self.assertFalse(result["submitted"])
                self.assertIsNone(result["available"])
                self.assertEqual(result["arguments"], json.loads(raw))
            device.assert_not_called()
            grant.assert_not_called()

    def test_names(self):
        base = dict(workspace="Example", name="test-1_2", is_private=True)
        for name in ("a"*80, "test-1_2", "123"):
            for flag in (True, False):
                self.run_preview(json.dumps(base | dict(name=name, is_private=flag)))
        for name, code in (("", "required"), ("a"*81,"maxlength"), ("--_", "punctuation"),
                           ("private name", "specials"), ("#demo", "specials"),
                           ("Demo", "specials"), ("a\n", "specials")):
            self.run_preview(json.dumps(base | dict(name=name)), "invalid_name_" + code)

    def test_explicit_scope(self):
        base = dict(workspace="Example", name="demo")
        for options in ({}, {"is_private":1}, {"is_private":"false"},
                        {"is_private":True, "workspace":" "},
                        {"is_private":True, "invite":["someone"]}):
            self.run_preview(json.dumps(base | options), "invalid_channel_request")
        self.run_preview('{"workspace":"Example","name":"demo","is_private":true,"is_private":false}',
                         "invalid_channel_request")


class WorkspacePreflight(unittest.TestCase):
    def test_preflight(self):
        request = {"workspace":"Example", "name":"private-demo", "is_private":True}
        for case in ("ok", "mismatch", "invalid", "restricted", "unverified"):
            with (self.subTest(case=case),
                patch("sys.argv", ["server", "--check-channel-target"]),
                patch("sys.stdin", io.StringIO(json.dumps(request if case != "invalid" else {}))),
                patch("sys.stdout", new_callable=io.StringIO) as out,
                patch.object(server, "PINNED_ROWS", "{}" if case == "restricted" else None),
                patch.object(server, "locked"),
                patch.object(server.reader, "open_device") as device,
                patch.object(server.reader, "check_layout") as check,
                patch.object(server, "load_grant") as grant
            ):
                check.return_value = {"expected_selected":case != "unverified"}
                if case == "mismatch":
                    check.side_effect = ValueError("sensitive")
                if case == "ok":
                    server.main()
                    self.assertEqual(json.loads(out.getvalue()), {
                        "status":"workspace_matched", "submitted":False, "available":None,
                        "visibility_verified":False, "name_verified":False})
                    check.assert_called_once_with(device.return_value,"create-workspace","Example")
                else:
                    with self.assertRaises(SystemExit) as failure:
                        server.main()
                    self.assertIn(failure.exception.code, ("invalid_channel_request","workspace_unverified","scan_only"))
                    self.assertFalse(out.getvalue())
                if case in ("invalid","restricted"):
                    device.assert_not_called()
                grant.assert_not_called()


class PreflightFlow(unittest.TestCase):
    def test_roundtrip(self):
        from waydroid_slack_mcp import reader
        from waydroid_slack_mcp.android import Channel, walk
        from test_channel import n
        for case in ("ok","wrong_workspace","occupied","wrong_visibility","changed"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                events=[]
                stage=["workspace"]
                editor=dict(n("",children=[n("","Channel name")]),clickable=True,
                            type="android.widget.EditText",focused=False)
                if case=="occupied":
                    editor["text"]="existing"
                def view():
                    button=dict(n("","Next"),clickable=True,enabled=True)
                    if stage[0]=="workspace":
                        return list(walk([n("toolbar",children=[button])]))
                    self.assertEqual(stage[0],"name")
                    button["enabled"]=bool(editor["text"])
                    return list(walk([n("container",children=[n("","Create a channel"),
                                        n("","Name"),editor,button])]))
                def tap(node):
                    if node is editor:
                        editor["focused"]=True
                        return
                    self.assertEqual(node["text"],"Next")
                    events.append("next")
                    stage[0]="name" if stage[0]=="workspace" else "visibility"
                def back():
                    if stage[0]=="visibility" and case=="changed":
                        editor["text"]="unrelated"
                    stage[0]="name" if stage[0]=="visibility" else "workspace"
                def fill(value):
                    events.append(value)
                    editor["text"]=value
                original=reader.check_layout
                def check(device,kind,config):
                    if kind=="create-workspace":
                        self.assertEqual(stage[0],"workspace")
                        if case=="wrong_workspace":
                            raise ValueError()
                        return {"expected_selected":True}
                    if kind=="create-visibility":
                        self.assertEqual(stage[0],"visibility")
                        return {"is_private":case!="wrong_visibility","submitted":False}
                    return original(device,kind,config)
                d.view,d.tap,d.back,d.fill,d.hide_keyboard=view,tap,back,fill,lambda:None
                target=dict(workspace="Demo",name="fixture",is_private=True)
                with patch.object(reader,"check_layout",side_effect=check):
                    if case in ("ok","wrong_visibility"):
                        result=reader.preflight_channel(d,target)
                        self.assertFalse(result["submitted"])
                        self.assertEqual(result["visibility_matched"],case=="ok")
                        self.assertEqual(events,["next","fixture","next",""])
                        self.assertEqual(stage[0],"workspace")
                    else:
                        with self.assertRaises(ValueError):
                            reader.preflight_channel(d,target)
                        self.assertNotIn("",events)
                        if case!="changed":
                            self.assertNotIn("fixture",events)

    def test_visibility_mismatch_exits_nonzero(self):
        target=dict(workspace="Demo",name="fixture",is_private=True)
        with (patch("sys.argv",["server","--preflight-channel"]),
              patch("sys.stdin",io.StringIO(json.dumps(target))),
              patch("sys.stdout",new_callable=io.StringIO) as out,
              patch.object(server,"locked"),patch.object(server.reader,"open_device"),
              patch.object(server.reader,"preflight_channel",return_value={
                  "submitted":False,"visibility_matched":False})):
            with self.assertRaises(SystemExit) as err:
                server.main()
            self.assertEqual(err.exception.code,1)
            self.assertFalse(json.loads(out.getvalue())["submitted"])


class ChannelCommit(unittest.TestCase):
    def test_attempt_ledger(self):
        import tempfile
        from unittest.mock import Mock
        from pathlib import Path
        from waydroid_slack_mcp import core
        target = dict(workspace="Demo",name="fixture",is_private=True)
        req = dict(operation="create_channel",files=[],**target)
        grant = dict(id="test",digest=core.digest(req,{}),expires_at=4102444800,
                     profile={"mode":"create_channel"})
        for case in ("ok","timeout","expired","changed","wrong_mode","before"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as root:
                ui=Mock()
                if case=="timeout":
                    ui.submit.side_effect=TimeoutError()
                if case=="before":
                    ui.prepare.side_effect=ValueError()
                approved = dict(grant)
                if case=="expired":
                    approved["expires_at"]=0
                if case=="wrong_mode":
                    approved["profile"]={"mode":"channel"}
                actual = dict(req,is_private=False) if case=="changed" else req
                def run():
                    return core.create_channel_once(actual,approved,Path(root),ui)
                first=run()
                if case in ("ok","timeout"):
                    self.assertEqual(first["status"],"creation_unknown")
                    self.assertEqual(run()["status"],"creation_unknown")
                    ui.prepare.assert_called_once()
                    ui.submit.assert_called_once()
                else:
                    self.assertEqual(first["status"],"not_submitted")
                    ui.submit.assert_not_called()
                    if case!="before":
                        ui.prepare.assert_not_called()

    def test_final_guard(self):
        from waydroid_slack_mcp import reader
        from unittest.mock import Mock
        for case in ("ok", "expired", "changed", "mismatch"):
            with self.subTest(case=case):
                adapter=reader.ChannelCreation()
                adapter.device=Mock()
                adapter.target=dict(name="fixture",workspace="Example",is_private=True)
                button=dict(ref="button")
                adapter.button=button
                adapter.device.check_tap_target.return_value="button"
                with patch.object(adapter,"final_button",return_value={} if case=="changed" else button), \
                     patch.object(reader,"check_layout",return_value={"is_private":case!="mismatch"}):
                    if case=="ok":
                        adapter.submit(4102444800)
                        adapter.device._dispatch_tap.assert_called_once_with("button",False)
                    else:
                        with self.assertRaises(ValueError):
                            adapter.submit(0 if case=="expired" else 4102444800)
                        adapter.device._dispatch_tap.assert_not_called()

    def test_channel_observation_is_not_a_creation_receipt(self):
        import tempfile
        from unittest.mock import Mock
        from pathlib import Path
        from waydroid_slack_mcp import core
        req = dict(operation="create_channel",files=[],workspace="Example",name="fixture",is_private=True)
        grant = dict(id="fixture",digest=core.digest(req,{}),expires_at=1,profile=dict(mode="create_channel"))
        observe=Mock(return_value={"channel_id":"C12345678",
                      "channel_link":"https://demo.slack.com/archives/C12345678",
                      "description":"private text"})
        with tempfile.TemporaryDirectory() as root:
            state=Path(root)
            def check(target=req):
                return core.inspect_channel_attempt(target,grant,state,"demo.slack.com",observe)
            self.assertEqual(check()["reason"],"no_pending_submission")
            key=state/(core.sha(b"fixture")+".pending")
            key.write_text(grant["digest"]+":invalid")
            self.assertEqual(check()["reason"],"invalid_pending_record")
            key.write_text(grant["digest"]+":1700000000000000")
            self.assertEqual(check(dict(req,is_private=False))["reason"],"approval_mismatch")
            observe.assert_not_called()
            result=check()
            self.assertEqual(result["status"],"channel_observed")
            self.assertFalse(result["creation_verified"])
            self.assertFalse(result["visibility_verified"])
            self.assertNotIn("description",result)
            self.assertFalse(key.with_suffix(".done").exists())
            self.assertTrue(key.exists())
            ui=Mock()
            self.assertEqual(core.create_channel_once(req,grant,state,ui)["status"],"creation_unknown")
            ui.prepare.assert_not_called()
            observe.return_value["observed_private"]=True
            verified=check()
            self.assertTrue(verified["visibility_verified"])
            self.assertFalse(verified["creation_verified"])
            self.assertFalse(key.with_suffix(".done").exists())
            public = dict(req, is_private=False)
            public_grant = dict(grant, id="other", digest=core.digest(public,{}))
            (state/(core.sha(b"other")+".pending")).write_text(public_grant["digest"]+":1700000000000000")
            conflict=core.inspect_channel_attempt(public,public_grant,state,"demo.slack.com",observe)
            self.assertEqual(conflict["reason"], "visibility_mismatch")
            self.assertNotIn("channel_id", conflict)
            observe.return_value["channel_link"]="https://other.slack.com/archives/C12345678"
            self.assertNotIn("channel_id",check())

    def test_private_selection_is_bounded_and_verified(self):
        from waydroid_slack_mcp import reader
        from waydroid_slack_mcp.android import Channel
        from unittest.mock import Mock
        from test_channel import n
        for case in ("ok","duplicate","moved","stuck","already","public","disabled"):
            with self.subTest(case=case):
                d=Channel()
                d.size=(780,838)
                d.tap=Mock()
                row=dict(n("",children=[n("","Private - restricted")]),ref="@e20",
                         type="android.view.View",clickable=True,enabled=case!="disabled")
                create=dict(n("","Create"),ref="@e31",clickable=True)
                def view(item):
                    return [n("container",children=[n("","Create a channel"),n("","fixture"),
                            n("","Visibility"),item,create]+([row] if case=="duplicate" else []))]
                d.view=Mock(side_effect=[view(row),view(dict(row,ref="@e99") if case=="moved" else row)])
                target=dict(name="fixture",is_private=case!="public")
                def state(*args):
                    return dict(is_private=case=="already" or (case=="ok" and d.tap.called))
                with patch.object(reader,"check_layout",side_effect=state):
                    if case in ("ok","already"):
                        self.assertTrue(reader.select_private(d,target)["is_private"])
                    else:
                        with self.assertRaises(ValueError):
                            reader.select_private(d,target)
                if case in ("ok","stuck"):
                    d.tap.assert_called_once_with(row)
                else:
                    d.tap.assert_not_called()

    def test_pending_target_blocks_fresh_grant(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        from waydroid_slack_mcp import core
        with tempfile.TemporaryDirectory() as root:
            ui = Mock()
            def run(number, private):
                req = dict(operation="create_channel",files=[],workspace="Demo",name="fixture",is_private=private)
                grant = dict(id=str(number),digest=core.digest(req,{}),expires_at=4102444800,
                             profile={"mode":"create_channel"})
                return core.create_channel_once(req,grant,Path(root),ui)
            self.assertEqual(run(1,True)["status"],"creation_unknown")
            for private in (True,False):
                self.assertEqual(run(2,private)["reason"],"channel_attempt_pending")
            ui.prepare.assert_called_once()
            ui.submit.assert_called_once()

    def test_creation_guard_only_survives_possible_dispatch(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        from waydroid_slack_mcp import core, reader
        req = dict(operation="create_channel", files=[], workspace="Demo", name="fixture", is_private=True)
        grant = dict(id="fixture", digest=core.digest(req, {}), expires_at=4102444800,
                     profile={"mode":"create_channel"})
        for case in ("moved", "visibility", "expired", "timeout"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as root:
                ui = reader.ChannelCreation()
                ui.prepare = Mock()
                ui.device = Mock()
                ui.target = req
                ui.button = {"ref":"@e1"}
                ui.final_button = Mock(return_value={} if case=="moved" else ui.button)
                recorded = []
                def tap(*args):
                    recorded.append(sorted(p.suffix for p in Path(root).iterdir()
                                           if p.suffix in (".pending", ".channel-attempt")))
                    raise TimeoutError
                ui.device._dispatch_tap.side_effect = tap
                with patch.object(reader, "check_layout", return_value={"is_private":case!="visibility"}), \
                     patch.object(reader, "time") as clock:
                    clock.time.return_value = grant["expires_at"] if case=="expired" else 1
                    result = core.create_channel_once(req,grant,Path(root),ui)
                if case=="timeout":
                    self.assertEqual(recorded, [[".channel-attempt", ".pending"]])
                    self.assertEqual(result["status"],"creation_unknown")
                    self.assertEqual(core.create_channel_once(req,grant,Path(root),ui),result)
                    ui.device._dispatch_tap.assert_called_once()
                else:
                    ui.device._dispatch_tap.assert_not_called()
                    self.assertEqual(result["status"],"not_submitted")
                    self.assertFalse(list(Path(root).glob("*.pending")))
                    self.assertFalse(list(Path(root).glob("*.channel-attempt")))

    def test_operator_host_binds_creation_and_observation(self):
        from unittest.mock import Mock
        import tempfile
        from pathlib import Path
        from waydroid_slack_mcp import core
        args = dict(workspace="Example",name="fixture",is_private=True)
        create, check = server.CREATE_CHANNEL, server.CHECK_CHANNEL
        with patch.dict(server.schemas, {create:server.channel_request,check:server.channel_request}), \
             patch.object(server,"CREATE_CHANNEL_HOST","demo.slack.com",create=True), \
             patch.object(server,"CHECK_CHANNEL_HOST","demo.slack.com"):
            original = server.normalize(create,args)
            self.assertEqual(original,server.normalize(check,args))
            with self.assertRaises(ValueError):
                server.normalize(create,dict(args,workspace_host="override.slack.com"))
            for bad in ("","https://demo.slack.com","-demo.slack.com","demo.slack.com.bad"):
                with self.subTest(host=bad), patch.object(server,"CREATE_CHANNEL_HOST",bad):
                    with self.assertRaises(ValueError):
                        server.normalize(create,args)
            grant = dict(id="synthetic",digest=core.digest(original,{}),expires_at=4102444800,
                         profile=dict(mode="create_channel"))
            ui, observe = Mock(), Mock()
            other = "other.enterprise.slack.com"
            with tempfile.TemporaryDirectory() as root, patch.object(server,"CREATE_CHANNEL_HOST",other), \
                 patch.object(server,"CHECK_CHANNEL_HOST",other):
                req = server.normalize(create,args)
                self.assertEqual(core.create_channel_once(req,grant,Path(root),ui)["reason"],"approval_mismatch")
                ui.prepare.assert_not_called()
                result = core.inspect_channel_attempt(server.normalize(check,args),grant,Path(root),other,observe)
                self.assertEqual(result["reason"],"approval_mismatch")
                observe.assert_not_called()
