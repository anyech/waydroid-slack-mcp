"""Two real stdio clients, synthetic UI. No Slack, ADB or real grants."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from test_combo import BODY, TEXT
from waydroid_slack_mcp import server
from waydroid_slack_mcp.android import Channel
from waydroid_slack_mcp.core import digest


class Screen(Channel):
    def bind(self, req, p):
        self.req, self.p = req, p
        self.text = ""
        self.names = []
        self.events = []

    def view(self):
        return []

    def field(self, u):
        return {"text": self.text, "focused": True}

    def chips(self, u):
        return self.names

    def append_text(self, s):
        self.text += s

    def insert_mention(self, handle, identity):
        self.events.append(identity["name"])
        self.text += "@" + handle + " "

    def insert_link(self, title, url, expected):
        self.events.append(url)
        self.text += title + " "
        assert self.text == expected

    def delete_space(self):
        assert self.text.endswith(" ")
        self.text = self.text[:-1]

    def attach(self, name, data):
        assert self.text == TEXT and data == b"<p>test</p>" and not self.names
        self.names.append(name)

    def button(self, nodes, key, text):
        assert key == "send" and text == "Send"
        return "send"

    def tap(self, button):
        assert button == "send" and self.names == ["report.html"]
        assert self.events == ["Alex", "Sam"] + [
            "https://example.org/" + str(i) for i in (1, 2, 3)
        ]
        with (server.STATE / "taps").open("a") as stream:
            stream.write("1")

    def verify(self):
        return True

    header = Mock()
    empty = Mock()
    attest = Mock()
    hide_keyboard = Mock()


async def run(root):
    profile = {
        "mode": "channel",
        "members": {
            "U12345678": {"handle": "alex1", "name": "Alex"},
            "W12345678": {"handle": "sam2", "name": "Sam"},
        },
    }
    req = server.normalize(server.SEND, BODY)
    files = {"report.html": b"<p>test</p>"}
    path = root / "report.html"
    grant = root / "grant"
    grant.write_text(
        json.dumps(
            {"id": "combo-test", "digest": digest(req, files), "profile": profile}
        )
    )
    grant.chmod(0o600)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", __file__, str(root)],
        env={"WAYDROID_SLACK_GRANT": str(grant)},
    )
    for replay in (False, True):
        async with stdio_client(params) as (r, w), ClientSession(r, w) as client:
            await client.initialize()
            if not replay:
                path.write_bytes(b"wrong")
                denied = await client.call_tool(server.SEND, BODY)
                assert denied.structuredContent["reason"] == "approval_mismatch"
                assert not (root / "taps").exists()
                path.write_bytes(files["report.html"])
            result = await client.call_tool(server.SEND, BODY)
            assert result.structuredContent["status"] == "confirmed", (
                result.structuredContent
            )
            assert result.structuredContent.get("replayed", False) == replay
    assert (root / "taps").read_text() == "1"
    print("combo stdio: 2 mentions, 3 links, multiline, 1 HTML, 1 simulated tap")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        server.Channel = Screen
        server.STATE = server.OUTBOX = Path(sys.argv[1])
        asyncio.run(server.serve())
    else:
        with tempfile.TemporaryDirectory() as d:
            asyncio.run(run(Path(d)))
