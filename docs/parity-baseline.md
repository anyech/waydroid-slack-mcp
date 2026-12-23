# Functional parity acceptance baseline

Baseline: 4599e387507ad78a5ae2968178ba29a2ebcbe655, 2026-12-20.
[Official reference](https://docs.slack.dev/ai/slack-mcp-server/), HTML SHA-256
f781baad7bb3b3556a949b1dd141f9a0a065815efb87cdf9f62a4e30aa7f8855.
This is the historical task inventory for the commit above. See [current
evidence](parity.md). No row is certified fully equivalent. P = partial, M = missing.
Rows group scenarios and must not be counted as official tool names.

## Read and discover

- P Message search: workspace-wide matches with date, sender and content filters, not just visible rows.
- M File search: metadata and authorized content with the same filters.
- M User search: partial name, email and ID, including status.
- M Channel search: name and description, private and public.
- M User conversations: page by type, prefix and workspace; include archived by default; detail, names or IDs.
- M Custom emoji directory: include workspace-specific names.
- P Channel history: collect all pages in order without gaps or duplicate IDs.
- P Thread history: return the correct root and every reply; distinguish broadcasts by message identity.
- M Profile: include custom fields and status.
- M Channel members: collect all authorized member IDs, not autocomplete suggestions.

## Communicate

- P Send: existing channels, direct and group messages, replies, formatting, files and exact destination.
- M Schedule: verify intended time and destination, including delayed execution and no duplicates.
- P Draft and preview: compare formatted output and draft lifecycle; do not submit.
- M Create conversations: create channel, group DM and DM; preserve membership and privacy.
- P Add reaction: match exact message and emoji without removing existing reactions.
- M Get reactions: compare emoji, counts and visible actors.
- M Pin, unpin, list pins: check resource identity and Slack Connect restrictions.
- P Upload: reconcile file ID and bytes, no visibility before completion, optional channel share and text.

## Structured content and integrations

- M Canvas create, edit, share and export: verify permissions and Markdown round trip.
- M Lists create and read: typed schemas and content.
- M Lists update: metadata, columns, select colors and multi-select, record insert and update by name or key.
- M To-dos list: status filters, due/creation sort, Markdown and overdue markers.
- M To-dos create: free text and linked message.
- M To-dos update: completion, reschedule, snooze, rename. Compare epoch seconds, date, local datetime and RFC 3339 offsets in the user's timezone.
- M Salesforce: record search, record-to-channel and reverse lookup, record-channel creation and linkage. Test connected and disconnected users plus admin restrictions.

## Waydroid-only acceptance

Use public Slack documentation to define the expected user outcome. Use
only the native Slack Android app on Waydroid to execute and verify it.
No official MCP connection, tool captures, Slack Web API, separate backend
or developer sandbox in development, testing or acceptance.

Freeze the app version, candidate commit, documentation date and authorized
scope. Record the starting UI, exact task, expected result, observed result,
denials, timeouts and side effects without account data. Require explicit
approval for each external write. Do not reopen old approvals. Never retry
an uncertain submission. When evidence is missing, record the gap rather
than guessing controls or assuming that an unavailable feature passed.

1. Compare search, history and thread fixtures first. Include off-screen
   matches, private conversations, denied access and multiple result pages.
2. Compare native delivery, scheduling, drafts and file visibility separately.
   A local preview is not a saved draft; picking a file is not staged upload.
3. Exercise structured content and integrations under enabled and restricted
   personas. Record unsupported operations as gaps, not exceptions.

For each task record the public documentation date, candidate version, persona, route,
expected and observed result, side effects, denial behavior and evidence.
Use verified, partial, missing or blocked. Mark verified only after all
applicable cases pass. Protocol compatibility and administrator controls
are separate evidence, not inferred from matching tool names. Do not
introduce a second backend or silent write fallback for missing features.

### Search, channel and thread read traces

Run `uv run --locked python parity_reads.py` with a JSON object containing
`reference` and `candidate` on stdin. Compare the same persona, query,
snapshot and sort. The reference is a fixture from public documentation and
authorized Android observations only. Each normalized trace is either exactly
`{"status":"denied"}` or shaped like this:

    {"status":"ok","complete":true,"pages":[{"cursor":null,"next_cursor":null,
      "messages":[{"channel":"C1","ts":"1700000000.000001","author":"U1","text":"demo"}]}]}

Preserve thread_ts and broadcast fields when applicable. Keep page order,
including empty intermediate pages. Do not sort, deduplicate or infer IDs.
Each side may paginate differently. Only mark complete after observing
exhaustion. Screen-local results remain partial. A match is evidence for
one normalized fixture only; this comparator does not fetch data or verify
the normalization. Use synthetic expected fixtures derived from public documentation and
authorized native observations. Never commit captures. Output is a verdict only, with nonzero exit on any mismatch.

### Local discovery comparison

Run `uv run --locked python acceptance_inventory.py` to initialize two
isolated local stdio servers and enumerate their tools without invoking
any of them. This checks only the default and opt-in interfaces of this
local project. It cannot establish behavior or functional parity.

### Known-receipt checks for partial native scans

Use `uv run --locked python parity_reads.py --known-receipts` with a JSON
object on stdin. Supply `receipts` (nonempty, confirmed native results with
message_ts and permalink) and `scans` (ordered structured results with links
and gap_detected from one channel, one thread, or one scoped linked search).
Use only receipts expected in that view. For thread scans use reply receipts,
not the separate parent. Check a broadcast independently in each view.
Do not include grants or persist private captures.

`known_once` means these identities occurred exactly once in the supplied
pages, no duplicate IDs or reported gaps, and unrelated rows may also exist.
This is not full coverage, a cursor-chain check, or a content comparison.
A missing or changed expected identity, mismatched host, mixed thread,
duplicate or reported gap is not a pass. The original full trace comparison
still rejects partial scans.

### Check a chain of channel scans

Run `uv run --locked python parity_reads.py --channel-traversal` with
the same receipts and scans envelope as --known-receipts. Supply linked
channel batches in call order, newest batch first. Preserve resume_cursor
and next_cursor verbatim. A first batch starts with null resume_cursor;
each later one must echo the previous checkpoint. The final batch must
report channel_beginning and no next cursor. The checker rejects gaps,
duplicate identities, invalid time indexes and out-of-order batches.

boundary_linked means the supplied observations form a chain back to the
UI boundary and contain the known receipts. It cannot prove the starting
viewport was latest, detect omissions inside a viewport, authenticate
the trace, or establish complete history. Older traces without the
incoming checkpoint cannot pass this stricter check.

### Check a forward reply chain

Use `uv run --locked python parity_reads.py --thread-traversal` with
confirmed reply receipts and at least two linked thread scans in call
order. Request direction=newer, include_parent and include_links. Keep
the verified parent in the first batch only. The checker verifies the
parent and reply links, checkpoint handoffs, chronological indexes,
strictly increasing batch ranges, known receipts, duplicates and gaps.
thread_linked verifies the supplied span, not the end of the thread.

When reply_coverage is present, --thread-traversal rejects conflicting
native totals, invalid counts, inconsistent status or more distinct
returned replies than the observed total with coverage_conflict. Do not
sum verified counts across calls: the same checkpoint may be observed
twice and filtering can omit verified rows. Partial chains and older
traces without counts can still be thread_linked, never proof of a tail.

The first forward thread batch may also stop with reply_count_matched
and a continuation cursor when positive, consistent native count evidence
is present. A resumed repeated_view with no emitted page is checked for
handoff and count conflicts, then reported as no_progress (nonzero exit).
It is neither a malformed trace nor proof that the last reply was reached.
