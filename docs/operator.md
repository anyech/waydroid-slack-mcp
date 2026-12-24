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
prevent rebuilding. For each pending record a nonempty matching completion
is required, not just a file named .done. Missing, linked, unreadable or
conflicting records block recovery. This does not resolve an uncertain
channel creation or authorize another attempt. The recovery attempt is
recorded before stopping the session;
do not delete the record or change approval IDs to force a second attempt.

**Scope of recovery_pending.** The check is shared across the state
directory, not scoped to the conversation being sent to. An unresolved
channel creation can block an unrelated operation that needs automatic
rebuilding, even after channel_observed. A schedule attempt with no
confirmed booking banner can have the same effect. Neither observation
justifies writing a completion marker. Keep all ledger files intact.
An independently approved operation on an already working transport
does not need a rebuild and is not blocked by this check. Never use a
different state directory, another approval or a manual restart to force
a retry. Record the first result, verify_stage and display_hint when
available, and inspect the original operation separately.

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

### Native quote paragraphs

With native=true, start each quoted line with a greater-than sign and one ASCII space. Only plain text is supported inside a quote. Use separate lines for links, mentions and bold headings. Plain native messages without markup are also accepted. Preview the exact markup before approval; changing it changes the digest. The client checks toolbar state, restores normal formatting after a quoted paragraph and matches Android's extra leading space only on quoted lines during readback. A confirmed text receipt alone does not verify visual formatting. Never retry an uncertain submission.

### Visible own-message changes (opt in)

Set WAYDROID_SLACK_MUTATIONS=1 only for a trusted, operator-approved channel session. This does not enable writes in scan-only mode. The default whole-post edit remains separate. For either operation provide channel_id, ts (the target message), thread_ts for a reply, expected_text (without the edited suffix), and attachment_names in visible order. Open the correct channel or thread first. The visible author, editable menu, host, channel, timestamp, parent, text and filenames must match.

- slack_update_message with replacements (one to twenty old/new pairs) patches unique non-overlapping spans in reverse order. Use simple ASCII words, digits, spaces and punctuation (.,()/_-). No crossing a mention or unsupported characters. Select plain spans only: matching text does not prove rich formatting was retained. Inspect the final rendering separately.
- slack_delete_file requires delete_filename and delete_slack_file=true. This permanently deletes the Slack file, not just the local attachment or one reference. Verify all affected references before approving. A filename is not a stable file ID. Use only for a uniquely identified disposable file.
  Prefer an independently known `delete_file_id` (F-prefixed). Include it
  in the preview, approval and reconciliation arguments. This opts into a
  native Copy link check of the host, ID and filename before reopening
  the menu. It overwrites the clipboard and rechecks the message and card.
  Omission preserves legacy filename-only behavior. The dialog does not
  expose an ID: this is not an atomic conditional delete. On-device, the native link check on a synthetic TXT accepted the
  independently copied ID and rejected an altered ID. The clipboard was
  blank after both checks. The message time label was used to verify the
  source post because its gutter was obstructed. This verified only the
  file menu helper: no deletion dialog, submit, or full ID-bound deletion
  was exercised. The full ID-bound workflow has only offline coverage.

Preview the exact operation and issue a separate approval for each change. A timeout or unknown result must never trigger a retry. Inspect the editor if preparation failed. Use slack_reconcile_message with the original arguments and approval to check the pending operation. Portable coverage is offline only.

### Experimental channel creation (offline coverage only)

Keep WAYDROID_SLACK_CREATE_CHANNEL unset for normal use. Setting it to 1
adds slack_create_channel, which can create a real channel. Never use a
shared workspace for testing without explicit approval. The operator
must independently verify the account and workspace; a visible name
does not prove a stable team ID. Start on the selected workspace screen.
Set WAYDROID_SLACK_CREATE_CHANNEL_HOST to the exact lowercase Slack host
(e.g. demo.slack.com) for both --preview and the creating process. The
operator-supplied host enters the approval digest, not the caller arguments.
This binds configuration, not the identity of the workspace shown by Android.
Enterprise workspaces may share a host. Never proceed on ambiguous identity.
The form checks the exact selected display name before and after locating Next.
It rejects visible duplicates even across case, compatibility characters,
format controls and spacing. This cannot detect off-screen duplicates or
guarantee the selection remains unchanged during the Android gesture.
Old hostless grants cannot authorize creation or inspection; preserve old
pending records for manual review and do not submit again.
Use --preview with the tool envelope and exact workspace, name and
is_private arguments. The separate approval must use profile.mode
create_channel, a fresh ID, the matching digest and an integer expires_at.
No invitations or other arguments are accepted.

For a private request, the tool may select Private once, then rechecks
the radio state and the native name with its private suffix. It never
switches a private selection to public. Only matching visibility allows
an attempt at Create, at most once per approval. Use --preflight-private-channel
to exercise private selection without creating anything. It requires
is_private=true. Ordinary --preflight-channel still observes the default
without selecting a different option. On Android, the private preflight
matched the name and visibility, cleared the temporary name and returned
to the selected workspace. No real channel creation was attempted.
A mismatch before submission can leave a populated form. Inspect it manually.
If the final UI checks fail before dispatch, the adapter releases only its own
reservations under lock and returns not_submitted; inspect the form before proceeding.
After a recorded attempt the result is creation_unknown, not confirmation.
Dispatch timeouts keep both replay guards. Never retry an uncertain creation.
Preserve the pending record and independently verify the outcome. Never
repeat the operation or issue another approval to resolve uncertainty.
There is not yet a creation receipt or an automatic reconciliation path.

