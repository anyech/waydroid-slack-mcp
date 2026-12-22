import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from waydroid_slack_mcp import server


class SourceVersion(unittest.TestCase):
    def test_startup_matches_health(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "STATE", Path(tmp)), \
                patch.object(server, "Android") as device:
            device.return_value.health.return_value = {"status": "reachable"}
            report = server.dispatch(server.HEALTH, {})
            self.assertEqual(report["source_version"], server.app.version)
            self.assertEqual(server.app.version, server.source_version())

    def test_change_or_unreadable_skips_device(self):
        for version, reason in (("different", "restart_client_required"),
                                (None, "source_unavailable")):
            with patch.object(server, "source_version", return_value=version), \
                    patch.object(server, "Android") as device, patch.object(server, "locked") as lock:
                report = server.dispatch(server.HEALTH, {})
                self.assertEqual(report["status"], "unavailable")
                self.assertEqual(report["reason"], reason)
                device.assert_not_called()
                lock.assert_not_called()
