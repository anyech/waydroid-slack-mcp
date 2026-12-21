import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from waydroid_slack_mcp import server
from waydroid_slack_mcp.core import locked


class Busy(unittest.TestCase):
    def test_no_access_when_locked(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "STATE", Path(tmp)), \
                patch.dict(server.schemas, {server.READ: server.schema({}, [])}), \
                patch.object(server, "Android") as device, patch.object(server.reader, "read") as read:
            with locked(server.STATE):
                for name in (server.HEALTH, server.READ):
                    with self.subTest(name=name):
                        self.assertEqual(server.dispatch(name, {}),
                                         {"status": "unavailable", "reason": "device_busy"})
            device.assert_not_called()
            read.assert_not_called()
