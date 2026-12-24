# What works and what remains

Task evidence as of 2026-12-24. Not a release manifest.
The [25 task groups](parity-baseline.md) summarize [public Slack documentation](https://docs.slack.dev/ai/slack-mcp-server/), not 25 tool names.
See [device observations](parity.md) for which client or deployment was
tested. Evidence from one build does not certify another.

## First release gate: reply under another author's post

In a private channel with one remaining member, the deployed Android
adapter posted one HTML attachment reply under another author's historical
post. The latest submission returned **confirmed** on the first call.
The reply link, parent, author, text and filename matched. Two earlier
submissions required reconciliation; neither counts as first-call success.
The portable adapter independently verified an existing reply with its
parent header scrolled out of view. This is readback evidence, not a fresh
portable send. Do not resend on uncertain results.

This does not close the [multi-member incident](parity.md#peer-authored-threads-open-delivery-verification-gap).

## Evidence and exit criteria

**Partial** means a narrower operation was observed on Android. **Open**
means no qualifying task result; forms, buttons and simulations do not count.
Neither label means the whole group passed. Each line ends with remaining
acceptance work. Require native evidence of identity, permissions, outcome
and side effects for every applicable case, including negative controls.

### Read and discover

- **Message search** — Partial: channel paging and scoped links. Verify workspace MCP queries, filters, zero results and complete pagination.
- **File search** — Partial: visible files and a TXT preview. Verify filtered multi-page results and full content by stable file ID.
- **User search** — Partial: name and handle suggestions. Verify exact email and ID lookup, status and namesakes.
- **Channel search** — Partial: name prefix and link discovery. Verify description search and public/private coverage.
- **User conversations** — Partial: visible Home entries. Verify joined and archived conversations, types, workspace boundaries and all pages.
- **Custom emoji directory** — Partial: overlapping label grids. Verify exact workspace shortcodes and the end of the directory.
- **Channel history** — Partial: one solo channel reached its beginning. Establish both boundaries and compare every identity in a multi-member fixture.
- **Thread history** — Partial: linked replies and checkpoint handoffs. Establish an actual end, not just a repeated view or count match.
- **Profile** — Partial: visible self fields. Verify custom fields and statuses for authorized profiles by stable ID.
- **Channel members** — Open: counts only. Recover all member IDs and verify membership across pages.

### Communicate

- **Send** — Partial: posts and replies in calibrated conversations. Close the peer reply gate above; verify direct and group destinations, formatting and files.
- **Schedule** — Partial: same-day Pacific delivery. Verify next-day and later booking banners, due-time delivery and absence of duplicates.
- **Draft and preview** — Partial: plain draft re-entry in one app session. Verify formatted draft lifecycle and fresh MCP inspection without submitting.
- **Create conversations** — Open: channel form only. Verify creation receipts, privacy and exact participants for channel, DM and group DM.
- **Add reaction** — Partial: isolated own reactions. Verify the actor and unchanged existing reactions in shared conversations.
- **Get reactions** — Partial: two tabs with one actor. Match all actors, counts and emoji across pages.
- **Pin, unpin, list pins** — Partial: solo-channel round trip. Verify permissions, full inventory and Slack Connect exclusions.
- **Upload** — Partial: native attachments and file identities. Verify byte fidelity, visibility before completion and optional sharing. Local staging is not remote upload.

### Structured content and integrations

- **Canvas create, edit, share and export** — Partial: visible plain text; later persistence inconclusive. Verify stable document identity, sharing, durable edits and Markdown export.
- **Lists create and read** — Partial: native creation and MCP readback of visible names and one item detail. Verify MCP typed creation, stable identity and full readback.
- **Lists update** — Partial: MCP renamed one item and an independent client verified the change after reopening. Verify metadata, columns, select colors and rows by key and name.
- **To-dos list** — Partial: one synthetic title observed after reopening Completed; MCP reads simulated. Verify actual tasks, filters, sorting, Markdown and overdue markers.
- **To-dos create** — Partial: native custom task created with reminder; MCP form submission simulated. Verify free-text and linked tasks with correct due times.
- **To-dos update** — Partial: native reminder removal and completion, MCP simulated. Verify MCP writes, rename, snooze, rescheduling and timezone conversions.
- **Salesforce** — Open: verify record search, channel mapping in both directions, creation, linkage and applicable permission limits.

## When to stop

Close a group only when all applicable outcomes are evidenced. Keep an
unavailable native action explicit rather than substituting another backend.
If an approval or fixture is missing, name it once. Do not count another
unchanged replay or another adjacent UI calibration as closing that gate.
