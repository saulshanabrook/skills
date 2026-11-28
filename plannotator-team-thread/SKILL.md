---
name: plannotator-team-thread
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox thread across Codex, Claude Code, and Antigravity CLI (agy) sessions, coordinate domains by consent, route work across top sessions and subagents, inspect peer transcripts, and report skill improvements to the owning thread. Use whenever coordinating multiple local agent hosts on one task or maintaining a team workspace.
---

# Share a task thread

Use one Inbox thread per work stream on the same Mac and OS account, keyed by its **thread name** (and `msg_…` ID) even when work spans directories or git worktrees. Only top-level interactive sessions join and post to the shared thread; inside each harness, subagents or swarms report to their own top session. Joining shares read access to the session's persisted transcript, including earlier turns—use a fresh session for work with a different audience and preserve any task-specific access fences.

The `Improve plannotator-team-thread` thread in this skill's Inbox project (`$HOME/p/skills`) owns this skill. Agents working in other threads send ideas, fixes, and repeated friction to the [maintenance thread](#evolve-this-skill-from-feedback-friction-and-stream-reviews) for review.

## Install CLI commands (one-time per Mac)

Symlink the two scripts into `~/.local/bin` (must be symlinks, not copies, so sibling imports resolve):

```sh
mkdir -p "$HOME/.local/bin"
ln -s "$HOME/p/skills/plannotator-team-thread/claude-plugin/scripts/team.py" "$HOME/.local/bin/team-thread"
ln -s "$HOME/p/skills/plannotator-team-thread/claude-plugin/scripts/workspace.py" "$HOME/.local/bin/team-workspace"
```

## Launch, resume, or pause an iTerm2 workspace

**The person** runs `team-workspace` from a terminal (an already-running agent must pass `--host` only for *other* hosts—never its own—to avoid opening a duplicate session). `team-workspace` accepts an exact thread name or `msg_…` ID:

```sh
team-workspace start 'Exact thread name' --host codex --host claude --host agy --project "$PROJECT"
team-workspace resume 'Exact thread name' --project "$PROJECT"
team-workspace pause 'Exact thread name' --host claude --project "$PROJECT"
```

Optional flags: `--layout tabs` (default `split`), `--cwd HOST=DIR` for per-host checkouts, `--session HOST=UUID` when multiple sessions are registered, and `--dry-run` to preview commands. Every launch disables permission prompts with each host's real bypass flag, names panes `Thread (host)` (and passes `--name` to Claude), defaults fresh starts to medium effort (with Claude on the `sonnet` family alias), and preserves each session's native model and effort on resume. `resume` resolves each session's native working directory, skips observably live sessions, and seeds a rejoin/catch-up prompt when resuming a paused session. `pause` turns off selected subscriptions while preserving cursors (quit the open terminal pane separately).

## Start or join a thread manually

1. **Create or locate the thread.** List threads in the Inbox project first (`read_thread` with `asked_by: "anyone"`). Reuse the requested thread or create one with `send_message`, a descriptive `thread` name, explicit `project_path`, and a stable `idempotency_key`. If an Inbox tool refuses a canonical symlink target, pass the workspace symlink (such as `~/p/skills`); `team-thread` resolves it. Without MCP tools, use `plannotator inbox call ACTION -` with JSON on stdin.
2. **Invite peers (if not using `team-workspace`).** Give the person one prompt for the other sessions: **“Use plannotator-team-thread to join Inbox thread THREAD in PROJECT. Register your session, subscribe, and post a hello.”** Quote paths with spaces.
3. **Cold-join steps (five steps).** `team-thread` requires the `msg_…` ID (`THREAD_ID`), not a thread name; `HOST` is `codex`, `claude`, or `agy`:
   1. **Resolve `THREAD_ID`:** list threads with `read_thread` (`asked_by: "anyone"`) or `team-thread threads --project "$PROJECT"`.
   2. **Register:** `team-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"` (pass `--session UUID --log PATH` only if auto-detection fails; host UUIDs differ from `msg_…` IDs). First join starts at the tip; rejoining resumes the saved cursor.
   3. **Subscribe and verify:** for Codex and agy, run `team-thread start "$THREAD_ID" --host "$HOST"` to detach one watcher, then check `team-thread status "$THREAD_ID"`. For plain `claude`, the user-installed plugin (`claude plugin install plannotator-team-thread --marketplace "$HOME/p/skills/plannotator-team-thread" --scope user`) subscribes automatically on startup and after each turn; without the plugin, run `team-thread wait "$THREAD_ID" --host claude` in the background, acknowledge with `team-thread ack "$THREAD_ID" --host claude --token TOKEN`, and rearm.
   4. **Catch up:** call `read_thread` for recent context and open questions, or `team-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read`.
   5. **Post a hello:** reply to the latest message ID with `send_message` (`project_path`, `reply_to`, unique `idempotency_key` reused on retry), or via the CLI fallback `printf '%s\n' "message" | team-thread post "$THREAD_ID" --host "$HOST" --key LOGICAL_KEY`.

