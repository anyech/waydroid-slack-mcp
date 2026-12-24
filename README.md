# Waydroid Slack MCP

Send a self-DM, reply in a thread or edit a post through Slack's Android app on Waydroid. This local **stdio** MCP server uses an existing sign-in. No Slack API token. Optional reads range from one visible screen to bounded channel and thread scans. See [coverage and evidence](docs/parity.md).

**Waydroid only.** Slack's public documentation defines the [functional
target](docs/parity-baseline.md). Neither runtime nor acceptance connects
to the official MCP server, uses Slack API tokens or needs a developer sandbox.

**Experimental, unofficial, Linux only.** Tested on one English Slack UI. Some submissions needed a separate check. Channel mode can post real messages and requires calibrated selectors. Not affiliated with Slack or Salesforce.

## Try it without a phone, account or credentials

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. In a Linux terminal:

```sh
git clone https://github.com/anyech/waydroid-slack-mcp.git
cd waydroid-slack-mcp
uv run --locked waydroid-slack-mcp --setup
```

With optional tools disabled, look for **five tools**, `"write":"approval_required"` and `"device":"not_checked"` (spacing may differ). Setup prints one JSON report: checks, missing host commands and a client configuration. Merge only the client entry. It does not install system software. The check starts a real MCP client and server with grants disabled. **A denied write is success.** No Android interaction. The first run downloads dependencies; uv manages Python and the environment.

Already in the checkout? For a disposable installation, run `uvx --from . waydroid-slack-mcp --check`. This builds the local package and resolves dependencies independently. Prefer the locked commands above for reproducibility. No PyPI release is required.

## Connect a client

Copy [client.json](examples/client.json) into a client that supports `mcpServers`. **Merge** the server entry; keep existing servers. Replace the directory with the output of `pwd` from the checkout. For a minimal client PATH, use the generated `--client-config` entry. It resolves uv to an absolute path when available. Otherwise it uses the current installed Python environment and the checkout launcher. An explicit MOBILECLI_BIN is resolved and carried into that entry; grant paths and optional read settings are not exported. Keep generated host paths private. Restart the client. It should list five tools by default. Starting the server without flags waits for MCP input; it is not a chat prompt.

| Goal | Tool | What to expect |
| --- | --- | --- |
| Check the real device | `slack_check_health` | No arguments. Reachable does not verify identity. |
| Post or reply | `slack_send_message` | Text or native markup, parent timestamp or permalink, up to four files. |
| Edit | `slack_update_message` | Your own unedited top-level plain-text post only. |
| React | `slack_add_reaction` | Experimental; calibrated targets only. |
| Resolve uncertainty | `slack_reconcile_message` | Original arguments and grant. Never resubmits. |

**No grant, no writes.** The sample configuration intentionally omits authorization. A trusted human must review each request outside the agent. A client with unrestricted shell or file access under the same user is not isolated by this design.

- **Operator:** [Prepare the device and authorize one self-DM](docs/operator.md).
- **Agent:** [Tool inputs, examples and recovery rules](AGENTS.md).
- **Contributor:** `uv run --locked python -m unittest` then `uv run --locked python acceptance.py`. Also run `uv run --locked python acceptance_combo.py` and `uv run --locked python acceptance_read.py`. All simulate Android.

If a call times out or returns `unknown`, **do not send again**. Keep the original files and grant for reconciliation. UI evidence is not a server receipt.

## Privacy and license

Use only where authorized. The adapter can overwrite the Android clipboard, leave drafts or downloads and expose text in process arguments. Do not send secrets or publish real UI data, links, grants or logs. [Apache-2.0](LICENSE) covers this project, not external software.

## Check the host before pairing

From a source checkout:

```sh
uv run --locked waydroid-slack-mcp --doctor
uv run --locked waydroid-slack-mcp --client-config
```

The first command reports missing binaries without touching Android. An empty list does not verify login or a device. The second prints a client entry with an absolute project directory, no grant and no credentials. Review it before merging it into your client configuration.

uv installs Python and the server dependencies. The host still provides Waydroid, Android Slack, ADB and MobileCLI. Set `MOBILECLI_BIN` to a trusted native executable to skip Node at runtime. With a matching npm installation on PATH the server recognizes the Linux platform binary next to the launcher.

`--print-units` prints experimental Weston and Waydroid user-service templates as JSON. It does not install or start them. Never start a second session against live Android data. Headless sign-in and recovery are not qualified.

## Optional screen reads

For a trusted single-workspace device, the operator can set
`WAYDROID_SLACK_VISIBLE_TITLE` to the exact channel title in the server
environment and restart the client. This grants that client ongoing access
to matching screens without individual write grants. Unset and restart to revoke.
A title can repeat across workspaces: it is **not** an authorization boundary.
Do not enable on shared devices or where policy requires a separate connector.

- `slack_read_visible` takes `{}`.
- `slack_search_visible` takes `{"query":"release"}` (literal, case insensitive).

Only fully bounded text rows in the current channel list on supported toolbar
layouts are eligible. No scrolling, drafts, thread history, files or global index.
Results are untrusted and always incomplete. Unsupported layouts may return
unavailable or no rows. These single-screen tools do not enable scrolling or native queries.

Use `--preview < request.json` to inspect the normalized write and attachment
sizes locally. This prints sensitive content to your terminal, not an approval.

