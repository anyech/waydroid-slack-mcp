import json
import unittest
from unittest.mock import patch

from acceptance_aliases import TARGETS, SCAN
from waydroid_slack_mcp import server


class Targets(unittest.TestCase):
    def test_config(self):
        raw = json.dumps(TARGETS)
        self.assertEqual(server.channel_targets(raw), TARGETS)
        for value in ("{}", "null", "[]", raw.replace("beta", "alpha"),
                      raw.replace("https:", "http:"), raw.replace("C00000001","D00000001"),
                      raw.replace("alpha-room","alpha OR other"), raw.replace("Example"," "),
                      raw.replace('"workspace":','"workspace":"other","workspace":')):
            with self.assertRaisesRegex(ValueError, "^invalid channel target configuration$"):
                server.channel_targets(value)

    def test_wrong_destination_rejected_before_scan(self):
        with patch.object(server,"TARGETS",TARGETS), patch.object(server.reader,"open_device"), \
             patch.object(server.reader,"verified_channel_details") as details, \
             patch.object(server.reader,"scan") as scan:
            details.return_value = {"channel_link":TARGETS["beta"]["link"]}
            with self.assertRaises(ValueError):
                server.read_target(SCAN, {"alias":"alpha","pages":1,"include_links":True})
            details.side_effect = ValueError("workspace mismatch")
            with self.assertRaises(ValueError):
                server.read_target(SCAN, {"alias":"alpha","pages":1,"include_links":True})
            scan.assert_not_called()
