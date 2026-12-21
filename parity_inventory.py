"""Fingerprint tools/list pages. No business tool invocations."""
import hashlib
import json
import sys
import re

from mcp.types import ListToolsResult


def inventory(pages):
    if not isinstance(pages, list) or not pages:
        raise ValueError("missing pages")
    expected = None
    seen = set()
    result = {}
    for page in pages:
        if not isinstance(page, dict) or "cursor" not in page or page["cursor"] != expected or expected in seen:
            raise ValueError("invalid cursor chain")
        seen.add(expected)
        listing = ListToolsResult.model_validate(page.get("result"))
        for tool in listing.tools:
            if not tool.name or tool.name in result or tool.inputSchema.get("type") != "object":
                raise ValueError("invalid or duplicate tool")
            contract = [tool.inputSchema, tool.outputSchema]
            raw = json.dumps(contract, sort_keys=True, separators=(",", ":"))
            result[tool.name] = hashlib.sha256(raw.encode()).hexdigest()
        expected = listing.nextCursor
    if expected is not None:
        raise ValueError("missing final page")
    return result


async def collect(session):
    """Discover interfaces on a caller-provided, initialized MCP session."""
    pages = []
    seen = set()
    cursor = None
    while True:
        if cursor in seen or len(pages) >= 256:
            raise ValueError("non-terminating inventory")
        seen.add(cursor)
        listing = await session.list_tools(cursor=cursor)
        pages.append({"cursor": cursor, "result": listing})
        cursor = listing.nextCursor
        if cursor is None:
            return inventory(pages)


def unpack(packet):
    """Read a minimal contract export, rejecting raw fields and malformed hashes."""
    if (not isinstance(packet, dict) or set(packet) != {"format", "tools"}
            or packet["format"] != "mcp-contracts-v1" or not isinstance(packet["tools"], dict)):
        raise ValueError("invalid snapshot envelope")
    for name, value in packet["tools"].items():
        if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name)
                or not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value)):
            raise ValueError("invalid contract")
    return packet["tools"]


async def snapshot(session):
    """Call only on an already authorized, initialized reference session."""
    packet = {"format": "mcp-contracts-v1", "tools": await collect(session)}
    unpack(packet)
    return packet


def compare(reference, candidate):
    common = reference.keys() & candidate.keys()
    return {
        "missing": sorted(reference.keys() - candidate.keys()),
        "extra": sorted(candidate.keys() - reference.keys()),
        "changed": sorted(k for k in common if reference[k] != candidate[k]),
        "same_schema": sorted(k for k in common if reference[k] == candidate[k]),
    }


if __name__ == "__main__":
    try:
        print(json.dumps(inventory(json.load(sys.stdin)), sort_keys=True))
    except (TypeError, ValueError):
        sys.exit("Invalid or incomplete tools/list capture")
