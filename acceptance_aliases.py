"""Two synthetic channel targets, one local stdio process, no device."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TARGETS = {key: dict(workspace="Example", channel=key+"-room",
                     link=f"https://demo.slack.com/archives/C{i:08}")
           for i, key in enumerate(("alpha", "beta"), 1)}
DETAILS = "slack_read_channel_details"
SCAN = "slack_scan_channel"


async def test(root):
    params = StdioServerParameters(command=sys.executable, args=[__file__, root],
        env={"WAYDROID_SLACK_CHANNEL_TARGETS":json.dumps(TARGETS)})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {t.name:t for t in (await client.list_tools()).tools}
        assert DETAILS in tools and SCAN in tools
        assert not tools[DETAILS].annotations.readOnlyHint
        marker = Path(root)/"opens"
        for args in ({}, {"alias":"unknown"}, {"alias":"alpha","link":TARGETS["beta"]["link"]}):
            assert (await client.call_tool(DETAILS,args)).isError
        assert not marker.exists()
        for alias, target in TARGETS.items():
            result = await client.call_tool(DETAILS, {"alias":alias})
            assert result.structuredContent["channel_link"] == target["link"]
            args = {"alias":alias,"pages":1,"include_links":True}
            result = (await client.call_tool(SCAN,args)).structuredContent
            assert result["pages"][0][0]["permalink"].startswith(target["link"]+"/p")
            assert result["next_cursor"]
            if alias == "alpha":
                cursor = result["next_cursor"]
        before = marker.read_text()
        for bad in (dict(args,cursor=cursor),dict(args,include_links=False)):
            assert (await client.call_tool(SCAN,bad)).isError
        assert marker.read_text() == before
        print("Two aliases verified; invalid targets and cross-target continuation made zero new opens")


async def navigation(root, level):
    env = {"WAYDROID_SLACK_CHANNEL_TARGETS":json.dumps(TARGETS),
           "WAYDROID_SLACK_NAVIGATE_CHANNEL":str(int(level > 0)),
           "WAYDROID_SLACK_SCAN_FROM_SEARCH":str(int(level == 2))}
    params = StdioServerParameters(command=sys.executable, args=[__file__, root, "search"], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {t.name:t for t in (await client.list_tools()).tools}
        for tool, enabled in ((DETAILS,level > 0),(SCAN,level == 2)):
            assert ("from_search" in tools[tool].inputSchema["properties"]) == enabled
            for alias, target in TARGETS.items():
                args = dict(alias=alias, from_search=True)
                if tool == SCAN:
                    args.update(pages=1, include_links=True)
                response = await client.call_tool(tool,args)
                if not enabled:
                    assert response.isError
                    continue
                assert not response.isError
                data = response.structuredContent
                if tool == DETAILS:
                    assert data["channel_link"] == target["link"]
                else:
                    assert data["pages"][0][0]["permalink"].startswith(target["link"]+"/p")
                    marker = Path(root)/"opens"
                    before = marker.read_text()
                    denied = await client.call_tool(tool,dict(args,cursor=data["next_cursor"]))
                    assert denied.isError and marker.read_text() == before


if __name__ == "__main__":
    if len(sys.argv) == 1:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(tmp))
            for level in range(3):
                asyncio.run(navigation(tmp,level))
            print("Alias search: independent details/scan gates, no navigation on resume")
    else:
        from waydroid_slack_mcp import server
        from test_scan import screen
        from test_channel import n
        from waydroid_slack_mcp.android import Channel
        server.STATE = Path(sys.argv[1])

        class Device(Channel):
            def __init__(self):
                super().__init__()
                self.size = (780,838)
                self.target = None
                self.query = ""
                with (server.STATE/"opens").open("a") as f:
                    f.write("1")

            def adb(self, *args):
                assert args == ("shell", "dumpsys window windows | grep 'Window #'")
                return "Window #1 com.Slack"

            def fill(self, value):
                assert not self.query and value in {t["channel"] for t in TARGETS.values()}
                self.query = value

            def view(self):
                if self.target:
                    return screen("sample", self.target["channel"])
                field = dict(n("nav_search_text_input",self.query), focused=True,
                             type="android.widget.MultiAutoCompleteTextView")
                rows = [dict(n("",children=[n("channel_icon"),n("channel_name",t["channel"])]),
                             type="android.view.ViewGroup",clickable=True) for t in TARGETS.values()]
                return list(server.reader.walk([n("nav_search_bar",children=[field]),
                                                n("recyclerview",children=rows)]))

            def tap(self, node, long=False):
                if self.target:
                    assert long
                    return
                assert not long
                chosen = server.reader.control(node["children"], "channel_name")["text"]
                assert chosen == self.query
                self.target = next(t for t in TARGETS.values() if t["channel"] == chosen)

            def copy_message_url(self, own):
                return self.target["link"]+"/p1700000000000001"

        def details(device, profile, link, **kwargs):
            search = len(sys.argv) > 2
            assert kwargs.get("from_search",False) is search
            assert kwargs.get("from_channel",False) is not search
            if search:
                server.reader.navigate_channel(device, profile["channel"])
            else:
                device.target = next(t for t in TARGETS.values() if t["link"] == link)
            assert device.target == dict(profile,link=link)
            return {"status":"ok","channel_link":link}

        server.reader.open_device = Device
        server.reader.verified_channel_details = details
        asyncio.run(server.serve())
