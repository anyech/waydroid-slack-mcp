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

This prints a digest, not an approval. It binds the normalized request and file bytes, **not the UI profile**. Review the profile separately. For an attachment, first put up to four distinct nonempty regular files (html, txt, md, png, pdf) of at most 8 MiB each in the outbox. Use a simple basename such as report.html. No symlinks.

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

If approval_required appears, check the server environment. For invalid_request_or_grant check the schema, path, owner, mode and JSON. For approval_mismatch verify the unchanged request and attachment. For device_busy check other controllers and state directory permissions. For attachment_unavailable check the outbox file, name, size and permissions. For preflight_failed_check_draft inspect the UI and any draft manually. None is a reason to automatically resubmit.

## 5. When the result is uncertain

Read structuredContent or the JSON text even on isError. Only ok (screen reads), reachable and confirmed are non-error results. A health check uses the local state directory and device.lock. It does not authorize a write.

- **unknown / reconcile_before_retry** after a write, or no response: preserve the exact inputs. With the original grant, call slack_reconcile_message once. It can navigate and replace clipboard contents but cannot send.
- **reconcile_unavailable**, another unknown or a failed check: stop. Inspect the intended conversation and thread manually. Compare author, text, attachments and message link. If unresolved, leave the operation blocked. Absence from the visible screen is not proof of non-delivery.
- **no_pending_submission**: verify the original server user, state directory and grant ID. **reconcile_preflight_failed**: check the device lock and unchanged outbox. **grant_id_conflict**: a different operation or damaged record occupies this ID. Check the original approval and both intended targets manually. Do not issue a replacement grant to retry.
- **not_submitted** concerns this write call only. For uncalibrated_target verify the profile mode; for plain_text_only check the [input limits](../AGENTS.md). Never treat a failed later call as evidence about an earlier one.

The ledger lives in ~/.local/state/waydroid-slack-mcp. Each approval ID hashes to a filename. A .pending file is written before the tap and retained even after confirmation; .done records UI confirmation. Keep both. Use the same server user and persistent home directory across restarts. Changing ID, host or ledger defeats replay protection. Store unresolved grants outside temporary directories, in a private persistent directory. After manual confirmation retire the grant; manual checks do not rewrite the ledger.

### Before reconciliation

Wait for the previous process to finish its operation (a client timeout does not cancel a worker). If uncertain, wait for a reachable health check on the same server user. Avoid concurrent controllers. Do not restart a write. The operator must open the same conversation, **not Home**, with a clear composer and the relevant messages, names and anchor visible. For a reply you can also start inside the correct thread with its parent visible. The check hides the keyboard and can back out of that thread; it cannot find the conversation from Home. If a draft remains, inspect it manually rather than clearing or submitting it automatically.

New sends require a native permalink newer than the anchor and the local pre-submit timestamp. Replies also need the correct parent in that link. Keep the host clock synchronized. Clock skew, older pending records without time evidence, missing links or unsupported UI layouts can prevent confirmation. This is not proof of failure. Use distinct text; identical concurrent posts or clock skew can still mislead UI checks. If manual inspection is inconclusive, retain the records and escalate to the operator. Even if the tap itself failed, do not reset the ledger or automate a retry.

### Calibration and limits

For an authorized Waydroid device not yet connected, run adb connect with the verified Waydroid IP and :5555, then verify the device. Do not accept an unexpected pairing prompt. Use `chmod 0600 "$work/grant.json"` after creating the file. Empty or non-string IDs are invalid. Schema errors including unsupported text return invalid_request_or_grant.

The sample's null button IDs mean **no identifier**, not a wildcard. The English label, enabled state and unique match must also agree. Use a verified profile matching your Android UI or stop. Use a new message distinct from visible labels. Only edit an unedited top-level post without attachments; a displayed anchor ending in " (edited)" is ambiguous and rejected. For the [reply and edit examples](../AGENTS.md#illustrations-not-permission), bind anchor_ts to thread_ts or ts respectively and compute a new digest for that envelope.

