"""Native query contract with an isolated fake search screen."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_workspace_search import PROFILE, QUERY


async def test(root):
    params = StdioServerParameters(
        command=sys.executable,
        args=[__file__, root],
        env={"WAYDROID_SLACK_SEARCH_PROFILE": json.dumps(PROFILE)},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        name = "slack_search_messages"
        assert len(tools) == 6 and not next(t for t in tools if t.name == name).annotations.readOnlyHint
        assert (await client.call_tool(name, {"query": "a\nb"})).isError
        result = await client.call_tool(name, {"query": QUERY})
        assert result.structuredContent == {
            "status": "ok", "scope": "visible_search_results", "complete": False,
            "messages": [{"text": "hit", "author": "Alex"}],
        }
        assert (await client.call_tool(name, {"query": QUERY})).isError
        denied = await client.call_tool("slack_send_message", {"channel_id":"C12345678","message":"test"})
        assert denied.structuredContent["reason"] == "approval_required"
        print("Native search: one simulated query, occupied screen and unapproved send denied")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_workspace_search import view
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel

        class Device(Channel):
            value = ""
            searched = False

            def connect(self):
                pass

            def view(self):
                return view(Device.value, Device.searched)

            def fill(self, value):
                assert value == QUERY and not Device.value
                Device.value = value

            def tap(self, node):
                assert node["identifier"] == "com.Slack:id/search" and not Device.searched
                Device.searched = True

            def adb(self, *args):
                assert args == ("shell", "wm size")
                return "Physical size: 780x838"

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