To inspect a pending attempt, disable WAYDROID_SLACK_CREATE_CHANNEL and set
WAYDROID_SLACK_CHECK_CHANNEL_HOST to the same approved Slack host. Open the candidate
channel message page with an empty composer and call slack_check_channel_creation
with the original arguments and original grant. This is a separate observation,
not another attempt. It checks the pending fingerprint, copies the channel
link twice (overwriting the Android clipboard), verifies the host, channel name
and workspace display name, and returns only the channel ID/link and flags.
An expired creation grant can be used to inspect its recorded attempt, never
to create again. channel_observed does not prove the channel is new, who
created it, or that it is public. A visible Private marker in the native
channel header before and after the verified details round trip can set
visibility_verified=true for a private request. A conflicting public
request is rejected. Missing markers mean unknown. This was exercised on
an existing private channel, not a newly created one. The attempt remains pending. No invitation,
creation, retry, or completion marker is produced by this check.

New channel attempts also reserve the workspace display name (case-folded)
and channel name together in a .channel-attempt guard before the click.
A different grant or privacy setting does not release it. Keep this guard
with the replay ledger. It cannot retroactively identify attempts from
older versions, different state directories or renamed workspaces. Do not
retry an unresolved attempt. The guard is not a channel creation receipt.

Local edits reject replacements whose before/after labels could be identical
because of the Android edited suffix. Pending, sending, failed or retry
status labels prevent card verification for edits and file deletion.

New native patch and file-deletion attempts require an explicit integer
expires_at (Unix seconds) in the operation grant. The adapter checks it
before binding the device, between keyboard batches and after refreshing
the final action reference. Expiry can leave an editor or confirmation
dialog open. Inspect the original attempt; never retry an uncertain click.
Read-only reconciliation of pending records does not require a fresh grant.

If approval expires during the final target refresh before the first
send, edit, reaction, pin or schedule long press, the native adapter can
report not_submitted with approval_expired_check_draft. Only this call's
unused reservation is released. Inspect the draft. A timeout during the
gesture or expiry after a scheduling long press retains the pending record.
Neither a stale channel badge nor an observed channel releases an unresolved
creation record for transport recovery.

### Query suggestions from Home

With suggestion queries and a target token enabled, set
WAYDROID_SLACK_QUERY_HOME_WORKSPACE to the exact Home workspace display
name to opt in to from_home=true on slack_query_suggestions. The adapter
checks the selected tab and workspace, opens Search, and requires an empty
field. It does not submit the query or select a conversation. After a
successful lookup it clears only its own query, hides the keyboard and
checks the original Home workspace before releasing results. Navigation
may affect search history. On failure inspect the current screen; an
occupied field is not cleared and Search may remain open. A display name
does not establish a stable workspace ID. Android acceptance covered a
channel suggestion and a people-prefix query with two distinct handles.
An incorrect workspace returned no candidates. Neither result is a
workspace-wide people or channel inventory.

### Open the current account profile from Home

With WAYDROID_SLACK_PROFILE_NAME set to the exact profile header name,
optionally set WAYDROID_SLACK_PROFILE_HOME to a JSON object such as
`{"workspace":"Demo","account":"Alex"}`. The account is the exact
displayed name in the Home user menu, which can differ from the header.
Call slack_read_visible_profile with from_home=true. This navigates to the
current account's profile and returns to Home on success. It checks for
the Edit profile button but never taps it. Results are withheld if the
workspace or account changes. Inspect the current screen on failure.
This is not a stable ID, and cannot authorize a send. Android tests
matched the current account and rejected a different menu name.

### Optional Work email check

Set WAYDROID_SLACK_PROFILE_EMAIL_SHA256 to the lowercase SHA-256 hex
digest of the exact displayed Work address encoded in UTF-8. Treat
the digest as sensitive: it is not anonymization. Do not publish it.
With this setting slack_read_visible_profile requires one matching
visible Work email in Contact Information. The Home path can scroll
the profile once. A mismatch withholds the profile. The response adds
work_email_verified=true, not the address or digest. The tool does
not search by email or establish a stable Slack user ID. On Android,
a digest calibrated from the current self profile matched again on
reopening from Home; a different digest failed on the open profile.

### Start a pinned channel scan at Home

In addition to an enabled fixed-channel from_search scan, set
WAYDROID_SLACK_SCAN_HOME_WORKSPACE to the exact workspace label on Home.
It may differ from the workspace display name in WAYDROID_SLACK_DETAILS_PROFILE.
Call slack_scan_channel with from_home=true, include_links=true and pages.
Do not combine with from_search or a cursor. This is not enabled for aliases,
allowlisted scans or thread scans via this channel setting. Navigation may mark messages read and
overwrites the clipboard. An unrelated search blocks navigation.
Android acceptance on one solo private channel matched three message links
and one known post exactly once. The initial position is Slack's restored
viewport, not necessarily the latest post.

