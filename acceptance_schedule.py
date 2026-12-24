"""Local MCP scheduling contract; all Android effects are simulated."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

TOOL = "slack_schedule_message"
ARGS = {"channel_id": "C12345678", "message": "Synthetic schedule", "post_at": 1797829980}


async def test(root):
    params = StdioServerParameters(command=sys.executable, args=[__file__, str(root)],
                                   env={"WAYDROID_SLACK_SCHEDULE": "1"})
    for replay in (False, True):
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            for name, args in (
                ("slack_send_message", {k:v for k,v in ARGS.items() if k != "post_at"}),
                (TOOL, dict(ARGS, post_at=ARGS["post_at"] + 60)),
            ):
                rejected = await client.call_tool(name, args)
                assert rejected.structuredContent["reason"] == "approval_mismatch"
            result = await client.call_tool(TOOL, ARGS)
            assert not result.isError and result.structuredContent["status"] == "scheduled"
            assert result.structuredContent["post_at"] == ARGS["post_at"]
            assert result.structuredContent.get("replayed", False) == replay
            verified = await client.call_tool("slack_reconcile_message", ARGS)
            evidence = verified.structuredContent
            assert evidence["status"] == "confirmed" and evidence["delay_us"] == 654321
            assert evidence["replayed"] == replay
            source = "recorded_evidence" if replay else "evidence"
            assert evidence[source] == "native_ui_reconcile"
            assert ("evidence" in evidence) != replay
    assert (root / "read").read_text() == "one"
    assert (root / "attempt").read_text() == "one"
    print("Scheduled once, changed time and immediate send rejected")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from waydroid_slack_mcp import server, core
        from unittest.mock import Mock

        server.STATE = Path(sys.argv[1])
        server.load_grant = lambda: dict(id="example", profile={"mode":"channel"},
            digest=server.digest(server.normalize(TOOL, ARGS), {}))
        def readback(*args):
            with (server.STATE / "read").open("a") as f:
                f.write("one")
            return True

        server.Channel = lambda: Mock(reconcile=readback, receipt={
            "message_ts": "1797829980.654321",
            "permalink": "https://demo.slack.com/archives/C12345678/p1797829980654321",
        })
        core.plan = lambda stamp, now: None

        def simulated(ui, stamp, deadline):
            assert list(server.STATE.glob("*.pending"))
            with (server.STATE / "attempt").open("a") as f:
                f.write("one")
            return True

        core.schedule = simulated
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(Path(tmp)))
