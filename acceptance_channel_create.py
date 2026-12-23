"""Offline creation contract: never use a real device or operator approval."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

NAME = "slack_create_channel"
CHECK = "slack_check_channel_creation"
ARGS = dict(workspace="Example", name="fixture-only", is_private=True)


async def check(root, mode):
    env = {"WAYDROID_SLACK_GRANT": "", "WAYDROID_SLACK_CREATE_CHANNEL": "1" if mode!="off" else ""}
    env["WAYDROID_SLACK_CREATE_CHANNEL_HOST"]="demo.slack.com"
    if mode in ("inspect", "restricted", "wrong_host"):
        env["WAYDROID_SLACK_CHECK_CHANNEL_HOST"]="demo.slack.com"
    if mode=="wrong_host":
        env["WAYDROID_SLACK_CHECK_CHANNEL_HOST"]="other.slack.com"
    if mode in ("inspect","wrong_host"):
        env["WAYDROID_SLACK_CREATE_CHANNEL"]=""
    if mode=="restricted":
        env["WAYDROID_SLACK_SCAN_ALLOWLIST"]="[]"
    params = StdioServerParameters(command=sys.executable, args=[__file__,root,mode],env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = {tool.name:tool for tool in (await client.list_tools()).tools}
        if mode in ("off","restricted"):
            assert NAME not in tools and CHECK not in tools
            return
        if mode=="wrong_host":
            assert NAME not in tools and CHECK in tools
            assert (await client.call_tool(CHECK,ARGS)).structuredContent["reason"]=="approval_mismatch"
            return
        if mode=="inspect":
            assert NAME not in tools and CHECK in tools
            assert (await client.call_tool(CHECK,dict(ARGS,name="other"))).structuredContent["reason"]=="approval_mismatch"
            observed=(await client.call_tool(CHECK,ARGS)).structuredContent
            assert observed["status"]=="channel_observed" and not observed["creation_verified"]
            assert not observed["visibility_verified"] and not observed["retry_allowed"]
            assert "description" not in observed
            return
        assert tools[NAME].annotations.destructiveHint and not tools[NAME].annotations.readOnlyHint
        if mode=="denied":
            assert (await client.call_tool(NAME,ARGS)).structuredContent["reason"]=="approval_required"
            return
        wrong = await client.call_tool(NAME,dict(ARGS,is_private=False))
        assert wrong.structuredContent["reason"]=="approval_mismatch"
        result = await client.call_tool(NAME,ARGS)
        assert result.structuredContent["status"]=="creation_unknown"


if __name__=="__main__":
    if len(sys.argv)==3:
        from waydroid_slack_mcp import server
        server.STATE=Path(sys.argv[1])
        class Device:
            def prepare(self,target):
                with (server.STATE/"events").open("a") as stream:
                    stream.write("prepare;")
            def submit(self,deadline):
                assert list(server.STATE.glob("*.pending"))
                with (server.STATE/"events").open("a") as stream:
                    stream.write("click;")
                raise TimeoutError()
        server.reader.ChannelCreation=Device
        if sys.argv[2] in ("inspect","wrong_host"):
            server.reader.open_device=lambda: Device()
            def details(device, profile, link, *, discover_host, from_channel):
                assert profile=={"workspace":"Example","channel":"fixture-only"}
                assert link is None and discover_host=="demo.slack.com" and from_channel
                with (server.STATE/"observations").open("a") as stream:
                    stream.write("read;")
                return dict(channel_id="C12345678",channel_link="https://demo.slack.com/archives/C12345678",
                            description="untrusted")
            server.reader.verified_channel_details=details
        if sys.argv[2] in ("mock","inspect","wrong_host"):
            req=server.normalize(NAME if sys.argv[2]=="mock" else CHECK,ARGS)
            req["workspace_host"]="demo.slack.com"  # original approved host, never the observer override
            server.load_grant=lambda: dict(id="synthetic",digest=server.digest(req,{}),
                profile=dict(mode="create_channel"),expires_at=4102444800)
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as root:
            for mode in ("off","restricted","denied","mock","wrong_host","inspect","mock"):
                asyncio.run(check(root,mode))
            assert (Path(root)/"events").read_text()=="prepare;click;"
            assert (Path(root)/"observations").read_text()=="read;"
            print("Channel creation: one simulated click, no replay")
