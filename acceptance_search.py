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


BASE = "https://demo.slack.com/archives/C12345678"


async def linked(root):
    params = StdioServerParameters(command=sys.executable, args=[__file__, root, "linked"],
        env={"WAYDROID_SLACK_SEARCH_PROFILE": json.dumps({"channel": "demo"}),
             "WAYDROID_SLACK_SCAN_SEARCH": "1", "WAYDROID_SLACK_SEARCH_LINK_TARGET": BASE})
    args = dict(query="after:2026-12-19", pages=1, include_links=True)
    name = "slack_search_messages"
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        pins = [dict(permalink=BASE+"/p1700000000000009",body_sha256="b"*64)]
        invalid = await client.call_tool(name, dict(query=args["query"],known_messages=pins))
        assert invalid.structuredContent["reason"] == "invalid_scan_options"
        args["known_messages"] = pins
        first = (await client.call_tool(name, args)).structuredContent
        assert first["pages"][0][0]["ts"] == "1700000000.000001"
        args["cursor"] = first["next_cursor"]
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        denied = await client.call_tool(name, dict(args, include_links=False))
        assert denied.structuredContent["reason"] == "invalid_scan_options"
        stale = await client.call_tool(name, {k:v for k,v in args.items() if k!="known_messages"})
        assert stale.structuredContent["reason"] == "stale_cursor"
        second = (await client.call_tool(name, args)).structuredContent
        assert second["pages"][0][0]["ts"] == "1700000000.000002"
        assert second["search_coverage"]["verified"] == 1 and second["gap_detected"]
        assert (await client.call_tool(name, args)).structuredContent["reason"] == "stale_cursor"
    print("Linked search: two processes, one simulated scroll, stale checkpoint rejected")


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
        if len(sys.argv) == 3:
            from test_channel_search import ChannelSearch
            fixture = ChannelSearch()
            fixture.setUp()

            class Results(Device):
                stamp = 1

                def view(self):
                    nodes = fixture.screen(fixture.query, True)
                    server.reader.control(nodes, "recyclerview")["rect"].update(width=300,height=400)
                    return nodes

                def adb(self, *args):
                    if args == ("shell", "wm size"):
                        return "Physical size: 780x838"
                    assert args[1].startswith("input swipe ") and Results.stamp == 1
                    Results.stamp += 1

            def resolve(*args, **kwargs):
                return dict(author="Alex", text="sample", ts=f"1700000000.{Results.stamp:06}",
                            permalink=BASE+f"/p1700000000{Results.stamp:06}")

            server.reader.Channel = Results
            server.reader.resolve_search = resolve
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
            asyncio.run(linked(tmp))
