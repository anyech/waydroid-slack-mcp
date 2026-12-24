"""Standalone local MCP; the client cannot issue its own approval."""

import argparse
import hashlib
import asyncio
import json
import logging
import os
import re
import stat
import shutil
import subprocess
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from . import reader, todo_actions as todo
from .pins import PinChannel
from .android import EmptySlackSurface, DEFAULT_CLI, Android, Channel, SelfDM
from .core import DumpFailure, inspect_channel_attempt, create_channel_once, DeviceBusy, attachments, digest, execute, locked, message_reference, reconcile
from .native_format import parse
from . import mutation, list_edit
from .runtime_support import doctor, units


def source_version():
    """Process-start source snapshot, independent of Git, profiles and state."""
    digest = hashlib.sha256()
    try:
        for name in "android core mutation native_format runtime_support server pins reader scheduling todos".split():
            data = Path(__file__).with_name(name + ".py").read_bytes()
            digest.update(hashlib.sha256(data).digest())
    except OSError:
        return None
    return "src-" + digest.hexdigest()[:20]


START_VERSION = source_version()
app = Server("waydroid-slack", version=START_VERSION or "source-unavailable")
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
    SEND: "Send once with operator approval. Optional native mentions, links, plain-text quote lines (> followed by a space) and up to four files. Never repeat unknown submissions.",
    CHECK: "Verify a previous request without submitting. May navigate and overwrite the clipboard.",
    EDIT: "Edit an approved own text post by timestamp or edit_permalink. Never retry unknown outcomes.",
    REACT: "Experimental: add an approved calibrated reaction once.",
}

CREATE_CHANNEL = "slack_create_channel"
CREATE_ENABLED = os.getenv("WAYDROID_SLACK_CREATE_CHANNEL") == "1"
CHECK_CHANNEL = "slack_check_channel_creation"
CREATE_CHANNEL_HOST = os.getenv("WAYDROID_SLACK_CREATE_CHANNEL_HOST", "").strip()
CHECK_CHANNEL_HOST = os.getenv("WAYDROID_SLACK_CHECK_CHANNEL_HOST", "").strip()
channel_request = schema({
        "workspace":{"type":"string","minLength":1},
        "name":{"type":"string","minLength":1,"maxLength":80},
        "is_private":{"type":"boolean"},
    }, ["workspace","name","is_private"])
if CHECK_CHANNEL_HOST:
    schemas[CHECK_CHANNEL] = channel_request
    descriptions[CHECK_CHANNEL] = (
        "Inspect an opened channel against the original pending creation request. "
        "Copies links; can verify private markers, not creation or public status. Never creates or retries.")
if CREATE_ENABLED:
    schemas[CREATE_CHANNEL] = channel_request
    descriptions[CREATE_CHANNEL] = (
        "Attempt channel creation once from the selected workspace, with separate approval. "
        "May select Private for a private request. Never switches to Public or invites users. Inspect unknown results; do not retry.")

MUTATIONS = os.getenv("WAYDROID_SLACK_MUTATIONS") == "1"
plain_edit_schema = schemas[EDIT]
if MUTATIONS:
    schemas[EDIT] = schema(dict(plain_edit_schema["properties"]), ["channel_id"])
    target = {"channel_id":common["channel_id"], "ts":TS, "thread_ts":TS,
              "expected_text":common["message"],
              "attachment_names":{"type":"array","maxItems":4,"uniqueItems":True,
                  "items":{"type":"string","pattern":mutation.FILE}}}
    required = ["channel_id","ts","expected_text","attachment_names"]
    changes = {"type":"array","minItems":1,"maxItems":20,
               "items":schema({"old":common["message"],"new":common["message"]},["old","new"])}
    patch_schema = schema(dict(target,replacements=changes),required+["replacements"])
    schemas[EDIT]["properties"].update(patch_schema["properties"])
    schemas[EDIT]["required"] = ["channel_id"]
    schemas[mutation.DELETE] = schema(dict(target,delete_filename={"type":"string"},
        delete_file_id={"type":"string","pattern":"^F[A-Z0-9]{7,}$"},
        delete_slack_file={"type":"boolean","const":True}),required+["delete_filename","delete_slack_file"])
    schemas[CHECK]["properties"].update(schemas[mutation.DELETE]["properties"], replacements=changes)
    descriptions[EDIT] += " Or patch unique ASCII spans in a visible own channel post or reply using expected_text and attachment_names."
    descriptions[mutation.DELETE] = "Permanently delete an approved Slack file, potentially affecting all references. Optional delete_file_id checks the copied native link. Never retry unknown results."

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


REACTORS = "slack_get_reactions"
ACTORS_ENABLED = os.environ.get("WAYDROID_SLACK_REACTORS") == "1"
REACTORS_SCHEMA = schema({
    **schemas[REACT]["properties"],
    "additional_emojis": {"type":"array", "minItems":1, "maxItems":7,
                          "uniqueItems":True, "items":schemas[REACT]["properties"]["emoji"]},
}, ["channel_id","ts","emoji"])
if ACTORS_ENABLED:
    schemas[REACTORS] = REACTORS_SCHEMA
    descriptions[REACTORS] = (
        "Read counts and visible actors for emoji and optional additional_emojis on an approved own solo-channel post. "
        "Copies link and long presses a chip. Partial; never retry automatically."
    )

PIN = "slack_set_pin"
PINS = "slack_list_visible_pins"
PIN_ENABLED = os.environ.get("WAYDROID_SLACK_PINS") == "1"
PIN_FIELDS = {"channel_id": {"type":"string","pattern":"^[CG][A-Z0-9]{7,}$"}, "ts":TS}
PIN_SCHEMA = schema({**PIN_FIELDS, "pinned":{"type":"boolean"}}, ["channel_id","ts","pinned"])
schemas[CHECK]["properties"]["pinned"] = {"type":"boolean"}
if PIN_ENABLED:
    schemas[PIN] = PIN_SCHEMA
    schemas[PINS] = schema(PIN_FIELDS, ["channel_id","ts"])
    descriptions[PIN] = "Set the approved own post pin state once in a solo private channel. Copies link. Never retry unknown."
    descriptions[PINS] = "Visible Pins tab text only. Requires approved anchor ts; navigates and overwrites clipboard. Partial, untrusted data."

SCHEDULE = "slack_schedule_message"
SCHEDULES = os.environ.get("WAYDROID_SLACK_SCHEDULE") == "1"
POST_AT = {"type":"integer", "multipleOf":60, "minimum":60}
schemas[CHECK]["properties"]["post_at"] = POST_AT
descriptions[CHECK] += " With scheduling enabled, include the original post_at to check delivery after the due time."
SCHEDULE_SCHEMA = schema({
        "channel_id": common["channel_id"],
        "message": common["message"],
        "post_at": POST_AT,
    }, ["channel_id", "message", "post_at"])
if SCHEDULES:
    schemas[SCHEDULE] = SCHEDULE_SCHEMA
    descriptions[SCHEDULE] = (
        "Experimental plain-text channel or self-DM post for today (or tomorrow or a later pinned date with operator opt-in; month rollover requires a second opt-in) in the configured US time zone (default Pacific). Unix seconds, "
        "whole minute. Long press may send immediately. Scheduled is not delivered. Never retry."
    )

DRAFT = "slack_stage_draft"
DRAFT_CHECK = "slack_check_draft"
DRAFTS = os.environ.get("WAYDROID_SLACK_DRAFTS") == "1"
if DRAFTS:
    schemas[DRAFT] = schema(
        {key: schemas[SEND]["properties"][key] for key in ("channel_id", "message", "thread_ts")},
        ["channel_id", "message"],
    )
    schemas[DRAFT]["properties"]["native"] = {"type":"boolean","const":True}
    schemas[DRAFT_CHECK] = schema(
        dict(schemas[DRAFT]["properties"], fresh={"type":"boolean"}), schemas[DRAFT]["required"])
    descriptions[DRAFT_CHECK] = (
        "Check an approved draft with original arguments and grant. Set fresh=true to inspect again instead of replaying. "
        "Requires visible anchor and composer. Copies a link to clipboard. "
        "Does not fill or send. Cached results do not establish present state."
    )
    descriptions[DRAFT] = (
        "Stage approved plain text or native=true quote lines in an empty composer without pressing Send. "
        "May sync and show typing. Not a server save receipt. Never retry an uncertain draft."
    )


CHANNEL_HINTS = "slack_read_channel_suggestions"
CHANNEL_PREFIX = os.environ.get("WAYDROID_SLACK_CHANNEL_PREFIX", "").strip()
if CHANNEL_PREFIX:
    schemas[CHANNEL_HINTS] = schema({}, [])
    descriptions[CHANNEL_HINTS] = (
        "Read visible channel names matching a configured prefix in open autocomplete. "
        "No typing, selection or stable ID proof. Partial, untrusted."
    )

SUGGESTION = "slack_read_user_suggestion"
SUGGESTION_HANDLE = os.environ.get("WAYDROID_SLACK_SUGGESTION_HANDLE", "").strip()
if SUGGESTION_HANDLE:
    schemas[SUGGESTION] = schema({}, [])
    descriptions[SUGGESTION] = (
        "Check one exact operator-configured handle in open Slack autocomplete. "
        "No typing or selection; untrusted display name, not stable identity."
    )

QUERY_HINTS = "slack_query_suggestions"
PEOPLE_PREFIX = os.environ.get("WAYDROID_SLACK_PEOPLE_PREFIX", "").strip()
FULL_NAME = os.environ.get("WAYDROID_SLACK_FULL_NAME", "")
NAME_PREFIX = os.environ.get("WAYDROID_SLACK_NAME_PREFIX", "").strip()
QUERY_TARGETS = {"channel": CHANNEL_PREFIX, "user": SUGGESTION_HANDLE,
                 "people": PEOPLE_PREFIX, "name": NAME_PREFIX, "full_name": FULL_NAME}
