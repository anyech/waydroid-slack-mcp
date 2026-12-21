"""Exercise the opt-in scroll tools over stdio without touching a device."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def test(root, kind):
    name = "slack_scan_" + kind
    params = StdioServerParameters(
        command=sys.executable,
        args=[__file__, root, kind],
        env={f"WAYDROID_SLACK_SCAN_{kind.upper()}_TITLE": "demo"},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert len(tools) == 6
        assert not next(t for t in tools if t.name == name).annotations.readOnlyHint
        for invalid in (0, 9, True):
            assert (await client.call_tool(name, {"pages": invalid})).isError
        result = await client.call_tool(name, {"pages": 2, "query": "old", "author": "Alex"})
        data = result.structuredContent
        assert not result.isError and data["complete"] is False
        assert data["pages"] == [[], [{"text": "Older", "author": "Alex"}]]
        counts = await client.call_tool(name, {"pages": 1, "include_reactions": True})
        assert counts.structuredContent["pages"][0][0]["visible_reactions"] == [
            {"name": "eyes", "count": 2}
        ]
        denied = await client.call_tool("slack_send_message", {"channel_id": "C12345678", "message": "test"})
        assert denied.structuredContent["reason"] == "approval_required"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_scan import screen
        from test_channel import n
        from test_scan_reactions import chip
        from waydroid_slack_mcp.android import walk
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel

        class Device(Channel):
            moved = False

            def connect(self):
                pass

            def view(self):
                nodes = screen("Older" if self.moved else "recent", thread=sys.argv[2] == "thread")
                row = next(x for x in nodes if x["identifier"] == "com.Slack:id/message_layout")
                layout = n("reactions_layout", children=[chip()])
                for item in walk([layout]):
                    item["rect"]["y"] = 80
                row["children"].append(layout)
                return nodes

            def adb(self, *args):
                if args == ("shell", "wm size"):
                    return "Physical size: 780x838"
                assert args == ("shell", "input swipe 151 140 151 340 500")
                self.moved = True

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            for kind in ("channel", "thread"):
                asyncio.run(test(tmp, kind))
            print("Bounded channel and thread scans verified independently")
