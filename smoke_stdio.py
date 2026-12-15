import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check():
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", "server.py"],
        env={
            "HOME": os.environ["HOME"],
            "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
        await session.initialize()
        tools = {t.name: t.inputSchema for t in (await session.list_tools()).tools}
        print(sorted(tools))
        assert set(tools["slack_send_message"]["required"]) == {"channel_id", "message"}
        body = {
            "channel_id": "C12345678",
            "message": "中文 • →\nline2",
            "thread_ts": "1700000000.123456",
            "files": ["report.html"],
        }
        for extra in (
            {},
            {"reply_broadcast": True},
            {"draft_id": "abc"},
            {"unfurl_app_links": True},
        ):
            r = await session.call_tool("slack_send_message", body | extra)
            assert r.structuredContent[
                "status"
            ] == "not_submitted" and "line2" not in str(r)
        h = await session.call_tool("slack_check_health", {})
        print(h.structuredContent)
        if sys.argv[1:] == ["--expect-permission"]:
            assert h.structuredContent == {
                "status": "unavailable",
                "reason": "android_permission_prompt",
            }
        else:
            assert h.structuredContent["status"] == "reachable"


if __name__ == "__main__":
    asyncio.run(check())
