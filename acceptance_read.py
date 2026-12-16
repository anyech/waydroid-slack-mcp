"""Real stdio transport with synthetic Android observations only."""

import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test(root):
    params = StdioServerParameters(
        command=sys.executable,
        args=[__file__, root],
        env={"WAYDROID_SLACK_VISIBLE_TITLE": "demo", "WAYDROID_SLACK_GRANT": ""},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 7
        for name, args, expected in [
            ("slack_read_visible", {}, ["Hello", "World"]),
            ("slack_search_visible", {"query": "HEL"}, ["Hello"]),
            ("slack_search_visible", {"query": "draft"}, []),
        ]:
            r = await client.call_tool(name, args)
            assert not r.isError and r.structuredContent == {
                "status": "ok",
                "scope": "visible_rows_only",
                "complete": False,
                "messages": expected,
            }
        assert (await client.call_tool("slack_search_visible", {"query": " "})).isError
        r = await client.call_tool(
            "slack_send_message", {"channel_id": "C12345678", "message": "test"}
        )
        assert r.structuredContent["reason"] == "approval_required"
    print("stdio: 7 tools, visible reads and filtered search, write denied")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_channel import n
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel, walk

        class Screen(Channel):
            def connect(self):
                pass

            def adb(self, *args):
                return "Physical size: 100x100"

            def view(self):
                return list(
                    walk(
                        [
                            n("toolbar_compose", children=[n("title", "demo")]),
                            n(
                                "messages_list",
                                children=[
                                    n("message_layout", children=[n("msg_text", t)])
                                    for t in ("Hello", "World")
                                ],
                            ),
                            n("message_input_field", "draft"),
                        ]
                    )
                )

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Screen
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
