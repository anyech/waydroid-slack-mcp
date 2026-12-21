"""Check the local Markdown snapshot over stdio, without touching a device."""
import asyncio
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SAMPLE = "测试\n````\n![not an image](https://example.invalid/x)\n"


async def check(root):
    params = StdioServerParameters(command=sys.executable, args=[__file__, root],
                                  env={"WAYDROID_SLACK_CANVAS_SHA256": "a"*64})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        name = "slack_read_visible_canvas"
        old = await client.call_tool(name, {})
        assert len(old.content) == 1 and old.structuredContent["text"] == SAMPLE
        bad = await client.call_tool(name, {"markdown_snapshot": True, "path": "other"})
        assert bad.isError and len(bad.content) == 1
        result = await client.call_tool(name, {"markdown_snapshot": True})
        assert not result.isError and len(result.content) == 2
        doc = result.content[1].resource
        assert str(doc.uri).endswith("/canvas-snapshot.md") and doc.mimeType == "text/markdown"
        assert doc.text == "`````text\n" + SAMPLE + "`````\n"
        assert not result.structuredContent["complete"] and result.structuredContent["untrusted"]
        assert result.structuredContent["text"] == SAMPLE
        print("Markdown snapshot, legacy response and invalid options verified")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        from waydroid_slack_mcp import server
        server.STATE = Path(sys.argv[1])
        server.reader.open_device = lambda: None
        server.reader.visible_canvas = lambda *_: dict(status="ok", scope="visible_canvas",
                                                        text=SAMPLE, untrusted=True, complete=False)
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(check(tmp))