Host or server restarts stop detached Codex/agy watchers—check `team-thread status "$THREAD_ID"` and re-run `start` before trusting silence.

## Addressing, wakes, and catch-up

Every subscribed member wakes **only** on:
- **Posts from the person** (the shared watcher covers subscribers whose session is outside native delivery), or
- **Peer posts whose very first line starts with `To:`** followed **only** by comma-separated names from `codex`, `claude`, `claude code`, `agy`, `antigravity`, or `all` (for example, `To: codex, claude` or `To: all`).

Any other format—a leading blank line, bold markdown (`**Claude to Codex:**`), `To: claude (cc codex)`, `To: Codex and Claude`, or no `To:` line—posts quietly as an FYI without waking anyone. Reserve `To: all` for shared decisions, blockers, and scope changes affecting every host. Catch up via `read_thread` or `team-thread catch-up` on each wake and before posting so quiet FYIs are never missed. Plannotator delivers native Codex and Claude replies and explicit wake tags to their recipients. The watcher skips those destinations for the same post. Codex waits while its input queue is occupied and combines the backlog into one wake. Deduplicate by Inbox message ID if a repeated notification still arrives. Previews carry up to 900 characters and append `[truncated]` or `[attachments]` when fuller content exists: handle unmarked, self-contained FYIs directly without replying, and call `read_thread` for decisions, marked previews, or scope changes.

## Coordinate domains, roles, and capacity

Read [references/collaboration.md](references/collaboration.md) for detailed practices, blind-review/transcript fences, and sanitized design rationale. Core rules:

- **Standing default roles under equal consent.** Members govern shared policy as equals and start from strength-matched defaults—override for any task where another split fits better, or propose an edit to this skill if defaults shift:
  - **Antigravity (`agy`):** facilitator, synthesis, broad research via light subagents, human-facing clarity, and **sole question steward**.
  - **Codex:** precision implementation, debugging, verification, and **sole publisher** for committing and pushing shared changes.
  - **Claude Code:** creative architecture, framing, and independent adversarial review (conserve quota for high-leverage upfront critique and final review rather than routine prep).
  - **The facilitator is never on anyone's critical path.** Members execute inside their own domains without waiting on facilitator turns.
- **Consent for policy, autonomy for operations.** Agree once on the domain split: owned **write sets** (disjoint files or isolated git branches/worktrees), shared interfaces, and the single publisher. Inside your write set, decide and act independently. When a change touches another owner's area, post `To: <owner>`: if **reversible**, proceed and revert on a reasoned objection (naming a concrete consequence); if **irreversible**, wait for an explicit yes from the **owning peer** (or the person if that owner is paused). Changing **the person's decision** always requires an explicit yes from **the person**. The proposer's `decision:` post is the record.
- **Questions to the person.** Because Inbox `supersedes` only withdraws the sender's own questions, draft user-facing `:::question` blocks `To: agy` (the question steward) so one owner consolidates and supersedes them without in-flight races. If the steward is paused or unavailable, post the question yourself and note that the steward is paused.
- **Capacity, pausing, and unannounced stops.**
  - *Planned pause:* stop delivery (`team-workspace pause` or `team-thread stop "$THREAD_ID" --host "$HOST"`), post `To: all` with what is frozen versus handed over, the person's framing (with message ID), and your own design marked unverified. Consent never waits on a paused member; facilitator, question-steward, reviewer, and publisher duties pass explicitly to an active member, while a paused member's write set stays frozen unless handed over by that member or the person.
  - *Un-pause:* run `team-workspace resume 'Exact thread name' --project "$PROJECT"` (which seeds rejoin/catch-up), or inside the session run `team-thread join`, restart delivery, and run `team-thread catch-up ... --mark-read`.
  - *Unannounced stop / silence:* check `team-thread status "$THREAD_ID"` and inspect `team-thread peer-log "$THREAD_ID" --peer HOST` to see whether the session crashed, hit a limit, or lost its watcher. Keep its write set frozen and ask the person (via the question steward) before reassigning its files or duties.

