"""Standalone local MCP; the client cannot issue its own approval."""

import asyncio
import json
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from android import Android, Channel, SelfDM
from core import attachments, digest, execute, locked, reconcile

app = Server("waydroid-slack")
STATE = Path.home() / ".local/state/waydroid-slack-mcp"
OUTBOX = STATE / "outbox"
HEALTH = "slack_check_health"
SEND = "slack_send_message"
CHECK = "slack_reconcile_message"
EDIT = "slack_update_message"
TS = {"type": "string", "pattern": r"^[0-9]{10}\.[0-9]{6}$"}


def schema(properties, required):
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


common = {
    "channel_id": {"type": "string", "pattern": "^[CDG][A-Z0-9]{7,}$"},
    "message": {"type": "string", "minLength": 1, "maxLength": 5000},
    "thread_ts": TS,
}
schemas = {
    HEALTH: schema({}, []),
    SEND: schema(
        {
            **common,
            "reply_broadcast": {"type": "boolean", "const": False},
            "files": {
                "type": "array",
                "maxItems": 1,
                "items": {
                    "type": "string",
                    "pattern": r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,109}\.html$",
                },
            },
        },
        ["channel_id", "message"],
    ),
    EDIT: schema({**common, "ts": TS}, ["channel_id", "message", "ts"]),
}
schemas[CHECK] = {"oneOf": [schemas[SEND], schemas[EDIT]]}
descriptions = {
    CHECK: "按原审批及原请求核验未知结果，不发送。会切换界面并覆盖 Android 剪贴板。",
    HEALTH: "检查本机 Waydroid、Android 锁和 Slack 控件是否可达。不验证账号。",
    SEND: "向已批准的会话发送明文。thread_ts 指定父消息；files 是本地扩展，仅一份 HTML。未知结果禁止重试。",
    EDIT: "本地扩展：按 ts 编辑已批准的本人纯文本消息，不编辑附件。未知结果禁止重试。",
}


@app.list_tools()
async def tools():
    return [
        types.Tool(
            name=k,
            description=descriptions[k],
            inputSchema=v,
            annotations=types.ToolAnnotations(
                readOnlyHint=k == HEALTH,
                destructiveHint=k == EDIT,
                idempotentHint=k == HEALTH,
                openWorldHint=k != HEALTH,
            ),
        )
        for k, v in schemas.items()
    ]


def normalize(name, args):
    if name not in schemas or not Draft202012Validator(schemas[name]).is_valid(args):
        raise ValueError("unsupported")
    return {
        k: v
        for k, v in args.items()
        if k not in ("message", "reply_broadcast", "files")
    } | {"text": args["message"], "files": args.get("files", [])}


def load_grant():
    filename = os.environ.get("WAYDROID_SLACK_GRANT")
    if not filename:
        return None
    with os.fdopen(os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid()
            or st.st_mode & 0o077
        ):
            raise ValueError()
        return json.load(f)


def dispatch(name, args):
    if name == HEALTH:
        try:
            if args:
                raise ValueError()
            with locked(STATE):
                return Android().health()
        except (
            ValueError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            subprocess.SubprocessError,
        ):
            return {"status": "unavailable"}
    try:
        req = normalize(name, args)
        grant = load_grant()
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        subprocess.SubprocessError,
    ):
        return {"status": "not_submitted", "reason": "invalid_request_or_grant"}
    if not grant:
        return {"status": "not_submitted", "reason": "approval_required"}
    profile = grant.get("profile") if isinstance(grant, dict) else None
    mode = profile.get("mode") if isinstance(profile, dict) else None
    if mode not in ("self_dm", "channel"):
        return {"status": "not_submitted", "reason": "uncalibrated_target"}
    ui = SelfDM() if mode == "self_dm" else Channel()
    action = reconcile if name == CHECK else execute
    return action(req, grant, OUTBOX, STATE, ui)


@app.call_tool(validate_input=False)
async def call(name, arguments):
    result = await asyncio.to_thread(dispatch, name, arguments)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result))],
        structuredContent=result,
        isError=result["status"] not in ("reachable", "confirmed"),
    )


async def serve():
    async with stdio_server() as (reader, writer):
        await app.run(reader, writer, app.create_initialization_options())


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    if sys.argv[1:] == ["--digest"]:
        try:
            packet = json.load(sys.stdin)
            req = normalize(packet["name"], packet["arguments"])
            print(digest(req, attachments(OUTBOX, req["files"])))
        except (
            ValueError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            subprocess.SubprocessError,
        ):
            sys.exit("Invalid request or attachment")
    elif len(sys.argv) == 1:
        asyncio.run(serve())
    else:
        sys.exit(2)
