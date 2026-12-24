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
             "WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET": BASE,
             "WAYDROID_SLACK_SCAN_THREAD_TITLE": "demo",
             "WAYDROID_SLACK_SCAN_THREAD_LINK_TARGET": BASE+"/p1700000000000001"},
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
        assert first["resume_cursor"] is None and second["resume_cursor"] == first["next_cursor"]
        assert second["gap_detected"] and not second["complete"]
        stale = await call(cursor=first["next_cursor"], **filters)
        assert stale["reason"] == "stale_cursor"
        opts = dict(pages=2,include_parent=True,include_links=True,direction="newer")
        start = (await client.call_tool("slack_scan_thread",opts)).structuredContent
        assert start["next_cursor"] and start["parent"]["ts"] == "1700000000.000001"
        opts.update(pages=1,cursor=start["next_cursor"])
        end = (await client.call_tool("slack_scan_thread",opts)).structuredContent
        assert end["stop"] == "repeated_view" and end["continuation_status"] == "no_progress"
        assert end["next_cursor"] is None and not end["complete"]
        import json
        import subprocess
        row = next(row for page in start["pages"] for row in page)
        receipt = dict(status="confirmed",message_ts=row["ts"],permalink=row["permalink"])
        legacy = dict(end, pages=[[]])
        del legacy["continuation_status"]
        for batch, expected in ((end,"no_progress"),(legacy,"progress_unverified")):
            check = subprocess.run([sys.executable, str(Path(__file__).with_name("parity_reads.py")),
                                    "--thread-traversal"], capture_output=True, text=True,
                                   input=json.dumps(dict(receipts=[receipt],scans=[start,batch])))
            assert check.returncode == 1 and check.stdout.strip() == expected, check.stdout
        print("stdio: thread continuation no_progress verified")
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

        class ThreadDevice(Device):
            at_parent = True

            def view(self):
                nodes = screen("same",thread=True)
                row = nodes[1]["children"][0]
                if ThreadDevice.at_parent:
                    row["identifier"] = "com.Slack:id/message_details_layout"
                else:
                    row["rect"]["height"] = 300
                return nodes

            def copy_message_url(self, own):
                if ThreadDevice.at_parent:
                    return BASE + "/p1700000000000001"
                return BASE + "/p1700000000000002?thread_ts=1700000000.000001&cid=C12345678"

            def adb(self,*args):
                if args == ("shell","wm size"):
                    return "Physical size: 780x838"
                assert args == ("shell","input swipe 151 340 151 140 500")
                ThreadDevice.at_parent = False

        original = server.reader.read
        def routed_read(*args,**opts):
            server.reader.Channel = ThreadDevice if opts.get("thread") else Device
            return original(*args,**opts)
        server.reader.read = routed_read
        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
