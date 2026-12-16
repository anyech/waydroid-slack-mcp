import json
import subprocess
import unittest
from unittest.mock import patch

from waydroid_slack_mcp.runtime_support import doctor


class Host(unittest.TestCase):
    def test_no_device(self):
        with patch("shutil.which", return_value=None), patch("subprocess.run") as run:
            self.assertEqual(doctor()["missing"], ["adb", "waydroid", "mobilecli"])
            run.assert_not_called()

    def test_configuration(self):
        tool = "waydroid-slack-mcp"
        result = json.loads(subprocess.check_output([tool, "--client-config"]))
        args = result["mcpServers"]["waydroid-slack"]
        check = subprocess.check_output(
            [args["command"], *args["args"], "--check"], cwd="/tmp", timeout=30
        )
        self.assertEqual(json.loads(check)["device"], "not_checked")
