"""A restricted scan server must not open an inherited write grant."""
import os
import subprocess
import sys
import unittest


class ScanIsolation(unittest.TestCase):
    def test_restricted_server(self):
        env = dict(os.environ, WAYDROID_SLACK_SCAN_ALLOWLIST="{}",
                   WAYDROID_SLACK_SCAN_CHANNEL_TITLE="demo",
                   WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET="https://demo.slack.com/archives/C12345678",
                   WAYDROID_SLACK_DRAFTS="1", WAYDROID_SLACK_PREVIEW="1",
                   WAYDROID_SLACK_VISIBLE_TITLE="demo")
        subprocess.run([sys.executable, "-c", """
import asyncio
from unittest.mock import patch
from waydroid_slack_mcp import server as s
with patch.object(s, "load_grant") as grant, patch.object(s.reader, "read") as read:
    for name in (s.SEND, s.CHECK, s.EDIT, s.REACT, s.DRAFT, s.DRAFT_CHECK, s.READ, s.PREVIEW):
        result = s.dispatch(name, {"channel_id":"C12345678","message":"test"})
        assert result["reason"] == "scan_only", name
    grant.assert_not_called()
    read.assert_not_called()
assert {t.name for t in asyncio.run(s.tools())} == {s.HEALTH, "slack_scan_channel"}
assert asyncio.run(s.check())["write"] == "disabled"
"""], env=env, check=True, timeout=20)
