# Functional coverage, not a drop-in replacement

Reference: [Slack MCP server overview](https://docs.slack.dev/ai/slack-mcp-server/).
These are task-level comparisons, not claims of identical tool schemas.
The adapter uses the Android app, not Slack API tokens or server receipts.

- **Post and reply:** existing conversations with calibrated profiles.
  Includes opt-in native formatting and one-submit channel broadcasts.
  No channel creation, scheduled sending or guaranteed delivery.
- **Preview:** local formatting and mention ID preview (not identity verification). No Slack-side drafts.
- **Files:** up to four supported attachments in one message. No standalone
  signed URL upload or remote file management.
- **Read and search:** opt-in screen-local text, including visible replies.
  No full history, pagination, global search, file search or workspace directory.
  Missing results never establish absence.
- **Reactions:** calibrated adds only. No reaction inventory, custom emoji directory, user search, channel member listing or pin management.
- **Other surfaces:** no Canvas, Lists, To-do or Salesforce operations.

Verification: run the unittest suite and acceptance scripts with uv. Synthetic
screens exercise the contract; they cannot establish compatibility with a
particular workspace, mobile release, or enterprise policy.
