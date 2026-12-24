import subprocess as sp
from unittest.mock import Mock, patch
from waydroid_slack_mcp import android
from waydroid_slack_mcp.core import execute
from test_core import Fixture


class Faults(Fixture):
    def send(self):
        return execute(self.req,self.grant,self.root,self.root,self.ui)

    def dump(self, errors):
        d=android.Channel()
        d.env={}
        d.unlocked=Mock()
        d.foreground=lambda:android.SLACK
        with patch("waydroid_slack_mcp.android.command",side_effect=errors) as run:
            self.run_dump=run
            return d.view()

    def error(self,msg=b"device offline private"):
        return sp.CalledProcessError(7,['private'],stderr=msg)

    def test_after_submit(self):
        self.ui.verify=lambda:self.dump([self.error()])
        out=self.send()
        self.assertEqual(out["status"],"unknown")
        self.assertEqual(self.send()["status"],"unknown")
        self.assertEqual(self.ui.calls.count("tap"),1)
        self.assertEqual(self.run_dump.call_count,1)
        self.assertNotIn("private",str(out))
        self.assertEqual(out["dump_failure"],dict(stage="verify",category="offline",exit_code=7))

    def test_transient(self):
        self.assertEqual(self.dump([self.error(b"connection reset by peer"),
            '{"status":"ok","data":{"elements":[{}]}}']),[{}])
        self.assertEqual(self.run_dump.call_count,2)

    def test_prepare(self):
        self.ui.prepare=lambda *a:self.dump([self.error(b"private")])
        out=self.send()
        self.assertEqual(out["status"],"not_submitted")
        self.assertNotIn("private",str(out))
        self.assertEqual(out["dump_failure"]["stage"],"prepare")

    def test_io_not_lock(self):
        self.ui.prepare=Mock(side_effect=BlockingIOError())
        self.assertNotEqual(self.send()["reason"],"device_busy")

    def test_wrong_surface(self):
        for nodes,issue in [([{"identifier":"com.Slack:id/message_details_toolbar"}],"thread_open"),
                            ([{"text":"Copy link to message"},{"text":"Reply"}],"message_menu_open")]:
            d=android.Channel()
            d.p={}
            with self.assertRaises(ValueError):
                d.header(nodes)
            self.assertEqual(d.issue,issue)

    def test_bounded(self):
        self.ui.prepare=lambda *a:self.dump([self.error(b"broken pipe private")]*3)
        out=self.send()
        self.assertEqual(out["dump_failure"]["category"],"pipe")
        self.assertEqual(self.run_dump.call_count,2)
        self.assertNotIn("private",str(out))

    def test_short_contention(self):
        with patch("waydroid_slack_mcp.core.fcntl.flock",side_effect=[BlockingIOError(),None]), patch("waydroid_slack_mcp.core.time.sleep") as wait:
            self.assertEqual(self.send()["status"],"confirmed")
            wait.assert_called_once_with(.1)
            self.assertEqual(self.ui.calls.count("tap"),1)

    def test_direct_dump_no_retry(self):
        d=android.Channel()
        d.env={}
        for args in (("dump","ui"), ("dump","ui","--format","raw")):
            with patch("waydroid_slack_mcp.android.command",side_effect=self.error(b"broken pipe private")) as run:
                with self.assertRaises(android.DumpFailure) as raised:
                    d.cli(*args)
                self.assertEqual(run.call_count,1)
                self.assertEqual(raised.exception.category,"pipe")
                self.assertNotIn("private",str(raised.exception))
