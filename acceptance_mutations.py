"""Offline stdio checks: no grant, no Android connection."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_patch import EDIT, DELETE


async def check(enabled, restricted):
    env = {"WAYDROID_SLACK_GRANT": "", "WAYDROID_SLACK_MUTATIONS": str(int(enabled))}
    if restricted:
        env["WAYDROID_SLACK_SCAN_ALLOWLIST"] = "[]"
    params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "waydroid_slack_mcp"], env=env)
    async with stdio_client(params) as (r,w), ClientSession(r,w) as client:
        await client.initialize()
        tools = {t.name:t for t in (await client.list_tools()).tools}
        edit, delete = "slack_update_message", "slack_delete_file"
        assert (delete in tools) == (enabled and not restricted)
        if restricted:
            assert edit not in tools and "slack_reconcile_message" not in tools
            return
        assert ("replacements" in tools[edit].inputSchema["properties"]) == enabled
        if enabled:
            for name, args in ((edit, EDIT), (delete, DELETE)):
                assert tools[name].annotations.destructiveHint
                for tool in (name, "slack_reconcile_message"):
                    result = await client.call_tool(tool, args)
                    assert json.loads(result.content[0].text)["reason"] == "approval_required"


CHECK = "slack_reconcile_message"
ACTIONS = {"slack_update_message": EDIT, "slack_delete_file": DELETE}


def fixture(root, operation):
    from waydroid_slack_mcp import server

    server.STATE = Path(root)
    req = server.normalize(operation, ACTIONS[operation])
    server.load_grant = lambda: dict(id="offline", digest=server.digest(req, {}),
                                    profile=dict(mode="channel", host="demo.slack.com"))

    class Device:
        def record(self, event):
            with (server.STATE / "events").open("a") as stream:
                stream.write(event + ";")

        def prepare(self, request, profile, files):
            self.record("prepare")
            return request == req and not files

        def submit(self):
            self.record("submit")
            raise TimeoutError()

        def reconcile(self, request, profile):
            self.record("verify")
            self.receipt = dict(message_ts=req["ts"], permalink=(
                "https://demo.slack.com/archives/C12345678/p1700000002000001"
                "?thread_ts=1700000000.000001&cid=C12345678"))
            return request == req

    server.mutation.Mutation = Device
    asyncio.run(server.serve())


async def recovery(operation):
    with tempfile.TemporaryDirectory() as root:
        params = StdioServerParameters(command=sys.executable, args=[__file__,root,operation],
                                      env={"WAYDROID_SLACK_MUTATIONS":"1","WAYDROID_SLACK_GRANT":""})
        args = ACTIONS[operation]
        other = next(key for key in ACTIONS if key != operation)

        async def run(tool, payload=args):
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                await client.initialize()
                return (await client.call_tool(tool, payload)).structuredContent

        assert (await run(CHECK))["reason"] == "no_pending_submission"
        assert (await run(operation))["status"] == "unknown"
        assert (await run(other, ACTIONS[other]))["reason"] == "approval_mismatch"
        assert (await run(operation))["status"] == "unknown"
        result = await run(CHECK)
        assert result["status"] == "confirmed" and result["message_ts"] == args["ts"]
        for tool in (operation, CHECK):
            replay = await run(tool)
            assert replay["status"] == "confirmed" and replay["replayed"]
        assert (Path(root) / "events").read_text() == "prepare;submit;verify;"


async def main():
    for mode in ((False,False), (True,False), (True,True)):
        await check(*mode)
    for operation in ACTIONS:
        await recovery(operation)
    print("mutation contracts and cross-process recovery OK")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        fixture(*sys.argv[1:])
    else:
        asyncio.run(main())
