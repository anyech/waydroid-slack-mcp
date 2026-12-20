# Waydroid Slack MCP

Send a self-DM, reply in a thread or edit a post through Slack's Android app on Waydroid. This local **stdio** MCP server uses an existing sign-in. No Slack API token. Optional read and search cover the current screen only.

**Experimental, unofficial, Linux only.** Tested on one English Slack UI. Some submissions needed a separate check. Channel mode can post real messages and requires calibrated selectors. Not affiliated with Slack or Salesforce.

## Try it without a phone, account or credentials

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. In a Linux terminal:

```sh
git clone https://github.com/anyech/waydroid-slack-mcp.git
cd waydroid-slack-mcp
uv run --locked waydroid-slack-mcp --setup
```

Look for **five tools**, `"write":"approval_required"` and `"device":"not_checked"` (spacing may differ). Setup prints one JSON report: checks, missing host commands and a client configuration. Merge only the client entry. It does not install system software. The check starts a real MCP client and server with grants disabled. **A denied write is success.** No Android interaction. The first run downloads dependencies; uv manages Python and the environment.

Already in the checkout? For a disposable installation, run `uvx --from . waydroid-slack-mcp --check`. This builds the local package and resolves dependencies independently. Prefer the locked commands above for reproducibility. No PyPI release is required.

## Connect a client

Copy [client.json](examples/client.json) into a client that supports `mcpServers`. **Merge** the server entry; keep existing servers. Replace the directory with the output of `pwd` from the checkout. If the client cannot find uv, use the absolute path from `command -v uv`. Restart the client. It should list five tools. Starting the server without flags waits for MCP input; it is not a chat prompt.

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
unavailable or no rows. This build has synthetic UI coverage, not device qualification.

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
