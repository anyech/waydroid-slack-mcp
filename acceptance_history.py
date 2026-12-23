"""Synthetic Slack UI, real stdio and durable single-submit replay."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_channel import n
from waydroid_slack_mcp import server
from waydroid_slack_mcp.android import Channel, walk
from waydroid_slack_mcp.core import digest

BASE = "<@U12345678|alex1> <@W12345678|sam2>\n\n" + "Item • detail → result.\n" * 24
BODY = {
    "channel_id": "C12345678",
    "thread_ts": "1700000000.000001",
    "native": True,
    "message": BASE + "x" * (624 - len(BASE) + 24),
}
PROFILE = {
    "mode": "channel",
    "private": True,
    "channel": "demo-room_one",
    "team": "T12345678",
    "channel_id": BODY["channel_id"],
    "author": "Me",
    "anchor_author": "Me",
    "anchor": "original",
    "anchor_ts": BODY["thread_ts"],
    "auto_open": True,
    "host": "test.slack.com",
    "ids": {"editor": "com.Slack:id/message_input_field", "send": None},
    "members": {
        "U12345678": {"name": "Alex", "handle": "alex1"},
        "W12345678": {"name": "Sam", "handle": "sam2"},
    },
}


PEER = dict(PROFILE, anchor_author="Peer", witness_ts="1700000000.000002")
del PEER["anchor"]


class Screen(Channel):
    attached = False

    def wait_clipboard(self):
        pass

    def attach(self, name, data):
        assert name == "report.html" and data == b"<p>sample</p>"
        self.attached = True

    def chips(self, nodes):
        return ["report.html"] if self.attached and not self.sent else []

    def bind(self, req, p):
        self.req, self.p = req, p
        self.size = (780, 838)
        self.pane = "latest"
        self.sent = False
        self.text = ""
        self.names = []

    def view(self):
        field = n("message_input_field", self.text)
        field.update(focused=True, type="android.widget.EditText")
        if self.pane == "thread":
            root = [n("toolbar_subtitle", self.subtitle()), field]
            if self.sent:
                root.append(
                    n(
                        "replies_list",
                        children=[
                            n(
                                "message_layout",
                                children=[
                                    n("msg_text", self.req["text"]),
                                    n("name", "Me"),
                                    *([n("file_name", "report.html")] if self.attached else []),
                                ],
                            )
                        ],
                    )
                )
            else:
                root += [
                    n(
                        "message_details_layout",
                        children=[n("name", self.p["anchor_author"]), n("msg_text", "original")],
                    ),
                    n("broadcast_checkbox", self.broadcast_label()),
                    dict(
                        n("send", "Send"),
                        identifier=None,
                        clickable=True,
                        type="Button",
                    ),
                ]
        else:
            listing = n(
                "messages_list",
                children=[
                    n(
                        "message_layout",
                        children=[
                            n("name", self.p["anchor_author"] if self.pane == "older" else "Me"),
                            n(
                                "msg_text",
                                "original" if self.pane == "older" else "other",
                            ),
                            n("replies_count", "4 replies"),
                        ],
                    )
                ],
            )
            listing["rect"] = {"x": 0, "y": 100, "width": 780, "height": 560}
            root = [
                n(
                    "toolbar_compose",
                    children=[
                        n("title", "demo-\u200broom_one"),
                        n("count", "94 members •"),
                    ],
                ),
                field,
                listing,
            ]
        for node in walk(root):
            node.setdefault("type", "View")
        return list(walk(root))

    def thread_link(self, nodes):
        self.parent(nodes)
        assert self.pane == "thread" and not self.text
        return self.req["thread_ts"]

    def link(self, text, author=None):
        if self.p["anchor_author"] == "Peer":
            if self.pane == "latest":
                assert text == "other" and author is None
                return self.message_ts("https://test.slack.com/archives/C12345678/p1700000000000002")
            assert author == "Peer"
        assert self.pane == "older" and text == "original"
        return self.message_ts(
            "https://test.slack.com/archives/C12345678/p1700000000000001"
        )

    def cli(self, *args):
        assert args[0] == "dump"
        return {
            "rawData": json.dumps(
                {
                    "hierarchy": [
                        {
                            "resource-id": "com.Slack:id/broadcast_checkbox",
                            "checked": False,
                            "checkable": True,
                        }
                    ]
                }
            )
        }

    def tap(self, node):
        if node["identifier"] == "com.Slack:id/replies_count":
            assert self.pane == "older"
            self.pane = "thread"
        else:
            assert (
                node["text"] == "Send"
                and self.names == ["Alex", "Sam"]
                and not self.sent
            )
            assert len(self.text) == 624 and self.text == self.req["text"]
            with (server.STATE / "taps").open("a") as log:
                log.write("1")
            self.sent = True
            self.text = ""

    def unlocked(self):
        pass

    def foreground(self):
        return "com.Slack"

    def adb(self, *args):
        if args[1].startswith("input swipe"):
            self.pane = "older"
        elif args[1] == "input keyevent BACK" or args[1].startswith("am start"):
            self.pane = "latest"
        else:
            assert args[1] == "dumpsys input_method"
        return ""

    def insert_mention(self, handle, identity):
        self.names.append(identity["name"])
        self.text += "@" + handle + " "

    def append_text(self, s):
        self.text += s

    def delete_space(self):
        self.text = self.text[:-1]

    def reply_evidence(self, row):
        assert self.sent
        self.verify_reply_url(
            "https://test.slack.com/archives/C12345678/p1999999999000001?thread_ts=1700000000.000001&cid=C12345678"
        )


async def run(root, peer=False):
    body = dict(BODY)
    files = {}
    if peer:
        files = {"report.html": b"<p>sample</p>"}
        body["files"] = list(files)
        (root / "report.html").write_bytes(files["report.html"])
    req = server.normalize(server.SEND, body)
    assert len(req["text"]) == 624, len(req["text"])
    grant = root / "grant"
    grant.write_text(
        json.dumps({"id": "history", "digest": digest(req, files), "profile": PEER if peer else PROFILE})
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
            result = (await client.call_tool(server.SEND, body)).structuredContent
            assert result["status"] == "confirmed", result
            assert result.get("replayed", False) == replay
            if replay:
                assert result["recorded_evidence"] == "native_ui" and "evidence" not in result
    assert (root / "taps").read_text() == "1"
    print(
        "history: confirmed, 624 characters, two mentions, one simulated tap across two processes"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        server.Channel = Screen
        server.STATE = server.OUTBOX = Path(sys.argv[1])
        with patch("time.sleep", return_value=None):
            asyncio.run(server.serve())
    else:
        for peer in (False, True):
            with tempfile.TemporaryDirectory() as folder:
                asyncio.run(run(Path(folder), peer))