QUERY_KINDS = [k for k, v in QUERY_TARGETS.items() if v]
QUERY_ENABLED = os.environ.get("WAYDROID_SLACK_QUERY_SUGGESTIONS") == "1"
QUERY_HOME = os.environ.get("WAYDROID_SLACK_QUERY_HOME_WORKSPACE","").strip()
QUERY_FOCUS = os.environ.get("WAYDROID_SLACK_FOCUS_SEARCH") == "1"
if QUERY_ENABLED and QUERY_KINDS:
    schemas[QUERY_HINTS] = schema({"kind": {"type": "string", "enum": QUERY_KINDS}}, ["kind"])
    descriptions[QUERY_HINTS] = (
        "Type the configured handle, full name, name token, people prefix or channel prefix in an empty focused Slack search box, "
        "read visible suggestions, then clear the same query. May affect search history. "
        "No submission or selection. Partial, untrusted; not identity proof."
    )

    if QUERY_HOME:
        schemas[QUERY_HINTS]["properties"]["from_home"] = {"type":"boolean"}
        descriptions[QUERY_HINTS] += " from_home=true opens Search on the configured Home workspace and returns after a verified query."
    if QUERY_FOCUS:
        schemas[QUERY_HINTS]["properties"]["focus"] = {"type": "boolean"}
        descriptions[QUERY_HINTS] += " focus=true may tap an empty Search landing field once."

EMOJI_DIRECTORY = "slack_list_visible_custom_emoji"
EMOJI_ENABLED = os.environ.get("WAYDROID_SLACK_CUSTOM_EMOJI") == "1"
EMOJI_EXPAND = os.environ.get("WAYDROID_SLACK_EXPAND_EMOJI") == "1"
EMOJI_SCROLL = os.environ.get("WAYDROID_SLACK_SCROLL_EMOJI") == "1"
if EMOJI_ENABLED:
    schemas[EMOJI_DIRECTORY] = schema({}, [])
    descriptions[EMOJI_DIRECTORY] = (
        "Read visible image labels from the already open Custom emoji category. "
        "Partial and untrusted; may include packs. Not shortcodes or IDs. No selection."
    )

    if EMOJI_SCROLL:
        schemas[EMOJI_DIRECTORY]["properties"]["pages"] = {"type": "integer", "minimum": 1, "maximum": 8}
        schemas[EMOJI_DIRECTORY]["properties"]["cursor"] = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
        descriptions[EMOJI_DIRECTORY] += " Resume with pages and cursor on the unchanged sheet, without expand. pages scrolls an expanded Custom sheet, preserving overlaps."
    if EMOJI_EXPAND:
        schemas[EMOJI_DIRECTORY]["properties"]["expand"] = {"type": "boolean"}
        descriptions[EMOJI_DIRECTORY] += " expand=true may expand the sheet and leave it open."

LIST_READ = "slack_read_visible_list"
LIST_TITLE = os.environ.get("WAYDROID_SLACK_LIST_TITLE", "")
LIST_EDIT = "slack_rename_list_item"
LIST_EDIT_SCHEMA = schema({"position": {"type": "integer", "minimum": 1},
                           "total": {"type": "integer", "minimum": 1},
                           "old": {"type": "string"}, "new": {"type": "string"}},
                          ["position", "total", "old", "new"])
LIST_WRITE = os.getenv("WAYDROID_SLACK_LIST_RENAME") == "1"
if LIST_TITLE.strip() and LIST_WRITE:
    schemas[LIST_EDIT] = LIST_EDIT_SCHEMA
    descriptions[LIST_EDIT] = "Append an ASCII suffix or replace the last character to an operator-opened List item name. Requires separate expiring approval. No stable ID check."
LIST_DETAIL = os.getenv("WAYDROID_SLACK_LIST_DETAIL") == "1"
LIST_NAV = os.environ.get("WAYDROID_SLACK_LIST_FROM_FILES") == "1"
if LIST_TITLE.strip():
    schemas[LIST_READ] = schema({}, [])
    descriptions[LIST_READ] = "Read visible names on an open, title-matched default List. Not stable identity. Empty may be a placeholder."

    if LIST_DETAIL:
        schemas[LIST_READ]["properties"]["verify_item"] = schema({
            "position": {"type":"integer", "minimum":1},
            "total": {"type":"integer", "minimum":1},
            "name": {"type":"string", "pattern":"^[A-Za-z0-9_-]{1,80}$"}},
            ["position","total","name"])
        descriptions[LIST_READ] += " verify_item opens a unique named row, checks its position and returns."
    if LIST_NAV:
        schemas[LIST_READ]["properties"]["from_files"] = {"type": "boolean"}
        descriptions[LIST_READ] += " from_files=true opens one visible recent List then returns to Files."

TODO_TITLE = os.getenv("WAYDROID_SLACK_TODO_TITLE", "")
TODO_WRITE = os.getenv("WAYDROID_SLACK_TODO_WRITE") == "1"
if re.fullmatch(r"[A-Za-z0-9_-]{8,80}", TODO_TITLE):
    for op in (todo.READ, *(todo.writes if TODO_WRITE else ())):
        schemas[op] = todo.schemas[op]
        descriptions[op] = {
            todo.READ: "Check one visible configured custom to-do. Title match only.",
            todo.CREATE: "Submit a prefilled custom to-do with approved local date, time and timezone.",
            todo.CLEAR: "Clear the configured visible to-do's reminder, not the task.",
            todo.COMPLETE: "Complete the configured visible reminder-free to-do and inspect Completed."
        }[op]

TODO_SUMMARY = "slack_read_todo_summary"
TODO_ENABLED = os.environ.get("WAYDROID_SLACK_TODO_SUMMARY") == "1"
if TODO_ENABLED:
    schemas[TODO_SUMMARY] = schema({}, [])
    descriptions[TODO_SUMMARY] = (
        "Read the Added by you tab count and visible file card count on the open To-dos screen. "
        "No task content, scrolling, clicks or completeness guarantee.")

HOME_CHANNELS = "slack_list_visible_home_channels"
HOME_WORKSPACE = os.environ.get("WAYDROID_SLACK_HOME_WORKSPACE", "").strip()
HOME_SCROLL = os.environ.get("WAYDROID_SLACK_SCAN_HOME") == "1"
if HOME_WORKSPACE:
    schemas[HOME_CHANNELS] = schema({}, [])
    descriptions[HOME_CHANNELS] = (
        "List visible private unread channel labels on the matching English Home screen. "
        "No navigation. Partial, untrusted; not IDs or proof of membership."
    )

    if HOME_SCROLL:
        schemas[HOME_CHANNELS]["properties"]["pages"] = {"type":"integer","minimum":1,"maximum":8}
        descriptions[HOME_CHANNELS] += " pages>1 scrolls Home; overlapping names are retained."

PROFILE = "slack_read_visible_profile"
PROFILE_EMAIL_PIN = os.environ.get("WAYDROID_SLACK_PROFILE_EMAIL_SHA256")
PROFILE_HOME = os.environ.get("WAYDROID_SLACK_PROFILE_HOME", "").strip()
PROFILE_NAME = os.environ.get("WAYDROID_SLACK_PROFILE_NAME", "").strip()
if PROFILE_NAME:
    schemas[PROFILE] = schema({}, [])
    descriptions[PROFILE] = (
        "Read name, visible title and presence from an already open English Profile header. "
        "Untrusted, partial; display name only, not proof of user ID or workspace."
    )

    if PROFILE_EMAIL_PIN is not None:
        descriptions[PROFILE] += " Requires exact configured Work email digest. May scroll on Home navigation. Never returns the address."
    if PROFILE_HOME:
        schemas[PROFILE]["properties"]["from_home"] = {"type":"boolean"}
        descriptions[PROFILE] += " from_home=true opens the configured own profile and returns to Home on success."

DETAILS = "slack_read_channel_details"
DETAILS_PROFILE = os.environ.get("WAYDROID_SLACK_DETAILS_PROFILE", "").strip()
DETAILS_LINK = os.environ.get("WAYDROID_SLACK_DETAILS_LINK", "").strip()
DISCOVER_HOST = os.environ.get("WAYDROID_SLACK_DISCOVER_HOST", "").strip()
DETAILS_SEARCH = os.environ.get("WAYDROID_SLACK_NAVIGATE_CHANNEL", "")
if DETAILS_PROFILE:
    schemas[DETAILS] = schema({}, [])
    descriptions[DETAILS] = (
        "Read the open Settings & details screen matching configured display names. "
        "Partial, untrusted channel description, not stable workspace or channel IDs."
    )

    if DETAILS_LINK:
        descriptions[DETAILS] = (
            "Start on the channel panel. Copies the channel link over the Android clipboard, "
            "checks the configured URL and opens Settings & details. Partial, untrusted fields."
        )

    elif DISCOVER_HOST:
        descriptions[DETAILS] = (
            "From the open channel panel, copy its link twice on the configured host, "
            "then check channel and workspace names. Changes clipboard and view. Not authorization."
        )

    if DETAILS_LINK or DISCOVER_HOST:
        schemas[DETAILS]["properties"]["from_channel"] = {"type": "boolean"}
        descriptions[DETAILS] += " from_channel=true starts on an empty channel composer page and returns to Messages on success."

    if ((DETAILS_LINK and DETAILS_SEARCH in ("1", "discover"))
            or (DISCOVER_HOST and DETAILS_SEARCH == "discover")):
        schemas[DETAILS]["properties"]["from_search"] = {"type": "boolean"}
        descriptions[DETAILS] += " from_search=true uses empty focused autocomplete or the exact retained channel query and opens a unique match. May mark read before link verification."

