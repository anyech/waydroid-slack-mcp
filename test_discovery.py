from waydroid_slack_mcp import server
import asyncio
import unittest


class ToolDiscovery(unittest.TestCase):
    def test_portable_input_schemas(self):
        tools = asyncio.run(server.tools())
        self.assertEqual(len(tools), 4)
        for tool in tools:
            spec = tool.inputSchema
            self.assertEqual(spec.get("type"), "object", tool.name)
            self.assertFalse({"oneOf", "anyOf", "allOf"} & spec.keys(), tool.name)

    def test_reconcile_preserves_operation_validation(self):
        body = {"channel_id": "D12345678", "message": "example"}
        edit = dict(body, ts="1700000000.000001")
        for args in (body, edit):
            server.normalize(server.CHECK, args)
        with self.assertRaises(ValueError):
            server.normalize(server.CHECK, dict(edit, files=["report.html"]))
