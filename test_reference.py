"""Offline reference transport test: no socket, credential or device."""
import json
import unittest

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from parity_inventory import snapshot, unpack


class Reference(unittest.IsolatedAsyncioTestCase):
    async def test_transport(self):
        calls = []

        def respond(request):
            packet = json.loads(request.content)
            method = packet["method"]
            calls.append(method)
            if method == "initialize":
                result = {"protocolVersion": packet["params"]["protocolVersion"],
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fixture", "version": "1"}}
            elif method == "notifications/initialized":
                return httpx.Response(202)
            else:
                self.assertEqual(method, "tools/list")
                cursor = packet.get("params", {}).get("cursor")
                self.assertEqual(cursor, None if len(calls) == 3 else "private-cursor")
                result = {"tools": [{"name": "second" if cursor else "first",
                                     "description": "private-description",
                                     "inputSchema": {"type": "object", "examples": ["private-example"]}}]}
                if not cursor:
                    result["nextCursor"] = "private-cursor"
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": packet["id"], "result": result})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            async with streamable_http_client("https://fixture.invalid/mcp", http_client=client) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    report = await snapshot(session)
        self.assertEqual(calls, ["initialize", "notifications/initialized", "tools/list", "tools/list"])
        self.assertNotIn("private-", json.dumps(report))
        self.assertEqual(set(unpack(report)), {"first", "second"})

    def test_reject_unsafe(self):
        for tools in ({"a": "not-a-digest"}, {"a\nb": "a"*64}, {"a": "A"*64}):
            with self.assertRaises(ValueError):
                unpack({"format": "mcp-contracts-v1", "tools": tools})