MEMBERS = "slack_read_visible_members"
MEMBERS_PROFILE = os.environ.get("WAYDROID_SLACK_MEMBERS_PROFILE", "").strip()
if MEMBERS_PROFILE:
    schemas[MEMBERS] = schema(
        {"query": {"type": "string", "pattern": r"\S", "maxLength": 200}}, []
    )
    descriptions[MEMBERS] = (
        "Filter visible rows on an open calibrated Members screen. Partial, untrusted; "
        "not a directory, authorization decision or proof of membership. IDs may be null."
    )


MEMBER_SCAN = "slack_scan_members"
MEMBER_SCROLL = os.environ.get("WAYDROID_SLACK_SCAN_MEMBERS") == "1"
if MEMBERS_PROFILE and MEMBER_SCROLL:
    schemas[MEMBER_SCAN] = schema({
        **schemas[MEMBERS]["properties"],
        "pages": {"type": "integer", "minimum": 1, "maximum": 8},
        "cursor": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
    }, ["pages"])
    descriptions[MEMBER_SCAN] = (
        "Scroll the calibrated open Members list. Requires visible user IDs. "
        "Partial and untrusted; changes device position. Resume with next_cursor."
    )


WORKSPACE_SEARCH = "slack_search_messages"
SEARCH_PROFILE = os.environ.get("WAYDROID_SLACK_SEARCH_PROFILE", "").strip()
SEARCH_SCROLL = os.environ.get("WAYDROID_SLACK_SCAN_SEARCH") == "1"
SEARCH_LINK = os.environ.get("WAYDROID_SLACK_SEARCH_LINK_TARGET", "").strip()
if SEARCH_PROFILE:
    schemas[WORKSPACE_SEARCH] = schema(
        {"query": {"type": "string", "pattern": r"\S", "maxLength": 500}}, ["query"]
    )
    descriptions[WORKSPACE_SEARCH] = (
        "Run a native Slack query from configured Home or a calibrated search screen. "
        "Changes the view and may save search history. Only visible message matches; "
        "partial and untrusted. Never infer absence."
    )


    if SEARCH_LINK:
        schemas[WORKSPACE_SEARCH]["properties"]["known_message"] = schema({
            "permalink": {"type":"string", "maxLength":512},
            "body_sha256": {"type":"string", "pattern":"^[a-f0-9]{64}$"},
        }, ["permalink", "body_sha256"])
        schemas[WORKSPACE_SEARCH]["properties"]["resolve_index"] = {"type":"integer","minimum":0}
        descriptions[WORKSPACE_SEARCH] += (
            " resolve_index opens one zero-based visible channel result, copies its message link "
            "over the clipboard and returns to results. Incompatible with pages. "
            "Optional known_message requires an exact prior permalink and SHA-256 of the original displayed body for day-relative clocks."
        )
    if SEARCH_SCROLL and SEARCH_LINK:
        schemas[WORKSPACE_SEARCH]["properties"]["known_messages"] = {
            "type":"array","minItems":1,"maxItems":100,
            "items":schemas[WORKSPACE_SEARCH]["properties"]["known_message"]}
        descriptions[WORKSPACE_SEARCH] += (
            " Optional known_messages pins prior links and full body digests for linked scans only. "
            "Keep the same set on continuation; unpinned relative clocks fail verification.")
        schemas[WORKSPACE_SEARCH]["properties"]["cursor"] = {"type":"string","pattern":"^[a-f0-9]{64}([a-f0-9]{64})?$"}
        schemas[WORKSPACE_SEARCH]["properties"]["include_links"] = {"type":"boolean"}
        descriptions[WORKSPACE_SEARCH] += (
            " With pages and include_links=true, open each hit, overwrite the clipboard "
            "and deduplicate by verified channel timestamp instead. Resume with cursor=next_cursor on the unchanged last screen."
        )
    if SEARCH_SCROLL:
        schemas[WORKSPACE_SEARCH]["properties"]["pages"] = {"type":"integer","minimum":1,"maximum":8}
        descriptions[WORKSPACE_SEARCH] += (
            " With pages, only scroll existing channel-scoped results for the same query. "
            "By default returns overlapping pages; never resubmits. A link lookup can scroll past a tall adjacent post."
        )

FILE_COUNT = "slack_search_file_count"
FILE_CHANNEL = os.environ.get("WAYDROID_SLACK_FILE_COUNT_CHANNEL", "").strip()
if FILE_CHANNEL:
    schemas[FILE_COUNT] = schema({"query": {"type":"string","pattern":r"\S","maxLength":500}}, ["query"])
    descriptions[FILE_COUNT] = (
        "Read the displayed count on the already selected Files tab for the configured channel "
        "and query. Does not submit, list or download files. A partial UI observation only."
    )

FILE_RESULTS = "slack_read_visible_files"
FILE_RESULTS_CHANNEL = os.environ.get("WAYDROID_SLACK_FILE_RESULTS_CHANNEL", "").strip()
FILE_SCROLL = os.environ.get("WAYDROID_SLACK_SCAN_FILES") == "1"
if FILE_RESULTS_CHANNEL:
    schemas[FILE_RESULTS] = schema({"query": {"type":"string","pattern":r"\S","maxLength":500}}, ["query"])
    descriptions[FILE_RESULTS] = (
        "Read visible recent file names, author labels and relative dates on an existing "
        "channel-scoped Files results screen. Partial, untrusted, not IDs."
    )

    if FILE_SCROLL:
        schemas[FILE_RESULTS]["properties"]["pages"] = {"type":"integer","minimum":1,"maximum":8}
        descriptions[FILE_RESULTS] += " Optional pages scrolls the file list. Overlapping rows are retained."

CANVAS = "slack_read_visible_canvas"
CANVAS_EDIT = "slack_replace_canvas_text"
CANVAS_CHECK = "slack_check_canvas_text"
CANVAS_PIN = os.environ.get("WAYDROID_SLACK_CANVAS_SHA256", "").strip()
if re.fullmatch(r"[0-9a-f]{64}", CANVAS_PIN):
    schemas[CANVAS] = schema({"markdown_snapshot": {"type": "boolean"}, "diagnose_blank": {"type": "boolean"}}, [])
    descriptions[CANVAS] = (
        "Read untrusted editor text from the operator-pinned canvas. May include off-screen lines; not a complete export. "
        "Opens the actions menu and overwrites the Android clipboard. diagnose_blank verifies the link even on blank editors. Optional markdown_snapshot embeds literal text in a Markdown code block, not native formatting."
    )

    if DETAILS_PROFILE and DETAILS_LINK and os.environ.get("WAYDROID_SLACK_CANVAS_FROM_CHANNEL") == "1":
        schemas[CANVAS]["properties"]["from_channel"] = {"type": "boolean"}
        descriptions[CANVAS] += " from_channel=true opens an existing pinned canvas from Messages and leaves it open."

    canvas_request = schema({
            "expected_sha256": {"type":"string","pattern":"^[0-9a-f]{64}$"},
            "text": {"type":"string","minLength":1,"maxLength":5000},
    }, ["expected_sha256","text"])
    if os.environ.get("WAYDROID_SLACK_CANVAS_CHECK") == "1":
        schemas[CANVAS_CHECK] = schema(
            dict(canvas_request["properties"], fresh={"type":"boolean"}), canvas_request["required"])
        descriptions[CANVAS_CHECK] = (
            "Check a pending canvas replacement with the original arguments and grant. "
            "May overwrite clipboard. Never fills text. Editor evidence only; fresh=true rechecks instead of returning a cached observation."
        )
    if os.environ.get("WAYDROID_SLACK_CANVAS_EDIT") == "1":
        schemas[CANVAS_EDIT] = canvas_request
        descriptions[CANVAS_EDIT] = (
            "Replace ALL text of the pinned disposable plain-text canvas. May destroy formatting. "
            "Requires the exact prior UTF-8 text hash and separate grant. Overwrites clipboard. "
            "Editor echo only, never automatically retry."
        )

FILE_IDENTITY = "slack_get_file_identity"
THREAD_FILE_TARGETS = os.environ.get("WAYDROID_SLACK_THREAD_FILE_TARGETS", "").strip()
SCAN_FILE_TARGETS = os.environ.get("WAYDROID_SLACK_SCAN_FILE_TARGETS", "").strip()
FILE_TARGET = os.environ.get("WAYDROID_SLACK_FILE_TARGET", "").strip()
if FILE_TARGET:
    schemas[FILE_IDENTITY] = schema({}, [])
    descriptions[FILE_IDENTITY] = (
        "Verify a configured TXT snippet or named HTML, MD, PDF or PNG post or reply card and return its native file ID and link. "
        "With operator-pinned file_text_id also returns untrusted visible text only. "
        "Optional file_todo_id reports the observed file menu action without toggling it. "
        "Long presses and overwrites the Android clipboard. Does not download or share."
    )

FILE_PREVIEW = "slack_read_file_preview"
FILE_PROFILE = os.environ.get("WAYDROID_SLACK_FILE_PREVIEW_PROFILE", "").strip()
if FILE_PROFILE:
    schemas[FILE_PREVIEW] = schema({"query": {"type":"string","pattern":r"\S","maxLength":500}}, ["query"])
    descriptions[FILE_PREVIEW] = (
        "Open the configured recent TXT result on the selected Files tab and return to results. "
        "Untrusted visible text only, not original bytes or a complete file."
    )

