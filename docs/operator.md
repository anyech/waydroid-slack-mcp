# Operator guide: first self-DM

Start with the [no-device test](../README.md). Stop there if you only want to evaluate the protocol. The following steps are for a trusted human, not an agent.

## 1. Check the device

Use Linux with Waydroid running, Android awake and unlocked, and Slack signed in with the English interface. Have only one controller active. Respect workspace policy. Do not expose ADB or disable authentication.

- Verify `waydroid status` shows an IP and `adb devices` lists that IP on port 5555 as an authorized device. Configure [Waydroid](https://docs.waydro.id/) and ADB separately.
- Install [MobileCLI](https://www.npmjs.com/package/mobilecli) separately (tested with 1.0.27). For example, with Node and npm: `npm install --prefix "$HOME/.local/share/slack-ui" mobilecli@1.0.27`. The executable will be under that prefix at `node_modules/.bin/mobilecli`.
- The **server process** must find waydroid, adb and mobilecli on PATH. You can set MOBILECLI_BIN to the absolute executable path in the MCP client's server env. Shell variables may not reach GUI clients.
- Bring Slack to the foreground. In the client call `slack_check_health` with `{}`. Expect `reachable`. If unavailable, check the above conditions, permission dialogs and other controllers. Do not automatically accept a prompt.

## 2. Identify the anchor

Open your self-DM with an empty composer and no attachments. Keep it accessible from Home. Use an existing, unique, visible plain-text post of yours with an author label. If necessary, manually post a harmless anchor to yourself first. Copy its Slack link and inspect it privately.

Example: `https://example.slack.com/archives/D12345678/p1700000000123456` gives host `example.slack.com`, channel_id `D12345678` and anchor_ts `1700000000.123456` (remove p, insert a dot before the final six digits). Use the actual host, including .enterprise if present. For a reply the anchor is the parent; for an edit it is the target. Keep the anchor text exactly as displayed.

## 3. Review and bind one request

From the repo root, prepare a private request outside Git. Replace the sample ID and message, then review both before calculating the digest.

```sh
umask 077
state="$HOME/.local/state/waydroid-slack-mcp"
mkdir -p "$state/outbox"
work=$(mktemp -d "$state/approval.XXXXXXXX")
cp examples/self-dm.json "$work/request.json"
printf 'Edit %s/request.json before continuing.\n' "$work"
```

```sh
uv run --locked waydroid-slack-mcp --digest < "$work/request.json"
```

This prints a digest, not an approval. It binds the normalized request and file bytes, **not the UI profile**. Review the profile separately. For an attachment, first put one nonempty regular HTML file of at most 8 MiB in the outbox. Use a simple basename such as report.html. No symlinks.

Create a new file at `$work/grant.json` with mode 0600. Replace every example value except mode and ids. Generate a fresh unique id for each distinct approval, e.g. with `uuidgen`. Never make a new grant for an uncertain submission.

```json
{
  "id": "replace-with-unique-id",
  "digest": "replace-with-64-hex-digits",
  "profile": {
    "mode": "self_dm",
    "host": "example.slack.com",
    "channel_id": "D12345678",
    "author": "Example Person",
    "anchor": "Example anchor",
    "anchor_ts": "1700000000.123456",
    "ids": {"editor":"com.Slack:id/message_input_field","add":null,"send":null,"save":null}
  }
}
```

Use the displayed author without the trailing (you). Verify the account, workspace and self-DM yourself. Add this env object **inside** the server entry in [client.json](../examples/client.json), using actual absolute paths. No tilde or shell expansion. Never give the agent file access to the grant.

```json
{"env":{"WAYDROID_SLACK_GRANT":"/absolute/private/path/grant.json","MOBILECLI_BIN":"/absolute/path/to/mobilecli"}}
```

## 4. One real submission

Restart the client. The following action **posts a real message**. Invoke the reviewed tool once with the exact arguments from your request. Check the result and the self-DM. Follow the [recovery rules](../AGENTS.md#decide-from-the-result) even if your client reports an error. Keep the original request, grant, ledger and files until resolved. After confirmation remove the grant from the active location and remove its env entry. Do not delete the replay ledger.

If approval_required appears, check the server environment. For invalid_request_or_grant check the schema, path, owner, mode and JSON. For approval_mismatch verify the unchanged request and attachment. For preflight_failed_check_draft inspect the UI and any draft manually. None is a reason to automatically resubmit.

## 5. When the result is uncertain

Read structuredContent or the JSON text even on isError. Only reachable and confirmed are non-error results. A health check uses the local state directory and device.lock. It does not authorize a write.

- **unknown / delivery_unverified** after a write, or no response: preserve the exact inputs. With the original grant, call slack_reconcile_message once. It can navigate and replace clipboard contents but cannot send.
- **reconcile_unavailable**, another unknown or a failed check: stop. Inspect the intended conversation and thread manually. Compare author, text, attachments and message link. If unresolved, leave the operation blocked. Absence from the visible screen is not proof of non-delivery.
- **no_pending_submission**: verify the original server user, state directory and grant ID. **reconcile_preflight_failed**: check the device lock and unchanged outbox. **grant_id_conflict**: a different operation or damaged record occupies this ID. Check the original approval and both intended targets manually. Do not issue a replacement grant to retry.
- **not_submitted** concerns this write call only. For uncalibrated_target verify the profile mode; for plain_text_only check the [input limits](../AGENTS.md). Never treat a failed later call as evidence about an earlier one.

The ledger lives in ~/.local/state/waydroid-slack-mcp. Each approval ID hashes to a filename. A .pending file is written before the tap and retained even after confirmation; .done records UI confirmation. Keep both. Use the same server user and persistent home directory across restarts. Changing ID, host or ledger defeats replay protection. Store unresolved grants outside temporary directories, in a private persistent directory. After manual confirmation retire the grant; manual checks do not rewrite the ledger.
