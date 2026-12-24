"""Local stdio acceptance with synthetic UI, no Android connection."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from waydroid_slack_mcp import todo_actions as todo
from waydroid_slack_mcp.core import digest


async def test(root):
    grant = root / "test-grant"
    args = dict(local="2099-01-01T12:00+00:00", timezone="UTC")
    params = StdioServerParameters(command=sys.executable, args=[__file__,str(root)],
        env={"WAYDROID_SLACK_TODO_TITLE":"SampleTest", "WAYDROID_SLACK_TODO_WRITE":"1",
             "WAYDROID_SLACK_GRANT":str(grant)})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert set(todo.schemas) <= {t.name for t in (await client.list_tools()).tools}
        grant.touch(mode=0o600)
        grant.write_text("{}")
        assert (await client.call_tool(todo.CREATE,args)).structuredContent["status"] == "not_submitted"
        for op, state in zip(todo.writes, ("reminded","active","completed")):
            packet = args if op == todo.CREATE else {}
            req = dict(title="SampleTest", operation=op, files=[], **packet)
            grant.write_text(json.dumps(dict(profile=dict(mode="todo"), id=op,
                                             expires_at=4070908800, digest=digest(req,{}))))
            first = (await client.call_tool(op,packet)).structuredContent
            assert first["status"] == "confirmed" and first["state"] == state, first
            assert (await client.call_tool(op,packet)).structuredContent["replayed"]
            assert (await client.call_tool(todo.READ,{})).structuredContent["state"] == state
    print("todo: three simulated writes, three fresh checks, no replayed gesture")


if __name__ == "__main__":
    if len(sys.argv)>1:
        from test_todo_actions import UI
        from waydroid_slack_mcp import server

        server.STATE = Path(sys.argv[1])
        ui = UI()
        ui.names = ["SampleTest"]
        server.reader.open_device = lambda:ui
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test(Path(tmp)))