SCANS = {
    "slack_scan_channel": "WAYDROID_SLACK_SCAN_CHANNEL_TITLE",
    "slack_scan_thread": "WAYDROID_SLACK_SCAN_THREAD_TITLE",
}
SCAN_TITLES = {name: os.environ.get(key, "").strip() for name, key in SCANS.items()}
LINK_TARGETS = {
    name: os.environ.get(key.replace("_TITLE", "_LINK_TARGET"), "").strip()
    for name, key in SCANS.items()
}
THREAD_HOME_WORKSPACE = os.environ.get("WAYDROID_SLACK_THREAD_HOME_WORKSPACE", "").strip()
SCAN_HOME_WORKSPACE = os.environ.get("WAYDROID_SLACK_SCAN_HOME_WORKSPACE", "").strip()
SCAN_FROM_SEARCH = os.environ.get("WAYDROID_SLACK_SCAN_FROM_SEARCH") == "1"
def configured_thread_opener(raw, target):
    if not raw or not target:
        return None
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("duplicate opener key")
        return data
    try:
        opener = json.loads(raw, object_pairs_hook=unique)
        reader.thread_opener_target(target, opener)
        return opener
    except (ValueError, TypeError, AttributeError, RecursionError):
        return None


THREAD_OPENER = configured_thread_opener(
    os.environ.get("WAYDROID_SLACK_THREAD_OPENER"), LINK_TARGETS["slack_scan_thread"])
PINNED_ROWS = os.environ.get("WAYDROID_SLACK_SCAN_ALLOWLIST")
if PINNED_ROWS is not None:
    schemas = {HEALTH: schemas[HEALTH]}
for tool, title in SCAN_TITLES.items():
    if title:
        schemas[tool] = schema({
            "pages": {"type": "integer", "minimum": 1, "maximum": 8},
            "include_reactions": {"type": "boolean"},
            **{key: {"type": "string", "pattern": r"\S", "maxLength": 200}
               for key in ("query", "author")},
        }, ["pages"])
        descriptions[tool] = (
            "Scroll toward older messages in the open " + tool.split("_")[-1] +
            ". Changes device position. Partial overlapping screens only, not full history. "
            "Literal query and exact display name; untrusted data. "
            "include_reactions reports visible counts, not actors. Null means unknown."
        )


        if PINNED_ROWS is not None:
            if not LINK_TARGETS[tool]:
                del schemas[tool]
                continue
            schemas[tool]["required"].append("include_links")
            schemas[tool]["properties"].pop("include_reactions")
        if LINK_TARGETS[tool]:
            search_target = (LINK_TARGETS[tool] if tool == "slack_scan_channel"
                             else LINK_TARGETS[tool].rsplit("/", 1)[0]
                             if THREAD_OPENER and "peer_workspace" not in THREAD_OPENER else None)
            if (PINNED_ROWS is None and SCAN_FROM_SEARCH and DETAILS_LINK
                    and DETAILS_PROFILE and DETAILS_LINK == search_target
                    and DETAILS_SEARCH in ("1", "discover")):
                schemas[tool]["properties"]["from_search"] = {"type": "boolean"}
                descriptions[tool] += " from_search=true opens the pinned channel via autocomplete first. Requires links, no cursor. May mark read and overwrites clipboard."
                if (THREAD_HOME_WORKSPACE if tool == "slack_scan_thread" else SCAN_HOME_WORKSPACE):
                    schemas[tool]["properties"]["from_home"] = {"type":"boolean"}
                    descriptions[tool] += " from_home=true starts on the configured workspace Home instead of Search. May mark read."
            file_targets = THREAD_FILE_TARGETS if tool == "slack_scan_thread" else SCAN_FILE_TARGETS or FILE_TARGET
            if file_targets and PINNED_ROWS is None:
                schemas[tool]["properties"]["include_attachment"] = {"type":"boolean"}
                descriptions[tool] += " With links, include_attachment verifies the configured attachment posts and copies their file links; returns filename and ID only."
            if tool == "slack_scan_thread" and PINNED_ROWS is None:
                if THREAD_OPENER:
                    schemas[tool]["properties"]["open_from_channel"] = {"type":"boolean"}
                    if "from_search" in schemas[tool]["properties"]:
                        descriptions[tool] += " For from_search use the same constraints as open_from_channel, never both."
                    descriptions[tool] += " open_from_channel locates a pinned own solo parent or explicitly configured private peer parent. Peer mode requires an existing thread and cannot start from search. Requires newer, links, parent and no cursor."
                schemas[tool]["properties"]["pages"]["maximum"] = 16
                descriptions[tool] += " Only verified newer scans accept 9–16 screens; these can pause at the displayed reply count."
                schemas[tool]["properties"]["include_parent"] = {"type":"boolean"}
                schemas[tool]["properties"]["direction"] = {"type":"string","enum":["older","newer"]}
                descriptions[tool] += " Use direction=newer with include_parent and include_links to scan from the root toward replies."
                descriptions[tool] += " With include_links, include_parent returns the verified matching root separately if reached."
            schemas[tool]["properties"].update({
                "include_links": {"type": "boolean"},
                "oldest": TS, "latest": TS, "inclusive": {"type": "boolean"},
                "cursor": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
            })
            descriptions[tool] += (
                " With links, optional oldest/latest Slack timestamps are exclusive unless inclusive=true."
                " Linked results include chronological_index: oldest-first [page,row] offsets (zero-based). Resume with next_cursor on the unchanged last screen. Gaps remain possible."
            )
            descriptions[tool] += " include_links=true long-presses rows and overwrites the Android clipboard."


            if PINNED_ROWS is not None:
                schemas[tool]["properties"]["include_links"]["const"] = True
                descriptions[tool] = (
                    "Search operator-allowlisted messages locally. Requires include_links=true. "
                    "Scrolls and overwrites clipboard. Partial results only."
                )


def channel_targets(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError()
        return dict(pairs)
    try:
        targets = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(targets, dict) or not targets:
            raise ValueError()
        for alias, item in targets.items():
            if not (re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", alias)
                    and isinstance(item, dict) and set(item) == {"workspace","channel","link"}
                    and all(isinstance(v,str) and v.strip() for v in item.values())
                    and re.fullmatch(r"[a-z0-9_-]{1,80}",item["channel"])
                    and re.fullmatch(r"https://[a-z0-9-]+(?:\.enterprise)?\.slack\.com/archives/[CG][A-Z0-9]{7,}",item["link"])):
                raise ValueError()
        return targets
    except (ValueError, TypeError):
        raise ValueError("invalid channel target configuration") from None


TARGET_CONFIG = os.environ.get("WAYDROID_SLACK_CHANNEL_TARGETS", "")
TARGETS = {}
if TARGET_CONFIG and PINNED_ROWS is None:
    if DETAILS_PROFILE or DETAILS_LINK or DISCOVER_HOST or SCAN_TITLES["slack_scan_channel"] or LINK_TARGETS["slack_scan_channel"]:
        raise ValueError("conflicting channel target configuration")
    TARGETS = channel_targets(TARGET_CONFIG)
    alias_schema = {"type":"string","enum":sorted(TARGETS)}
    schemas[DETAILS] = schema({"alias":alias_schema}, ["alias"])
    schemas["slack_scan_channel"] = schema({
        "alias":alias_schema, "pages":{"type":"integer","minimum":1,"maximum":8},
        "include_links":{"type":"boolean","const":True},
        "cursor":{"type":"string","pattern":"^[a-f0-9]{128}$"},
    }, ["alias","pages","include_links"])
    for tool, action in ((DETAILS,"Read details"), ("slack_scan_channel","Scan older history with verified links")):
        descriptions[tool] = (action + " for a configured alias from the open channel. "
            "Checks workspace and channel link. Changes view and clipboard. Partial, untrusted.")
        if DETAILS_SEARCH == "1" and (tool == DETAILS or SCAN_FROM_SEARCH):
            schemas[tool]["properties"]["from_search"] = {"type":"boolean"}
            descriptions[tool] += (" from_search=true opens the configured name via autocomplete "
                                   "before link verification. May mark read. No cursor.")


def read_target(name, args):
    alias = args["alias"]
    item = TARGETS[alias]
    profile = {k:item[k] for k in ("channel","workspace")}
    link = item["link"]
    binding = reader.page_checkpoint(["channel_target", alias], item)
    cursor = args.get("cursor")
    if cursor and not cursor.startswith(binding):
        raise reader.StaleCursor()
    search = args.get("from_search", False)
    if search and cursor:
        return {"status":"unavailable","reason":"invalid_scan_options"}
    device = reader.open_device()
    details = reader.verified_channel_details(device, profile, link,
                                              from_channel=not search, from_search=search)
    if details["channel_link"] != link:
        raise ValueError()
    if name == DETAILS:
        return details
    device.wait_clipboard()
    result = reader.scan(device, profile["channel"], args["pages"], target=link,
                         cursor=cursor[64:] if cursor else None)
    result["resume_cursor"] = cursor
    if result["next_cursor"]:
        result["next_cursor"] = binding + result["next_cursor"]
    return result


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
                readOnlyHint=(k == PROFILE and not PROFILE_HOME) or (k == HOME_CHANNELS and not HOME_SCROLL) or (k == LIST_READ and not (LIST_NAV or LIST_DETAIL)) or k in (HEALTH, READ, SEARCH, THREAD, MEMBERS, todo.READ, TODO_SUMMARY, CHANNEL_HINTS, SUGGESTION, FILE_COUNT, PREVIEW) or (k == EMOJI_DIRECTORY and not (EMOJI_EXPAND or EMOJI_SCROLL)) or (k == FILE_RESULTS and not FILE_SCROLL) or (k == DETAILS and not (DETAILS_LINK or DISCOVER_HOST or TARGETS)),
                destructiveHint=k in (*todo.writes, LIST_EDIT, CREATE_CHANNEL, EDIT, PIN, CANVAS_EDIT, mutation.DELETE),
                idempotentHint=k in (HEALTH, PREVIEW),
                openWorldHint=k not in (HEALTH, PREVIEW),
            ),
        )
        for k, v in schemas.items()
    ]


