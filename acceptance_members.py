"""Only synthetic Members views over real stdio."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_members import PROFILE, view


async def test(root, scroll=False):
    params = StdioServerParameters(
        command=sys.executable, args=[__file__, root, str(int(scroll))],
        env={"WAYDROID_SLACK_MEMBERS_PROFILE": json.dumps(PROFILE),
             "WAYDROID_SLACK_SCAN_MEMBERS": str(int(scroll))},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        scan = "slack_scan_members"
        names = {t.name for t in (await client.list_tools()).tools}
        assert (scan in names) == scroll
        if scroll:
            first = (await client.call_tool(scan, {"pages": 1})).structuredContent
            second = (await client.call_tool(scan, {
                "pages": 1, "cursor": first["next_cursor"],
            })).structuredContent
            assert [m["handle"] for m in second["members"]] == ["alex3"]
            assert not second["gap_detected"] and not second["complete"]
            return
        tool = "slack_read_visible_members"
        result = await client.call_tool(tool, {"query": "Alex"})
        assert not result.isError and not result.structuredContent["complete"]
        assert [m["id"] for m in result.structuredContent["members"]] == ["U12345678", "W12345678"]
        wrong = await client.call_tool(tool, {})
        assert wrong.structuredContent == {"status": "unavailable", "reason": "screen_unverified"}
        assert "Alex" not in str(wrong)
        print("Members: namesakes preserved; wrong channel rejected")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_member_pages import roster
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel

        class Device(Channel):
            calls = 0

            def connect(self):
                pass

            def view(self):
                if sys.argv[2] == "1":
                    return roster(2, 3) if Device.calls else roster(1, 2)
                nodes = view()
                if Device.calls:
                    nodes[1]["text"] = "wrong"
                Device.calls += 1
                return nodes

            def adb(self, *args):
                if sys.argv[2] == "1" and args == ("shell", "input swipe 151 340 151 140 500"):
                    Device.calls += 1
                    return
                assert args == ("shell", "wm size")
                return "Physical size: 780x838"

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
            asyncio.run(test(tmp, True))