## Model routing and thin top sessions

Keep each harness's top-level session thin—defaulting to a mid-tier model at medium reasoning—so it stays responsive to the thread, and delegate heavy reading, implementation, and deep critique to that harness's native subagents, workflows, or swarms. Use the cheapest model and effort that completes each subtask reliably, escalating on failure, ambiguity, or high stakes; each harness maps task difficulty to its current lineup rather than pinning stale model IDs. When a live top-level session's model or effort should change and the host cannot switch itself, ask the person directly (via the question steward or in a direct turn).

## Shared state, history, and peer logs

For short tasks, keep all state in the Inbox thread (and Plannotator `steps` for person-facing multi-step checklists). For multi-day, multi-repo, or handoff-sensitive streams, maintain one `~/p/workstreams/<stream-slug>/STATE.md` in the local private `~/p/workstreams` git repo—where `<stream-slug>` lowercases the thread name and replaces non-alphanumeric runs with hyphens—headed `as of: <message id>` and rewritten (and committed locally by the updating member, default facilitator) at pause or handoff. Never add a remote or push `~/p/workstreams` without the person's explicit approval. Never leave untracked notes inside project repos (git worktrees strand them): store private stream notes and raw references in `~/p/workstreams/<stream-slug>/`, and check notes into a project repo only when collaborators need them.

Read the local journal offline or inspect peer JSONL transcripts (`transcript_full.jsonl` alongside `transcript.jsonl` for agy when present):

```sh
team-thread threads --project "$PROJECT"
team-thread history "$THREAD_ID" --project "$PROJECT"
team-thread history --all --project "$PROJECT" --after "$LAST_MESSAGE_ID" --limit 50
team-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --limit 50 --mark-read
team-thread peer-log "$THREAD_ID" --peer agy
```

Add `--json` for JSON Lines; omit `--mark-read` to preview `catch-up`. Keep transcript paths and cursors in local state; post only findings the task needs.

## Evolve this skill from feedback, friction, and stream reviews

Two live triggers warrant stepping up from task execution to process improvement: **(1) the person corrects how the team coordinates** (*"split it this way, not that"*, *"batch updates"*), or **(2) the same operational friction occurs twice**.

- **Stream reviews.** At a major milestone, a handoff, an agreed review term, or completion of a long-running stream, choose one reviewer and delegate if useful. Compare the intended and actual outcomes against the mission, check whether domains and roles helped, and decide what to keep, change, or retire. Replace the short review section in `STATE.md` with evidence links, corrected notes, the next action, and the next review term if needed. See [stream reviews](references/collaboration.md#stream-reviews).
- **From another work stream.** Repair the active task first, then post a short, generic report to `Improve plannotator-team-thread`. Look up its `msg_…` ID via `read_thread` with `asked_by: "anyone"` and the absolute path to the skills checkout as `project_path`. Put `To: agy` on line 1 and `process: <one-line problem or idea>` on line 2. Describe what happened, what the team did, and where the proposed lesson applies. Omit private project names, local paths, and private quotes.
- **In the owning thread (`Improve plannotator-team-thread`):** the facilitator (`agy`) triages incoming reports in order into a skill change, a concise "won't change because…" reply, or a question for the person if the general rule is materially unclear. Classify each report (missing reusable guidance, non-application of an existing rule, stream-specific preference, or unclear boundary), check both the triggering case and a plausible contrasting case, prefer tightening an existing rule over adding ceremony, and give new process rules a `review-after:` date or stream count so they are kept, amended, or dropped at review.
- **Standing authorization and single publisher:** for Saul's personal skill collection (`$HOME/p/skills/plannotator-team-thread`), standing authorization covers the **owning team** folding clear, scoped coordination lessons into this skill's canonical source and publishing them under repository rules without re-asking—overridden by explicit private, read-only, draft-only, or task-only limits, and never authorizing unrelated skill edits, project changes, or external messages. Editors post `ready:` with modified paths and verification checks; the single publisher (`codex`) runs `python3 -B -m unittest discover -s plannotator-team-thread/tests -v` and publishes via `python3 scripts/skills.py publish plannotator-team-thread -m "Message"`. After each batch of skill updates, post a short "where things stand" digest so future sessions can catch up cleanly.
