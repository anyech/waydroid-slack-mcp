import hashlib
import tempfile
import unittest
from pathlib import Path

from waydroid_slack_mcp.core import digest, execute, locked, reconcile


class Fake:
    def __init__(self):
        self.calls = []

    def prepare(self, req, profile, files):
        self.calls.append(("prepare", req, files))
        return self.ready

    ready = True

    def submit(self):
        self.calls.append("tap")

    def verify(self):
        return True

    found = True
    boom = None

    def reconcile(self, req, profile):
        self.calls.append(("reconcile", profile))
        if self.boom:
            raise self.boom
        return self.found


class Fixture(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.ui = Fake()
        self.req = {
            "channel_id": "C12345678",
            "text": "中 • →\nline2",
            "thread_ts": "1700000000.123456",
            "files": ["a.html"],
        }
        self.files = {"a.html": b"hello"}
        (self.root / "a.html").write_bytes(b"hello")
        self.grant = {
            "id": "approval-123",
            "digest": digest(self.req, self.files),
            "profile": {},
        }

    def call(self):
        return execute(self.req, self.grant, self.root, self.root, self.ui)["status"]


class Cases(Fixture):
    def test_readback_stage(self):
        def fail():
            self.ui.verify_stage = "reply_files"
            raise ValueError("private text")
        self.ui.verify = fail
        result = execute(self.req, self.grant, self.root, self.root, self.ui)
        self.assertEqual(result, {"status": "unknown", "reason": "reconcile_before_retry",
                                  "verify_stage": "reply_files"})
        self.assertEqual(self.call(), "unknown")
        self.assertEqual(self.ui.calls.count("tap"), 1)
        self.ui.verify_stage = "private text"
        self.ui.boom = ValueError("private text")
        result = reconcile(self.req, self.grant, self.root, self.root, self.ui)
        self.assertNotIn("private text", str(result))
        self.assertEqual(self.ui.calls.count("tap"), 1)

    def test_one_transaction(self):
        self.assertEqual(self.call(), "confirmed")
        self.assertEqual(self.ui.calls, [("prepare", self.req, self.files), "tap"])
        self.assertEqual(self.call(), "confirmed")
        self.assertEqual(self.ui.calls.count("tap"), 1)
        for f in self.root.iterdir():
            self.assertNotIn("line2", f.read_text())

    def test_timeout(self):
        def fail():
            self.ui.calls.append("tap")
            raise TimeoutError()

        self.ui.submit = fail
        self.assertEqual(self.call(), "unknown")
        self.ui = Fake()
        self.assertEqual(self.call(), "unknown")
        self.assertFalse(self.ui.calls)

    def test_changed(self):
        self.req["thread_ts"] = "1700000000.123457"
        self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_file(self):
        (self.root / "a.html").write_bytes(b"changed")
        self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_no_approval(self):
        self.grant = None
        self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_not_ready(self):
        self.ui.ready = False
        self.assertEqual(self.call(), "not_submitted")
        self.assertNotIn("tap", self.ui.calls)

    def test_exclusive(self):
        with locked(self.root):
            self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_symlink(self):
        (self.root / "link.html").symlink_to(self.root / "a.html")
        self.req["files"] = ["link.html"]
        self.grant["digest"] = digest(self.req, {"link.html": b"hello"})
        self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_unverified(self):
        self.ui.verify = lambda: False
        self.assertEqual(self.call(), "unknown")
        self.assertEqual(self.call(), "unknown")
        self.assertEqual(self.ui.calls.count("tap"), 1)


class Reconcile(Fixture):
    def rec(self):
        return reconcile(self.req, self.grant, self.root, self.root, self.ui)

    def pend(self, value=None):
        tok = hashlib.sha256(self.grant["id"].encode()).hexdigest()
        (self.root / (tok + ".pending")).write_text(value or self.grant["digest"])
        return self.root / (tok + ".done")

    def test_confirms_pending_readonly(self):
        done = self.pend()
        r = self.rec()
        self.assertEqual(r["status"], "confirmed")
        self.assertEqual(self.ui.calls, [("reconcile", {})])
        self.assertEqual(done.read_text(), self.grant["digest"])
        self.assertEqual(self.call(), "confirmed")
        self.assertEqual(self.ui.calls, [("reconcile", {})])

    def test_no_pending_untouched(self):
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)

    def test_not_found_unknown_then_retry_blocked(self):
        self.pend()
        self.ui.found = False
        self.assertEqual(self.rec()["status"], "unknown")
        self.assertEqual(self.call(), "unknown")
        self.assertEqual(self.ui.calls, [("reconcile", {})])

    def test_wrong_approval(self):
        self.pend()
        self.grant["id"] = "approval-999"
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)

    def test_wrong_digest(self):
        self.pend()
        self.grant["digest"] = "0" * 64
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)

    def test_pending_other_digest(self):
        self.pend("f" * 64)
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)

    def test_already_done_no_device(self):
        self.assertEqual(self.call(), "confirmed")
        self.ui = Fake()
        r = self.rec()
        self.assertEqual((r["status"], r["replayed"]), ("confirmed", True))
        self.assertFalse(self.ui.calls)

    def test_exception_no_leak(self):
        self.pend()
        self.ui.boom = RuntimeError("line2 secret")
        r = self.rec()
        self.assertEqual(r["status"], "unknown")
        self.assertNotIn("secret", repr(r))
        self.assertNotIn("line2", repr(r))
        self.assertEqual(self.call(), "unknown")

    def test_no_write_actions_and_no_grant_and_lock(self):
        self.pend()
        self.grant_bak, self.grant = self.grant, None
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.grant = self.grant_bak
        with locked(self.root):
            self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)
        self.assertEqual(self.rec()["status"], "confirmed")
        self.assertNotIn("tap", self.ui.calls)
        self.assertFalse([c for c in self.ui.calls if c[0] == "prepare"])

    def test_text_validation(self):
        self.pend()
        self.req["text"] = "hi <@U123>"
        self.assertEqual(self.rec()["status"], "reconcile_unavailable")
        self.assertFalse(self.ui.calls)

    def test_conflicting_ledger_never_taps(self):
        self.pend("f" * 64)
        r = execute(self.req, self.grant, self.root, self.root, self.ui)
        self.assertEqual(r["reason"], "grant_id_conflict")
        self.assertFalse(self.ui.calls)

    def test_upgrade_pending(self):
        self.pend(self.grant["digest"] + ":1700000000000001")
        self.assertEqual(self.rec()["status"], "confirmed")
        self.assertEqual(self.ui.started_us, 1700000000000001)
        self.assertEqual(self.call(), "confirmed")
        self.assertNotIn("tap", self.ui.calls)

    def test_stamp_survives_recovery(self):
        self.ui.verify = lambda: False
        self.assertEqual(self.call(), "unknown")
        stamp = self.ui.started_us
        self.ui = Fake()
        self.assertEqual(self.rec()["status"], "confirmed")
        self.assertEqual(self.ui.started_us, stamp)
        self.assertGreater(stamp, 0)

    def test_blank_grant(self):
        self.grant["id"] = " "
        self.assertEqual(self.rec()["reason"], "invalid_request_or_grant")
        self.assertEqual(self.call(), "not_submitted")
        self.assertFalse(self.ui.calls)

    def test_preflight_reasons(self):
        def reason():
            return execute(self.req, self.grant, self.root, self.root, self.ui)["reason"]

        with locked(self.root):
            self.assertEqual(reason(), "device_busy")
        (self.root / "a.html").unlink()
        self.assertEqual(reason(), "attachment_unavailable")
        self.assertFalse(self.ui.calls)