### Start a pinned thread scan at Home

For an existing from_search thread configuration, independently set
WAYDROID_SLACK_THREAD_HOME_WORKSPACE to the exact Home workspace label.
The channel scan Home setting does not enable this. Use from_home=true,
include_links=true, include_parent=true and direction=newer. No cursor,
from_search or open_from_channel is allowed alongside this entry.
Only the calibrated own parent in a solo private channel is supported.
Navigation can mark messages read and overwrite the clipboard.
A native stdio call read 15 screens, returning three replies bound to
the configured parent, including one known attachment reply exactly
once and no gap warning. This is not evidence of universal completeness.

### Obstructed peer thread anchors

For a pinned peer in an already open private group channel, the read-only
locator filters by visible author and exact body digest before opening a
message menu. A visible, verified time label beside the author can open
the menu even on a short row. Without a time label, a pre-gesture margin
obstruction may be skipped within the existing page budget. If every
matching candidate is obstructed, expect message_margin_unavailable.
A failed menu or conflicting permalink stops the scan, not a second
gesture. The peer path has synthetic coverage, not live group acceptance.

The local thread scanner advertises only the start modes allowed by its
opener configuration. A peer opener permits open_from_channel but never
from_search or from_home. A malformed opener (including duplicate JSON
keys) disables automatic thread entry, not an otherwise configured
open-screen scan. Inspect the configured target before using that mode.

When the native autocomplete list contains only loading placeholders,
the adapter checks up to four snapshots before reporting search_loading.
This is not evidence of an empty directory or a missing channel. An
unrelated existing query takes priority and is never replaced. On a
persistent Android placeholder page the guard made no taps or text inputs.
No channel or thread was reached in that run.

A visible Home toolbar is not enough to establish readiness. If the raw
Android Home layout contains the empty feed and active progress indicator
seen on device, health returns unavailable with home_loading. This is a
snapshot, not a network diagnosis or authorization to restart Slack.

On a linked forward thread continuation, continuation_status=no_progress
means a repeated viewport yielded neither a new verified timestamp nor a
newly matching row. This includes long replies that fill the viewport.
The SDK response keeps stop=repeated_view, next_cursor=null and
complete=false. Do not infer the end of a thread from this signal.
An empty filtered result alone is not evidence of a stalled scan.
For a final repeated viewport containing only empty page lists and no
explicit stall marker, the offline thread checker returns
`progress_unverified` (exit 1). Even a matching footer count may include
the checkpoint. This does not invalidate a filtered intermediate page
with a valid handoff to later replies.

Home-originated directory, profile and history navigation also check the
raw feed after verifying the requested workspace and selected Home tab.
If only the loading indicator and empty feed are present, home_loading
is returned before tapping Search or the account menu. This does not
diagnose connectivity or establish whether the requested target exists.

During post readback the adapter may re-read the same channel up to
twice if the exact row disappears before the first link gesture. It
rechecks the header and empty composer each time. It never retries a
gesture or a submission. post_not_visible and reply_not_visible mean
no exact displayed body was available, not proof of non-delivery.
post_ambiguous and reply_ambiguous indicate multiple matching cards.
post_link and post_row distinguish link acquisition from later row checks.
These fixed stage names contain no message text or identifiers.

When an exact post or reply is absent, display_hint may identify one
same-author candidate matching an alternate rendering: mention_display
(calibrated names instead of handles), link_display (URLs instead of
titles), or line_endings (CRLF). The hint is a diagnostic, never proof
of delivery or of the cause. It does not authorize a retry, bind a
permalink or change the approved text. No candidate text is returned.

### Historical confirmation source

On replay, a validated message receipt can expose recorded_evidence:
native_ui for confirmation during submission or native_ui_reconcile for
a later check. This is the source stored with that receipt, not a fresh
observation or proof that the original caller received the response.
Legacy or unrecognized sources are omitted. Keep the original first-call
status separately; do not count a replay as a new successful send.

### Offline list preview

Run `uv run --locked waydroid-slack-mcp --preview-list < plan.json` with a local JSON table:

```json
{"name":"Test","fields":[{"name":"Item","type":"text"},{"name":"State","type":"select","options":["New","Done"]}],"rows":[{"Item":"Example","State":"New"}]}
```

This checks a proposed table, not an existing Slack list. Supply 1–50 fields
and an array of rows (possibly empty). Use exact column names and options.
Supported types: text, date (YYYY-MM-DD), select and multi_select (array of
distinct choices). No users, sharing or permissions. Only counts are returned.
This does not access a device, create a list or guarantee Android support.

For a channel thread reply with attachments, a locator-only profile is not
enough. `reply_editor_not_configured` means the editor ID is absent or invalid;
preparation stopped before connecting to Android. Check the calibrated
`ids.editor` and the attachment and send button mappings. A button whose
identifier is absent in the native UI can have an explicit null mapping.
