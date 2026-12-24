"""Exercise quote drafts across process restarts with a synthetic Android editor."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ARGS = dict(channel_id="C12345678", message="> sample\nplain", native=True)
NAME = "slack_stage_draft"


async def run(root, interrupt):
    params = StdioServerParameters(command=sys.executable, args=[__file__, str(root), str(interrupt)],
                                   env={"WAYDROID_SLACK_DRAFTS":"1"})
    for replay in (False, True):
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            denied = await client.call_tool("slack_send_message", ARGS)
            assert denied.structuredContent["reason"] == "approval_mismatch"
            result = (await client.call_tool(NAME, ARGS)).structuredContent
            assert result["status"] == ("draft_unknown" if interrupt else "draft_staged"), result
            assert bool(result.get("replayed")) == (replay and not interrupt)
            check = await client.call_tool("slack_check_draft", dict(ARGS, fresh=True))
            assert check.structuredContent["status"] == "draft_unknown"
    assert (root / "events").read_text() == ("Q" if interrupt else "QNP")
    assert not (root / "submit").exists()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for interrupt in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                asyncio.run(run(Path(tmp), interrupt))
        print("Quote staging and interruption: no repeat input or submit")
    else:
        from waydroid_slack_mcp import server
        from waydroid_slack_mcp.android import Channel
        server.STATE = Path(sys.argv[1])

        class Editor(Channel):
            body = ""
            selected = False

            def bind(self, req, profile):
                self.req, self.p = req, profile

            def header(self, nodes):
                pass

            def empty(self, nodes):
                assert not self.body

            def attest(self):
                pass

            def view(self):
                prefix = "Selected, " if self.selected else ""
                return [dict(text=prefix+"Quote text formatting", clickable=True)]

            def visible(self, node):
                return True

            def field(self, nodes):
                return dict(text=self.body, focused=True)

            def chips(self, nodes):
                return []

            def tap(self, node):
                assert node == self.view()[0]
                assert list(server.STATE.glob("*.pending"))
                self.selected = not self.selected
                if self.selected:
                    self.body += " "

            def action(self, title):
                assert title == "Dismiss formatting toolbar" and not self.selected

            def append_text(self, value):
                step = {("sample",True):"Q", ("\n",True):"N", ("plain",False):"P"}[value,self.selected]
                with (server.STATE / "events").open("a") as stream:
                    stream.write(step)
                self.body += value
                if sys.argv[2] == "True":
                    raise TimeoutError()

            def button(self, nodes, key, text):
                assert key == "send" and self.body == " sample\nplain" and not self.selected

            def submit(self):
                (server.STATE / "submit").touch()
                raise AssertionError()

        server.Channel = Editor
        server.load_grant = lambda: dict(id="fixture",profile={"mode":"channel"},
            digest=server.digest(server.normalize(NAME,ARGS),{}))
        asyncio.run(server.serve())
