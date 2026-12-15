"""Real SDK across stdio; substitute only the device and private state root."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def backend(root):
    from waydroid_slack_mcp import server

    class Device:
        def prepare(self, req, p, files):
            self.req = req
            return (
                req["text"] == "中文 • →\nsecond"
                and req["channel_id"] == "C12345678"
                and req["thread_ts"] == "1700000000.123456"
                and files == {"test.html": b"<p>test</p>"}
            )

        def submit(self):
            with (root / "taps").open("a") as f:
                f.write("1")

        def verify(self):
            return False

        def reconcile(self, req, profile):
            return (root / "taps").read_text() == "1"

    server.Channel = Device
    server.STATE = root
    server.OUTBOX = root
    asyncio.run(server.serve())


async def test(root):
    from waydroid_slack_mcp.core import digest

    body = {
        "channel_id": "C12345678",
        "message": "中文 • →\nsecond",
        "thread_ts": "1700000000.123456",
        "files": ["test.html"],
    }
    req = dict(body)
    req["text"] = req.pop("message")
    files = {"test.html": b"<p>test</p>"}
    (root / "test.html").write_bytes(files["test.html"])
    grant = root / "grant"
    grant.write_text(
        json.dumps(
            {"id": "test", "digest": digest(req, files), "profile": {"mode": "channel"}}
        )
    )
    grant.chmod(0o600)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", __file__, str(root)],
        env={"WAYDROID_SLACK_GRANT": str(grant)},
    )
    for i in range(2):
        async with stdio_client(params) as (r, w), ClientSession(r, w) as c:
            await c.initialize()
            for extra in [
                {"approved": True},
                {"channel_id": "C12345679"},
                {"reply_broadcast": True},
                {"files": ["../test.html"]},
            ]:
                bad = await c.call_tool("slack_send_message", body | extra)
                assert (
                    bad.isError and bad.structuredContent["status"] == "not_submitted"
                )
            if not i:
                before = await c.call_tool("slack_reconcile_message", body)
                assert before.structuredContent["status"] == "reconcile_unavailable"
                assert before.structuredContent["reason"] == "no_pending_submission"
                assert not (root / "taps").exists()
                pending = await c.call_tool("slack_send_message", body)
                assert pending.structuredContent["status"] == "unknown"
            result = await c.call_tool(
                "slack_reconcile_message" if not i else "slack_send_message", body
            )
            assert (
                not result.isError and result.structuredContent["status"] == "confirmed"
            )
            assert result.structuredContent.get("replayed", False) == bool(i)
    assert (root / "taps").read_text() == "1"
    print("stdio replay: 2 processes, 1 simulated submit")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        backend(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(Path(tmp)))
