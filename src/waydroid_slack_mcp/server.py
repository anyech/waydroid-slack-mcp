"""Standalone local MCP; the client cannot issue its own approval."""

import argparse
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

from .runtime_support import doctor, units
from .android import Android, Channel, SelfDM
from .core import attachments, digest, execute, locked, reconcile

app = Server(
    "waydroid-slack",
    version="0.1.0",
    instructions=(
        "Use only with an independent operator grant for this exact request. "
        "Never create or modify grants. Health does not verify identity. "
        "After unknown, timeout or lost responses never resubmit; use slack_reconcile_message "
        "with unchanged arguments and the same grant. Inspect structuredContent even on errors."
    ),
)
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
    "message": {
        "type": "string",
        "minLength": 1,
        "maxLength": 5000,
        "description": "Plain text only. No mentions, tabs or email-like @word tokens.",
        "allOf": [
            {"pattern": r"\S"},
            {"not": {"pattern": r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w"}},
        ],
    },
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
    EDIT: schema(
        {"message": common["message"], "channel_id": common["channel_id"], "ts": TS},
        ["channel_id", "message", "ts"],
    ),
}
# Clients require an object root. Validate the exact original operation below.
schemas[CHECK] = schema(
    {**schemas[SEND]["properties"], "ts": TS}, ["channel_id", "message"]
)
descriptions = {
    CHECK: "Verify an uncertain send or edit with its exact arguments and original grant. Never submits. May navigate and overwrite the Android clipboard. If unknown or reconcile_unavailable, stop for manual verification. Never resend.",
    HEALTH: "Check device, foreground Slack UI and lock state. Creates a local state directory and lock file. Does not verify account, grant or delivery.",
    SEND: "Send an approved plain-text self-DM or reply (thread_ts = parent timestamp). Optional files: one outbox HTML basename up to 8 MiB. Channels experimental. Do not retry on uncertainty.",
    EDIT: "Edit an approved own plain-text top-level post by ts. No attachments or replies. Do not retry on uncertainty.",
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
    if name == CHECK and isinstance(args, dict):
        name = EDIT if "ts" in args else SEND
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
    refusal = "reconcile_unavailable" if name == CHECK else "not_submitted"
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
        return {"status": refusal, "reason": "invalid_request_or_grant"}
    if not grant:
        return {"status": refusal, "reason": "approval_required"}
    profile = grant.get("profile") if isinstance(grant, dict) else None
    mode = profile.get("mode") if isinstance(profile, dict) else None
    if mode not in ("self_dm", "channel"):
        return {"status": refusal, "reason": "uncalibrated_target"}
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


async def check():
    """Use a clean child without an approval file or Android interaction."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "waydroid_slack_mcp"],
        env={"WAYDROID_SLACK_GRANT": ""},
    )
    async with stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        names = sorted(tool.name for tool in (await client.list_tools()).tools)
        result = await client.call_tool(
            SEND, {"channel_id": "D12345678", "message": "Offline check"}
        )
        if (
            names != sorted(schemas)
            or not result.isError
            or result.structuredContent
            != {"status": "not_submitted", "reason": "approval_required"}
        ):
            raise RuntimeError("Unexpected MCP contract")
    print(
        json.dumps(
            {"tools": names, "write": "approval_required", "device": "not_checked"}
        )
    )


def main():
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(
        description="Run the local Waydroid Slack MCP over stdio (default)."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="Test MCP discovery and denied writes without Android",
    )
    mode.add_argument(
        "--digest",
        action="store_true",
        help="Digest a send/edit envelope on stdin; never approves or sends",
    )
    mode.add_argument(
        "--doctor",
        action="store_true",
        help="Check host executables without starting Android",
    )
    mode.add_argument(
        "--print-units",
        action="store_true",
        help="Print optional systemd user service templates; do not install",
    )
    mode.add_argument(
        "--client-config",
        action="store_true",
        help="Print a grant-free client configuration for a source checkout",
    )
    args = parser.parse_args()
    if args.doctor:
        print(json.dumps(doctor()))
        return
    if args.print_units:
        print(json.dumps(units()))
        return
    if args.client_config:
        root = Path(__file__).resolve().parents[2]
        if not (root / "uv.lock").is_file() or not (root / "pyproject.toml").is_file():
            parser.error("Run --client-config from a uv source checkout, not a wheel.")
        print(
            json.dumps(
                {
                    "mcpServers": {
                        "waydroid-slack": {
                            "command": "uv",
                            "args": [
                                "--directory",
                                str(root),
                                "run",
                                "--locked",
                                "waydroid-slack-mcp",
                            ],
                        }
                    }
                },
                indent=2,
            )
        )
        return
    if args.check:
        asyncio.run(asyncio.wait_for(check(), timeout=20))
    elif args.digest:
        try:
            packet = json.load(sys.stdin)
            if set(packet) != {"name", "arguments"} or packet["name"] not in (
                SEND,
                EDIT,
            ):
                raise ValueError()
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
    else:
        asyncio.run(serve())