def normalize(name, args):
    if name in todo.writes:
        if name not in schemas or not Draft202012Validator(todo.schemas[name]).is_valid(args):
            raise ValueError()
        return dict(operation=name, title=TODO_TITLE, files=[], **args)

    if name == LIST_EDIT:
        if name not in schemas or not Draft202012Validator(LIST_EDIT_SCHEMA).is_valid(args):
            raise ValueError()
        old, new = args["old"], args["new"]
        replace_last = len(old) == len(new) > 1 and old[:-1] == new[:-1]
        if (not all(re.fullmatch("[A-Za-z0-9_-]{1,80}", v) for v in (old,new)) or old == new
                or not (new.startswith(old) or replace_last) or args["position"] > args["total"]
                or any(type(args[k]) is not int for k in ("position", "total"))):
            raise ValueError()
        return dict(operation="rename_list_item", title=LIST_TITLE, files=[], **args)

    if name in (CREATE_CHANNEL, CHECK_CHANNEL):
        if name not in schemas or PINNED_ROWS is not None:
            raise ValueError("disabled")
        host = CREATE_CHANNEL_HOST if name == CREATE_CHANNEL else CHECK_CHANNEL_HOST
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.enterprise)?\.slack\.com", host):
            raise ValueError("invalid_workspace_host")
        return dict(validate_channel(args), operation="create_channel", files=[], workspace_host=host)
    if MUTATIONS and PINNED_ROWS is None and isinstance(args, dict) and ("replacements" in args or name == mutation.DELETE
            or (name == CHECK and "delete_filename" in args)):
        op = (mutation.DELETE if "delete_filename" in args else EDIT)
        spec = schemas[mutation.DELETE] if op == mutation.DELETE else patch_schema
        if name not in (op, CHECK) or not Draft202012Validator(spec).is_valid(args):
            raise ValueError("invalid_mutation")
        return mutation.normalize(args)
    if name == CHECK and isinstance(args, dict):
        name = (
            PIN if "pinned" in args else SCHEDULE if "post_at" in args else REACT
            if "emoji" in args
            else EDIT
            if "ts" in args or "edit_permalink" in args
            else SEND
        )
    if name not in schemas or not Draft202012Validator(schemas[name]).is_valid(args):
        raise ValueError("unsupported")
    if name == EDIT and not Draft202012Validator(plain_edit_schema).is_valid(args):
        raise ValueError("invalid_edit")
    if name == DRAFT_CHECK:
        args = {k:v for k,v in args.items() if k != "fresh"}
    if name in (CANVAS_EDIT, CANVAS_CHECK):
        if name == CANVAS_CHECK:
            args = {k:v for k,v in args.items() if k != "fresh"}
        return dict(args, canvas_pin=CANVAS_PIN, files=[])
    if name == REACTORS and args["emoji"] in args.get("additional_emojis", []):
        raise ValueError("duplicate_emoji")
    if name in (PIN, PINS, REACTORS):
        return dict(args, files=[], text=name)
    if name == REACT:
        return {**args, "text": args["emoji"], "files": []}
    link = "edit_permalink" if name == EDIT else "permalink"
    key = "ts" if name == EDIT else "thread_ts"
    if link in args:
        host, cid, stamp = message_reference(args[link])
        if cid != args["channel_id"] or args.get(key, stamp) != stamp:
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
        if name in (DRAFT, DRAFT_CHECK):
            kinds = {kind for kind, _, _ in parse(markup)}
            if "quote" not in kinds or not kinds <= {"quote", "text"}:
                raise ValueError("quote_draft_only")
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
        | ({"stage_draft": True} if name in (DRAFT, DRAFT_CHECK) else {})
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
    if PINNED_ROWS is not None and name != HEALTH and name not in SCANS:
        return {"status": "unavailable", "reason": "scan_only"}
    failure = "reconcile_unavailable" if name in (CHECK, DRAFT_CHECK, CANVAS_CHECK, CHECK_CHANNEL) else "not_submitted"
    if name == PREVIEW:
        if PREVIEWS:
            try:
                return preview(args)
            except (ValueError, KeyError, TypeError):
                pass
        return {"status": "unavailable", "reason": "disabled_or_invalid"}
    if name in (READ, SEARCH, THREAD, MEMBERS, LIST_READ, todo.READ, TODO_SUMMARY, HOME_CHANNELS, PROFILE, EMOJI_DIRECTORY, CHANNEL_HINTS, SUGGESTION, QUERY_HINTS, DETAILS, MEMBER_SCAN, WORKSPACE_SEARCH, FILE_COUNT, FILE_RESULTS, FILE_IDENTITY, CANVAS, FILE_PREVIEW) or name in SCANS:
        if name not in schemas or not Draft202012Validator(schemas[name]).is_valid(
            args
        ):
            return {"status": "unavailable", "reason": "disabled_or_invalid"}
        try:
            with locked(STATE):
                if TARGETS and name in (DETAILS, "slack_scan_channel"):
                    return read_target(name, args)
                if name == CANVAS:
                    options = {"diagnose_blank": True} if args.get("diagnose_blank") else {}
                    if args.get("from_channel"):
                        return reader.channel_canvas(reader.open_device(), CANVAS_PIN,
                                                     json.loads(DETAILS_PROFILE), DETAILS_LINK, **options)
                    return reader.visible_canvas(reader.open_device(), CANVAS_PIN, **options)
                if name == FILE_IDENTITY:
                    return reader.file_identity(reader.open_device(), json.loads(FILE_TARGET))
                if name == FILE_RESULTS:
                    return reader.visible_files(reader.open_device(), FILE_RESULTS_CHANNEL, args["query"], pages=args.get("pages"))
                if name == FILE_PREVIEW:
                    return reader.file_preview(reader.open_device(), json.loads(FILE_PROFILE), args["query"])
                if name == FILE_COUNT:
                    return reader.channel_file_count(reader.open_device(), FILE_CHANNEL, args["query"])
                if name == QUERY_HINTS:
                    kind = args["kind"]
                    query = QUERY_TARGETS[kind]
                    reader.suggestion_reader(query, kind)
                    if args.get("from_home"):
                        return reader.query_from_home(reader.open_device(), QUERY_HOME, query, kind)
                    return reader.query_suggestions(reader.open_device(), query, kind, focus=args.get("focus", False))
                if name == CHANNEL_HINTS:
                    return reader.channel_suggestions(reader.open_device(), CHANNEL_PREFIX)
                if name == SUGGESTION:
                    return reader.user_suggestion(reader.open_device(), SUGGESTION_HANDLE)
                if name == EMOJI_DIRECTORY:
                    if "cursor" in args and ("pages" not in args or args.get("expand")):
                        return {"status": "unavailable", "reason": "disabled_or_invalid"}
                    return reader.visible_custom_emoji(reader.open_device(), expand=args.get("expand", False),
                                                       pages=args.get("pages"), cursor=args.get("cursor"))
                if name == LIST_READ:
                    if args.get("from_files"):
                        return reader.list_from_files(reader.open_device(), LIST_TITLE, args.get("verify_item"))
                    return reader.read_list(reader.open_device(), LIST_TITLE, args.get("verify_item"))
                if name == todo.READ:
                    device = reader.open_device()
                    state, _, _ = todo.observe(device, device.view(), TODO_TITLE)
                    return dict(status="ok", state=state, complete=False, evidence="visible_title")
                if name == TODO_SUMMARY:
                    return reader.todo_summary(reader.open_device())
                if name == HOME_CHANNELS:
                    return reader.home_channels(reader.open_device(), HOME_WORKSPACE, pages=args.get("pages", 1))
                if name == PROFILE:
                    if PROFILE_EMAIL_PIN is not None and not re.fullmatch(r"[a-f0-9]{64}", PROFILE_EMAIL_PIN):
                        raise ValueError()
                    if args.get("from_home"):
                        home = json.loads(PROFILE_HOME)
                        if not isinstance(home, dict) or set(home) != {"workspace","account"} or not all(
                                isinstance(v,str) and v.strip() for v in home.values()):
                            raise ValueError()
                        return reader.profile_from_home(reader.open_device(), home["workspace"], home["account"], PROFILE_NAME, email_pin=PROFILE_EMAIL_PIN)
                    return reader.visible_profile(reader.open_device(), PROFILE_NAME, email_pin=PROFILE_EMAIL_PIN)
                if name == DETAILS:
                    profile = json.loads(DETAILS_PROFILE)
                    if not isinstance(profile, dict) or set(profile) != {"workspace", "channel"} or not all(
                        isinstance(v, str) and v.strip() for v in profile.values()
                    ):
                        raise ValueError()
                    if args.get("from_search") and args.get("from_channel"):
                        raise ValueError()
                    if DETAILS_LINK:
                        return reader.verified_channel_details(reader.open_device(), profile, DETAILS_LINK,
                                                               from_channel=args.get("from_channel", False),
                                                               from_search=args.get("from_search", False))
                    if DISCOVER_HOST:
                        return reader.verified_channel_details(reader.open_device(), profile, None,
                                                               discover_host=DISCOVER_HOST, from_channel=args.get("from_channel", False),
                                                               from_search=args.get("from_search", False))
                    return reader.channel_details(reader.open_device(), profile)
                if name in (MEMBERS, MEMBER_SCAN):
                    profile = json.loads(MEMBERS_PROFILE)
                    if not isinstance(profile, dict):
                        raise ValueError()
                    return reader.read("", args.get("query", ""), members_profile=profile,
                                       limit=args.get("pages"), cursor=args.get("cursor"))
                if name == WORKSPACE_SEARCH:
                    profile = json.loads(SEARCH_PROFILE)
                    if not isinstance(profile, dict):
                        raise ValueError()
                    if "known_message" in args and "resolve_index" not in args:
                        return {"status":"unavailable","reason":"invalid_scan_options"}
                    linked = args.get("include_links", False)
                    if "known_messages" in args:
                        if not linked or "pages" not in args or "resolve_index" in args:
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        reader.search_evidence(SEARCH_LINK, args["known_messages"])
                    if "cursor" in args and not linked:
                        return {"status":"unavailable","reason":"invalid_scan_options"}
                    if linked and (not SEARCH_LINK or not SEARCH_SCROLL or "pages" not in args):
                        return {"status":"unavailable","reason":"invalid_scan_options"}
                    if "resolve_index" in args:
                        if not SEARCH_LINK or "pages" in args or set(profile) != {"channel"}:
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        return reader.resolve_search(reader.open_device(), profile["channel"], args["query"],
                                                     SEARCH_LINK, args["resolve_index"], scroll=SEARCH_SCROLL,
                                                     known_message=args.get("known_message"))
                    if "pages" in args:
                        if not SEARCH_SCROLL or set(profile) != {"channel"}:
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        return reader.scan_search(reader.open_device(), profile["channel"], args["query"], args["pages"], target=SEARCH_LINK if linked else None, cursor=args.get("cursor"), known_messages=args.get("known_messages"))
                    return reader.read("", args["query"], search_profile=profile)
                if name in SCANS:
                    if PINNED_ROWS is not None:
                        allowed = json.loads(PINNED_ROWS)[LINK_TARGETS[name]]
                        if not allowed or not args.get("include_links") or args.get("include_reactions"):
                            return {"status": "unavailable", "reason": "invalid_scan_options"}
                    else:
                        allowed = None
                    filters = {k: args[k] for k in ("oldest", "latest", "inclusive", "cursor", "include_parent", "direction") if k in args}
                    navigate = args.get("from_home") or args.get("from_search")
                    if args.get("from_home"):
                        if args.get("from_search"):
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        filters["home_workspace"] = THREAD_HOME_WORKSPACE if name == "slack_scan_thread" else SCAN_HOME_WORKSPACE
                    if navigate:
                        if not args.get("include_links") or "cursor" in args:
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        filters["channel_search"] = json.loads(DETAILS_PROFILE)
                        if not isinstance(filters["channel_search"], dict):
                            raise ValueError()
                    if args.get("open_from_channel") and navigate:
                        return {"status":"unavailable","reason":"invalid_scan_options"}
                    if args.get("open_from_channel") or (name == "slack_scan_thread" and navigate):
                        if (not args.get("include_links") or not args.get("include_parent")
                                or args.get("direction") != "newer" or "cursor" in args):
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        if not THREAD_OPENER or (navigate and "peer_workspace" in THREAD_OPENER):
                            return {"status":"unavailable","reason":"invalid_scan_options"}
                        filters["opener"] = dict(THREAD_OPENER)
                    if args.get("include_attachment"):
                        targets = THREAD_FILE_TARGETS if name == "slack_scan_thread" else SCAN_FILE_TARGETS
                        profile = json.loads(targets or FILE_TARGET)
                        if not isinstance(profile, list if targets else dict):
                            raise ValueError()
                        filters["file_profile"] = profile
                    if args["pages"] > 8 and args.get("direction") != "newer":
                        return {"status": "unavailable", "reason": "invalid_scan_options"}
                    if (args.get("direction") == "newer" and not args.get("include_parent")) or (filters and not args.get("include_links")) or (
                        "oldest" in args and "latest" in args and args["oldest"] > args["latest"]
                    ):
                        return {"status": "unavailable", "reason": "invalid_scan_options"}
                    return reader.read(SCAN_TITLES[name], args.get("query", ""),
                                       thread=name == "slack_scan_thread",
                                       author=args.get("author", ""), limit=args["pages"],
                                       allowed=allowed, include_reactions=args.get("include_reactions", False),
                                       target=LINK_TARGETS[name] if args.get("include_links") else None, **filters)
                if name == THREAD:
                    return reader.read(
                        THREAD_TITLE,
                        args.get("query", ""),
                        thread=True,
                        author=args.get("author", ""),
                    )
                return reader.read(TITLE, args.get("query", ""))
        except DeviceBusy:
            return {"status": "unavailable", "reason": "device_busy"}
        except DumpFailure as error:
            return {"status":"unavailable", "reason":"screen_unverified"} | error.detail("read")
        except reader.NoSafeMargin:
            return {"status": "unavailable", "reason": "message_margin_unavailable"}
        except reader.HomeLoading:
            return {"status":"unavailable","reason":"home_loading"}
        except reader.SearchLoading:
            return {"status":"unavailable","reason":"search_loading"}
        except reader.SearchFieldOccupied:
            return {"status": "unavailable", "reason": "search_field_occupied"}
        except reader.SuggestionsUnverified:
            return {"status": "unavailable", "reason": "suggestions_unverified"}
        except reader.StaleCursor:
            return {"status": "unavailable", "reason": "stale_cursor"}
        except Exception:  # noqa: BLE001 - never expose device output
            return {"status": "unavailable", "reason": "screen_unverified"}
    if name == HEALTH:
        try:
            if args:
                raise ValueError()
            current = source_version()
            if not current or not START_VERSION:
                return {"status": "unavailable", "reason": "source_unavailable"}
            if current != START_VERSION:
                return {"status": "unavailable", "reason": "restart_client_required",
                        "source_version": START_VERSION, "disk_version": current}
            with locked(STATE):
                return Android().health() | {"source_version": START_VERSION}
        except DeviceBusy:
            return {"status": "unavailable", "reason": "device_busy"}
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
    if name in todo.writes:
        return todo.run(req, grant, STATE)
    if name == LIST_EDIT:
        return list_edit.rename(req, grant, STATE)
    if name == CHECK_CHANNEL:
        def observe(target, host):
            return reader.verified_channel_details(
                reader.open_device(), {"workspace":target["workspace"], "channel":target["name"]},
                None, discover_host=host, from_channel=True)
        return inspect_channel_attempt(req, grant, STATE, CHECK_CHANNEL_HOST, observe)
    if name == CREATE_CHANNEL:
        return create_channel_once(req, grant, STATE, reader.ChannelCreation())
    if name in (CANVAS_EDIT, CANVAS_CHECK):
        if mode != "canvas" or profile.get("disposable_plain_text") is not True:
            return {"status":failure, "reason":"uncalibrated_target"}
        if name == CANVAS_CHECK:
            return reconcile(req, grant, OUTBOX, STATE, reader.CanvasEditor(),
                             fresh_canvas=args.get("fresh", False))
        return execute(req, grant, OUTBOX, STATE, reader.CanvasEditor())
    if "expected_host" in req and (
        not isinstance(profile, dict) or profile.get("host") != req["expected_host"]
    ):
        return {"status": failure, "reason": "workspace_mismatch"}
    if "post_at" in req and mode != (
        "self_dm" if req["channel_id"].startswith("D") else "channel"
    ):
        return {"status": failure, "reason": "uncalibrated_target"}
    if mode not in ("self_dm", "channel"):
        return {"status": failure, "reason": "uncalibrated_target"}
    if name in (PINS, REACTORS):
        try:
            from .core import check_expiry
            if mode != "channel" or grant["digest"] != digest(req, {}) or not check_expiry(grant):
                return {"status":"unavailable","reason":"approval_mismatch"}
            with locked(STATE):
                ui = PinChannel()
                nodes, _, marked = ui.target(req, profile)
                if name == REACTORS:
                    ui.deadline = grant.get("expires_at")
                    return reader.reactor_details(ui, req["emoji"], req.get("additional_emojis", ()))
                items, empty = ui.pins(nodes)
                if (empty and marked) or (not marked and profile["anchor"] in items):
                    return {"status":"unavailable","reason":"pin_state_conflict"}
                return dict(status="ok", items=items, empty_state=empty, complete=False)
        except Exception:
            reason = "pins_not_verified" if name == PINS else "reactions_not_verified"
            return {"status":"unavailable","reason":reason}
    if req.get("operation") in ("patch", "delete_file"):
        if mode != "channel":
            return {"status":failure,"reason":"uncalibrated_target"}
        ui = mutation.Mutation()
    elif "pinned" in req:
        if mode != "channel":
            return {"status":failure, "reason":"uncalibrated_target"}
        ui = PinChannel()
    else:
        ui = SelfDM() if mode == "self_dm" else Channel()
    if name == DRAFT_CHECK:
        return reconcile(req, grant, OUTBOX, STATE, ui, fresh_draft=args.get("fresh", False))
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
    content = [types.TextContent(type="text", text=json.dumps(result))]
    if name == CANVAS and result["status"] == "ok" and arguments.get("markdown_snapshot"):
        text = result["text"]
        # Keep untrusted text literal, even if it contains Markdown fences.
        fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
        separator = "" if text.endswith("\n") else "\n"
        doc = types.TextResourceContents(
            uri="canvas-snapshot:///canvas-snapshot.md", mimeType="text/markdown",
            text=f"{fence}text\n{text}{separator}{fence}\n",
        )
        content.append(types.EmbeddedResource(type="resource", resource=doc))
    return types.CallToolResult(
        content=content,
        structuredContent=result,
        isError=result["status"] not in ("reachable", "confirmed", "ok", "draft_staged", "scheduled", "canvas_observed"),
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
            "WAYDROID_SLACK_CREATE_CHANNEL_HOST": CREATE_CHANNEL_HOST,
            "WAYDROID_SLACK_CHECK_CHANNEL_HOST": CHECK_CHANNEL_HOST,
            "WAYDROID_SLACK_CREATE_CHANNEL": "1" if CREATE_ENABLED else "",
            "WAYDROID_SLACK_MUTATIONS": "1" if MUTATIONS else "",
            **({"WAYDROID_SLACK_SCAN_ALLOWLIST": PINNED_ROWS} if PINNED_ROWS is not None else {}),
            **{key.replace("_TITLE", "_LINK_TARGET"): LINK_TARGETS[name] for name, key in SCANS.items()},
            **{key: SCAN_TITLES[name] for name, key in SCANS.items()},
            "WAYDROID_SLACK_REACTORS": "1" if ACTORS_ENABLED else "",
            "WAYDROID_SLACK_PINS": "1" if PIN_ENABLED else "",
            "WAYDROID_SLACK_SCHEDULE": "1" if SCHEDULES else "",
            "WAYDROID_SLACK_DRAFTS": "1" if DRAFTS else "",
            "WAYDROID_SLACK_SCAN_MEMBERS": "1" if MEMBER_SCROLL else "",
            "WAYDROID_SLACK_MEMBERS_PROFILE": MEMBERS_PROFILE,
            "WAYDROID_SLACK_SCROLL_EMOJI": "1" if EMOJI_SCROLL else "",
            "WAYDROID_SLACK_EXPAND_EMOJI": "1" if EMOJI_EXPAND else "",
            "WAYDROID_SLACK_CUSTOM_EMOJI": "1" if EMOJI_ENABLED else "",
            "WAYDROID_SLACK_NAME_PREFIX": NAME_PREFIX,
            "WAYDROID_SLACK_FULL_NAME": FULL_NAME,
            "WAYDROID_SLACK_PEOPLE_PREFIX": PEOPLE_PREFIX,
            "WAYDROID_SLACK_QUERY_HOME_WORKSPACE": QUERY_HOME,
            "WAYDROID_SLACK_FOCUS_SEARCH": "1" if QUERY_FOCUS else "",
            "WAYDROID_SLACK_QUERY_SUGGESTIONS": "1" if QUERY_ENABLED else "",
            "WAYDROID_SLACK_CHANNEL_PREFIX": CHANNEL_PREFIX,
            "WAYDROID_SLACK_SUGGESTION_HANDLE": SUGGESTION_HANDLE,
            "WAYDROID_SLACK_HOME_WORKSPACE": HOME_WORKSPACE,
            "WAYDROID_SLACK_SCAN_HOME": "1" if HOME_SCROLL else "",
            "WAYDROID_SLACK_LIST_DETAIL": "1" if LIST_DETAIL else "",
            "WAYDROID_SLACK_LIST_FROM_FILES": "1" if LIST_NAV else "",
            "WAYDROID_SLACK_LIST_RENAME": "1" if LIST_WRITE else "",
            "WAYDROID_SLACK_LIST_TITLE": LIST_TITLE,
            "WAYDROID_SLACK_TODO_WRITE": "1" if TODO_WRITE else "",
            "WAYDROID_SLACK_TODO_TITLE": TODO_TITLE,
            "WAYDROID_SLACK_TODO_SUMMARY": "1" if TODO_ENABLED else "",
            "WAYDROID_SLACK_PROFILE_NAME": PROFILE_NAME,
            "WAYDROID_SLACK_PROFILE_HOME": PROFILE_HOME,
            "WAYDROID_SLACK_CHANNEL_TARGETS": TARGET_CONFIG,
            "WAYDROID_SLACK_DETAILS_PROFILE": DETAILS_PROFILE,
            "WAYDROID_SLACK_NAVIGATE_CHANNEL": DETAILS_SEARCH,
            "WAYDROID_SLACK_DETAILS_LINK": DETAILS_LINK,
            "WAYDROID_SLACK_DISCOVER_HOST": DISCOVER_HOST,
            "WAYDROID_SLACK_SEARCH_PROFILE": SEARCH_PROFILE,
            "WAYDROID_SLACK_FILE_COUNT_CHANNEL": FILE_CHANNEL,
            "WAYDROID_SLACK_FILE_RESULTS_CHANNEL": FILE_RESULTS_CHANNEL,
            "WAYDROID_SLACK_SCAN_HOME_WORKSPACE": SCAN_HOME_WORKSPACE,
            "WAYDROID_SLACK_THREAD_HOME_WORKSPACE": THREAD_HOME_WORKSPACE,
            "WAYDROID_SLACK_SCAN_FROM_SEARCH": "1" if SCAN_FROM_SEARCH else "",
            "WAYDROID_SLACK_SCAN_FILES": "1" if FILE_SCROLL else "",
            "WAYDROID_SLACK_CANVAS_FROM_CHANNEL": os.environ.get("WAYDROID_SLACK_CANVAS_FROM_CHANNEL", ""),
            "WAYDROID_SLACK_CANVAS_SHA256": CANVAS_PIN,
            "WAYDROID_SLACK_FILE_TARGET": FILE_TARGET,
            "WAYDROID_SLACK_SCAN_FILE_TARGETS": SCAN_FILE_TARGETS,
            "WAYDROID_SLACK_THREAD_FILE_TARGETS": THREAD_FILE_TARGETS,
            "WAYDROID_SLACK_FILE_PREVIEW_PROFILE": FILE_PROFILE,
            "WAYDROID_SLACK_SEARCH_LINK_TARGET": SEARCH_LINK,
            "WAYDROID_SLACK_SCAN_SEARCH": "1" if SEARCH_SCROLL else "",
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
        expected = (
            {"status": "unavailable", "reason": "scan_only"}
            if PINNED_ROWS is not None
            else {"status": "not_submitted", "reason": "approval_required"}
        )
        if (
            names != sorted(schemas)
            or not result.isError
            or result.structuredContent != expected
        ):
            raise RuntimeError("Unexpected MCP contract")
    write = "disabled" if PINNED_ROWS is not None else "approval_required"
    return {"tools": names, "write": write, "device": "not_checked"}


def preview_channel(stream):
    """Validate the exact requested name and visibility locally, never infer availability."""
    def unique(items):
        packet = dict(items)
        if len(packet) != len(items):
            raise ValueError()
        return packet

    try:
        packet = json.load(stream, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise SystemExit("invalid_channel_request") from None
    try:
        validate_channel(packet)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    return dict(arguments=packet, submitted=False, available=None)


def validate_channel(packet):
    if (not isinstance(packet, dict) or set(packet) != {"workspace", "name", "is_private"}
            or type(packet["is_private"]) is not bool
            or not isinstance(packet["workspace"], str)
            or not packet["workspace"].isprintable()
            or not packet["workspace"].strip()
            or packet["workspace"].strip() != packet["workspace"]
            or not isinstance(packet["name"], str)):
        raise ValueError("invalid_channel_request")
    name = packet["name"]
    if not name:
        raise ValueError("invalid_name_required")
    if len(name) > 80:
        raise ValueError("invalid_name_maxlength")
    if not re.fullmatch("[a-z0-9_-]+", name):
        raise ValueError("invalid_name_specials")
    if not re.search("[a-z0-9]", name):
        raise ValueError("invalid_name_punctuation")
    return packet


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
    mode.add_argument(
        "--check-layout", choices=("members", "search", "channel", "thread", "attachments", "canvas-format", "search-tabs", "create-menu", "create-workspace", "create-name", "todo-editor", "files-home", "new-message"),
        help="Check one already open authorized Slack test screen; no navigation or input",
    )
    mode.add_argument("--canvas-fingerprint", metavar="HOST",
                      help="Verify open canvas link twice; overwrites clipboard, no editor input")
    mode.add_argument("--stage-file", metavar="NAME", help="Stage stdin in the local outbox only; never overwrite or submit")
    mode.add_argument("--check-channel-visibility", action="store_true",
                      help="Compare channel name and visibility on the final form; no clicks or workspace proof")
    mode.add_argument("--preflight-private-channel", action="store_true",
                      help="Temporarily select Private in the channel form, verify and return; never create")
    mode.add_argument("--preflight-channel", action="store_true",
                      help="Temporarily enter a name, inspect visibility and return; never create")
    mode.add_argument("--check-channel-target", action="store_true",
                      help="Validate local channel intent and inspect the open workspace selector; never submit")
    mode.add_argument("--preview-channel", action="store_true",
                      help="Validate channel name, workspace and explicit privacy locally; never submit")
    mode.add_argument("--check-schedule-date", action="store_true",
                      help="Select a future date from the open Today schedule sheet; never book")
    mode.add_argument("--check-todo-time", action="store_true",
                      help="Compare the empty to-do form with a timed custom create request on stdin; never submit")
    mode.add_argument("--inspect-todo-time", action="store_true",
                      help="Open and dismiss the calendar on an empty to-do form; never submit")
    mode.add_argument("--preview-list", action="store_true", help="Validate a local table on stdin; no device access")
    mode.add_argument("--preview-todo", choices=("list", "create", "update"),
                      help="Normalize to-do arguments from stdin locally; never submit")
    mode.add_argument("--render-todos", action="store_true",
                      help="Render authorized offline todos.list pages; no device or network")
    args = parser.parse_args()
    if args.check_channel_target or args.check_channel_visibility or args.preflight_channel or args.preflight_private_channel:
        if PINNED_ROWS is not None:
            raise SystemExit("scan_only")
        target = preview_channel(sys.stdin)["arguments"]
        if args.preflight_private_channel and not target["is_private"]:
            raise SystemExit("private_target_required")
        try:
            with locked(STATE):
                if args.preflight_channel or args.preflight_private_channel:
                    evidence = reader.preflight_channel(reader.open_device(), target, choose_private=args.preflight_private_channel)
                    print(json.dumps(evidence))
                    if evidence["visibility_matched"] is not True:
                        raise SystemExit(1)
                    return
                if args.check_channel_visibility:
                    evidence = reader.check_layout(reader.open_device(), "create-visibility", target)
                    print(json.dumps(evidence))
                    return
                evidence = reader.check_layout(reader.open_device(), "create-workspace", target["workspace"])
                if evidence.get("expected_selected") is not True:
                    raise ValueError()
        except DeviceBusy:
            raise SystemExit("device_busy") from None
        except EmptySlackSurface:
            raise SystemExit("slack_surface_empty") from None
        except Exception:
            if args.preflight_channel or args.preflight_private_channel:
                raise SystemExit("preflight_unverified_inspect_form") from None
            raise SystemExit("visibility_unverified" if args.check_channel_visibility else "workspace_unverified") from None
        print(json.dumps(dict(status="workspace_matched", submitted=False, available=None,
                              visibility_verified=False, name_verified=False)))
        return
    if args.preview_channel:
        print(json.dumps(preview_channel(sys.stdin)))
        return
    if args.stage_file is not None:
        from .core import stage_file
        try:
            print(json.dumps(stage_file(OUTBOX, args.stage_file, sys.stdin.buffer)))
        except FileExistsError:
            raise SystemExit("attachment_already_exists") from None
        except (ValueError, OSError):
            raise SystemExit("attachment_not_staged") from None
        return
    if args.check_schedule_date:
        if PINNED_ROWS is not None:
            raise SystemExit("scan_only")
        from .scheduling import ZONE_NAMES, date_range, preflight_date, preflight_clock
        from datetime import date, datetime
        from zoneinfo import ZoneInfo
        try:
            packet = json.load(sys.stdin)
            if not isinstance(packet, dict) or set(packet) not in ({"timezone", "date"}, {"timezone", "date", "post_at"}):
                raise ValueError()
            zone = packet["timezone"]
            if zone not in ZONE_NAMES:
                raise ValueError()
            target = date.fromisoformat(packet["date"])
            if packet["date"] != target.isoformat():
                raise ValueError()
            today = datetime.now(ZoneInfo(zone)).date()
            date_range(today, target)
            if "post_at" in packet:
                preflight_clock(target, zone, packet["post_at"])
        except (ValueError, TypeError, RecursionError):
            raise SystemExit("invalid_schedule_date_request") from None
        try:
            with locked(STATE):
                result = preflight_date(reader.open_device(), today, target, zone, post_at=packet.get("post_at"))
        except DeviceBusy:
            raise SystemExit("device_busy") from None
        except Exception:
            raise SystemExit("schedule_date_unverified_inspect_sheet") from None
        print(json.dumps(result))
        return
    if args.inspect_todo_time or args.check_todo_time:
        if PINNED_ROWS is not None:
            raise SystemExit("scan_only")
        if args.check_todo_time:
            from .todos import preview
            from datetime import datetime
            try:
                packet = json.load(sys.stdin)
                if (not isinstance(packet, dict) or set(packet) != {"timezone", "arguments"}
                        or not isinstance(packet["arguments"], dict)
                        or set(packet["arguments"]) != {"title","date_due"}):
                    raise ValueError()
                zone = packet["timezone"]
                due = preview("create", packet["arguments"], zone)["date_due"]
                if due % 60:
                    raise ValueError()
            except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError):
                raise SystemExit("invalid_todo_time_request") from None
        try:
            with locked(STATE):
                result = reader.inspect_todo_time(reader.open_device())
                if args.check_todo_time:
                    local = datetime.fromisoformat(result["displayed_local"])
                    matched = local.tzinfo is not None and result["timezone"] == zone and local.timestamp() == due
                    result = dict(status="time_checked", time_matched=matched, submitted=False,
                                  title_verified=False)
        except DeviceBusy:
            raise SystemExit("device_busy") from None
        except Exception:
            raise SystemExit("todo_time_unverified") from None
        print(json.dumps(result))
        if args.check_todo_time and not result["time_matched"]:
            raise SystemExit(1)
        return
    if args.render_todos:
        from .todos import render_pages
        try:
            packet = json.load(sys.stdin)
            print(render_pages(packet["pages"], packet["timezone"], packet["now"]))
        except (ValueError, TypeError, KeyError, OSError, OverflowError):
            raise SystemExit("Invalid or incomplete to-do trace") from None
        return
    if args.preview_list:
        from .lists import preview as preview_list
        try:
            print(json.dumps(preview_list(sys.stdin)))
        except (ValueError, RecursionError):
            raise SystemExit("invalid_list_request") from None
        return
    if args.preview_todo:
        from .todos import preview as todo_preview
        try:
            packet = json.load(sys.stdin)
            if not isinstance(packet, dict) or set(packet) != {"timezone", "arguments"}:
                raise ValueError()
            result = todo_preview(args.preview_todo, packet["arguments"], packet["timezone"])
        except (ValueError, TypeError, KeyError, OSError, OverflowError):
            raise SystemExit("Invalid to-do arguments or time zone") from None
        print(json.dumps({"submitted": False, "arguments": result}))
        return
    if args.canvas_fingerprint is not None:
        try:
            if PINNED_ROWS is not None:
                raise ValueError()
            reader.CanvasEditor.host({"host": args.canvas_fingerprint})
            with locked(STATE):
                report = reader.canvas_fingerprint(reader.open_device(), args.canvas_fingerprint)
        except DeviceBusy:
            raise SystemExit("device_busy") from None
        except Exception:
            raise SystemExit("canvas_unverified") from None
        print(json.dumps(report))
        return
    if args.check_layout:
        config = {"members": MEMBERS_PROFILE, "search": SEARCH_PROFILE,
                  "channel": TITLE, "thread": THREAD_TITLE, "attachments": None, "canvas-format": None, "search-tabs": None, "create-menu": None,
                  "new-message": None, "todo-editor": None, "files-home": None, "create-name": None, "create-workspace": os.environ.get("WAYDROID_SLACK_EXPECT_WORKSPACE")}[args.check_layout]
        reason = "missing_config"
        try:
            if not config and args.check_layout not in ("attachments", "canvas-format", "search-tabs", "create-menu", "create-workspace", "create-name", "todo-editor", "files-home", "new-message"):
                raise ValueError()
            reason = "device_busy"
            with locked(STATE):
                reason = "layout_unverified"
                report = reader.check_layout(reader.open_device(), args.check_layout, config)
        except Exception:  # Never emit device output, configuration or exception text.
            print(json.dumps({"status": "unavailable", "reason": reason}))
            raise SystemExit(1) from None
        print(json.dumps(report))
        if report["status"] != "matched":
            raise SystemExit(1)
        return
    if args.setup:
        checks = asyncio.run(asyncio.wait_for(check(), timeout=20))
        args.client_config = True
    if args.locate_anchor or args.calibrate_members:
        ui = None
        reason = "invalid_profile"
        try:
            packet = json.load(sys.stdin)
            p = packet["profile"]
            verify_thread = packet.get("verify_thread", False)
            if type(verify_thread) is not bool or (verify_thread and args.calibrate_members):
                raise ValueError()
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
                if "search_workspace" in p:
                    reason = "invalid_profile"
                    if args.calibrate_members:
                        raise ValueError()
                    reason = "target_not_verified"
                    ui.search_reply_channel(locate=True)
                if args.calibrate_members or verify_thread:
                    reason = "keyboard_obstructed"
                    ui.hide_keyboard()
                    reason = "target_not_verified"
                    ui.calibration_start()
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
                if verify_thread:
                    reason = "thread_anchor_not_verified"
                    ui.req["thread_ts"] = p["anchor_ts"]
                    ui.wait_clipboard()
                    ui.open_thread(readback=True)
                    ui.hide_keyboard()
                    nodes = ui.view()
                    ui.empty(nodes)
                    if ui.thread_link(nodes) != p["anchor_ts"]:
                        raise ValueError()
                    reason = "channel_return_not_verified"
                    ui.wait_clipboard()
                    ui.empty(ui.view())
                    ui.back()
                    nodes = ui.view()
                    ui.header(nodes)
                    ui.empty(nodes)
                    result["thread_verified"] = True
                if args.calibrate_members:
                    reason = "candidate_unavailable_check_draft"
                    result["members"] = ui.calibrate(packet["handles"])
            print(json.dumps(result, ensure_ascii=False))
        except DumpFailure as error:
            sys.exit(json.dumps({"status":"unavailable", "reason":reason} | error.detail("locate")))
        except Exception:  # noqa: BLE001 — never print UI content
            issue = getattr(ui, "issue", None)
            if issue in (
                "target_not_verified",
                "thread_open", "message_menu_open",
                "parent_not_visible",
                "invalid_peer_navigation",
                "witness_ts_required",
                "witness_not_visible",
                "message_margin_unavailable",
                "thread_margin_unavailable",
                "thread_menu_unavailable",
                "message_menu_opened_profile",
                "message_menu_left_slack",
                "message_menu_unverified",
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
        entry = config["mcpServers"]["waydroid-slack"]
        uv = shutil.which("uv")
        if uv:
            entry["command"] = os.path.abspath(uv)
        else:
            entry.update(command=sys.executable, args=["-B", str(root / "server.py")])
        if os.environ.get("MOBILECLI_BIN"):
            executable = shutil.which(os.environ["MOBILECLI_BIN"])
            if not executable:
                parser.error("MOBILECLI_BIN must point to an executable")
            entry["env"] = {"MOBILECLI_BIN": os.path.abspath(executable)}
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
                PIN, PINS, REACTORS, SCHEDULE, CANVAS_EDIT, mutation.DELETE, CREATE_CHANNEL, LIST_EDIT, *todo.writes,
                DRAFT,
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
