"""Real stdio client, synthetic Android Files tab. No device or network."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(root, listing, scroll=False):
    name = "slack_read_visible_files"
    env = {"WAYDROID_SLACK_FILE_COUNT_CHANNEL": "" if listing else "demo",
           "WAYDROID_SLACK_FILE_RESULTS_CHANNEL": "demo" if listing else ""}
    env["WAYDROID_SLACK_SCAN_FILES"] = "1" if scroll else ""
    params = StdioServerParameters(command=sys.executable, args=[__file__, root], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {tool.name:tool for tool in (await client.list_tools()).tools}
        assert (name in tools) == listing
        assert ("slack_search_file_count" in tools) != listing
        assert "slack_read_file_preview" not in tools
        if not listing:
            return
        assert tools[name].annotations.readOnlyHint == (not scroll)
        paged = await client.call_tool(name, {"query":"sample","pages":2})
        assert paged.isError == (not scroll)
        if scroll:
            assert len(paged.structuredContent["pages"]) == 1
        good = await client.call_tool(name, {"query":"sample"})
        assert not good.isError and not good.structuredContent["complete"]
        assert [row["filename"] for row in good.structuredContent["files"]] == ["note.txt"]*2
        bad = await client.call_tool(name, {"query":"other"})
        assert bad.isError and "note.txt" not in str(bad)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        from test_file_results import screen
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel

        class Device(Channel):
            def connect(self):
                pass

            def adb(self, *args):
                assert args == ("shell", "wm size")
                return "Physical size: 780x838"

            def view(self):
                return screen("File, note.txt, Alex, Today","File, note.txt, Alex, Yesterday")

            def cli(self, *args):
                raise AssertionError("unexpected device interaction")

        server.STATE = Path(sys.argv[1])
        server.reader.Channel = Device
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as root:
            for listing in (False, True):
                asyncio.run(check(root, listing))
            asyncio.run(check(root, True, True))
            asyncio.run(check(root, False, True))
        print("Files count and visible metadata permissions isolated")