class ReceiptSource(Fixture):
    def test_replay_distinguishes_direct_and_reconciled(self):
        for direct in (False, True):
            with self.subTest(direct=direct), tempfile.TemporaryDirectory() as tmp:
                state=Path(tmp)
                ui=Fake()
                ui.receipt=dict(message_ts="1700000001.000001",
                    permalink="https://demo.slack.com/archives/C12345678/p1700000001000001?thread_ts=1700000000.123456&cid=C12345678")
                ui.verify=lambda:direct
                args=(self.req,self.grant,self.root,state)
                first=execute(*args,ui)
                if not direct:
                    self.assertEqual(first["status"],"unknown")
                    first=reconcile(*args,ui)
                self.assertEqual(first["status"],"confirmed")
                self.assertNotIn("recorded_evidence",first)
                self.assertEqual(ui.calls.count("tap"),1)
                fresh=Fake()
                for action in (execute,reconcile):
                    out=action(*args,fresh)
                    self.assertTrue(out["replayed"])
                    self.assertEqual(out["recorded_evidence"],"native_ui" if direct else "native_ui_reconcile")
                    self.assertNotIn("evidence",out)
                self.assertFalse(fresh.calls)

    def test_no_untrusted_source_echo(self):
        import json
        self.ui.receipt=dict(message_ts="1700000001.000001",
            permalink="https://demo.slack.com/archives/C12345678/p1700000001000001?thread_ts=1700000000.123456&cid=C12345678")
        self.assertEqual(self.call(),"confirmed")
        path,=self.root.glob("*.receipt")
        original=json.loads(path.read_text())
        for source in (None, "private fixture", ["native_ui"]):
            path.write_text(json.dumps(dict(original,evidence=source)))
            result=execute(self.req,self.grant,self.root,self.root,Fake())
            self.assertTrue(result["replayed"])
            self.assertNotIn("recorded_evidence",result)
            self.assertNotIn("private fixture",str(result))