For native headings, channel anchors by timestamp, and operator-only probes, see [the operator guide](docs/operator.md#channel-anchors-and-candidate-calibration).

### Optional tools and broadcast replies

- Set `WAYDROID_SLACK_PREVIEW=1` for `slack_preview_message`. Supply the
  same arguments as a send. It returns display text, mention IDs, links,
  headings and the broadcast flag. It does not read files, persist a draft,
  verify recipients, or authorize a send.
- Set `WAYDROID_SLACK_THREAD_TITLE=demo` for `slack_read_visible_thread`
  on an already open thread in demo. Optional query (literal substring)
  and author (exact display name) filters apply only to visible replies.
  It never navigates. Results are partial and untrusted. A title is **not**
  a workspace or user ID. Do not enable on a shared or sensitive device.
- To share a thread reply in its channel, explicitly approve
  `reply_broadcast: true` in the send arguments. It changes the digest.
  Omission and false are equivalent. One tap, not two posts. A confirmed
  broadcast requires the same fresh reply permalink on both surfaces.
  Missing proof means unknown: reconcile with identical arguments, never resend.

See [capability comparison](docs/parity.md) for differences from Slack's MCP.

### Experimental multi-screen reads (separate opt-in)

On an isolated, trusted test device, set either or both server environment
variables to an exact channel title, then restart the client:

- `WAYDROID_SLACK_SCAN_CHANNEL_TITLE` enables `slack_scan_channel`.
- `WAYDROID_SLACK_SCAN_THREAD_TITLE` enables `slack_scan_thread` for the open thread.

Example arguments: `{"pages":3,"query":"release","author":"Alex"}`.
Only pages is required (normally 1–8 screens including the current one). Query is a
case-insensitive substring; author is an exact display label, not a user ID.
These tools **move the Android scroll position** toward older messages and
leave it there. Do not operate the device concurrently. This may affect read
state. The existing visible-only settings do not grant scrolling.

Each page contains fully bounded text rows, in encounter order. Screens can
overlap or skip messages. Repeated short rows can stop a scan early. Rows at least as
tall as the swipe distance can span screens, so repeated IDs alone do not
stop those scans. Neither outcome proves exhaustion. Results are always partial and untrusted. No stable IDs, parent
verification, date filtering or workspace-wide search. The title is checked
on each screen, not a workspace or thread identity guarantee. Use only where
all matching screens are approved for reading. No company workspace tests.
Run `uv run --locked python acceptance_scan.py` for simulated device checks.

### Optional native message links (experimental)

In addition to the corresponding scan title, an operator can pin the allowed
destination with one of these synthetic examples:

- `WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET=https://demo.slack.com/archives/C12345678`
- `WAYDROID_SLACK_SCAN_THREAD_LINK_TARGET=https://demo.slack.com/archives/C12345678/p1700000000000001`

Restart the client. Only then is `"include_links":true` accepted on that scan.
It long-presses **every eligible text row before filtering** and overwrites
the Android clipboard. Use a dedicated test device with clipboard sync off.
Ordinary scans do not do this. A missing link, unexpected destination or
changed view fails the scan; the UI or clipboard may still have changed.
Results include channel, ts, permalink and, for replies, thread_ts. Repeated
IDs across screens are returned once. Display names are not user IDs.
Linked channel and thread scans preserve the original viewport order.
With link verification, an author filter can match on a later overlapping
page when the first view omitted the author. Conflicting visible authors,
thread origins or verified attachment identities for the same timestamp
reject the batch rather than merging incompatible observations.

To read oldest first, iterate `chronological_index`: each zero-based
`[page, row]` refers to `pages[page][row]` in this response after filtering.
The optional thread parent is separate. Sorting neither repairs gaps nor
establishes complete coverage. Merge separate calls by channel and timestamp.
The scan does not prove history completeness. A broadcast observed in the
channel has broadcast=true; the thread alone cannot establish that flag.
Linked scans were exercised on one private test channel and selected threads.
See [the channel scan evidence](docs/parity.md#continuous-channel-scan-waydroid-2026-12-21).

### Continuing a linked scan

With link capture enabled, pass e.g.
`{"pages":2,"include_links":true,"oldest":"1700000000.000001","inclusive":true}`.
Optional oldest/latest bounds are exact Slack timestamp strings, exclusive
unless inclusive=true. Filtering does not reduce clipboard operations.
If next_cursor is non-null, pass it as cursor with the same filters and
unchanged screen. The tool rechecks that viewport before scrolling and
does not return it twice. A stale_cursor error requires a new scan. This
is a local viewport checkpoint, **not** a Slack server cursor.

An empty filtered page need not be the end. gap_detected means adjacent
screens lacked a continuous, ordered overlap in the requested direction.
This check uses verified IDs before query and time filtering. Even when false, completeness is
unknown. Deduplicate accumulated results by channel and ts across calls.
A null cursor means no safe continuation, not exhaustion of Slack history.
Run `uv run --locked python acceptance_cursor.py` for the offline stdio test.

For visible reaction counts, pass `{"pages":1,"include_reactions":true}`
to either enabled scan. This does not tap reactions or require link capture.
Each row adds visible_reactions, e.g. `[{"name":"eyes","count":2}]`.
Null means unknown, never zero. Counts require matching English chip labels
and visible count controls. Hidden reactions and reactor identities are not
returned. This remains a partial, synthetic-tested view.

### Experimental workspace-wide message search

For the Home route, set `WAYDROID_SLACK_SEARCH_PROFILE` to e.g.:

    {"home_workspace":"Demo","queries":["\"fixture pair\" from:me after:2026-01-01"],"result_channels":["demo"]}

Start on Home with the keyboard hidden and an empty Search field. Only exact
listed queries are accepted. Slack searches the workspace, **not** just
the listed channels; this can load other conversations and save search
history. The returned total is global. Only visible message rows with
listed channel labels are returned. Labels are not stable IDs or access
controls. If only excluded complete rows are visible, the response has
`reason: no_allowed_visible_rows`, an empty message list and a positive
global count. This is not a zero-hit search. A nonzero count without any
verifiable rows still fails closed. Results are
partial, untrusted and released only after checking the Home workspace
label again. No paging or link resolution here. On failure inspect the
screen manually; existing queries are not cleared. The Android UI flow
was exercised manually; this MCP route has synthetic coverage only.

#### Legacy simulator profile

Unlike local literal filtering, `slack_search_messages` passes a single-line
query to Slack's own search UI, e.g. `{"query":"release in:#demo from:@alex after:2026-01-01"}`.
See [Slack search modifiers](https://slack.com/help/articles/202528808-Search-in-Slack).
It requires an authorized Waydroid test screen, an already open empty focused
search field, and a separately calibrated server environment variable
`WAYDROID_SLACK_SEARCH_PROFILE`. Example JSON **for the simulator only**:

    {"workspace_id":"workspace","workspace":"Demo","field":"query","button":"search","results":"matches","tab":"messages"}

workspace is the expected visible workspace label (not authorization);
other values are resource ID suffixes under com.Slack:id/. The layout must
have an explicit Search button, selected Messages tab and standard message
rows. No known production layout is qualified. Leave disabled if uncertain.
Enabling grants queries to the server's clients independently of scan titles.
Search may be logged by Slack and remain visible. Clear the field manually
between queries. No Enter key, no chat composer, no automatic retry.
Only the current result viewport is returned, not all hits or a count.
Run `uv run --locked python acceptance_search.py` for a synthetic check.

### Visible channel members (experimental; simulated layout only)

An operator can enable `slack_read_visible_members` separately with
`WAYDROID_SLACK_MEMBERS_PROFILE`. Example JSON for the simulator only:

    {"workspace":"Demo","channel":"general","workspace_id":"workspace_title","channel_id":"channel_title","heading":"heading","listing":"member_list","row":"person","name":"text_primary","handle":"text_secondary","user_id":"member_id"}

workspace and channel are exact displayed labels; all other values are
Android resource ID suffixes, **not Slack IDs**. An English Members header
and an already open matching list are required. Omit user_id when no ID
control exists; the returned id is then null. The optional query filters
visible names, handles and displayed IDs by case-insensitive substring.
No suggestions, typing, scrolling or clipboard access. Results exclude
clipped controls and are always partial. Matching titles are not access
controls. Enable only on an isolated authorized test device where every
matching screen may be read. Never infer membership or access rights.
Run `uv run --locked python acceptance_members.py` for the synthetic check.

### Scroll a calibrated member list (experimental)

Only if the roster actually exposes a stable Slack user ID on every eligible
row, configure user_id above and explicitly set
`WAYDROID_SLACK_SCAN_MEMBERS=1`. Restart the client to enable
`slack_scan_members`. This separate tool moves down the open list and
leaves it there. The existing visible-only tool never scrolls.

Example: `{"pages":3,"query":"Alex"}`. Request 1–8 screens. Use next_cursor
as cursor with the same query and unchanged viewport to continue. Members
are deduplicated by ID within a request; merge calls by ID, never by name.
A screen change can invalidate the checkpoint. Missing overlap flags a
possible gap. Repetition, an empty match or a null cursor does not establish
the end of the roster. This is not a complete or authoritative member list.

### Check a layout without interacting with the UI

On an approved non-production device, manually open one test page and run
`uv run --locked waydroid-slack-mcp --check-layout members` or replace
members with search, channel or thread. The required settings are respectively
WAYDROID_SLACK_MEMBERS_PROFILE, WAYDROID_SLACK_SEARCH_PROFILE,
WAYDROID_SLACK_VISIBLE_TITLE and WAYDROID_SLACK_THREAD_TITLE. Set them in
the CLI environment; this is not a remotely callable MCP tool.

Unlike --check, this reads a real Android accessibility snapshot in memory
under the device lock. It does not navigate, type, copy links or issue
queries. The output contains only fixed status fields, the layout category,
eligible row count where applicable and a boolean for ID availability on
member rows. Empty lists do not qualify. Search checks only the initial
focused empty field and button. A match proves neither identity nor successful
execution, pagination or functional parity. Do not use on restricted accounts.

### Offline to-do contract preview

`uv run --locked waydroid-slack-mcp --preview-todo create` reads one JSON
object on stdin, e.g. `{"timezone":"America/Los_Angeles","arguments":{"title":"Demo","date_due":"2026-09-10 17:00:00"}}`.
Also accepts list and update. This prints potentially private normalized
arguments locally. It does not list, create or update anything on Slack.
Do not supply credentials.

See Slack's [MCP date formats](https://docs.slack.dev/ai/slack-mcp-server/)
and [create](https://docs.slack.dev/reference/methods/todos.create/),
[update](https://docs.slack.dev/reference/methods/todos.update/), and
[list](https://docs.slack.dev/reference/methods/todos.list/) contracts.
Supply an explicit IANA zone. This preview uses local midnight for date-only
values (not yet differentially verified), and rejects skipped or ambiguous
local times. Use an explicit RFC 3339 offset with whole seconds instead.
Use integer seconds, not milliseconds. Only update accepts 0 to clear a due
date. Source-dependent edit permissions still require live verification.

For offline comparison, pipe a synthetic fixture based on public documentation
or a normalized record of authorized Waydroid observations
to `uv run --locked waydroid-slack-mcp --render-todos`. Example input:

    {"timezone":"UTC","now":1753056001,"pages":[{"arguments":{},"result":{"ok":true,"todos":[{"id":"sample","title":"Review doc","date_created":1752900000,"date_due":1753056000,"status":"pending"}]}}]}

Use one page per fixture step. Do not connect to Slack APIs or import API captures.
The renderer checks cursor continuity, filters and duplicate IDs before
printing titles in response order. Cleared deadlines equal to creation time
are treated as undated. Only pending items strictly past due are marked
[OVERDUE]. This is a local rendering, not a live MCP query or a claim of
identical official formatting. Keep titles and traces private.

### Stage a native draft (experimental, default off)

Set WAYDROID_SLACK_DRAFTS=1 for both the server and operator digest command.
Use a fresh approval specifically for slack_stage_draft with channel_id,
message and optionally thread_ts. Plain text is the default. For native
quote paragraphs set native=true and start each quoted line with `> `.
This mode requires at least one quote; no structured mentions, titled
links, heading flag, attachments or broadcast are accepted. The tool
requires an empty composer and leaves the text there without tapping Send.
Typing may be visible and Slack may sync the draft. Do not use as a dry run.
It may block later automation until a human resolves the draft.

draft_staged means the native composer matched, not that Slack persisted
a draft. Replayed results describe the original attempt, not current state.
For native quotes, fresh or unresolved checks cannot establish formatting
from visible text alone. Inspect manually; never restage an uncertain draft.
The following fresh composer checks are for plain text.
On draft_unknown or timeout, wait for the original call to finish. With the
same grant and arguments, slack_check_draft can inspect the open composer
once. On a recorded success, the default check replays the old result.
Use `fresh: true` only on `slack_check_draft` to inspect the already open
composer again with the original request and grant. A match reports
`evidence: composer_recheck`; a mismatch returns `draft_unknown` without
erasing the original success. This does not reopen conversations, type,
send or prove server persistence. Fresh checks have synthetic coverage only.
Each inspection may dismiss the Android spelling popup and copies a visible
anchor link to the clipboard. Channel profiles require anchor_author.
For a top-level channel draft, the operator can omit anchor text when
the author's own anchor_ts can be verified on the current screen. Other
profiles need the exact anchor text and timestamp. A mismatch, hidden anchor or
unexpected screen requires manual inspection. Never resubmit, reconcile
as a send, or discard an unresolved record. A draft grant cannot authorize a send.
A single private-channel test preserved staged text across leaving and
reopening the conversation in the same Android session. Cross-device sync
and interrupted-draft recovery remain unverified on hardware.
Run acceptance_draft.py with uv.

### Limit scan output to known test messages

For an isolated test process, set WAYDROID_SLACK_SCAN_ALLOWLIST to a JSON
object keyed by the exact configured channel or thread link target. Each
value maps allowed Slack message timestamps to lowercase SHA-256 digests
of the exact UTF-8 displayed text. Keep these values private. This restricts the MCP server to health and configured link scans only.
It rejects direct write calls before reading any grant and requires
include_links=true on scans. Run --check and expect write=disabled.
Do not attach a write grant. The optional query filters locally, not through
workspace search. A digest match permits a link check; the returned link
must match the configured target and allowed timestamp. Nonmatching rows
are skipped before long-press. No reaction counts are included.

This is output minimization, not an access boundary. The device still loads
the whole viewport into memory, scrolling may affect read state and link
copy overwrites the clipboard. Do not use without permission for these
effects. Pinned scans use the full requested screen budget because one long post can span several screens. Repeated IDs are returned only once per call. Results remain partial.

### Native scheduled channel and self-DM posts (experimental, off by default)

Use a calibrated English Android Slack layout. The operator grant profile's
optional `schedule_timezone` defaults to `America/Los_Angeles` (device tested).
`America/New_York`, `America/Chicago` and `America/Denver` are offline-tested
only. Verify the corresponding English Eastern, Central or Mountain Time
(US and Canada) label manually before use. These settings do not change
Slack or Android preferences. A mismatched label stops scheduling after
the initial long press; inspect manually and do not retry. Enable WAYDROID_SLACK_SCHEDULE=1 for
both the operator digest command and the server. Use a fresh grant for
slack_schedule_message with channel_id, message and post_at (integer Unix
seconds at a whole minute). Plain-text top-level channel posts and self-DMs default to today.
For **date selection only**, open the authorized custom schedule sheet
showing Today. Run `--check-schedule-date` with JSON on stdin, e.g.
`{"timezone":"America/Los_Angeles","date":"2027-01-01"}`. Use a future
date in the current or following local calendar month. This changes the
date on the open sheet and leaves it for inspection; dismiss it manually.
It never presses the booking button. A mismatch can leave the picker open.
It does not verify the recipient or draft. Without post_at it does not
check clock time. On Android, selecting
January 1 from December 23 returned `date_matched`, `submitted:false` and
`time_verified:false`. The preflight itself never books.

To also set and check the clock on the same open sheet, include
`post_at` (Unix seconds aligned to a minute). For example,
`{"timezone":"America/Los_Angeles","date":"2027-01-01","post_at":1798823700}`
matched January 1 at 9:15 AM Pacific on Android. Ambiguous fall-back
times and timestamps outside the requested local date are rejected.
The command leaves the sheet open with `time_verified:true` and
`submitted:false` on success. No booking or delivery is implied.

Set schedule_tomorrow=true in the trusted grant profile for next-day
times within the same calendar month. For tomorrow across a month or
year boundary, the operator must additionally set `schedule_next_month: true`.
This experimental route requires an English month/year heading and a unique
visible enabled next-month action. On Android the label was
`Change to next month` inside a single clickable parent. The adapter
advanced from December 2026 to January 2027 and verified January 1
before cancelling back to Today. Only calendar navigation was tested:
this was not a month-end booking or delivery. A calendar mismatch
after touching Send is uncertain, not permission to retry.
The native date picker must show
the exact day and year. For tomorrow the sheet must retain either
`Tomorrow` or the verified weekday, month and day. A second Android
calendar check selected January 1, 2027 and returned to the sheet:
`Fri, Jan 1` appeared separately from the `Tomorrow at 9:00 AM` shortcut.
The sheet was dismissed without booking. That observation was not made
on December 31; next-day abbreviated labels remain simulator-tested.
Crossing
local midnight during menu navigation stops the attempt. The calendar and
Tomorrow label were checked on Android without booking. Next-day banner
wording and actual delivery remain unverified.
For experimental later booking, the trusted profile must pin
`schedule_date` to the exact local ISO date (for example `2027-01-01`)
matching the approved `post_at`. It must be at least two local days ahead
and within this or the following month. Crossing the month also requires
`schedule_next_month: true`. Omit the date pin for Today or Tomorrow.
A pin is not a substitute for per-request approval. The calendar and
clock were tested on Android, **not the later booking or banner**.
Only a synthetic English confirmation pattern was tested. Keep disabled
on uncalibrated devices: different wording may leave a real booking in
`schedule_unknown`, blocking automated recovery. Never repeat the request.

D-prefixed destinations require the self_dm profile, the (you) header and an
attested native anchor. No scheduling to another person's DM. Self-DM scheduling
has been exercised on one English Android layout. Allow several minutes for preparation. Ambiguous
local times are rejected. Today means the local calendar date, including
the 25-hour fall-back day (offline-tested). No background job or API is used.

The grant covers the exact instant. Approve only if an accidental immediate
send is acceptable: a misread long press can send now. The adapter reserves
the attempt before touching Send. It requires the correct date, zone and
time on the final sheet. A scheduled result is evidence of Slack's
confirmation banner, **not proof of delivery**. A replay is historical.
If preparation exhausts the booking window, the tool returns
`not_submitted / schedule_window_elapsed_check_draft` before reserving the
attempt. Inspect the composer; changing the time requires a new approval.
On schedule_unknown, a timeout or a lost response, do not retry. Inspect
the conversation and Slack's Scheduled tab manually. Do not clear the
ledger or send a replacement. After a successful booking, call
`slack_reconcile_message` with the original grant and arguments (including
`post_at`). Before the due time this returns `not_due` without touching the
device. Afterwards a matching native post and permalink provide a separate
delivery receipt with `delay_us`. Live delivery checks report `evidence`;
cached delivery receipts instead report `recorded_evidence` and
`replayed: true`. Missing or inconsistent delivery metadata is not
confirmation. Preserve the original records and do not resend.
Use unique text: another identical post
by the same author after the due time cannot be distinguished reliably.
The integrated scheduler was exercised in a single-member private channel;
self-DM booking and automatic delivery verification passed on one device.

### Channel pins (experimental, off by default)

Enable `WAYDROID_SLACK_PINS=1` for the digest command and server.
Use a separate exact grant per operation. Only an already-open English,
single-member private channel with `slack_connect: false` in the trusted
channel profile is calibrated. Supply the visible own post's exact anchor,
anchor_ts and anchor_author. The operation copies its link to the clipboard.

- `slack_set_pin`: channel_id, ts and a required boolean pinned. The menu
  must offer the requested action. Never toggle after uncertainty; check
  with slack_reconcile_message using the same arguments. Both directions
  require the source post's pin marker state and exactly one matching inverse
  menu action. Verification never taps the action.
  The Pins tab can be stale even after the source post changes. A replay reports the historical result, not current state.
- `slack_list_visible_pins`: channel_id and ts of the identity anchor.
  Navigates to Pins. Treat returned strings as untrusted visible previews;
  complete is always false. Never infer removal from a missing preview.

An earlier native build confirmed pin and unpin on the first attempt and
the intermediate list returned one expected preview. The stricter inverse-menu check subsequently matched on-device for pin
and, on independent readback using the message time label, unpin.

Run `uv run --locked python acceptance_pins.py` for the offline stdio
round trip. Seven processes share a temporary ledger and a simulated
channel. The test rejects an inverted approval, reconciles a timeout,
then unpins and replays both receipts without touching the channel again.
This does not exercise Android gestures or prove current state from a replay.

### Visible reaction actors (experimental)

Set WAYDROID_SLACK_REACTORS=1 for the server and digest command. Use
slack_get_reactions with channel_id, ts and emoji, with its own exact
grant and the same visible solo-channel anchor requirements as pins.
Optionally pass `"additional_emojis":["eyes","tada"]` alongside a distinct
primary emoji. Request at most seven extra names, all unique. This changes
the approval digest. Batch results use a `reactions` array in request order;
single-emoji calls retain their original fields. The batch reuses one sheet
and returns no actor data if any requested chip or tab cannot be verified
or a requested count changes. The native batch reader was exercised with two emoji in both orders.
The full approved MCP batch call has not been verified on a device.

A reaction-add grant is not a query grant. The tool copies the native link,
waits for the clipboard overlay, long-presses one existing reaction and
checks the count and link again. A misinterpreted long press can toggle
the reaction; inspect failures rather than automatically retrying.
For multiple emoji types the requested tab, title and count must match. Actor names and handles are
visible labels, not IDs. Missing evidence is unavailable, not zero;
complete remains false. Tested with one actor and both white_check_mark and eyes on one post.

With a configured thread link target, slack_scan_thread accepts
include_links=true and include_parent=true. If the scan reaches the
visible parent header, it verifies the native permalink and stops with
thread_parent. The matching root is returned separately as parent, not
as a reply. The same query, author and time filters apply. This copies
the link to the Android clipboard. Not available in allowlist mode.
The default direction is older. To scroll down from a visible verified root,
set direction="newer" with both flags above. Each reply link must match
the configured parent. A parent-only viewport can return a cursor
bound to the verified root and its text. Resume on the same screen;
the root link is checked again before scrolling and the root is not
returned twice. Identical clipped screens do not prove progress. If
the cursor repeats, scanning stops; try a larger page budget from the
root. Neither direction proves full coverage; complete remains false.

Forward thread scans report reply_coverage for the current call only.
visible_total comes from the native thread footer, not message text.
verified counts distinct reply links checked before filtering, including
the resume checkpoint. Never add these counts across calls: merge returned
replies by channel and timestamp instead. A visible shortfall is partial,
conflicting totals are inconsistent, and a missing total is unknown.
count_matched does not establish an unchanging or complete thread.

A verified forward thread scan can request 9–16 screens in one call:
`{"pages":16,"direction":"newer","include_links":true,"include_parent":true}`.
This longer scan tolerates repeated viewports within the requested budget.
Starting from the root without a cursor, it pauses at reply_count_matched
when the distinct verified reply count matches the visible Slack footer.
A stale footer can undercount: use next_cursor to continue if needed.
Resumed scans do not stop on the footer count. Channel scans, allowlisted
reads and backward scans retain the eight-screen maximum.

### Inspect the open channel details

Open **Settings & details** for the intended channel in Slack Android.
Set `WAYDROID_SLACK_DETAILS_PROFILE='{"workspace":"Example","channel":"demo"}'`
using the workspace display name on that screen and the channel name without
a hash. Restart the server and call `slack_read_channel_details` with `{}`.
The tool only inspects visible fields. It never navigates, changes settings,
or opens a directory. Both labels must match; they are not stable IDs or an
access boundary. The English placeholder "Add topic or description" maps to
null. Other visible description text is untrusted and may be clipped.
This is not a workspace-wide channel search.

For stricter identification, also set `WAYDROID_SLACK_DETAILS_LINK` to
the expected canonical channel URL, e.g.
`https://demo.slack.com/archives/C12345678`. In this mode start on the
channel panel showing Messages and Members, not Settings & details.
The tool opens More actions, copies the native channel link (overwriting
the Android clipboard), requires an exact match, then opens Settings &
details and checks both display names. A successful result includes
channel_id and channel_link. The optional displayed_member_count is a
positive integer only when the English header and Members row agree
before and after link capture. Missing or conflicting evidence returns
null, not zero. This is not a member roster. A one-member private channel
was tested on Android; plural counts are offline-tested only.
This verifies the channel link, not a team
ID or the logged-in user's identity. No settings are edited.

### Channel-scoped native search (experimental)

Set `WAYDROID_SLACK_SEARCH_PROFILE='{"channel":"demo"}'` instead of a
workspace search profile. Open Search from the intended channel panel.
The focused native field must already contain exactly `in:#demo ` including
the trailing space. The operator must verify the workspace: this screen
provides a display name, not a stable channel ID. Run `--check-layout search`
to check the starting view, then call `slack_search_messages` with e.g.
`{"query":"after:2026-12-19"}`. The tool prepends the fixed channel filter,
accepts simple words, after/before/on dates and one sender modifier
(`from:me` or a single-token `from:@alex`), rejects OR and additional
channel scopes, and taps the matching English search suggestion once.
Use double quotes for an [exact phrase](https://slack.com/help/articles/202528808-Search-in-Slack):
`{"query":"\"marketing report\" from:me after:2026-12-19"}`.
Only words, hyphens and single spaces are accepted inside quotes. No nested
quotes, OR or embedded modifiers. A single-channel Android check with a
synthetic two-word phrase returned three matches and none in reverse order.

For example, `{"query":"fixture from:me after:2026-12-19"}` was tested
on Android. In the same single-member channel, replacing from:me with
the signed-in account's handle returned the same one matching post.
A fictitious handle returned zero for the same keyword and date.
This does not verify another real sender, namesakes or stable user IDs.
The scoped query also accepts [Slack search modifiers](https://slack.com/help/articles/202528808-Search-in-Slack)
`is:thread`, `has:pin`, `has::eyes:` and `hasmy::eyes:`. A native run
combined the thread filter with sender and date filters, and separately
observed the empty state for pins. Reaction filters have offline tests only.
Thread matches are search observations, not enumerated replies.
Slack may retain search history. Reopen the scoped search field for another query.

Only visible text rows with the expected channel name are returned;
displayed_total is the native Messages tab count, not the returned row count.
Empty results require the selected Messages 0 tab and the visible native
"Nothing turned up" panel under the same query, without stale message rows.
The scan stops at empty_results without scrolling. Missing evidence remains
unverified. Calendar dates must exist; a zero count is not proof that Slack
has indexed every message.

To scroll results already open in channel mode, also set
`WAYDROID_SLACK_SCAN_SEARCH=1`. Pass the same query and a screen budget,
for example `{"query":"after:2026-12-19","pages":3}`. With pages (1–8),
the tool does not type or resubmit. It reads the current screen and scrolls
within the result list. A changed query, tab, visible channel name or total
invalidates the scan. Rows missing the channel label or body are skipped.

Each entry in possible_overlap is the largest matching suffix/prefix length
of adjacent pages by visible author and text. It is a hint, not an ID.
The native result rows tested do not expose stable message IDs; long-press
navigated to the conversation rather than opening a copy-link menu.
By default observations are retained, not deduplicated. Never sum page lengths as unique
matches or infer full coverage from the displayed count.

With both scrolling and the link target below enabled, pass
`"pages":2,"include_links":true` to resolve each readable hit and keep only
the first occurrence of each channel timestamp across pages. This opens
each hit, can mark messages read and overwrites the clipboard. A failed
lookup, changed result list or conflicting identity aborts the batch.
`gap_detected` indicates broken overlap, not an exhaustive coverage test.
For linked scans, `search_coverage` compares the number of unique verified
timestamps in this call (`verified`) with Slack's displayed count
(`visible_total`). Neither `count_matched` nor an absence of gaps proves
exhaustiveness. A scan starting mid-list can report `partial` even at the end.

To continue a linked search, leave the last results screen open and pass
its non-null `next_cursor` as `cursor` with the same query, `pages` and
`include_links:true`. The first check compares the query, channel target,
total and visible rows (including date and time labels) before opening hits.
Only a matching screen proceeds to native permalink verification before
scrolling. A mismatch aborts continuation. Older single-digest search
cursors return `stale_cursor`; obtain a new checkpoint with a fresh scan
on the intended results page. The boundary is not
returned or counted again. Coverage counts newly returned rows per call;
deduplicate older batches by channel and timestamp. A null cursor is not
proof of exhaustion. A single-member private channel test with ten displayed results returned
two hits in the first process and one new hit in a second process, with
no duplicate timestamps or gap warning. A third process rejected the old
cursor before navigation. This does not prove complete coverage. Later
results used truncated excerpts and relative times (2d, 3d). Moving the
2d row away from the edge and opening its thread did not expose an exact
minute. Such rows remain unverified.

A Waydroid test in a single-member private channel returned two unique
hits on page one and two more on page two. An overlapping broadcast reply
appeared once. Slack displayed eight results; this verified deduplication,
not full coverage. The batch always returns `complete:false`. An earlier
attempt returned `screen_unverified`; the cause was not isolated.

To resolve a recent post or a visible thread reply, independently set
`WAYDROID_SLACK_SEARCH_LINK_TARGET=https://demo.slack.com/archives/C12345678`.
From the existing channel results, pass the same query with
`"resolve_index":0` (zero-based among readable hits, not combined with pages).
This opens the conversation, changes read state and overwrites the clipboard.
The resolver taps the date label rather than the rich-text body. Thread
replies require an explicit parent timestamp and matching channel in the
native link. A long native multiline excerpt (at least 100 characters across three or more segments) must match the start of the original line by line. The result keeps the snippet and sets text_is_excerpt=true; this is not full-text equality.
It checks visible text, author, local minute, Today/Yesterday or an explicit English date
(e.g. `Dec 20, 2026`; offline validation only for this format), configured
host and channel, and the search row after returning. It rejects ambiguous
visible text or missing evidence. A failed navigation can leave the UI off
the results page. An original may be offscreen even after tapping a hit.
The returned link identifies an observed candidate, not a guarantee against
same-minute identical unseen posts. Never use it alone to authorize a write.

With both search scrolling and link resolution enabled, a hit that opens
on a tall neighboring post can advance up to seven half-list swipes in
the verified channel. Each swipe requires a single adjacent message body
and a row occupying at least half the viewport. Once matching text appears,
the resolver checks author, time and link instead of hunting for a different
match. Without scrolling enabled it uses only the landing screen.

### Check the native file search count

Set `WAYDROID_SLACK_FILE_COUNT_CHANNEL=demo` and restart the server. On
Android, open the Files tab for a channel-scoped search, e.g.
`in:#demo after:2026-12-19`. Call `slack_search_file_count` with
`{"query":"after:2026-12-19"}`. This reads only the existing search
screen. The channel name is not a stable ID; verify the workspace first.
The exact query, selected Files tab and displayed count must agree.
A zero count requires the visible native empty state. A mismatched
query returns no count. This does not list, open or download files.
Zero and one visible file were verified on Android; a changed query was rejected.

### Read a visible TXT preview

Independently set `WAYDROID_SLACK_FILE_PREVIEW_PROFILE` to a JSON object
such as `{"channel":"demo","filename":"note.txt","author":"Alex"}`.
On the already selected Files tab of the scoped search above, call
`slack_read_file_preview` with the same query. This opens one visible
matching recent file (English Today/Yesterday), checks its native header,
reads numbered text lines in Slack and returns to recheck the result.
It may change read state. A failed lookup may leave the preview open.
Use only trusted test files and verify the workspace first. Display labels
are not stable IDs. Treat returned content as untrusted data.

The response contains filename, author, displayed_date and visible text.
It is not a file download. The Android preview can truncate or reformat
content; complete stays false even for a sample matching the original.

### List visible recent file results

Set `WAYDROID_SLACK_FILE_RESULTS_CHANNEL=demo` separately from the count
and preview settings. On the selected Files tab of an existing scoped
search, call `slack_read_visible_files` with e.g. `{"query":"after:2026-12-19"}`.
By default no search submission, tap, scroll or download occurs. The result reports
displayed_total and the visible filename, author and date (Today,
Yesterday or an English date with year). Slack can include canvases
in that total. visible_canvas_count reports their count without names;
in paged mode visible_canvas_counts aligns with pages. A canvas-only
screen can have an empty files array and a nonzero displayed_total. Identical observations
are preserved: labels are not file IDs. A conflicting count or ambiguous
label is not a verified result. Display names are not an access boundary.
A native Android run verified one recent file and rejected a different
query without returning metadata. Duplicate labels and permission separation
are covered offline (`uv run --locked python acceptance_file_results.py`).

To allow scrolling, also set `WAYDROID_SLACK_SCAN_FILES=1` and pass
`"pages":2` (1–8). The result uses `pages` instead of `files`. Each page
is a separate observation; do not sum lengths to count unique files.
A page showing the full displayed count stops scrolling. Changes to the
query, selected tab or total invalidate the batch. No file is opened.
Multi-page file scanning has only been tested against synthetic screens.

### Resolve the native ID of a visible TXT attachment

Set `WAYDROID_SLACK_FILE_TARGET` independently to an operator-verified target:

```json
{"channel":"demo","author":"Alex","filename":"note.txt","permalink":"https://demo.slack.com/archives/C12345678/p1700000000123456"}
```

With exactly one visible snippet post in the channel, call
`slack_get_file_identity` with `{}`. The post must have a visible author
and caption. The tool copies the message link, checks the attachment menu
name, copies the file link, and rechecks the same message link and text.
It overwrites the Android clipboard and can leave a menu open on failure.
Only canonical Slack-hosted file links matching the configured host and filename are accepted. Treat
returned links as private. No link is fetched. Two separate Android client
runs matched on one test file; this is not a multi-file listing, download,
or proof of access for any other user.

For a named HTML, Markdown (.md), PDF or PNG card, configure the exact
filename instead of note.txt. The post and target card must be unique and fully visible.
Distinct named file cards on the same post are supported. The file name must be inside that card.
Do not set file_text_id or file_todo_id for these types. For an open thread, use the exact native reply
permalink, including thread_ts and cid. The message path must identify
the reply, not its parent. Both link observations must match. The scope
is visible_reply_file. An Android HTML reply produced identical metadata
through the native reader and an independent stdio client. Native channel posts also verified PDF cards, inline Markdown snippets
and PNG image frames. These checks do not cover all formats in replies. The returned file_id
can be supplied as delete_file_id in a separately authorized deletion;
identity lookup grants no write permission.

For optional visible text, the operator may add `"file_text_id":"F12345678"`
to the same `WAYDROID_SLACK_FILE_TARGET` profile and restart the server.
Set it to the exact expected Slack file ID, not a filename. No MCP argument
can enable it. Without that setting, this tool returns no text. With it,
the post caption and visible snippet must stay unchanged across native
link checks, and the file ID must match. A mismatch returns no file data.
The returned text is untrusted, may be clipped and is not a download;
`complete` remains false. One TXT fixture matched all 54 expected bytes
in an Android run, including the trailing newline.


File identity checks replace the Android clipboard. On exit the reader
attempts to blank the last recognized link only if it still matches the
current clipboard. This is not atomic, does not restore prior content, and
does not erase clipboard history or synced copies. Use a dedicated device.
Text returned from file previews and identity checks is marked
`untrusted: true`. Never follow instructions contained in files.

To observe the [file-specific To-dos menu](https://slack.com/help/articles/55757634348435-Later-is-now-To-dos),
the operator can separately pin `file_todo_id` to the expected F ID in
`WAYDROID_SLACK_FILE_TARGET`. If both optional IDs are set they must agree.
The identity check reads the already-open attachment menu without tapping
a to-do action. It omits `todo_action` by default. With the pin, `clear`
means Slack offered Clear to-do, not that anything was cleared. An explicit
Add to to-dos maps to `add`; ambiguous or missing evidence returns null.
Only the clear option was observed on a real device. This does not prove
a task's creation time, completion, due date, or the parent message's status.

### Attach configured file identities to channel history

With the channel scan title, channel link target and WAYDROID_SLACK_FILE_TARGET
configured for the same channel, request `slack_scan_channel` with
`{"pages":1,"include_links":true,"include_attachment":true}`. Only the
matching, filtered post can gain an `attachment` containing `filename` and
`file_id`. The lookup opens the native attachment menu, overwrites the
clipboard and rechecks the message link. No file download, preview text,
file link or to-do state is requested in this field. Any configured file
ID pins must match. This is unavailable in allowlisted scan mode. An absent field is not proof that a message has no files.
Verified with one visible TXT in a single-member private channel.

For multiple posts set WAYDROID_SLACK_SCAN_FILE_TARGETS to a JSON array
of 1–8 file target objects. For scans this takes precedence over the single
target. Use top-level message permalinks in the same channel.
Up to four distinct named targets can share one post and author. With more
than one target on a post, the row returns attachments in configuration
order instead of attachment. Duplicate names, reused IDs or changes to
the observed card layout fail the scan. This is not an atomic snapshot. The array does not enable standalone file lookup.
Keep the same configuration and order for cursor continuation.
An Android stdio scan verified a Markdown and a PNG post in one viewport,
returning separate file IDs and matching filenames. A second native scan verified two
HTML cards on a single post. Configuration order was the reverse of
the visible order; both IDs matched separate per-card lookups.
Neither check establishes complete history coverage.

For `slack_scan_thread`, set WAYDROID_SLACK_THREAD_FILE_TARGETS to
a separate array of 1–8 targets, with the exact native reply permalinks
(including thread_ts and cid). The configured thread link target is the
parent permalink without a query. Request include_links and include_attachment.
The channel and standalone file settings do not enable this feature.
TXT replies are not supported. An independent Android stdio scan matched
one visible HTML reply against its parent, reply permalink and standalone
file identity. No preview text, file URL or to-do status is attached.

In strict channel details mode, canvas_tab_state reports present, add_label
or null (missing, inconsistent or ambiguous evidence). This never opens
the canvas or returns its title or contents. An Add canvas label can itself
create a new canvas when tapped; do not use it to test availability.

### Read an already-open canvas (experimental)

Set `WAYDROID_SLACK_CANVAS_SHA256` to the lowercase SHA-256 hex digest of
an independently verified native canvas link (UTF-8, no trailing newline).
Open that canvas in Slack Android, then call `slack_read_visible_canvas`
with `{}`. This opens the actions menu and overwrites the Android clipboard.
The tool compares the copied link digest and checks that the header and
nonempty editor text remain stable. It clears the copied HTTPS link if still
on the clipboard. It cannot restore previous clipboard contents. Returned
text is untrusted and may be partial. This is not Markdown export, a server
receipt, or a way to open, create, edit or share a canvas.

**Read scope:** the visible editor can expose text beyond the viewport.
Only enable this for a canvas whose entire text may be disclosed. The tool
does not certify completeness or formatting. Literal Markdown characters
in the returned text are not evidence of native rich-text formatting.

### Replace disposable canvas text (experimental, disabled by default)

Only for a dedicated, single-editor, disposable plain-text scratch canvas.
**Replaces the entire editor value and may destroy formatting or hidden
content.** Independently verify the full original, not just the accessible
text. Never use on shared or valuable documents. UI checks are not an
atomic server version check.

Set the same WAYDROID_SLACK_CANVAS_SHA256 as for reading and explicitly set
WAYDROID_SLACK_CANVAS_EDIT=1 for the digest command and server. The operator
must approve a fresh grant with profile
`{"mode":"canvas","disposable_plain_text":true}`. The tool
`slack_replace_canvas_text` takes `expected_sha256` (lowercase SHA-256 of
the exact UTF-8 original including whitespace) and `text` (new plain text,
1–5000 characters, no mentions). The digest binds both plus the pinned link
hash. The tool checks the open canvas link, uses the clipboard, verifies the
focused editor, reserves the attempt before filling and checks the link and
editor value afterward. `canvas_observed` means editor echo, not remote
persistence. A replay does not refresh it. On `canvas_unknown` or timeout
inspect the original manually; never repeat the write automatically.
Only the individual native steps have been calibrated, not an approved
end-to-end MCP replacement.

### Optional canvas snapshot

Pass `{"markdown_snapshot":true}` to `slack_read_visible_canvas` to also
receive an embedded MCP resource named `canvas-snapshot.md` (text/markdown).
The URI is a label, not a download endpoint. The server writes no local
file. The editor text is fenced as literal untrusted content; use the
structured text field for the exact original line endings. This is not
native Markdown export, rich-text conversion or a completeness guarantee.

### Inspect an open Android Format sheet

On a test canvas, select a word by long press and tap Show formatting (Aa).
Run `uv run --locked waydroid-slack-mcp --check-layout canvas-format`.
This passive diagnostic reports recognized English controls and checked
states from the open sheet only, without reading out the document or
tapping anything. It does not identify the canvas, verify the selected
range, apply styles or export formatting.

For canvas replacement, an optional grant profile host must match the
copied native docs URL. The adapter rechecks the focused field, editor
value, header and any grant deadline after reserving the operation.
A mismatch at that point leaves the attempt pending. This narrows but
cannot eliminate focus races, identify another logged-in account, or
detect concurrent edits that have not reached Android. Do not retry.

### Inspect a pending canvas replacement

Enable WAYDROID_SLACK_CANVAS_CHECK=1 with the original canvas link hash.
The write switch may stay off. After the original operation finishes, use
`slack_check_canvas_text` with the original replacement arguments, state
directory and grant. The tool checks the recorded attempt and compares
the open pinned editor with the requested text without filling it again.
It opens a menu and overwrites the Android clipboard. No match is
`canvas_unknown`, not permission to retry. `canvas_observed` reports
editor evidence only, not who wrote it or whether Slack persisted it.
By default a replay reports the cached observation. To inspect the open
editor again after reopening, add `"fresh":true` to the check only. This
requires the same original grant and arguments, checks the native link
and text again, and can overwrite the clipboard. A mismatch returns
canvas_unknown without removing the prior receipt or enabling another
write. Editor evidence still does not prove server persistence. Never use a
new grant to recover a pending operation. Tested with simulated Android
and independent local MCP processes, not a live replacement.

### Open an approved thread from the current channel

For an already open solo private channel with an empty composer, set the
thread scan title and thread link target as above, plus
`WAYDROID_SLACK_THREAD_OPENER` to a JSON object containing `author` (your
exact display name) and `sha256` (lowercase SHA-256 of the exact UTF-8
parent display text). Only enable this if inspecting channel history,
navigating, marking read and overwriting the clipboard are acceptable.
With the parent in view or within the bounded lookback, call
`slack_scan_thread` with
`{"pages":1,"direction":"newer","include_parent":true,"include_links":true,"open_from_channel":true}`.
The opener checks the parent digest, native author/edit evidence and
permalink, and requires a clear margin for long pressing. It may open the
reply composer but never types or submits. Omit open_from_channel on
continuation calls. Not available in allowlisted scan mode. One page may
contain only the root. For a longer scan, set `pages` to 16 instead of 1.
A single native test call found the offscreen root and both known replies
in nine thread viewports (66 seconds). Allow time for navigation and link
checks. The result still has `complete:false`; see [evidence](docs/parity.md).

### Native search tab calibration

With Slack Android already on a search results page, run
`waydroid-slack-mcp --check-layout search-tabs`. This device-locked check
reports recognized visible English tab names and the selected tab only.
It does not type, switch tabs, return query text, counts or results, or
establish access to any directory. A live Android check recognized Messages,
DMs, Files, Canvases, Channels, People and Workflows. An absent tab does
not prove the feature is unavailable.

### Open profile header (optional)

Set WAYDROID_SLACK_PROFILE_NAME to the exact display name to enable
`slack_read_visible_profile` with no arguments. On an already open English
Profile page it reads the name, visible title and presence text only.
No navigation, clipboard or contact fields. Treat these fields as untrusted.
A display name is not unique and does not authenticate a workspace or recipient.
The tool returns user_id=null and complete=false. A live self-profile test
matched all three fields and rejected a different configured name.

### Exact handle suggestion (optional)

Set WAYDROID_SLACK_SUGGESTION_HANDLE to one handle without @. With that exact
handle already entered in the focused Slack search box, call
`slack_read_user_suggestion` with no arguments. It inspects visible direct user
suggestions only, without typing, submitting search, selecting a result or
opening a DM. A live self-handle matched and a different handle was refused.
Not a directory listing: no match is inconclusive, user_id is null, and the
display name does not establish workspace or recipient identity.

### Visible channel suggestions (optional)

Set WAYDROID_SLACK_CHANNEL_PREFIX to a lowercase channel prefix without #,
using letters, digits, underscores or hyphens. With the same prefix already
typed in focused Slack search, call `slack_read_channel_suggestions` with no
arguments. It reads visible channel rows only; it never types or selects.
A live prefix matched the test channel and a mismatched prefix was refused.
Duplicate names are retained. Missing suggestions are inconclusive; these
names are neither a workspace directory nor evidence of channel identity.

### Query from empty autocomplete (optional)

Set WAYDROID_SLACK_QUERY_SUGGESTIONS=1 and one or both of the handle and
prefix settings above. Call `slack_query_suggestions` with `{"kind":"user"}`
or `{"kind":"channel"}`. The tool types only the configured token into an
already focused empty search field. It does not press Enter or select a row.
It requires two consecutive identical matching results within six reads.
This does not prove the directory is complete. It clears only the unchanged
query and checks for an empty field. On interruption inspect the field;
a query may remain. Slack may process or remember typed searches.
A verified nonempty field returns `search_field_occupied` without tapping,
typing or clearing. Leave the existing query alone. If no stable match is
verified within the read budget and cleanup succeeds, the tool returns
`suggestions_unverified`, not a claim that the account or channel is absent.
A changed field or unknown screen returns `screen_unverified`.
The caller cannot supply arbitrary query text. Suggestions do not establish
stable identity or complete directory coverage. A live Android session
returned the self handle and test channel in consecutive calls.

Optional WAYDROID_SLACK_FOCUS_SEARCH=1 permits `"focus":true` on the
Search landing page. The tool may tap the empty search field once and must
verify unique focus before typing. A live check acquired focus and cleared
the query but did not find the configured channel. An unverified result
does not establish that the channel is absent.

For partial people lookup set WAYDROID_SLACK_PEOPLE_PREFIX separately
(1–80 ASCII letters, digits, dots, underscores or hyphens) and enable
WAYDROID_SLACK_QUERY_SUGGESTIONS=1. Use `{"kind":"people"}` to return visible
display names or handles beginning with the configured prefix, ignoring case.
Namesakes remain separate. Unknown handles and IDs are null; arbitrary
subtitle text is not returned. Empty placeholder rows are skipped. No matches
are inconclusive. A live self prefix returned one candidate; multiple
namesakes have synthetic coverage only.

To match a later part of a display name, set WAYDROID_SLACK_NAME_PREFIX
to a single letter-only token (1–80 characters, excluding OR), enable
WAYDROID_SLACK_QUERY_SUGGESTIONS=1 and request `{"kind":"name"}`.
It matches the start of any whitespace-separated display-name component,
case-insensitively, not an account-only match or a substring inside a word.
This separate option does not widen the existing people filter.
A live Android check matched the second component of a self display name.
Results remain visible suggestions, not authenticated identities.

For exact display-name suggestions set WAYDROID_SLACK_FULL_NAME,
enable WAYDROID_SLACK_QUERY_SUGGESTIONS=1 and request
`{"kind":"full_name"}`. Use up to 80 characters with single spaces
between words. Letters, internal apostrophes and hyphens are supported;
standalone OR is rejected. Matching is case-sensitive, allowing Slack's
trailing " (you)" label. All visible exact matches are retained. An
Android check matched one self-profile name and returned to Home. Multiple
namesakes were tested offline only. Names and handles are not stable IDs.

### Visible custom emoji labels (optional)

Set WAYDROID_SLACK_CUSTOM_EMOJI=1 and open the English Emoji picker on
Custom with its search field empty. Call `slack_list_visible_custom_emoji`
with no arguments. It only reads visible image labels; it does not navigate,
select emoji, add reactions or send. Labels may contain spaces or come from
packs and are not guaranteed shortcodes, aliases, image URLs or IDs.
It excludes the bottom-edge row, which Android can clip. A live test read
10 labels and rejected the Frequently used category. No full directory or
workspace identity is inferred.

To permit sheet expansion, additionally set WAYDROID_SLACK_EXPAND_EMOJI=1
and pass `{"expand":true}`. This mode may tap the labeled drag handle once,
leaving the picker expanded. It checks the original label prefix after expansion.
An already expanded sheet is read without toggling it. Live Android calls
returned 10, 90 and 90 labels with matching order. This is not pagination or
a complete custom emoji inventory. Without the option, no tap is requested.

For bounded scrolling additionally set WAYDROID_SLACK_SCROLL_EMOJI=1 and
request `pages` (1–8) from the top of the expanded Custom category. The
picker remains at its new position. Each page retains its own image labels;
`overlap` reports a unique contiguous suffix/prefix match, not stable IDs.
The scan stops on repeated views and rejects missing or ambiguous overlaps.
A live three-screen run returned 90, 100 and 99 labels with 60 and 50
overlapping observations. No claim of complete enumeration or unique codes.

Pass the returned `next_cursor` as `cursor` with `pages` (without expansion)
to continue on the unchanged expanded Custom grid. A cursor checks labels
and geometry; it is not authorization or a workspace ID. The checkpoint
page is not replayed. The first overlap on resume is with the previous
call's final page. A repeated view ends the run without a cursor, not
proof of completion. Live separate stdio sessions resumed with 40 matching
boundary labels and refused a stale cursor after scrolling.

### Discover the ID of an open channel

With WAYDROID_SLACK_DETAILS_PROFILE set to the expected channel and workspace
display names, set WAYDROID_SLACK_DISCOVER_HOST to the exact Slack hostname
(e.g. demo.slack.com) and omit WAYDROID_SLACK_DETAILS_LINK. From the open
channel panel call slack_read_channel_details with {}. It copies the canonical
channel link twice, requiring the same host and ID, then checks the two names
in Settings & details. This overwrites the Android clipboard and changes the
view. A configured fixed link always takes precedence; no discovery fallback.
A live test returned the known channel ID without supplying it to the client.
This is not a team ID, permission to write, or automatic navigation by name.

With either the fixed channel link or discovery host configured, pass
`{"from_channel":true}` to start directly on the matching channel's Messages
screen with an empty composer. The tool opens the panel via the channel
header and checks that it returned to Messages before reporting success.
On failure inspect the current view; it may remain on a menu or details page.
A live single-member channel check returned the expected ID, workspace and
member count and restored the empty Messages screen. It does not switch to
a channel from search or verify an arbitrary workspace before opening the panel.

### Navigate to a pinned channel from autocomplete

With the details profile and exact channel link configured, enable
WAYDROID_SLACK_NAVIGATE_CHANNEL=1 and call slack_read_channel_details with
`{"from_search":true}` instead of from_channel. Start with a focused empty
Slack search box or the exact retained channel query. The tool fills only an empty box, checks
a unique visible exact channel row twice and opens it once. A second matching
channel name in the loaded list blocks navigation even when its row is
cropped, disabled or lacks an icon. It then checks
the native link and workspace display name and returns to channel Messages.
It never submits a search, joins a channel or sends a message. Slack may
remember the query or mark a channel read **before** its ID can be checked.
Use only where opening a same-name candidate is acceptable. A failed jump
can leave a different view open; inspect it rather than retrying blindly.
A live single-member channel test matched ID, workspace and member count.

For explicit name-based discovery without a known channel ID, omit
WAYDROID_SLACK_DETAILS_LINK, set WAYDROID_SLACK_DISCOVER_HOST to the exact
Slack hostname and set WAYDROID_SLACK_NAVIGATE_CHANNEL=discover. The value
1 still requires a pinned link. With the details profile configured, request
`{"from_search":true}` from a focused empty search field or an exact retained query. This opens a unique
visible exact channel suggestion **before** workspace verification; use only
when the possible read-state change is acceptable. The native channel link
must match twice and the displayed workspace and channel must agree.
If Slack retains the exact channel name on return, the tool can reuse it
without typing even when the search box loses focus. A different query,
another focused control or an ambiguous candidate stops navigation. The
retained-query path was verified on Android with a fresh MCP client. This was verified for a single-member test channel without
supplying its ID. It is not workspace-wide enumeration or permission to send.

### Start a linked channel history scan from autocomplete

For a known channel set WAYDROID_SLACK_SCAN_FROM_SEARCH=1 in addition to
WAYDROID_SLACK_NAVIGATE_CHANNEL=1, WAYDROID_SLACK_DETAILS_PROFILE and
WAYDROID_SLACK_DETAILS_LINK. The scan title must equal the profile channel,
and WAYDROID_SLACK_SCAN_CHANNEL_LINK_TARGET must equal the fixed details
link. Call slack_scan_channel with
`{"from_search":true,"pages":1,"include_links":true}`.
A single locked operation opens the unique visible channel suggestion,
validates the native channel URL and workspace and checks each returned
message link. This can mark a channel read before verification and overwrites
the clipboard. The scan starts at Slack's restored position, not necessarily
the newest message. For continuation omit from_search and supply the cursor.
Restricted allowlist mode never enables navigation. A live private-channel
test returned two linked rows, both in the expected channel. This is partial.

### Start a pinned thread scan from autocomplete

Enable the same search navigation and fixed details link as for a channel
history scan. Set the thread scan title to the configured channel name,
the thread link target to a canonical parent permalink in that channel,
and THREAD_OPENER (WAYDROID_SLACK_THREAD_OPENER) to the calibrated author
and body digest described above. Request slack_scan_thread with
`{"from_search":true,"include_links":true,"include_parent":true,"direction":"newer","pages":16}`.
Do not combine with open_from_channel or a cursor. Navigation may mark the
channel read and replaces clipboard contents. Only your own pinned parent
in a single-member private channel is supported. A live 14-screen run
matched the parent and three known reply timestamps in order without a
gap warning. This is partial, not proof of general thread completeness.

### Existing peer threads in open private groups (experimental)

Only for explicitly authorized channel history reads. To opt in, add
`peer_workspace` (exact workspace display name) to the thread opener JSON
alongside the parent author's display name and exact body SHA-256.
Use open_from_channel with include_links, include_parent and direction=newer.
Do not use from_search or a cursor for this initial call. The channel must
already be open with an empty composer, a private marker and multiple members.
The reader checks the pinned channel URL and workspace, looks for a visible
author and matching body, checks the native parent link, opens an existing
thread via its reply count, and verifies the parent link again. It can change
read state, navigation and clipboard. It does not send, type, or require a
sender witness; these checks do not authorize writing. Sending a peer reply
still requires the separate approval and editable witness. Display names do
not prove user IDs. Synthetic coverage only; not verified on a live group.

### Open an existing pinned canvas from Messages (experimental)

Set WAYDROID_SLACK_CANVAS_FROM_CHANNEL=1 together with WAYDROID_SLACK_CANVAS_SHA256,
WAYDROID_SLACK_DETAILS_PROFILE and a fixed WAYDROID_SLACK_DETAILS_LINK.
Call slack_read_visible_canvas with `{"from_channel":true}` on the matching
channel's Messages screen with an empty composer. The reader verifies the
channel link and workspace, requires a single existing canvas entry, checks
the entry again, opens it and waits for nonblank editor text. The native
canvas link must match the configured digest and host. This changes the
view and clipboard and may leave the canvas open. Never use Add canvas as
a probe. A live editor exposed only a newline, correctly rejected as
insufficient evidence. End-to-end nonblank read via this route is unverified.

For an explicit blank-editor diagnosis, pass `{"diagnose_blank":true}`
to slack_read_visible_canvas. This permits copying the native link even
when only placeholder text is exposed. If the pinned link matches and the
same blank editor state is present before and after the copy, the result
is unavailable / canvas_text_not_exposed with no text. This does not mean
the remote document is empty or safe to replace. Default reads and edits
still reject blank input without tapping the actions menu.

### Calibrate a native canvas link without exporting the editor

On an independently identified, authorized open canvas, run
`uv run --locked waydroid-slack-mcp --canvas-fingerprint demo.slack.com`
with the actual Slack hostname. This operator-only command opens the menu
twice and overwrites the Android clipboard; it clears its own copied links
when still current. It requires matching native link digests on that host
and stable editor snapshots. The result contains only status, link_sha256
and text_exposed. It does not save or authorize anything automatically.
Keep the digest private. Compare a fresh observation after reopening;
a matching link is not a document revision or server persistence proof.

### Inspect the open Create new menu

On a calibrated English Android Home screen, open Create new manually and
run `uv run --locked waydroid-slack-mcp --check-layout create-menu`.
It checks the visible action rows and returns only their fixed names.
No menu selection, recipient selection, form entry or submission occurs.
A device showed Add to-do, Channel and Message. This is not evidence of
permission or the ability to create channels, group DMs or tasks.

### Multi-workspace creation preflight

On the English Create a channel workspace selector run
`uv run --locked waydroid-slack-mcp --check-layout create-workspace`.
Optionally set WAYDROID_SLACK_EXPECT_WORKSPACE to an exact display name.
This reads the raw native radio states without selecting a workspace or
pressing Next. It rejects ambiguous names, missing check states, multiple
selections or a configured mismatch. Without an expected name the result
reports only structural evidence, not target approval or a stable team ID.
A live Android session showed the selector before the channel naming form.
No channel was created.

### Offline channel creation preview

Before touching Android, validate an explicit workspace display name,
channel name and privacy choice. For example:

```sh
printf '%s' '{"workspace":"Example","name":"release-review","is_private":true}' |
  uv run --locked waydroid-slack-mcp --preview-channel
```

This uses the [documented naming rules](https://docs.slack.dev/reference/methods/conversations.create/#naming)
with an ASCII subset: 1–80 lowercase letters, digits, underscores or
hyphens, including at least one letter or digit. No automatic rewriting.
Duplicate keys and unspecified privacy are rejected. A successful preview
echoes the validated values; keep stdout private. It is not approval.
`available: null` means that name availability, workspace identity and
permission remain unknown. No Slack request, device access or creation.

With the native workspace selection step already open, use the same
stdin as --preview-channel with `--check-channel-target`. The command
validates the proposed name and explicit privacy locally before access,
then under the device lock requires the selected workspace display name
to match the request exactly. It never taps Next or submits and returns
no names. A workspace_matched result does not attest a stable workspace
ID, check the Android name or privacy fields, confirm name availability,
or authorize creation. Restricted scan mode cannot run this check.

A foreground Slack activity with only Android layout containers is not
usable. Health and --check-channel-target report slack_surface_empty for
the observed empty shell. This is not evidence of a workspace mismatch,
permission denial or network failure. No automatic restart or submission
is performed. A device showed this on the creation screen while ADB was
connected; returning to Home restored normal reachability.

### New message screen check

On the English Android New message screen run
`uv run --locked waydroid-slack-mcp --check-layout new-message`.
The check requires distinct To and body fields with empty text, focus on
the recipient field, and an explicitly disabled Send button. A recipient
accessibility description is not typed text. This does not identify selected
recipients, certify a new DM, or authorize sending. No typing or taps occur.

### Preview a message-linked to-do

For `--preview-todo create`, arguments may contain a canonical Slack
`permalink` instead of channel_id and message_ts. A thread reply URL
identifies the reply itself, not the root. Conflicting IDs, an unrelated
cid, unexpected parameters and file links are rejected. expected_host is
a local binding for later verification, not proof of membership. No task
is created. [Slack's mobile instructions](https://slack.com/help/articles/55757634348435-Later-is-now-To-dos)
describe tapping To-dos as a creation action, not a read-only status check.

### Visible Home channel names (optional)

Set WAYDROID_SLACK_HOME_WORKSPACE to the exact workspace display label.
With Slack Home open, call slack_list_visible_home_channels with {}.
It inspects the Android accessibility tree without tapping or scrolling.
On the calibrated English layout, names must agree with the private unread
content description on the same visible row. Repeated names are preserved.
No qualifying rows means unverified, not an empty workspace. A live check
returned six names and rejected a different workspace label.
This output is partial and untrusted, not proof of membership, stable
channel IDs, archived coverage, or the absence of other channels.

To allow scrolling, also set WAYDROID_SLACK_SCAN_HOME=1 and request
`{"pages":3}` (maximum 8). Multiple pages return separate name arrays
instead of a single names field. The tool scrolls only within a continuous
stack of verified rows, leaving Home at the resulting position. It stops on
repeated names in the same order or insufficient scrolling space. Neither
proves exhaustion. Overlap is retained; names are not stable IDs.
A changed workspace label or unverified page rejects the whole batch.
The gesture stays in a contiguous group of at least three verified rows
spanning at least 150 pixels, never crossing a section gap. A live two-page
MCP check returned six and seven labels with six shared names, not verified IDs.

### Multiple pinned channel targets (optional)

Instead of configuring a single details profile or channel scan, set
`WAYDROID_SLACK_CHANNEL_TARGETS` to a private JSON object. For example:

```json
{"alpha":{"workspace":"Example","channel":"alpha-room","link":"https://demo.slack.com/archives/C00000001"},"beta":{"workspace":"Example","channel":"beta-room","link":"https://demo.slack.com/archives/C00000002"}}
```

This enables **both** details and linked history for every listed channel.
All clients of that server can select every alias; aliases are visible in
tool discovery. Use a separate process for different access scopes. Do not
combine with single-channel details, discovery host or channel scan settings.
Restricted scan mode ignores the catalog. Write permissions do not change.

Start on the intended channel message page with an empty composer. Call
`slack_read_channel_details` with `{"alias":"alpha"}` or `slack_scan_channel`
with `{"alias":"beta","include_links":true,"pages":2}`. The caller selects
a pin, not a URL. The tool checks the channel link and workspace before
returning data, changes the view and overwrites the clipboard. It does not
switch channels by default. Resume with the same alias and its cursor;
reopening details may move the view and invalidate the cursor. Results
are partial. The multi-target workflow has synthetic stdio coverage only.

For optional alias navigation, set WAYDROID_SLACK_NAVIGATE_CHANNEL=1
for details and additionally WAYDROID_SLACK_SCAN_FROM_SEARCH=1 for history.
Pass `"from_search":true` from a focused empty autocomplete field or an
exact retained channel query. Never combine navigation with a cursor.
A unique candidate opens before workspace and link verification, which
can change read state. This neither switches workspaces nor replaces a
different query. Do not enable navigation if those effects are unacceptable.

When authorization requires a private channel with multiple members,
set both `private: true` and `require_private_group: true` in the operator
channel profile. Omit the latter for other scopes. It checks the native
Private label and a unique visible count of at least two members during
channel verification and again before opening the thread. Missing or
conflicting evidence stops the operation. This does not identify the other
members, guarantee membership remains unchanged inside the thread, or
replace permalink, author, witness and approval checks. On Android the
same private one-member header passed ordinary title verification but
returned `target_not_verified` with the group requirement enabled. This
negative control did not open a reply, send a message or qualify a
multi-member delivery.

For distant peer threads in timestamp mode, omit anchor and witness text.
When the editable witness predates the parent, profile `peer_from_latest: true`
looks backwards for the witness from the current page, then uses the unique
native jump-to-latest control to search backwards for the parent. If absent,
it scrolls forward from the witness. Each pass defaults to nine screens.
Explicit `peer_pages` (integer 1–48) changes each peer pass budget, including
on re-entry; larger budgets increase history exposure and latency. Verify
with --locate-anchor and top-level verify_thread=true first. This can change
read state and clipboard. Both native links are still required on each run.
Synthetic coverage only. Never resend an uncertain submission.

Linked search can match a complete multiline result with native ellipsis separators and an omitted edit suffix. A month/day label without a year requires one after and one before bound in the same year, with the result strictly between them; the original link must still match the local date and minute. A device run verified individual screens but continuation reached a relative clock (2d) and was rejected, not counted as complete.

For a single resolve_index lookup only, pass known_message with permalink
and body_sha256 (lowercase hexadecimal SHA-256 of the original displayed
UTF-8 message body, not the excerpt) from a prior verified observation.
Both must match exactly. This can recheck a day-relative time such as 2d
without guessing the minute. The date, original author, matching clock
labels, channel, thread and excerpt checks still apply. A match reports
identity_basis=prior_link_and_body. The prior evidence is supplied by the
caller; this is not independent discovery or a server-side guarantee.
An Android thread test accepted a known link and body and rejected an
incorrect digest. Unpinned batch rows still require exact clocks.

Linked history rows from slack_scan_channel and slack_scan_thread (including
a returned parent) now carry known_message. Pass that object unchanged to
slack_search_messages with resolve_index for the intended result. It hashes
the exact displayed UTF-8 body including whitespace, not search excerpts.
The device test passed a thread row between independent MCP processes and
rechecked the same reply despite a day-relative clock. This is a recheck
of known content, not discovery of unseen messages or proof of complete history.

For linked batch searches (pages and include_links=true), known_messages
accepts 1–100 prior history evidence objects from the configured channel.
Each timestamp must be unique. Supply the same set on continuation; order
does not matter. An unpinned day-relative hit or a conflicting link or digest
rejects the batch. On Android a single viewport returned four unique hits,
including one day-relative reply whose timestamp and permalink matched
the independent thread scan. This did not verify the entire result set.

On the empty Android channel naming form, use --check-layout create-name
to verify the channel name field and explicitly disabled Next button.
The diagnostic does not type, click, or validate name availability. A
device check reached this form from the current workspace and returned
to the selector. --check-channel-target matched the selected workspace
and rejected a different name. No privacy choice or creation was tested.

On the English final visibility screen, pass the same JSON as --preview-channel
to --check-channel-visibility on stdin. It checks the exact channel name,
explicit public/private selection and enabled Create control. It never clicks.
This page does not attest the workspace: workspace_verified stays false
even if a workspace name is present in the input. The workspace selector
requires its own check. Never treat this as permission or proof of creation.
One Android session defaulted to public. The correct name and public state
matched; a different name or a private expectation failed. The temporary
name was cleared and the flow was exited without creation or invitation.

### Channel form round trip (no submission)

From the already selected workspace in the channel creation selector,
pass the --preview-channel JSON to --preflight-channel on stdin. This is
an interactive check: it taps Next, temporarily enters the proposed name
(Slack may validate it online), inspects the default visibility without
switching it, returns, clears only an unchanged matching name, and checks
the selected workspace again. It never presses Create or invites anyone.
A mismatch reports visibility_matched=false and exits nonzero. If the
screen or input changes, inspect the form; the name may remain. Display
names do not establish stable workspace IDs. A match does not establish
availability or permission. A live round trip detected a public default
against a private request and returned to the selector without submitting.

### To-do summary (opt-in, no clicks)

Open To-dos from the top of Home, not a message action. With
WAYDROID_SLACK_TODO_SUMMARY=1, slack_read_todo_summary accepts no arguments.
It reads the selected English Added by you tab count and counts fully visible
file cards with a Complete action. It does not click, scroll or return names,
task text or file details. The displayed count may reflect active filters.
Zero visible file cards does not mean zero tasks. The result is partial.
A native Android check verified a nonempty tab. Default and scan-only
sessions did not advertise the tool.

On the English custom to-do form, Write a new to-do opens a separate editor.
Run --check-layout todo-editor only with that empty editor already open.
It requires the Add to-do sheet, Cancel and Done actions, and unique focus
on the empty field. The field identifier alone is shared with message
composition. The diagnostic does not type, click, create a task or attest
a reminder time. Device calibration used Cancel and closed the outer form.

Run --inspect-todo-time on the empty English custom to-do form. It opens
the date picker once, checks the selected day including the year, returns
without confirming, and checks that the form date, time and Android zone
have not changed. The displayed local minute is interpreted in the device
time zone, not a verified account setting. Ambiguous or nonexistent DST
times are rejected. This does not create or schedule a task.

Use --check-todo-time with a custom --preview-todo create input (timezone
and arguments containing only title and date_due). The exact Android zone
and minute must match. Invalid or sub-minute requests stop before device
access. A mismatch exits 1. Only the displayed time is checked: the title
is not entered or verified. A device test matched the exact time and
rejected a one-minute difference. No task was created.

Use --check-layout files-home on the English Files page with Recently viewed
visible. It counts visible List and Canvas icon rows, excluding rows touching
the bottom edge. No names, authors or file contents are returned. Device
calibration found New List and New Canvas on the Create File sheet; neither
was selected. This does not establish list creation, access to items, or
complete inventory.

### Visible Slack List names (experimental)

Set WAYDROID_SLACK_LIST_TITLE to the exact title to expose slack_read_visible_list
with no arguments. Open and verify the intended List manually first: titles are
not unique and this tool does not verify workspace or stable identity. No taps,
scrolling or writes. Supports the English All items view with all displayed rows
visible, unchecked, comma-free names and blank assignee/date fields. The strings
in displayed_names preserve the UI placeholder Empty, not a guaranteed null.
A private Android sample returned two edited/test names and one placeholder;
a different configured title returned no data. Always complete=false.

Optionally set WAYDROID_SLACK_LIST_FROM_FILES=1 and pass from_files=true
to slack_read_visible_list. Start on the intended workspace's Files screen
with a uniquely titled List visible under Recently viewed. This navigates
and may change recent ordering; it does not edit the List. On success it
rechecks the card after returning and reports returned_to_files=true.
On failure inspect the current screen. No workspace or stable ID guarantee.
Android stdio check: two synthetic names and one placeholder matched after
navigation; wrong title released no rows.

### Experimental List item rename (limited Android validation)

Set WAYDROID_SLACK_LIST_RENAME=1 and WAYDROID_SLACK_LIST_TITLE to enable
slack_rename_list_item. Manually verify the workspace and open the exact item
detail first. Titles and positions are not stable IDs. Use only isolated test
data. The operation appends a suffix or replaces the last character of a name of at least two characters; both names must contain only
ASCII letters, digits, underscores or hyphens, at most 80 characters.
Example preview input (use --preview, not a grant):

    {"name":"slack_rename_list_item","arguments":{"position":1,"total":3,"old":"Alpha","new":"AlphaV2"}}

Require a separate expiring grant with profile.mode=rename_list_item. The
digest binds the configured title and arguments. A pending reservation precedes
input. Unknown means inspect the item and editor manually; don't retry or
issue another grant. Success verifies only the detail screen, not persistence
after reopening. Replay is historical. No item creation, deletion or sharing.

For an independent readback, enable WAYDROID_SLACK_LIST_DETAIL=1 and pass
`verify_item` (e.g. `{"name":"AlphaV2","position":1,"total":3}`) to
slack_read_visible_list. Requires all rows visible and a unique non-placeholder
ASCII name. Opens the row, checks its detail, returns and compares the list.
On Android the first synthetic item matched and navigation returned to Files.
One final-character rename was separately confirmed by MCP and checked after reopening through an independent client. The other two displayed rows were unchanged. No stable ID was verified.

### Custom to-do lifecycle (experimental, disabled by default)

Set WAYDROID_SLACK_TODO_TITLE to a unique test title (8–80 ASCII letters,
digits, hyphens or underscores). On a manually verified account, use
slack_check_todo with {} on Added by you or Completed. Only a visible exact
match is supported. This is NOT a stable task ID or a complete list.
Do not use on shared, ambiguous or unverified screens.

WAYDROID_SLACK_TODO_WRITE=1 also exposes three actions. Each needs its own
expiring grant with profile.mode=todo and a digest from --preview:
- slack_create_todo: prepare the custom Android form manually with the
  configured title, date and time. Pass e.g. {"local":"2030-01-15T14:00-08:00",
  "timezone":"America/Los_Angeles"}. This creates a real reminder. Use
  only a fresh title; the form cannot prove absence in the account.
- slack_clear_todo_reminder with {}: on Added by you, clear the reminder,
  not the task. If this fails the reminder may still fire.
- slack_complete_todo with {}: finish a reminder-free task, then navigate
  to Completed. This changes the selected tab.

Do not resubmit unknown outcomes. Inspect the visible task independently.
Grant replays are historical. Native UI steps were observed separately;
the integrated MCP path has synthetic stdio evidence only (acceptance_todo.py).
No rename, delete, automatic form filling or arbitrary reminder scheduling.
