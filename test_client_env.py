import json
import os
import subprocess
import sys
import unittest


class ClientEnv(unittest.TestCase):
    def test_only_binary_persists(self):
        env = dict(os.environ, MOBILECLI_BIN=sys.executable,
                   WAYDROID_SLACK_GRANT="/private/never-export",
                   WAYDROID_SLACK_VISIBLE_TITLE="never-export")
        raw = subprocess.check_output(["waydroid-slack-mcp", "--client-config"], env=env)
        self.assertNotIn(b"never-export", raw)
        server = json.loads(raw)["mcpServers"]["waydroid-slack"]
        self.assertEqual(server.get("env"), {"MOBILECLI_BIN": sys.executable})

    def test_no_uv_on_path(self):
        import shutil
        env = dict(os.environ, PATH="")
        cmd = shutil.which("waydroid-slack-mcp")
        raw = subprocess.check_output([cmd, "--client-config"], env=env)
        entry = json.loads(raw)["mcpServers"]["waydroid-slack"]
        self.assertEqual(entry["command"], sys.executable)
        self.assertTrue(entry["args"][-1].endswith("/server.py"))
        result = subprocess.check_output([entry["command"], *entry["args"], "--doctor"], env=env)
        self.assertEqual(json.loads(result)["device"], "not_checked")
