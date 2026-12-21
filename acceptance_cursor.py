"""Exercise cursor continuation over stdio using only synthetic Slack rows."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BASE = "https://demo.slack.com/archives/C12345678"


async def test(root):
    params = StdioServerParameters(
        command=sys.executable,
        args=[__file__, root],
        env={"WAYDROID_SLACK_SCAN_CHANNEL_TITLE": "demo",
             "WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET": BASE},
    )
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(**args):
            result = await client.call_tool("slack_scan_channel", {"pages": 1, **args})
            return result.structuredContent

        filters = {"latest": "1700000000.000003"}
        assert (await call(**filters))["reason"] == "invalid_scan_options"
        filters["include_links"] = True
        first = await call(**filters)
        assert first["pages"] == [[]] and first["next_cursor"]
        second = await call(cursor=first["next_cursor"], **filters)
        assert second["pages"][0][0]["ts"] == "1700000000.000002"
        assert first["chronological_index"] == [] and second["chronological_index"] == [[0, 0]]
        assert second["gap_detected"] and not second["complete"]
        stale = await call(cursor=first["next_cursor"], **filters)
        assert stale["reason"] == "stale_cursor"
        print("stdio: time range, empty page continuation, gap and stale cursor verified")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from test_scan import screen
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel

        class Device(Channel):
            stamp = 3

            def connect(self):
                pass

            def view(self):
                return screen("same")

            def tap(self, node, long=False):
                assert long

            def copy_message_url(self, own):
                return BASE + "/p170000000000000" + str(Device.stamp)

            def adb(self, *args):
                if args == ("shell", "wm size"):
                    return "Physical size: 780x838"
                assert args == ("shell", "input swipe 151 140 151 340 500")
                Device.stamp -= 1

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
