"""Discover local stdio contracts. No external reference client."""
import argparse
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from parity_inventory import collect, compare
from test_members import PROFILE


async def discover(optional, *, overrides=None):
    env = {"WAYDROID_SLACK_GRANT": ""}
    if optional:
        env.update({
            "WAYDROID_SLACK_SCHEDULE": "1",
            "WAYDROID_SLACK_REACTORS": "1",
            "WAYDROID_SLACK_PINS": "1",
            "WAYDROID_SLACK_PREVIEW": "1",
            "WAYDROID_SLACK_DRAFTS": "1",
            "WAYDROID_SLACK_SCAN_MEMBERS": "1",
            "WAYDROID_SLACK_FILE_PREVIEW_PROFILE": json.dumps({"channel":"demo","author":"Alex","filename":"note.txt"}),
            "WAYDROID_SLACK_FILE_RESULTS_CHANNEL": "demo",
            "WAYDROID_SLACK_FILE_TARGET": json.dumps({"channel":"demo","author":"Alex","filename":"note.txt","permalink":"https://demo.slack.com/archives/C12345678/p1700000000123456"}),
            "WAYDROID_SLACK_FILE_COUNT_CHANNEL": "demo",
            "WAYDROID_SLACK_MEMBERS_PROFILE": json.dumps(PROFILE),
            "WAYDROID_SLACK_DETAILS_PROFILE": json.dumps({"workspace":"Example","channel":"demo"}),
            "WAYDROID_SLACK_VISIBLE_TITLE": "demo",
            "WAYDROID_SLACK_THREAD_TITLE": "demo",
            "WAYDROID_SLACK_SCAN_CHANNEL_TITLE": "demo",
            "WAYDROID_SLACK_SCAN_THREAD_TITLE": "demo",
            "WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET": "https://demo.slack.com/archives/C12345678",
            "WAYDROID_SLACK_SCAN_THREAD_LINK_TARGET": "https://demo.slack.com/archives/C12345678/p1700000000000001",
            "WAYDROID_SLACK_SEARCH_PROFILE": json.dumps(dict(
                workspace_id="workspace", workspace="Demo", field="query",
                button="search", results="matches", tab="messages")),
        })
    if overrides:
        env.update(overrides)
    params = StdioServerParameters(command=sys.executable,
        args=["-B", "-m", "waydroid_slack_mcp"], env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        return await collect(client)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    default = await discover(False)
    extended = await discover(True)
    assert set(default) == {"slack_send_message", "slack_update_message",
                            "slack_add_reaction", "slack_reconcile_message", "slack_check_health"}
    delta = compare(default, extended)
    assert not delta["missing"] and not delta["changed"]
    assert set(delta["extra"]) == {
        "slack_read_visible", "slack_search_visible", "slack_read_visible_thread",
        "slack_read_channel_details", "slack_search_file_count", "slack_get_file_identity", "slack_read_visible_files", "slack_read_file_preview",
        "slack_get_reactions", "slack_set_pin", "slack_list_visible_pins",
        "slack_schedule_message", "slack_check_draft", "slack_stage_draft", "slack_scan_members", "slack_read_visible_members", "slack_preview_message", "slack_scan_channel", "slack_scan_thread", "slack_search_messages",
    }
    # Exercise switches not covered by the original optional profile.
    switches = {
        "WAYDROID_SLACK_CANVAS_SHA256": "a" * 64,
        "WAYDROID_SLACK_DETAILS_LINK": "https://demo.slack.com/archives/C12345678",
        "WAYDROID_SLACK_SCAN_FILES": "1",
        "WAYDROID_SLACK_SCAN_SEARCH": "1",
        "WAYDROID_SLACK_SEARCH_PROFILE": json.dumps({"channel": "demo"}),
        "WAYDROID_SLACK_SEARCH_LINK_TARGET": "https://demo.slack.com/archives/C12345678",
    }
    read_canvas = await discover(True, overrides=switches)
    read_delta = compare(extended, read_canvas)
    assert read_delta["extra"] == ["slack_read_visible_canvas"]
    assert not read_delta["missing"]
    assert read_delta["changed"] == ["slack_read_channel_details", "slack_read_visible_files", "slack_search_messages"]
    routed = await discover(True, overrides=switches | {"WAYDROID_SLACK_CANVAS_FROM_CHANNEL": "1"})
    assert compare(read_canvas, routed)["changed"] == ["slack_read_visible_canvas"]
    switches["WAYDROID_SLACK_CANVAS_EDIT"] = "1"
    editable = await discover(True, overrides=switches)
    edit_delta = compare(read_canvas, editable)
    assert edit_delta["extra"] == ["slack_replace_canvas_text"]
    assert not edit_delta["changed"] and not edit_delta["missing"]
    switches.update(WAYDROID_SLACK_HOME_WORKSPACE="Example", WAYDROID_SLACK_CHANNEL_PREFIX="demo-", WAYDROID_SLACK_PROFILE_NAME="Example",
                    WAYDROID_SLACK_SUGGESTION_HANDLE="alice")
    directory = await discover(True, overrides=switches)
    assert set(directory) - set(editable) == {
        "slack_list_visible_home_channels", "slack_read_channel_suggestions", "slack_read_visible_profile", "slack_read_user_suggestion"}
    assert not set(editable) - set(directory)
    switches["WAYDROID_SLACK_QUERY_SUGGESTIONS"] = "1"
    interactive = await discover(True, overrides=switches)
    assert set(interactive) == set(directory) | {"slack_query_suggestions"}
    focused = await discover(True, overrides=switches | {"WAYDROID_SLACK_FOCUS_SEARCH":"1"})
    assert compare(interactive, focused)["changed"] == ["slack_query_suggestions"]
    switches["WAYDROID_SLACK_CUSTOM_EMOJI"] = "1"
    emojis = await discover(True, overrides=switches)
    assert set(emojis) == set(interactive) | {"slack_list_visible_custom_emoji"}
    switches["WAYDROID_SLACK_NAVIGATE_CHANNEL"] = "1"
    navigation = await discover(True, overrides=switches)
    assert compare(emojis, navigation)["changed"] == ["slack_read_channel_details"]
    switches["WAYDROID_SLACK_SCAN_FROM_SEARCH"] = "1"
    nav_scan = await discover(True, overrides=switches)
    assert compare(navigation, nav_scan)["changed"] == ["slack_scan_channel"]
    switches["WAYDROID_SLACK_THREAD_OPENER"] = json.dumps({"author":"Alex","sha256":"a"*64})
    thread_nav = await discover(True, overrides=switches)
    assert compare(nav_scan, thread_nav)["changed"] == ["slack_scan_thread"]
    switches.pop("WAYDROID_SLACK_THREAD_OPENER")
    switches["WAYDROID_SLACK_DETAILS_LINK"] = "https://demo.slack.com/archives/C99999999"
    mismatch = await discover(True, overrides=switches)
    assert compare(navigation, mismatch)["changed"] == []
    switches.pop("WAYDROID_SLACK_DETAILS_LINK")
    switches["WAYDROID_SLACK_DISCOVER_HOST"] = "demo.slack.com"
    without_id = await discover(True, overrides=switches)
    assert compare(emojis, without_id)["changed"] == []
    switches["WAYDROID_SLACK_NAVIGATE_CHANNEL"] = "discover"
    discovery = await discover(True, overrides=switches)
    assert compare(navigation, discovery)["changed"] == []
    switches["WAYDROID_SLACK_SCAN_HOME"] = "1"
    home_scan = await discover(True, overrides=switches)
    assert compare(discovery, home_scan)["changed"] == ["slack_list_visible_home_channels"]
    switches["WAYDROID_SLACK_SCAN_ALLOWLIST"] = "{}"
    restricted = await discover(True, overrides=switches)
    isolated = await discover(True, overrides=switches | {"WAYDROID_SLACK_CHANNEL_TARGETS": "invalid"})
    assert isolated == restricted
    assert set(restricted) == {"slack_check_health", "slack_scan_channel", "slack_scan_thread"}
    report = {"local_optional_vs_default": delta, "behavior_verified": False,
              "local_tool_counts": {"default":len(default), "optional":len(extended),
                                    "linked_canvas_read":len(read_canvas),
                                    "linked_canvas_edit":len(editable), "directory":len(directory), "restricted":len(restricted)}}
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    asyncio.run(main())
