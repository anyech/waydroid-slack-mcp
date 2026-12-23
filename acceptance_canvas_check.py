"""Offline stdio recovery: one simulated fill, one inspection, then replay."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EDIT = "slack_replace_canvas_text"
CHECK = "slack_check_canvas_text"
ARGS = {"text":"new", "expected_sha256":"b"*64}


async def run(root, write, *, fresh=False):
    env = {"WAYDROID_SLACK_CANVAS_SHA256":"a"*64,
           "WAYDROID_SLACK_CANVAS_EDIT" if write else "WAYDROID_SLACK_CANVAS_CHECK":"1"}
    params = StdioServerParameters(command=sys.executable,args=[__file__,root],env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names={tool.name for tool in (await client.list_tools()).tools}
        assert (EDIT in names)==write and (CHECK in names)!=write
        if not write:
            assert (await client.call_tool(EDIT,ARGS)).isError
            bad=await client.call_tool(CHECK,ARGS | {"text":"different"})
            assert bad.structuredContent["reason"]=="approval_mismatch"
        if write:
            assert (await client.call_tool(EDIT,ARGS | {"fresh":True})).isError
        args = ARGS | {"fresh":True} if fresh else ARGS
        return (await client.call_tool(EDIT if write else CHECK,args)).structuredContent


if __name__=="__main__":
    if len(sys.argv)>1:
        from waydroid_slack_mcp import server as s
        s.STATE=Path(sys.argv[1])
        class Fixture:
            def prepare(self,*args):
                self.reserve_draft()
                with (s.STATE/"events").open("a") as stream:
                    stream.write("fill;")
                raise TimeoutError()
            def check_canvas(self,*args):
                with (s.STATE/"events").open("a") as stream:
                    stream.write("read;")
                return True
        s.reader.CanvasEditor=Fixture
        req=dict(ARGS,canvas_pin="a"*64,files=[])
        s.load_grant=lambda: dict(id="fixture",digest=s.digest(req,{}),
                                  profile=dict(mode="canvas",disposable_plain_text=True))
        asyncio.run(s.serve())
    else:
        with tempfile.TemporaryDirectory() as root:
            assert asyncio.run(run(root,False))["reason"]=="no_pending_submission"
            assert asyncio.run(run(root,True))["status"]=="canvas_unknown"
            assert asyncio.run(run(root,False))["evidence"]=="editor_recheck"
            assert asyncio.run(run(root,False))["replayed"]
            assert (Path(root)/"events").read_text()=="fill;read;"
            assert asyncio.run(run(root,False,fresh=True))["evidence"]=="editor_recheck"
            assert (Path(root)/"events").read_text()=="fill;read;read;"
            print("Canvas: one simulated fill, two inspections, no resubmission")
