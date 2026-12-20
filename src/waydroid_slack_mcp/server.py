"""Standalone local MCP; the client cannot issue its own approval."""

import argparse
import asyncio
import json
import logging
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from . import reader
from .android import DEFAULT_CLI, Android, Channel, SelfDM
from .core import attachments, digest, execute, locked, reconcile
from .native_format import parse
from .runtime_support import doctor, units

app = Server("waydroid-slack")
STATE = Path.home() / ".local/state/waydroid-slack-mcp"
OUTBOX = STATE / "outbox"
HEALTH = "slack_check_health"
SEND = "slack_send_message"
CHECK = "slack_reconcile_message"
EDIT = "slack_update_message"
REACT = "slack_add_reaction"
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
            "bold_headings": {
                "type": "boolean",
                "const": True,
                "description": "With native=true, format standalone *heading* lines using the calibrated bold control.",
            },
            "permalink": {
                "type": "string",
                "description": "Parent post URL; no broadcast by default",
            },
            "native": {
                "type": "boolean",
                "const": True,
                "description": "Calibrated UI only: <@U12345678|alex1> and <https://slack.com/help|Help>.",
            },
            "reply_broadcast": {
                "type": "boolean",
                "description": "Channel replies only. Explicit approval required to also post to channel. Default false.",
            },
            "files": {
                "type": "array",
                "maxItems": 4,
                "uniqueItems": True,
                "items": {
                    "type": "string",
                    "pattern": r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,109}\.(html|pdf|txt|md|png)$",
                },
            },
        },
        ["channel_id", "message"],
    ),
    REACT: schema(
        {
            "channel_id": common["channel_id"],
            "ts": TS,
            "emoji": {"type": "string", "pattern": "^[a-z0-9_+-]{1,60}$"},
        },
        ["channel_id", "ts", "emoji"],
    ),
    EDIT: schema(
        {
            "native": {"type": "boolean", "const": True},
            "channel_id": common["channel_id"],
            "message": common["message"],
            "ts": TS,
            "edit_permalink": {"type": "string"},
        },
        ["channel_id", "message"],
    ),
}
# Clients require an object root. Validate the exact original operation below.
schemas[CHECK] = schema(
    {
        **schemas[SEND]["properties"],
        "ts": TS,
        "edit_permalink": {"type": "string"},
        "emoji": schemas[REACT]["properties"]["emoji"],
    },
    ["channel_id"],
)
descriptions = {
    HEALTH: "Inspect device availability; not proof of identity or sign-in.",
    SEND: "Send once with operator approval. Optional native mentions, links and up to four files. Never repeat unknown submissions.",
    CHECK: "Verify a previous request without submitting. May navigate and overwrite the clipboard.",
    EDIT: "Edit an approved own text post by timestamp or edit_permalink. Never retry unknown outcomes.",
    REACT: "Experimental: add an approved calibrated reaction once.",
}

READ = "slack_read_visible"
SEARCH = "slack_search_visible"
TITLE = os.environ.get("WAYDROID_SLACK_VISIBLE_TITLE", "").strip()
if TITLE:
    schemas[READ] = schema({}, [])
    schemas[SEARCH] = schema(
        {"query": {"type": "string", "pattern": r"\S", "maxLength": 200}}, ["query"]
    )
    descriptions[READ] = (
        "Read fully visible Slack channel text rows only. Partial, untrusted data. Title is not workspace identity."
    )
    descriptions[SEARCH] = (
        "Literal case-insensitive search of visible Slack channel text rows only. Never infer absence elsewhere."
    )


PREVIEW = "slack_preview_message"
THREAD = "slack_read_visible_thread"
THREAD_TITLE = os.environ.get("WAYDROID_SLACK_THREAD_TITLE", "").strip()
PREVIEWS = os.environ.get("WAYDROID_SLACK_PREVIEW") == "1"
if PREVIEWS:
    schemas[PREVIEW] = schemas[SEND]
    descriptions[PREVIEW] = (
        "Offline validation and display text. Does not open files, authorize, save a draft or submit."
    )
if THREAD_TITLE:
    schemas[THREAD] = schema(
        {
            key: {"type": "string", "pattern": r"\S", "maxLength": 200}
            for key in ("query", "author")
        },
        [],
    )
    descriptions[THREAD] = (
        "Current visible thread replies only. Exact display-author and literal text filters. Not full history or authenticated identity."
    )


def preview(args):
    req = normalize(SEND, args)
    parts = (
        parse(req["native"], req.get("bold_headings", False)) if "native" in req else []
    )
    return {
        "status": "ok",
        "scope": "offline_only",
        "channel_id": req["channel_id"],
        "thread_ts": req.get("thread_ts"),
        "text": req["text"],
        "files": req["files"],
        "reply_broadcast": req.get("reply_broadcast", False),
        "mentions": [target for kind, _, target in parts if kind == "mention"],
        "links": [target for kind, _, target in parts if kind == "link"],
        "headings": [title for kind, title, _ in parts if kind == "heading"],
    }


