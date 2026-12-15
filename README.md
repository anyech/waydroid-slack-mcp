# Waydroid Slack MCP

An unofficial local stdio MCP server for sending approved messages through the Slack Android app in Waydroid. It uses the existing UI session, not a Slack API token. It does not provide history or search. Not affiliated with Slack or Salesforce.

**Experimental.** Tests on one English UI covered a self-DM post, a plain-text edit and a threaded multilingual reply with an HTML file. Some results needed reconciliation. Channels have simulated tests only. No native mentions, rich text or reply edits. UI changes can break verification.

## Setup

Use only where authorized. Keep device and organization controls enabled. Do not expose ADB or this process to untrusted clients.

1. On Linux, start Waydroid with Android awake and unlocked and Slack signed in. Verify adb devices shows the authorized Waydroid IP on port 5555.
2. Install [MobileCLI](https://www.npmjs.com/package/mobilecli) separately (tested with 1.0.27). Put mobilecli on PATH or set MOBILECLI_BIN to its absolute path. Use one device controller at a time.
3. From this directory with Python 3.12:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -B -m unittest
python -B acceptance.py
```

These tests simulate the device. Configure a trusted MCP client to run the absolute path to .venv/bin/python with the absolute path to server.py as its argument. Start without a grant. Call slack_check_health with an empty object. Reachability does not prove login or identity.

## Self-DM workflow

Open your self-DM first. Keep a plain-text anchor post with its author visible and the self-DM accessible from the home list. Use the conversation ID, not a user ID.

```json
{"name":"slack_send_message","arguments":{"channel_id":"D12345678","message":"Hello from a test device"}}
```

For replies add thread_ts as a string. Optional files accepts one HTML basename (8 MiB maximum) from ~/.local/state/waydroid-slack-mcp/outbox/. For slack_update_message supply channel_id, ts and message. Edit only your own plain-text top-level posts without files.

A trusted operator must verify the exact destination, text and files. Run python server.py --digest with the request JSON on stdin. This computes a digest, not permission. Outside the checkout prepare a private file (mode 0600, private parent) with this shape. Replace all sample values. Use the author without the self marker and the anchor as displayed. For edits and replies use the target post as the anchor.

```json
{"id":"one-time-example-0001","digest":"replace-with-request-digest","profile":{"mode":"self_dm","host":"example.slack.com","channel_id":"D12345678","author":"Example Person","anchor":"Example anchor","anchor_ts":"1700000000.123456","ids":{"editor":"com.Slack:id/message_input_field","add":null,"send":null,"save":null}}}
```

Set WAYDROID_SLACK_GRANT in the server environment to the absolute file path. Use one unique ID per approved action. Remove the active grant after use. Never let a calling model write grants. This does not isolate processes running as the same OS user.

- not_submitted: no submit tap. Inspect drafts before continuing.
- unknown: never resend or issue a new grant. Retain the original grant, state and files. Call slack_reconcile_message with the original arguments to check without submitting.
- confirmed: UI evidence, not a server receipt. Replayed results come from local state.

The adapter can overwrite the Android clipboard, leave drafts or downloads and expose text in local process arguments. Do not send secrets. Keep real messages, grants and device data out of public reports.

## License

Apache-2.0. External tools and the Slack app are not bundled. Their own licenses and terms apply.
