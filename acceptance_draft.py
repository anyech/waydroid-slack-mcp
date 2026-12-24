"""Two MCP processes, real prepare branch, synthetic composer; no external writes."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ARGS = {"channel_id":"C12345678", "message":"Synthetic draft"}
NAME = "slack_stage_draft"


async def run(root, timeout=False):
    params = StdioServerParameters(command=sys.executable, args=[__file__, str(root), str(int(timeout))],
                                   env={"WAYDROID_SLACK_DRAFTS":"1"})
    for replay in (False, True):
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            denied = await client.call_tool("slack_send_message", ARGS)
            assert denied.structuredContent["reason"] == "approval_mismatch"
            bad = await client.call_tool(NAME, ARGS | {"reply_broadcast":True})
            assert bad.isError
            if timeout:
                if not replay:
                    result = await client.call_tool(NAME, ARGS)
                    assert result.structuredContent["status"] == "draft_unknown"
                else:
                    check = await client.call_tool("slack_check_draft", ARGS)
                    assert check.structuredContent == {"status":"draft_staged","evidence":"composer_recheck"}
                continue
            result = await client.call_tool(NAME, ARGS)
            assert not result.isError and result.structuredContent["status"] == "draft_staged"
            assert result.structuredContent.get("replayed", False) == replay
            if replay:
                assert (await client.call_tool(NAME, dict(ARGS, fresh=True))).isError
                current = await client.call_tool("slack_check_draft", dict(ARGS, fresh=True))
                assert current.structuredContent == {"status":"draft_staged","evidence":"composer_recheck"}
                cached = await client.call_tool("slack_check_draft", ARGS)
                assert cached.structuredContent == {"status":"draft_staged","replayed":True}
    assert (root / "events").read_text() == "fill"
    print("Draft grant rejected for Send; one fill, no submit across two processes")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel
        server.STATE = Path(sys.argv[1])

        class Composer(Channel):
            body = ARGS["message"] if (server.STATE / "events").exists() else ""

            def link(self, text):
                assert text == "anchor"
                return "1700000000.123456"

            def bind(self, req, profile):
                self.req, self.p = req, profile

            def view(self):
                return []

            def header(self, nodes):
                pass

            def empty(self, nodes):
                assert not self.body

            def attest(self):
                pass

            def field(self, nodes):
                return {"text":self.body, "focused":True}

            def chips(self, nodes):
                return []

            def fill(self, text):
                assert list(server.STATE.glob("*.pending"))
                with (server.STATE / "events").open("a") as f:
                    f.write("fill")
                self.body = text
                if sys.argv[2] == "1":
                    raise TimeoutError()

            def ready(self):
                assert self.body == ARGS["message"]

            def submit(self):
                raise AssertionError("draft reached submit")

        server.Channel = Composer
        server.load_grant = lambda: dict(id="demo", profile={"mode":"channel","anchor":"anchor","anchor_ts":"1700000000.123456"},
            digest=server.digest(server.normalize(NAME, ARGS), {}))
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(run(Path(tmp)))
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(run(Path(tmp), True))