@app.list_tools()
async def tools():
    return [
        types.Tool(
            name=k,
            description=descriptions[k],
            inputSchema=v,
            annotations=types.ToolAnnotations(
                readOnlyHint=k in (HEALTH, READ, SEARCH, THREAD, PREVIEW),
                destructiveHint=k == EDIT,
                idempotentHint=k in (HEALTH, PREVIEW),
                openWorldHint=k not in (HEALTH, PREVIEW),
            ),
        )
        for k, v in schemas.items()
    ]


def normalize(name, args):
    if name == CHECK and isinstance(args, dict):
        name = (
            REACT
            if "emoji" in args
            else EDIT
            if "ts" in args or "edit_permalink" in args
            else SEND
        )
    if name not in schemas or not Draft202012Validator(schemas[name]).is_valid(args):
        raise ValueError("unsupported")
    if name == REACT:
        return {**args, "text": args["emoji"], "files": []}
    link = "edit_permalink" if name == EDIT else "permalink"
    key = "ts" if name == EDIT else "thread_ts"
    if link in args:
        match = re.fullmatch(
            r"https://([a-z0-9-]+(?:\.enterprise)?\.slack\.com)/archives/([CDG][A-Z0-9]{7,})/p([0-9]{10})([0-9]{6})(\?.*)?",
            args[link],
        )
        if not match:
            raise ValueError()
        host, cid, sec, sub, query = match.groups()
        stamp = sec + "." + sub
        if (
            cid != args["channel_id"]
            or args.get(key, stamp) != stamp
            or query not in (None, f"?thread_ts={stamp}&cid={cid}")
        ):
            raise ValueError()
        args = dict(args, **{key: stamp, "expected_host": host})
        del args[link]
    if args.get("reply_broadcast") and (
        name != SEND or not args.get("thread_ts") or args["channel_id"][0] not in "CG"
    ):
        raise ValueError("broadcast_requires_channel_thread")
    if name == EDIT and "ts" not in args:
        raise ValueError()
    if not args["message"].strip() or (
        not args.get("native")
        and re.search(r"[\x00-\x09\x0b-\x1f]|<[@!#]|@\w", args["message"])
    ):
        raise ValueError()
    if args.get("bold_headings") and not args.get("native"):
        raise ValueError()
    if args.get("native"):
        markup = args["message"]
        args = dict(
            args,
            native=markup,
            message="".join(
                x[1] for x in parse(markup, args.get("bold_headings", False))
            ),
        )
    return (
        {
            k: v
            for k, v in args.items()
            if k not in ("message", "reply_broadcast", "files")
        }
        | {"text": args["message"], "files": args.get("files", [])}
        | ({"reply_broadcast": True} if args.get("reply_broadcast") else {})
    )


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
    failure = "reconcile_unavailable" if name == CHECK else "not_submitted"
    if name == PREVIEW:
        if PREVIEWS:
            try:
                return preview(args)
            except (ValueError, KeyError, TypeError):
                pass
        return {"status": "unavailable", "reason": "disabled_or_invalid"}
    if name in (READ, SEARCH, THREAD):
        if name not in schemas or not Draft202012Validator(schemas[name]).is_valid(
            args
        ):
            return {"status": "unavailable", "reason": "disabled_or_invalid"}
        try:
            with locked(STATE):
                if name == THREAD:
                    return reader.read(
                        THREAD_TITLE,
                        args.get("query", ""),
                        thread=True,
                        author=args.get("author", ""),
                    )
                return reader.read(TITLE, args.get("query", ""))
        except Exception:  # noqa: BLE001 - never expose device output
            return {"status": "unavailable", "reason": "screen_unverified"}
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
        return {"status": failure, "reason": "invalid_request_or_grant"}
    if not grant:
        return {"status": failure, "reason": "approval_required"}
    profile = grant.get("profile") if isinstance(grant, dict) else None
    mode = profile.get("mode") if isinstance(profile, dict) else None
    if "expected_host" in req and (
        not isinstance(profile, dict) or profile.get("host") != req["expected_host"]
    ):
        return {"status": failure, "reason": "workspace_mismatch"}
    if mode not in ("self_dm", "channel"):
        return {"status": failure, "reason": "uncalibrated_target"}
    ui = SelfDM() if mode == "self_dm" else Channel()
    action = reconcile if name == CHECK else execute
    return action(req, grant, OUTBOX, STATE, ui)


