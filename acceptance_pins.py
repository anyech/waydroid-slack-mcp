"""Offline stdio pin round trip with a persistent synthetic Android surface."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PIN = "slack_set_pin"
CHECK = "slack_reconcile_message"
TARGET = dict(channel_id="C12345678", ts="1700000000.123456")
URL = "https://demo.slack.com/archives/C12345678/p1700000000123456"


def backend(root):
    from waydroid_slack_mcp import server

    class Surface(server.PinChannel):
        def connect(self, **kwargs):
            raise AssertionError("no device access")

        def target(self, req, profile):
            assert req["ts"] == TARGET["ts"] and req["channel_id"] == TARGET["channel_id"]
            self.req, self.p = req, profile
            self.receipt = dict(message_ts=req["ts"], permalink=URL)
            self.size = (780, 838)
            self.marked = (root / "pinned").exists()
            with (root / "reads").open("a") as log:
                log.write("1")
            return [], {}, self.marked

        def open_actions(self, nodes, row):
            self.opened = True

        def view(self):
            assert self.opened
            action = "Unpin from conversation" if self.marked else "Pin to conversation"
            return [dict(text=t, rect=dict(x=0,y=100,width=200,height=40))
                    for t in ("Close sheet","More actions",action)]

        def back(self):
            self.opened = False

        def tap(self, button):
            assert button == self.action(self.view())
            assert list(root.glob("*.pending"))
            with (root / "clicks").open("a") as log:
                log.write("+" if self.req["pinned"] else "-")
            if self.req["pinned"]:
                (root / "pinned").touch(exist_ok=False)
                raise TimeoutError()
            (root / "pinned").unlink()

    server.PinChannel = Surface
    server.STATE = server.OUTBOX = root
    asyncio.run(server.serve())


async def run(root):
    from waydroid_slack_mcp.core import digest

    async def call(pinned, tool=PIN, *, invert=False):
        args = dict(TARGET, pinned=pinned)
        grant = root / ("pin" if pinned else "unpin")
        if not grant.exists():
            grant.write_text(json.dumps(dict(id=grant.name, expires_at=4102444800,
                profile=dict(mode="channel", host="demo.slack.com"),
                digest=digest(dict(args, files=[], text=PIN), {}))))
            grant.chmod(0o600)
        params = StdioServerParameters(command=sys.executable, args=["-B",__file__,str(root)],
            env={"WAYDROID_SLACK_PINS":"1","WAYDROID_SLACK_GRANT":str(grant)})
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            result = await client.call_tool(tool, dict(args,pinned=not pinned) if invert else args)
            payload = result.structuredContent
            if payload["status"] == "confirmed":
                assert not result.isError and payload["permalink"] == URL
                assert payload["message_ts"] == TARGET["ts"]
            return payload

    assert (await call(True,invert=True))["reason"] == "approval_mismatch"
    assert not (root / "reads").exists()
    assert (await call(True))["status"] == "unknown"
    assert (root / "pinned").exists()
    assert (await call(True))["status"] == "unknown"
    assert (root / "reads").read_text() == "1"
    assert (await call(True,CHECK))["evidence"] == "native_ui_reconcile"
    assert (await call(False))["evidence"] == "native_ui"
    reads = (root / "reads").read_text()
    assert reads == "1111"
    for state, tool in ((True,PIN),(False,CHECK)):
        result = await call(state,tool)
        assert result["status"] == "confirmed" and result["replayed"] is True
        assert result["recorded_evidence"] == ("native_ui_reconcile" if state else "native_ui")
        assert "evidence" not in result
    assert (root / "reads").read_text() == reads
    assert (root / "clicks").read_text() == "+-"
    assert not (root / "pinned").exists()
    print("7 stdio processes: 1 simulated pin, 1 unpin, historical replay only")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        backend(Path(sys.argv[1]))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(run(Path(tmp)))