**Channel mode can send real messages.** This package is tested with simulated screens. Do not use it as a sandbox. It needs mode channel, a C or G channel ID, channel (name without #), anchor_author and the other profile fields above. If the anchor is someone else's, only replies are supported. With explicit anchor text, provide witness and witness_ts on the same screen. For bounded two-pass discovery, omit anchor and witness, set auto_open=true, author (self), anchor_author (peer), anchor_ts (parent), and witness_ts (your editable channel post). Each pass checks at most nine screens. Pre-open the channel if team is unknown, or use the opt-in search route below. Use --locate-anchor with top-level verify_thread=true before replying with the matching thread_ts. Deployment feedback verified split-screen peer location twice. The portable build has simulated coverage; first-pass attachment delivery confirmation remains unverified. Never test in a shared channel without explicit authorization.

An optional grant expires_at is a Unix timestamp in whole seconds. Expiry blocks new submissions, not recovery. Protect .receipt files: they can contain private message permalinks.

### Historical channel replies
For your own older parent, bind the exact channel, team, anchor body, author
and timestamp in the channel profile. Set auto_open to true and supply the
same thread_ts in the request. A bounded scan can move up to eight times;
this is not a workspace search. A mismatch, ambiguous row or draft blocks
submission. If the parent scrolls away after submission, confirmation still
requires an editable matching reply with a fresh permalink for that parent.
Run uv run --locked python acceptance_history.py for a device-free simulation.

### Optional transport recovery

Only for an exclusive headless session with no other users or unsaved work:
set profile `repair_session: true` together with `start_session: true` and
`reconnect_serial` (the already paired Waydroid IP and port). This permits
one interruption of Android during a fresh approved prepare, not on health
checks or reconciliation. It requires a failed targeted connection reporting
"No route to host", a FAILED neighbor on waydroid0, the active user unit
slack-mcp-session.service and display wayland-mcp. Keep it off for shared
devices. A changed IP, authentication prompt or failed recovery requires
operator inspection. Never mint another grant to retry an uncertain send.
Two directed probes must agree. Fresh boots and unresolved submissions
prevent rebuilding. The attempt is recorded before stopping the session;
do not delete the record or change approval IDs to force a second attempt.

### Channel anchors and candidate calibration

For a new channel post with an older anchor, set `auto_open: true`,
`anchor_author` to your own display name and `anchor_ts` to your verified
post timestamp. Omit `anchor`. For a reply to your own post, omit both
anchor fields (keep anchor_author); pass thread_ts or permalink in the
request. Set private=true for private channels. The adapter looks through
up to nine screens, for an editable permalink
with the exact host, channel and timestamp. It checks the parent again
inside the thread. Group channels require a visible author. Omit an unknown
team instead of guessing; open the target channel yourself in that case.
A no-team post stays in-channel for fresh link verification.

Use the following operator commands only in an authorized session:
- `waydroid-slack-mcp --locate-anchor < locate.json` accepts an object
  containing the channel profile under `profile`, with anchor_ts and no
  anchor text. It navigates, may mark posts read and overwrites the clipboard.
- `waydroid-slack-mcp --calibrate-members < probe.json` also requires
  `"allow_temporary_input":true` and a `handles` object mapping verified
  Slack user IDs to usernames without @. Only use a private solo channel
  with an empty composer and a current-page anchor. The probe types transient
  text and may sync drafts. It does not select or send. Check for residual
  drafts if interrupted. The returned members map reflects UI names, not
  proof of account IDs. Recheck mappings in the target workspace.

For bold headings, set native=true and bold_headings=true in send arguments;
put each *heading* on a line by itself. Calibrate profile.bold_label
("Bold text formatting" or "Bold"). Bullets and indentation are literal
characters. Never infer formatting from plain-text readback. A long message
may need the author scrolled into view. If confirmation fails, retain the
original grant and request and reconcile; never send again to test delivery.

## Optional local attachment staging

On the host running the server, before preview or approval:

```sh
uv run --locked waydroid-slack-mcp --stage-file note.txt < ./note.txt
```

This reads up to 8 MiB per file (HTML, PDF, Markdown, TXT or PNG) and
returns the local name, byte count and SHA-256. Use a private outbox.
Existing names are never overwritten. Only stage trusted content; the
extension is checked, not the file format. Reference the same filename in
the request and use --preview before approval. Keep the file for recovery
until the operation is resolved. Staging does not contact Slack or Android,
authorize a message, generate a Slack file ID, or upload a private file.

For peer timestamp lookup, `witness_ts_required` means the editable witness timestamp is missing, malformed or equals the parent timestamp. `witness_not_visible` means the bounded scan did not verify that post, not that it does not exist.

### Long-lived clients

Compare MCP initialize serverInfo.version with slack_check_health source_version.
These fingerprint the runtime source files at startup, not Git or device state.
After an in-place update, restart_client_required reports the new disk_version
without accessing Android. Let active calls settle, reconnect with a fresh
stdio process and compare its handshake. source_unavailable means the source
could not be read. Missing fields on older releases do not establish freshness.
This diagnostic does not block or retry writes. Reconcile unresolved submissions;
never repeat them on reconnect.

For an unresolved reply, retain the optional `verify_stage` from the first
response. It identifies the last check (for example `parent_lookup`,
`reply_search`, `reply_files`, `reply_row`, or `reply_link`), not the root cause.
Do not resend. Use the original request and grant for reconciliation.
A single inline preview can be checked in a busy thread using its own card
and file menu. Split-card previews still require unambiguous attribution
to one reply. This change has offline coverage, not a field diagnosis.

### Search preflight for replies without a team ID

Only for a calibrated channel reply or --locate-anchor. In the trusted
profile set search_workspace to the exact workspace display name, set
auto_open=true, omit team and anchor, and pin host, channel, channel_id,
anchor_author, author and anchor_ts. For peer parents keep witness_ts.
The request thread_ts must equal anchor_ts. Start in empty focused Slack
autocomplete or its exact retained channel query. Do not pass this setting
in tool arguments. It opens a unique exact candidate, verifies the fixed
native channel URL and workspace and returns to Messages before locating
the parent. Opening a candidate can mark it read before verification;
navigation also replaces the clipboard. This is not a fallback from a
failed deep link. Reconciliation never runs this search. A live solo-channel
--locate-anchor with verify_thread=true matched an offscreen parent without
a team ID. No live submission was part of this check.

For ordinary message submissions and reconciliation, `unknown / receipt_conflict`
means stored or newly observed evidence is inconsistent or unreadable.
Do not resubmit, change the grant ID, or remove ledger files. Independently
check the original target. A legacy completion without a receipt can still
replay without a link; this is not a fresh device observation.