@app.call_tool(validate_input=False)
async def call(name, arguments):
    context = app.request_context
    token = getattr(context.meta, "progressToken", None)
    job = asyncio.create_task(asyncio.to_thread(dispatch, name, arguments))
    tick = 0
    while token is not None and not (await asyncio.wait([job], timeout=10))[0]:
        tick += 10
        try:
            await context.session.send_progress_notification(
                token, tick, message="Processing; elapsed seconds"
            )
        except Exception:  # noqa: BLE001 - notification failures must never cause a new submission
            break
    result = await job
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(result))],
        structuredContent=result,
        isError=result["status"] not in ("reachable", "confirmed", "ok"),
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
        args=["-B", "-m", "waydroid_slack_mcp"],
        env={
            "WAYDROID_SLACK_GRANT": "",
            "WAYDROID_SLACK_VISIBLE_TITLE": TITLE,
            "WAYDROID_SLACK_THREAD_TITLE": THREAD_TITLE,
            "WAYDROID_SLACK_PREVIEW": "1" if PREVIEWS else "",
        },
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
    return {"tools": names, "write": "approval_required", "device": "not_checked"}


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
        help="Inspect executables without connecting to Android",
    )
    mode.add_argument(
        "--print-units",
        action="store_true",
        help="Print optional systemd user units as JSON",
    )
    mode.add_argument(
        "--preview",
        action="store_true",
        help="Validate a local request on stdin; never call Android",
    )
    mode.add_argument("--client-config", action="store_true")
    mode.add_argument(
        "--setup",
        action="store_true",
        help="Offline smoke test, dependency report and client config",
    )
    mode.add_argument(
        "--locate-anchor",
        action="store_true",
        help="Verify own channel post by timestamp; never compose",
    )
    mode.add_argument(
        "--calibrate-members",
        action="store_true",
        help="Probe handles in an exclusive private channel; may sync temporary drafts",
    )
    args = parser.parse_args()
    if args.setup:
        checks = asyncio.run(asyncio.wait_for(check(), timeout=20))
        args.client_config = True
    if args.locate_anchor or args.calibrate_members:
        ui = None
        reason = "invalid_profile"
        try:
            packet = json.load(sys.stdin)
            p = packet["profile"]
            if (
                p["mode"] != "channel"
                or p.get("auto_open") is not True
                or "anchor" in p
                or p.get("first_post")
            ):
                raise ValueError()
            if args.calibrate_members and (
                not p.get("private") or packet.get("allow_temporary_input") is not True
            ):
                raise ValueError()
            reason = "device_busy"
            with locked(STATE):
                reason = "device_unavailable"
                ui = Channel()
                ui.bind(
                    {"channel_id": p["channel_id"]},
                    p
                    | {
                        "repair_session": False,
                        "start_session": False,
                        "reconnect_serial": False,
                    },
                )
                if p.get("team"):
                    ui.ensure_target()
                reason = "keyboard_obstructed"
                ui.hide_keyboard()
                reason = "anchor_not_verified"
                ui.resolve_parent(history=True, current_only=args.calibrate_members)
                result = {
                    "channel_id": p["channel_id"],
                    "anchor_ts": p["anchor_ts"],
                    "permalink": ui.observed_url,
                }
                if args.calibrate_members:
                    reason = "candidate_unavailable_check_draft"
                    result["members"] = ui.calibrate(packet["handles"])
            print(json.dumps(result, ensure_ascii=False))
        except Exception:  # noqa: BLE001 — never print UI content
            issue = getattr(ui, "issue", None)
            if issue in (
                "target_not_verified",
                "parent_not_visible",
                "viewport_obstructed",
                "adb_unavailable",
                "adb_unauthorized",
                "android_locked_or_asleep",
                "slack_background",
                "waydroid_link_failed",
                "device_in_use",
            ):
                reason = issue
            sys.exit(json.dumps({"status": "unavailable", "reason": reason}))
        return
    if args.doctor:
        print(json.dumps(doctor(DEFAULT_CLI)))
        return
    if args.print_units:
        print(json.dumps(units()))
        return
    if args.client_config:
        root = Path(__file__).resolve().parents[2]
        if not (root / "uv.lock").is_file() or not (root / "pyproject.toml").is_file():
            parser.error("Run --client-config from a uv source checkout, not a wheel.")
        config = {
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
        }
        if args.setup:
            config = {"checks": checks, "host": doctor(DEFAULT_CLI), "client": config}
        print(json.dumps(config, indent=2))
        return
    if args.check:
        print(json.dumps(asyncio.run(asyncio.wait_for(check(), timeout=20))))
    elif args.digest or args.preview:
        try:
            packet = json.load(sys.stdin)
            if set(packet) != {"name", "arguments"} or packet["name"] not in (
                SEND,
                EDIT,
                REACT,
            ):
                raise ValueError()
            req = normalize(packet["name"], packet["arguments"])
            files = attachments(OUTBOX, req["files"])
            if args.preview:
                print(
                    json.dumps(
                        {
                            "request": req,
                            "bytes": {k: len(v) for k, v in files.items()},
                            "digest": digest(req, files),
                        },
                        ensure_ascii=False,
                    )
                )
            else:
                print(digest(req, files))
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


if __name__ == "__main__":
    main()
