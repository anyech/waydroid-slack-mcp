import json
import os
import subprocess
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

from waydroid_slack_mcp import server as s


class Onboarding(unittest.TestCase):
    def test_tool_contract(self):
        for name, schema in s.schemas.items():
            self.assertEqual(schema.get("type"), "object")
            Draft202012Validator.check_schema(schema)
            self.assertTrue(s.descriptions[name].isascii())
        self.assertNotIn("thread_ts", s.schemas[s.EDIT]["properties"])

    def test_schema_rejects_unsupported(self):
        for msg in ["  ", "@person", "<@U123>", "x\t"]:
            with self.assertRaises(ValueError):
                s.normalize(s.SEND, {"channel_id": "D12345678", "message": msg})

    def test_no_device(self):
        with patch.dict(os.environ, {"WAYDROID_SLACK_GRANT": "/invalid/grant"}):
            p = subprocess.run(
                ["waydroid-slack-mcp", "--check"],
                capture_output=True,
                text=True,
                timeout=25,
                check=True,
            )
        result = json.loads(p.stdout)
        self.assertEqual(set(result["tools"]), set(s.schemas))
        self.assertEqual(result["write"], "approval_required")

    def test_digest_is_not_permission(self):
        packet = {
            "name": s.SEND,
            "arguments": {"channel_id": "D12345678", "message": "Hello"},
        }
        result = subprocess.check_output(
            ["waydroid-slack-mcp", "--digest"], input=json.dumps(packet), text=True
        )
        self.assertRegex(result.strip(), r"^[a-f0-9]{64}$")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                s.dispatch(s.SEND, packet["arguments"])["reason"], "approval_required"
            )

    def test_examples(self):
        import re
        import tempfile
        import tomllib
        from pathlib import Path

        repo = Path(__file__).resolve().parent
        sample = json.loads((repo / "examples/self-dm.json").read_text())
        self.assertEqual(sample["name"], s.SEND)
        self.assertEqual(
            s.normalize(s.SEND, sample["arguments"])["text"], "First self-DM test"
        )
        for path in (repo / "README.md", repo / "AGENTS.md", repo / "docs/operator.md"):
            text = path.read_text()
            for link in re.findall(r"\]\(([^)]+)\)", text):
                if not link.startswith("https://"):
                    self.assertTrue((path.parent / link.split("#")[0]).is_file(), link)
            for blob in re.findall(r"```json\n(.*?)\n```", text, re.DOTALL):
                packet = json.loads(blob)
                if "arguments" in packet:
                    s.normalize(packet["name"], packet["arguments"])
                    s.normalize(s.CHECK, packet["arguments"])
        config = json.loads((repo / "examples/client.json").read_text())["mcpServers"][
            "waydroid-slack"
        ]
        args = config["args"]
        self.assertEqual(args[1], "/absolute/path/to/waydroid-slack-mcp")
        args[1] = str(repo)
        with tempfile.TemporaryDirectory() as tmp:
            check = subprocess.check_output(
                [config["command"], *args, "--check"], cwd=tmp, timeout=45
            )
        self.assertEqual(json.loads(check)["write"], "approval_required")
        metadata = tomllib.loads((repo / "pyproject.toml").read_text())
        self.assertEqual(
            set(metadata["project"]["dependencies"]),
            set((repo / "requirements.txt").read_text().splitlines()),
        )

class Recovery(unittest.TestCase):
    def test_check_without_grant_or_valid_arguments(self):
        with patch.dict(os.environ, {"WAYDROID_SLACK_GRANT": ""}):
            for args in [{}, {"channel_id": "D12345678", "message": "test"}]:
                self.assertEqual(s.dispatch(s.CHECK, args)["status"], "reconcile_unavailable")
