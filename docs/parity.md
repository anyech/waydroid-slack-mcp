# Functional coverage, not a drop-in replacement

[Task status and exit criteria](task-status.md) · Reference: [Slack MCP server overview](https://docs.slack.dev/ai/slack-mcp-server/).
These are task-level comparisons, not claims of identical tool schemas.
The adapter uses the Android app, not Slack API tokens or server receipts.

- **Post and reply:** existing conversations with calibrated profiles.
  Includes opt-in native formatting and one-submit channel broadcasts.
  Scheduling is limited to plain text in channels and self-DMs. Same-day
  Pacific delivery was observed on Android; Eastern, Central and Mountain
  have offline tests only. Opt-in next-day selection within the same month
  reached the Tomorrow confirmation screen, not a verified booking or delivery.
  Delivery is not guaranteed. Native quote rendering and direct confirmation
  were observed on a separate deployment candidate. The portable adapter
  has offline tests for quotes, selective edits and permanent file deletion.
  A file deletion can affect all references, not just the target message.
- **Preview:** local formatting and mention ID preview (not identity verification). Optional native plain-text staging, no confirmed server-side draft persistence.
- **Files:** local byte staging is not a private server upload. Native
  delivery supports up to four calibrated attachments with a message.
  A single recent TXT fixture was checked on Android through the Files tab
  and an independently verified post link. Metadata, stable file ID and
  visible text matched. No general download, signed URL or remote management.
- **History:** opt-in channel and thread scans check native links and
  support viewport checkpoints. The tests below do not establish complete
  coverage. A forward scan found both known replies in a two-reply thread.
- **Search:** Android channel-scoped date search, zero matches, overlapping
  result pages and two recent post links were exercised. Workspace-wide
  Android UI checks covered a keyword, exact phrase, sender and date
  filters and a zero-hit control. The Home-based MCP route has only
  synthetic coverage; no end-to-end workspace MCP claim. Linked channel search can resume on the last
  results screen. On Android two clients returned two then one new hit;
  a third rejected the stale checkpoint. One four-hit viewport included
  a day-relative reply verified against a prior link and displayed-body
  digest. This is not discovery for unknown relative-time messages.
  Visible results can omit clipped rows.
- **Channels:** on Android, an exact suggestion led to a test channel whose
  ID was discovered without prefilling it. The adapter compared two copies
  of the native link and checked the displayed workspace and channel name.
  This can change read state before verification. Suggestions alone are not
  identity evidence. Home scrolling exposed overlapping private unread names,
  not stable IDs or an inventory of joined and archived conversations.
- **Channel creation:** a private preflight selected Private and returned
  without submitting. Only simulated clients attempted Create. An existing
  private channel passed identity and visibility checks, which do not
  prove who created it. No invitations or verified creation receipts.
- **People and profiles:** a self handle, partial name and later name token
  matched in autocomplete. A Home-originated Android people query returned
  two distinct handles matching the configured prefix and returned to the
  same workspace. A wrong-workspace control returned no personal data.
  The open self profile exposed the display name,
  job title and presence. No stable ID, email lookup, complete custom fields
  or multi-person identity proof. A display name cannot authorize a send.
- **Channel members:** the header and member count agreed for a private
  test channel but the member list exposed no usable rows. This does not
  establish an empty list. Member ID pagination remains simulated.
- **Custom emoji:** Android exposed image labels, including spaces, not a
  verified list of shortcodes. Three screens overlapped and a separate
  process resumed on a matching grid. This checks continuity at a boundary,
  not workspace-wide completeness. See [operator options](../README.md#visible-custom-emoji-labels-optional).
- **Reactions and pins:** one actor and two different emoji tabs were
  verified, not complete multi-user coverage. See pin restrictions below.
- **Lists:** Native Android creation produced three blank rows. Two were
  populated, the first renamed, and both values verified after reopening.
  Separately, the portable MCP client opened the recent List from Files,
  read two names and one blank placeholder, verified the first item in
  detail and returned to Files. A wrong title released no data. This is
  not stable ID verification. MCP renamed one item after a no-submit focus failure; independent reopen verified it; typed
  creation, full field coverage and sharing remain unverified.
- **To-dos:** the native Added by you count and visible file-card count
  were observed without returning task names. The empty custom editor and
  the displayed reminder minute were checked, including a one-minute
  mismatch. A private synthetic Android item was created with a future reminder,
  the reminder cleared and the item completed. Reopening Completed found
  the original title once. No rename action was found. The MCP lifecycle
  passed synthetic stdio only; full task inventory is unverified.
- **Other surfaces:** no full Canvas or Salesforce parity.

Verification: run the unittest suite and acceptance scripts with uv. Synthetic
screens exercise the contract; they cannot establish compatibility with a
particular workspace, mobile release, or enterprise policy.

### Native channel pins: limited MCP round trip verified

The [public feature list](https://docs.slack.dev/ai/slack-mcp-server/)
distinguishes pin, unpin and list. Slack Connect excludes pin and unpin.
The [help article](https://slack.com/help/articles/205239997-Pin-messages-and-bookmark-links)
describes desktop menus; do not infer Android labels or availability from it.
The scanner's operator allowlist is not Slack's Pins tab.

For an approved, non-shared test channel, identify one synthetic top-level
message by workspace, channel and native permalink. Record the initial
pin state. Stop on ambiguity or an existing pin. With explicit authorization
for both changes, pin once, reopen Pins and match the same permalink;
unpin that message once and verify removal after reopening. A missing
row in a partial list is not proof of removal. Do not toggle on timeout.
Neither a self-DM nor a local bookmark qualifies as a channel pin.

Observed on an English Android layout in a private one-member channel:
long-press the verified message, expand More actions and scroll the sheet.
Pin to conversation changes to Unpin from conversation. The marked row has
a Pinned indicator. Open channel details → Pins, match author and content,
then open the entry and verify its original permalink. This jump can show
a history view without a composer. After unpinning, the details count
still showed one even though the Pins list showed its explicit empty state
and the same message menu offered Pin to conversation again. Never use
the tab count alone to infer state or repeat a mutation.

The integrated adapter also exercised two separate existing posts in one
private solo channel. Independent reads returned both previews, then only
the expected remaining preview twice, then the explicit empty state.
Both original links and their unpinned indicators were checked afterwards.
One of the four mutations needed reconciliation with the original grant;
no mutation was retried. This is not evidence of exhaustive pagination,
multi-member behavior or guaranteed first-call confirmation.

On one Android layout the private channel header reported one member,
but All Members showed no rows, even after switching tabs. For diagnosis
only, run --check-layout members with WAYDROID_SLACK_MEMBERS_PROFILE
set to {"channel":"demo"} (replace demo). A recognized blank layout
reports member_rows_not_visible and exits nonzero. This is not a zero
count, identity proof, or usable roster configuration. Do not reuse the
diagnostic profile to run a server.

Channel history: stop=channel_beginning means the Android list exposed a
native introduction block with the matching channel name and explicit
English beginning notice. Observed on a private solo channel on screen
two of a five-screen scan. Neither this nor a repeated viewport proves
gap-free retrieval. The adapter still reports complete=false.

### Channel history checkpoint exercise (Waydroid, 2026-12-21)

In a single-member test channel, five known synthetic messages were
identified across separate observations: two scheduled posts, a broadcast
reply with the expected parent, and two older posts. The first eight-screen
report was lost in the test harness. A fresh checkpoint at the current
viewport and two subsequent calls reached the native channel beginning
without repeating the checkpoint post. The final cursor was null.
The recent messages were verified again after restoring the viewport.

This verifies recovery from a lost report, not uninterrupted coverage.
Absence of a jump-to-latest control did not prove the viewport was current.
Clipboard contents and scroll position can change; no messages were sent.

### Continuous channel scan (Waydroid, 2026-12-21)

Three independent stdio clients followed the preceding cursor, starting at
two known recent scheduled posts. Results (screens / new rows / stop):
8 / 4 / limit, 8 / 1 / limit, 4 / 1 / channel_beginning. No join flagged
a gap. The five known messages each matched once, including the broadcast
with its expected thread parent. A separate first-screen check at the
beginning identified the membership event and earliest known post.
The final cursor was null. Recent posts were visible again after restoration.

This exercises one static, single-member conversation, not general history
completeness. A subsequent fix preserved the caller's navigation profile
during link validation; a live single-screen scan followed by a same-device
channel header check passed. The three-client scan preceded that fix.

### Visible file results (Waydroid, 2026-12-21)

An independent stdio client enabled only the optional visible file results
reader on the existing Files tab of a scoped, single-member channel search.
The exact date query returned one file, matching the synthetic TXT name,
author and Today label, with displayed_total 1 and complete false. A
different date query returned unavailable / screen_unverified and no file
metadata. The reader did not tap or navigate; setup used Android Back to
leave the existing preview. This does not verify stable file IDs, multiple
pages, original file bytes or workspace-wide search.

### Channel attachment actions (Waydroid, 2026-12-21)

On an authorized channel, open the Android Attachments sheet and run
`uv run --locked waydroid-slack-mcp --check-layout attachments`.
The command does not navigate or select anything. It reports only known
visible action labels with enabled, clickable rows. In a single-member
channel the observed actions were Upload a file, Create a List Item,
Recent canvases and Recent files. This does not establish access to any
specific list or canvas. In particular, creating an item is not creating
a list, and a recent-items picker is not a channel-scoped directory.

Slack documents mobile creation via the workspace Files surface for
[Lists](https://slack.com/help/articles/27452748828179-Use-lists-in-Slack)
and [Canvas](https://slack.com/help/articles/203950418-Use-a-canvas-in-Slack).
That surface was not opened as part of this channel-only check.

### Linked channel search — five-viewport device check

Starting at the top of a static, single-member private channel search, one
Waydroid MCP call verified 12 observations across five viewports. The counts
of newly returned message timestamps were 2, 2, 2, 2, 0. The eight unique
timestamps matched the displayed count, including two scheduled posts and
one broadcast reply counted once. The first two viewports had no shared
verified timestamp: `gap_detected: true` remained appropriate despite
`search_coverage.status: count_matched`. This is not proof of completeness.

With the adaptive linked-search stride, the same five-viewport device
check returned 2, 2, 1, 2, 1 new timestamps. All four joins had verified
overlap. The displayed and unique counts were both eight, with one broadcast
and two scheduled messages. The unchanged gap detector reported false.
This static sample does not prove completeness for other layouts or live
result changes. Unlinked scans retain the original half-viewport stride.

### File results: single-page stopping on Android

In a scoped search with one visible TXT and a displayed file count of one,
two independent stdio clients exercised the paging option. With scrolling
disabled the server rejected an eight-page request. With it enabled the
same request returned one page, one row and `complete:false`, without
invoking the swipe helper. A mismatched date query returned no metadata.
This does not exercise scrolling between real file rows or prove stable
file identity. No files were opened, uploaded or downloaded in this check.

### Member filtering boundary

On a private channel reporting one member, the unfiltered Android member
page had no rows. Neither the account handle nor the display name yielded
a member row. Clearing the filter restored the empty container. This does
not establish that the member is absent. The calibrated reader now rejects
empty or wholly clipped lists and active native filters before local matching.
A local filter can still return zero matches on a verified nonempty page.
Successful roster extraction remains unverified on this device.

### Native first-reaction shortcuts

For an approved own post without existing reactions in a calibrated solo
private channel, the first_reaction profile accepts white_check_mark,
eyes, tada and +1 only. Each must be present as a unique matching shortcut
in both Android trees and report enabled, unchecked and unselected.
One device check verified all four button identities without tapping.
No custom emoji directory was opened. A subsequent native calibration on a verified own test post used the
candidate shortcut selector for +1, observed exactly one
`+1 emoji, 1 reaction` chip and restored the original no-reaction state.
Default receipt verification requires an explicitly selected chip. On the
tested Android build an own eyes reaction had no simplified selected field
and the raw flag was false. For a solo private first reaction only, the
operator may set profile.first_reaction_handle to the exact native secondary
label. This opts into opening the reaction sheet by long press, checking one
actor with that handle and the exact author plus ' (you)', then verifying the
count and original permalink again. The receipt does not expose actor data.
A device readback rejected a different handle and matched a handle calibrated
from the same sheet in a prior observation. The test reaction was removed and
zero reactions rechecked. This is not an independent stable user ID check or
an end-to-end MCP approval test. Never retry an uncertain reaction.

### Batch reaction detail calibration

On one synthetic post in a private single-member channel, the native reader
queried eyes and white_check_mark in both orders. Each invocation used
one reaction long press for both tabs and a separate message long press
for the permalink check. Both tabs showed one actor and a count of one.
The self display label included a (you) suffix; the account handle matched.
The API preserves the original labels, not a guessed member ID. Both
temporary reactions were removed and the original post link and empty
reaction state were rechecked. This was an adapter-level device check,
not a real MCP grant round trip or a multi-actor test.

### Native channel canvas observation

On one private test channel, the clickable parent of Add canvas opened
an Untitled WebView editor directly. Reopening the channel sheet showed
a persistent canvas tab. Treat this as a write, not a discovery gesture.
No text was entered or shared separately. The strict channel details
reader only observes the tab before and after channel link capture.
This does not implement MCP creation, editing, sharing or export.

### Native canvas edit and reopen

The existing blank channel canvas was identified by its native Copy link
action (workspace and file path components), not just the Untitled title.
The focused WebView editor accepted two synthetic plain-text lines. After
leaving the editor, selecting the exact channel suggestion restored the
canvas directly rather than the message list. A fresh native link matched
the original and the editor exposed all 40 characters including the line
break, exactly. No separate share action was used. The sample was retained.
This was Android UI calibration, not an MCP write or Markdown export test.
A channel jump must not assume that the message composer is active.

### Visible canvas via local MCP

On the retained Android sample above, the local stdio client saw a
non-read-only tool, rejected a caller-supplied target and returned the
exact 40 characters with `complete=false` and `untrusted=true` for `{}`.
The native toolbar exposed two text rows. This checks only an already-open,
operator-pinned canvas. Rich formatting, complete export, other permissions,
and MCP creation, editing and sharing remain unverified.

### Native canvas editor text boundaries

A single pinned test canvas retained 48 literal characters containing heading,
bold and list syntax. No separate formatting evidence was exposed. A second
sample with 65 numbered paragraphs plus start/end lines returned all 2,739
characters through the stdio MCP reader from a single 689-pixel-high editor.
The original 40-character text was restored. This tests plain-text transport
only, not Markdown rendering, complete export or server-side version history.

The tested Android canvas menu exposed Copy link, Share in Slack and
Save for later, not an explicit Markdown export. The optional embedded
Markdown snapshot reproduced a two-line fixture as a literal code block
over stdio. This does not establish that native export is unavailable on
other layouts, or that the snapshot preserves formatting.

### Android canvas formatting visibility

[Slack's mobile instructions](https://slack.com/help/articles/203950418-Use-a-canvas-in-Slack)
say to start typing to reveal the formatting bar. On the pinned test
canvas, focus and a selection shortcut exposed no identifiable formatting
action in the regular or multi-window accessibility tree. A hardware-key
probe did not change the observed text. A verified editor fill changed
40 characters to 41, but still yielded no identifiable formatting toolbar
or style state. The original text was restored. This tests the observed
WebView and input methods only; it does not establish that the visual
toolbar is absent or that other Android clients cannot format text.
Do not infer formatting from literal markup or tap guessed coordinates.

A later visual probe found the toolbar after an actual word long press
and keyboard appearance. Show formatting opened a separate Format sheet.
The raw clickable parent exposed checked, not selected. The diagnostic
identified 14 controls and the body style. One Bold tap did not yield
a checked state; the style change was not confirmed or retried. Plain
text equality does not prove that all styling is unchanged.

### Canvas selection evidence

On the test WebView, the initial IME offsets matched a newly selected word.
Extending the highlight by keyboard visibly changed its width but left the
reported initial offsets unchanged. Neither Ctrl+C nor Android KEYCODE_COPY
replaced a fresh clipboard marker. Do not use those initial offsets to
authorize range formatting. The passive Format diagnostic explicitly returns
`selection_verified: false`. No style action was taken during this probe.
The pinned editor text matched the original after dismissal.

### Android floating Copy action

A visual check on the synthetic canvas located the system floating Copy
action and confirmed the highlighted word before invocation. One four-letter
selection produced an exact clipboard match. A different five-letter
selection left the clipboard at its previous blank marker at the observation
time. The visible selection disappeared after Copy. Even a successful
clipboard match is therefore historical evidence, not proof of the current
range for a later formatting action. Do not use it to enable style writes.
No formatting command was issued during this check.

### Native known-receipt coverage

One scoped, linked channel viewport matched four previously confirmed
identities (two scheduled posts, a broadcast reply, and a TXT post)
exactly once. Removing or duplicating one observed row in memory produced
the missing and duplicate verdicts. The actual scan remained partial.
Thread batches with a separate parent must also agree on its host, channel
and root timestamp; this additional check was tested offline.

### Native thread receipt coverage across processes

From the scoped test channel the verified long parent was located after
nine swipes. The channel and thread links agreed. Two independent stdio
clients scanned six and five viewports using the same checkpoint chain.
One known reply appeared in each batch, in expected order, with neither
gap flag set. The combined receipt check returned known_once. Replacing
the explicit root in memory with another valid channel post returned
parent. This is a static two-reply fixture, not a complete-history claim.

### One call from channel to pinned thread

Candidate ca9d7fd, single-member private channel, static fixture. The
preflight established the expected root and moved it offscreen before the
call. With a 16-viewport budget and open_from_channel enabled, one local
stdio call verified the root and returned the two known reply timestamps
once each, in order, on thread viewports four and nine. The result was
known_once, gap_detected=false, stop=reply_count_matched, complete=false.
The call took 66 seconds, excluding fixture setup. An earlier outer
timeout supplied no usable evidence. No messages were sent or edited.

### Chronological index on a reverse thread scan

On a single-member private channel, a one-page native scan first verified
both known reply links. After moving to a viewport containing only the
newer reply, a two-page scan returned one new row per page, newest first.
Following chronological_index returned the two expected native timestamps
oldest first. Both parent timestamps matched and gap_detected was false.
No message was created or changed. This static result remains incomplete
by contract and says nothing about live updates during pagination.

### Peer-authored threads: open delivery verification gap

Operator-reported deployment observation, not a portable release certification:
in a multi-member private channel, a separately located editable witness and
peer parent passed thread verification in both cases (2/2). Fresh stdio
processes submitted multiline replies with one HTML attachment each.
Independent readback verified both bodies, attachment names, lengths and
thread placement. Native MCP confirmation was **0/2**: both calls returned
`unknown` / `reconcile_before_retry`. No native reconciliation result or
failing stage was reported. Do not infer an attachment failure or resubmit.
Close this gap only with native evidence for both reply and attachment
under the correct parent; track initial confirmation separately from recovery.

### Long parent with existing replies and one HTML attachment

A deployment candidate in a single-member channel verified the native
parent menu across multiple screens. The original attempt stopped before
submission because the action bar was below the fold. After repair,
one submission returned confirmed on initial readback (about 86 s).
The reply text and HTML filename each appeared once. Starting near the
parent was required: an unrelated short card had no safe margin during
initial discovery. This does not resolve the peer-authored 0/2 observation.

A follow-up deployment candidate started from the latest page with two
short posts and located the offscreen parent without manual positioning.
Thread verification matched the native channel, timestamp and full link.
Only geometric obstructions before gesture dispatch are skippable; menu
failures or disjoint layouts stop the scan. No send was performed.

### Later Canvas persistence check

A later native visit to the test channel's existing Canvas tab showed title
and body placeholders. The editor exposed only a newline after loading.
A new client verified the current link digest and reported no readable text.
The earlier 40-character observation establishes only same-session UI
readback. No retained historical link digest or server version was available
to distinguish document replacement, sync failure or non-persistence.
No document was edited or restored during this check.

Two later independent operator CLI processes each captured the same native
canvas link twice, leaving and reopening the existing channel tab between
runs. Both returned text_exposed=false. This establishes reproducibility
of the blank observation, not the identity of a much earlier text sample.

### Pinned channel-to-Canvas negative controls

A fresh stdio client started on the private test channel's Messages screen
and used from_channel and diagnose_blank with the previously saved link
fingerprint, not a fingerprint inferred during that call. It returned
unavailable / canvas_text_not_exposed. A separate client using an incorrect
digest on the open editor returned unavailable / screen_unverified. Neither
result contained text. The operator restored Messages and verified an empty
composer. This checks the navigation and rejection branches, not a successful
nonblank read or the persistence of earlier content.

### Native creation entry points (observation only)

The Android Home button labeled Create new opened a menu offering
Add to-do, Channel and Message. A structural CLI check matched the three
rows; the menu was dismissed without selecting any. The public
[channel instructions](https://slack.com/help/articles/201402297-Create-a-channel)
distinguish naming, visibility and final creation. The
[DM guide](https://slack.com/help/articles/212281468-Understand-direct-messages)
describes composing, not proof that a separate conversation exists without
a first message. Creation, recipients, permissions and side effects remain
unverified. Do not use a send as a discovery probe.

The native New message surface loaded from Home while the channel creation
activity had previously shown only an empty shell. The recipient field was
focused, both input texts were empty, and the Send button was marked clickable
but disabled. The layout check matched and Home was restored without selecting
a recipient or submitting. This does not establish general Slack connectivity,
a channel creation failure cause, or conversation creation support.

### Recipient lookup: no stable ID evidence from the new-message form

On one Android session, the signed-in user's known handle was entered in
the empty, focused To field. The standard and multi-window accessibility
trees did not expose a matching Slack candidate. A key-event input control
also produced no observable candidate, and no stable ID was verified.
The empty form check passed after clearing each query. No recipient was
selected, no body entered and no send attempted; Home was restored.

This negative result does not establish account absence, a general client
limitation, or the cause of the missing rows. Do not use the query text,
an empty candidate set or sender-side autocomplete as a delivery identity.
The previously observed search suggestion is a display-name/handle hint
only. Conversation creation and recipient identity remain unverified.

### Home selection and private unread rows

Android exposed the selected state on the Home tab's parent, not its
text node. The reader now requires that Home alone be selected and uses
its tab container's top as the lower cutoff. A manual browse found more
private unread rows and also rows marked only unread. The latter cannot
be classified as public channels or direct messages from that label.
Visible names alone do not establish membership or directory coverage.

### Channel edit entry and cancellation

On a synthetic own post in a solo private channel, the native adapter
verified the permalink and empty composer, long-pressed the message gutter,
checked the copy and edit actions, and opened Edit message. Two reads of
the focused editor matched all 55 characters. After Cancel, the composer
was empty and the original body and permalink matched. No text was filled
or saved. This validates the entry and cancellation only, not an approved
MCP update, rich-text preservation on save, or a thread reply edit.

### Pin action menu

On a synthetic own post in a solo private channel, the native adapter
verified the permalink, opened the message menu from the verified gutter,
and found Pin to conversation under More actions. It exited without
selecting the action and rechecked the empty composer and permalink.
This checks menu navigation, not an MCP pin/unpin round trip.

A later native adapter test confirmed the pin marker and inverse action on
the same permalink. Unpin was dispatched once and the marker disappeared,
but the subsequent long press opened a profile instead of a message menu.
The initial unpin readback was inconclusive; no second toggle was issued. The adapter
now rejects a profile surface even if stale menu labels remain visible
(message_menu_opened_profile). This guard has offline coverage only.

A later, independent native unpin reconciliation matched the original
permalink, absent pin marker and Pin to conversation menu item. A long
press on the non-clickable message_time child beside the author opened
the correct menu on this post. The accessibility bounds alone did not
explain the avatar hit. This was a read-only follow-up, not a new toggle
or a test of the complete MCP grant flow.

### Short attachment post menu

Pin and local mutation paths share a channel card menu helper. On a solo
test channel, an existing short TXT post had insufficient avatar gutter.
The helper used its verified time label, confirmed the expected native
message timestamp and found the same card after copying the link. This
read-only check did not enter the file menu or test permanent deletion.

### File result dates

The native Files tab can display both relative labels and English dates
with a year on one screen. An independent stdio client read the visible
HTML and TXT rows together after the date parser fix. The selected tab
reported three results; two file rows were identified. A follow-up identified the third result as a Canvas.
An eight-screen request returned one page with two file rows and one
visible Canvas count, without returning the Canvas title. This is not evidence of full coverage. Full-date TXT
preview parsing was tested offline only.

### Named PDF post

The standalone stdio file identity tool matched the PDF filename, file ID,
file link and exact channel post link on a synthetic one-page PDF. No file
content was returned. The original send was unknown. A separate native
reconciliation of that same attempt matched its timestamp after using
the time label for short attachment captions. No resend was performed.
This does not establish first-attempt confirmation or download fidelity.

### Markdown channel post

Slack displayed an uploaded Markdown file as an inline snippet without a
filename field. The native file menu provided the exact name and link.
An independent stdio call verified the file ID and original post link,
without returning text. The initial send was unknown; reconciliation
confirmed the original attempt without resending. First-call confirmation
for this layout remains unverified.

### PNG channel post

The native composer represented the file as a Photo preview with a
Remove photo button. The posted image had a clickable file frame with
an Open image label, not a separate filename control. An independent
stdio client verified the PNG ID, filename, file link and source post.
The first actual submission returned unknown. The updated adapter
confirmed that same pending record without resending. This does not
verify first-call confirmation, download fidelity or arbitrary images.

### Two HTML attachments on one post

In a solo private channel, a synthetic post with two distinct HTML
files returned confirmed on its first submission. A separate MCP stdio
client requested the two files in reverse display order. Both names
mapped to distinct IDs, matching individual native file-link checks.
The history attachment entries exposed only filename and file_id.
This does not validate four files, split cards, or multi-member channels.

### People directory discovery on Android

[Slack's mobile directory instructions](https://slack.com/help/articles/360003534892-Browse-people-and-user-groups-in-Slack)
describe Search → Browse People → a profile. On the tested account, with
the keyboard hidden and the search field empty, neither the simplified
nor raw accessibility tree exposed Browse People on the landing screen.
Three bounded scrolls also showed no such entry. Recent searches and
user suggestions are not a directory. This observation does not prove
absence on other app versions, accounts or layouts.

[Slack's member profile link guidance](https://slack.com/help/articles/360003827751-Create-a-link-to-a-members-profile)
describes Copy member ID in a profile's More menu. That operation has not
been verified on the tested Android client. Never infer a message author's
ID from a file URL: a file can be shared by someone other than its creator.
Keep user_id null when no direct member evidence is available.

### Email autocomplete and inconclusive searches

The current self profile exposed a Work email, but entering that exact
address in the native search autocomplete did not expose a verifiable
person row. A delayed check still showed only a generic suggestion.
No global search was submitted. This does not establish absence from the
directory. The profile digest check is not an email lookup.

A separate Android stdio check using an unmatched synthetic channel name
returned suggestions_unverified after clearing the tool's query and
returning to the same Home workspace. If the field has been replaced,
the tool must not clear it or navigate away.

### Linked history across mixed attachment posts

A single native Android stdio scan of four screens in the solo test
channel returned 3, 1, 3 and 1 rows after deduplication. The known PDF,
Markdown, PNG and paired HTML post receipts each matched once. The
chronological index restored their expected order; no boundary gap was
flagged. The stop reason was the page limit, not the beginning of history.
This checks message identity, not file bytes or full channel coverage.

### Linked channel history through the native beginning marker

From the verified paired-HTML post, four independent Android stdio
sessions followed viewport checkpoints over 8 + 8 + 8 + 1 screens.
They returned 12, 2, 1 and 0 new records respectively. All 15 timestamps
were distinct. Eight known post receipts each matched once, including
the PDF, Markdown, PNG and paired HTML fixtures. Each batch's time index
was ordered. No gap was flagged, and the last batch reported
channel_beginning with no next cursor. The starting post was rechecked
after restoring the original viewport.

This establishes bounded traversal of one solo channel, not a certified
inventory. The visible anchor is not an authoritative latest-message
boundary, and the reference set does not cover every returned record.

### Fresh channel checkpoint-chain acceptance

A separate Android run on 7aebf09 started at the verified paired-file
post and used four independent local stdio clients (8 + 8 + 8 + 1 pages).
The first resume_cursor was null. Each of the three subsequent calls
echoed the preceding next_cursor. The last call stopped at the native
channel_beginning with a null next_cursor. The channel_traversal check
returned boundary_linked: 15 distinct timestamps, eight known receipts
each matched once, ordered chronological indexes and no reported gap.
In-memory controls on the same trace returned chain for removing the
second batch and swapping the first two batches, and order for removing
the first time index. The starting post and empty composer were rechecked
after restoration. No raw cursor, link or message is included here.

This validates channel checkpoint handoffs, not thread reply traversal,
an authoritative latest boundary, or absence of within-screen omissions.

### Native forward thread checkpoint acceptance

Two independent Android stdio clients read eight screens each, starting
at a verified own parent in the solo test channel. The first batch returned
one reply and the second returned two more. The checker returned
thread_linked with three distinct reply timestamps, one known HTML reply
receipt matched exactly once and no gap flag. A changed incoming cursor
and reversed batch order each returned chain. Both calls stopped at their
page limit. No terminal reply boundary or multi-member coverage is claimed.

### Forward thread stall after matching the native count

On a solo Android test thread, four further forward swipes at the last
known HTML reply produced identical visible row layouts and labels. The
raw replies list exposed no directional scroll state, range or explicit
end marker. A separate linked scan from the verified parent returned
three distinct timestamps in 15 screens, matching the displayed count.
The known HTML reply occurred once. A fresh stdio client echoed that cursor
and requested one more screen. It reverified two overlapping rows, added
none, and returned repeated_view, continuation_status=no_progress and no
next cursor. The offline chain checker also returned no_progress, not
success. Neither batch flagged a gap; both retained complete=false.
This verifies the stall signal, not the absence of additional replies.

A further live visit after an Android Slack client restart matched the
previously stored Canvas fingerprint, but returned canvas_text_not_exposed
again. No overwrite was attempted. A separate offline stdio replay tested
fresh=true on slack_check_canvas_text, not a live persistence observation.

### Native Reply menu on an own short post

On Android in a one-member private test channel, the portable adapter
verified an editable short post by its native message link. It reopened
the menu through the same card's timestamp and rechecked Reply and Copy
link to message at dispatch. One Reply tap opened an empty thread composer;
the parent author, body and independently copied parent timestamp matched.
The channel composer remained empty after returning. This exercised the
adapter directly, not an MCP send, another author's post or file delivery.

### Two-file parent split across native cards

A HOME candidate tapped Reply once on an editable short post in a solo
test channel. The composer was empty but the single-card verifier rejected
two adjacent message_details_layout nodes. The first held the header,
body and one file; the second held another file, reactions and the only
thread action bar. On that same screen the updated portable adapter copied
the parent link through that bar, returned to the channel, and independently
matched the editable post's native channel and timestamp. No message was
sent. This covers the fully visible two-card layout only, not arbitrary
attachment groups, other authors, or an end-to-end HOME send.

The portable history reader also exercised this layout on Android. A
one-screen forward scan pinned the author, body digest and native parent
link, returned the parent and a checkpoint with no reply rows. Resuming
in the same process returned no duplicate parent and no gap flag. It
stopped at repeated_view with complete=false, not a proven thread end.
For a split parent-only checkpoint, the ordered displayed filenames are
also bound to the cursor. They are not stable file IDs.

A separate live run used two independent portable MCP stdio processes
on the same solo-channel two-file parent. The first one-screen scan
matched the parent timestamp, author and text and returned a cursor.
The second process rejected a one-digit cursor change with stale_cursor,
then accepted the original cursor without returning the parent again.
It reported no gap, repeated_view, no_progress and complete=false. This
tests checkpoint handoff at a stationary viewport, not new reply coverage.

### Collapsed thread draft inspection

In a solo Android test channel, a temporary unsent reply under an editable
two-file parent was checked after hiding the keyboard. The collapsed
composer omitted the broadcast checkbox. The portable adapter rejected
a different expected string, matched the exact draft and rechecked the
parent link. Only the temporary text was cleared; the composer was
verified empty before leaving. This was a direct adapter check, not an
end-to-end fresh MCP grant replay or evidence of cross-device persistence.
Sending still requires the native broadcast check.

A second Android run left the thread after one synthetic draft fill,
reopened the same two-file parent via the channel and verified its native
link again. A separate Python process using the portable Android adapter
matched the unsent text and thread link. After clearing only the matching
test draft, another exit and re-entry confirmed an empty composer. The
channel composer was empty and no send was invoked. Both visits used the
same Android app session. This is not evidence of cross-device sync,
process restart persistence in Slack, or a full MCP grant round trip.
