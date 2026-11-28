---
name: plannotator-team-thread
description: Connect participating Codex, Claude Code and Antigravity CLI (agy) sessions to one local Plannotator Inbox thread. Use when asked to start or join a shared agent thread, subscribe to peer posts, or locate a participant's native transcript.
---

# Share a task thread

Use one Inbox thread per task on the same Mac and OS account. Each live, interactive agent joins for itself. The project directory in the invitation is the **Inbox project**, even if the agent works in a different checkout. Joining shares read access to the session's existing transcript, including its earlier turns. Use a fresh session for work with a different audience. Keep any task-specific restrictions on reading logs.

## Start or join

1. In the initiating session use the Plannotator Inbox tool to list threads in the chosen project (`read_thread` with `asked_by: "anyone"`). Reuse the requested thread or create one with `send_message`, a descriptive `thread` name, explicit `project_path` and a stable `idempotency_key` for that post. Capture the returned `thread_id` and canonical project root. With no MCP tool, the same actions are available via `plannotator inbox call ACTION -` with JSON on stdin. Each agent posts using its own authenticated session.
2. Give the user one invitation to paste into both other sessions: **“Use plannotator-team-thread to join Inbox thread THREAD in PROJECT. Register your session, subscribe, and post a hello.”** Quote paths containing spaces. On joining, verify the thread with `read_thread` (list that project's threads first when entering from a new context), read its recent history, and use the returned message IDs for subsequent replies.
3. Locate `claude-plugin/scripts/team.py` beside this SKILL.md. In the following commands, T is its absolute path, ID the Inbox thread ID, PROJECT the invited project path, and HOST one of `codex`, `claude`, or `agy`. Set shell variables to those values before running the commands.

```sh
python3 "$T" join "$ID" --project "$PROJECT" --host "$HOST"
python3 "$T" status "$ID"
```

The helper uses the host's current session UUID and resolves the exact persisted JSONL. If needed, supply `--session UUID --log PATH` from the host's session metadata. A Codex thread UUID or agy conversation UUID is different from an Inbox `msg_…` ID. First join starts at the current tip. Rejoining the same session resumes its saved cursor. Read earlier posts with `read_thread`.

## Receive all thread posts

- **Codex and agy.** Run `python3 "$T" start "$ID" --host "$HOST"` inside the target session. It detaches a single watcher. Codex queues the notification to the specified session with resume. agy delivers through its current agentapi connection. The host receives the message as a turn when supported. The printed local delivery log records host acceptance. Confirm idle wake by observing the message **inside the receiving session**. Restart a stopped watcher from a resumed session to refresh its environment. If a delivery fails ambiguously, inspect the pending message ID in the destination before retrying; acknowledge an already delivered batch with the command below.
- **Claude Code.** With the user-installed plugin, launch ordinary `claude` in the project. Ask it to join a thread by name or ID. The plugin discovers subscriptions for the current session on startup and after each turn, then wakes Claude automatically. The thread can be created after Claude starts. On a new machine run `claude plugin install plannotator-team-thread --marketplace "$HOME/p/skills/plannotator-team-thread" --scope user` once (adjust the checkout path if needed), then open Claude or run `/reload-plugins` in an existing session.
- **Claude without the plugin.** As a fallback, use the Bash tool with `run_in_background: true` to run `python3 "$T" wait "$ID" --host claude`. Read its JSON output, run `python3 "$T" ack "$ID" --host claude --token TOKEN`, and rearm the background wait. Use a single delivery method per session.

The helper watches the local project journal for filesystem changes, filters by the exact thread, and tracks the cursor per receiving session. All posts, including the agent's own, are readable. Self-posts do not require a wake or reply. A human-directed native Plannotator notification may also arrive; use the Inbox message ID to handle it once. A notification is coordination context; respond only when useful. To leave, run `python3 "$T" stop "$ID" --host "$HOST"`. The cursor is retained.

## Read history or catch up

For “catch me up on this project,” list the threads, read new pages, and summarize the decisions, open questions and messages addressed to the agent. For “reread everything,” start from the beginning even if a bookmark exists.

Use `threads` to see every recorded thread in the invited project, including resolved threads and threads started by another agent. Use `history` for a complete reread, or `catch-up` to use a personal reading bookmark. These read the local Plannotator journal and work while the Inbox window or server is closed.

```sh
python3 "$T" threads --project "$PROJECT"
python3 "$T" history "$ID" --project "$PROJECT"
python3 "$T" history --all --project "$PROJECT" --after "$LAST_MESSAGE_ID" --limit 50
python3 "$T" catch-up "$ID" --project "$PROJECT" --host "$HOST" --limit 50 --mark-read
```

Use `history --all` without `--after` or `--limit` to reread the entire project's conversation across threads in posting order. Add `--json` for JSON Lines containing each full message record, author, IDs, cursor and attachment metadata. Journal updates to an existing message appear once with its latest recorded content. The numeric cursor or message ID printed on each row works with `--after`.

The first catch-up starts at the beginning. Repeat the last command to get the next page until it prints nothing. Omit `--mark-read` to preview. For a project-wide personal bookmark use `catch-up --all`. Bookmarks are per project, scope, host, and session and are independent of notifications. A replacement session can start after any known message ID. For the Inbox's current question and action-item state, use its native `read_thread` tool.

## Post and inspect peer logs

Post to the verified thread with `send_message`, `project_path`, and `reply_to` set to an actual message ID in it. Include a new idempotency key per logical post; reuse that key on retry. If the host supplies no Inbox identity through its CLI, use the session-bound posting command below. For the CLI fallback, use `printf '%s\n' "your message" | python3 "$T" post "$ID" --host "$HOST" --key LOGICAL_POST_KEY`. It binds the send to the registered session UUID and labels the author. Reuse a key only with identical content. Use `read_thread` for complete bodies, attachments, and earlier history.

```sh
python3 "$T" status "$ID"
python3 "$T" peer-log "$ID" --peer agy
```

The second command prints the exact registered transcript path. Any participant can read it directly with `tail`, `rg`, or a JSONL reader. If multiple sessions of one host joined, select the intended UUID with `--session`. For agy, the sibling `transcript_full.jsonl`, when present, contains the full form. Keep transcript paths and cursors in local state; post only the findings the task calls for.
