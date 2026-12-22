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
