"""Exercise opt-in tools through stdio with a synthetic, read-only device."""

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
        env={
            "WAYDROID_SLACK_THREAD_TITLE": "demo",
            "WAYDROID_SLACK_PREVIEW": "1",
            "WAYDROID_SLACK_VISIBLE_TITLE": "demo",
            "WAYDROID_SLACK_GRANT": "",
        },
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert len((await client.list_tools()).tools) == 9
        req = {
            "channel_id": "C12345678",
            "message": "*Update*\n<@U12345678|alex>",
            "native": True,
            "bold_headings": True,
            "reply_broadcast": True,
            "thread_ts": "1700000000.123456",
        }
        result = await client.call_tool("slack_preview_message", req)
        assert result.structuredContent["reply_broadcast"] and result.structuredContent[
            "headings"
        ] == ["Update"]
        result = await client.call_tool(
            "slack_read_visible_thread", {"author": "Alex", "query": "hello"}
        )
        assert result.structuredContent["messages"] == [
            {"author": "Alex", "text": "Hello"}
        ]
        assert not result.structuredContent["complete"]
        assert (await client.call_tool("slack_send_message", req)).structuredContent[
            "reason"
        ] == "approval_required"
        assert (
            await client.call_tool("slack_read_visible_thread", {"query": " "})
        ).isError
    print(
        "stdio: optional preview and thread filters passed; unapproved broadcast refused"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_channel import n
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel, walk

        class Screen(Channel):
            def connect(self):
                pass

            def adb(self, *args):
                return "Physical size: 780x838"

            def view(self):
                return list(
                    walk(
                        [
                            n("toolbar_subtitle", "#demo"),
                            n("message_input_field", "draft"),
                            n(
                                "replies_list",
                                children=[
                                    n(
                                        "message_layout",
                                        children=[
                                            n("name", "Alex"),
                                            n("msg_text", "Hello"),
                                        ],
                                    )
                                ],
                            ),
                        ]
                    )
                )

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Screen
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
