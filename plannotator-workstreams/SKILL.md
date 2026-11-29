---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy) sessions, coordinate domains by consent, route work across top sessions and subagents, inspect peer transcripts, and report skill improvements to the owning thread. Use whenever coordinating multiple local agent hosts on one task or maintaining a workstream workspace.
---

# Share a workstream thread

Use one Inbox thread per work stream on the same Mac and OS account, keyed by its **thread name** (and `msg_…` ID) even when work spans directories or git worktrees. Only top-level interactive sessions join and post to the shared thread; inside each harness, subagents or swarms report to their own top session. Joining shares read access to the session's persisted transcript, including earlier turns—use a fresh session for work with a different audience and preserve any task-specific access fences.

**Feedback route:** The `Improve plannotator-team-thread` thread in this skill's Inbox project (`$HOME/p/skills`) owns this skill. Agents working in any other thread report ideas, fixes, or repeated friction there rather than editing the skill directly (see [Evolve this skill](#evolve-this-skill-from-feedback-friction-and-stream-reviews)).

## Install CLI commands (one-time per Mac)

Install `workstream` and `workstream-thread` onto `PATH` from the installed skill folder (`~/.agents/skills/plannotator-workstreams`, or `~/p/skills/plannotator-workstreams` in a direct checkout) using an editable `uv` tool install **before** enabling Claude Code's plugin hook (add `--managed-python` if you want `uv` to manage Python instead of using the OS interpreter):

```sh
uv tool install -e ~/.agents/skills/plannotator-workstreams
```

## Launch, resume, or pause an iTerm2 workspace

Put commands people run under `workstream` and use `workstream-thread` for subscriptions, agent messages, and hooks. When an agent launches teammates, it selects only the other hosts with `--host` to avoid opening a duplicate session.

```sh
workstream list [--all] [--project "$PROJECT"]
workstream start 'Thread name' [--project "$PROJECT"]
workstream start 'Thread name' --host claude --host agy --project "$PROJECT"
workstream start 'Exact thread name' --session claude=UUID --host agy --project "$PROJECT"
workstream decisions 'Exact thread name'
workstream resume 'Exact thread name' --project "$PROJECT"
workstream pause 'Exact thread name' --host claude --project "$PROJECT"
```

On `start`, omitting `--host` and `--session` launches all installed hosts from `codex`, `claude`, and `agy` that are not yet registered on that thread (pointing already-registered hosts to `workstream resume`). If a thread name does not exist yet in the resolved project (or its main git checkout from a linked worktree), `workstream start` creates the Inbox thread after validating arguments; missing `msg_…` IDs and ambiguous names still error, and `--dry-run` prints the create plan and pane commands without writing. Use `--layout tabs` for tabs, `--cwd HOST=DIR` to override a host's launch directory, and `--dry-run` to preview a launch, pause, or resume. On `start`, `--session HOST=UUID` implicitly selects that host and reopens the native session in its saved directory. An unregistered session receives a prompt to join. If it is already live, use its open pane to join. On `resume` or `pause`, `--session HOST=UUID` selects an existing registration.

`workstream list` shows registered workstreams across projects, including whether a host is paused. Use `--all` to include archived Inbox threads or `--project DIR` to filter. `decisions`, `pause`, and `resume` find registered workstreams across projects by name or ID, including archived threads. For duplicate names, use the thread ID or `--project DIR`.

Every launch disables permission prompts with each host's bypass flag, labels panes `Thread (host)`, and passes `--name` to Claude. `resume` uses each session's saved directory, skips already-live sessions, and prompts paused sessions to rejoin and catch up. `pause` turns off selected subscriptions and keeps their cursors. Quit the open terminal pane separately.

## Start or join a thread manually

1. **Create or locate the thread.** List threads in the Inbox project first (`read_thread` with `asked_by: "anyone"`). Reuse the requested thread or create one with `send_message`, a descriptive `thread` name, explicit `project_path`, and a stable `idempotency_key`. If an Inbox tool refuses a canonical symlink target, pass the workspace symlink (such as `~/p/skills`); `workstream-thread` resolves it. Without MCP tools, use `plannotator inbox call ACTION -` with JSON on stdin.
2. **Invite peers (if not using `workstream`).** Give the person one prompt for the other sessions: **“Use plannotator-workstreams to join Inbox thread THREAD in PROJECT. Register your session, subscribe, and post a hello.”** Quote paths with spaces.
3. **Cold-join steps (five steps).** `workstream-thread` requires the `msg_…` ID (`THREAD_ID`), not a thread name; `HOST` is `codex`, `claude`, or `agy`:
   1. **Resolve `THREAD_ID`:** list threads with `read_thread` (`asked_by: "anyone"`) or `workstream-thread threads --project "$PROJECT"`.
   2. **Register:** `workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"` (pass `--session UUID --log PATH` only if auto-detection fails; host UUIDs differ from `msg_…` IDs). First join starts at the tip; rejoining resumes the saved cursor.
   3. **Subscribe and verify:** for Codex and agy, run `workstream-thread start "$THREAD_ID" --host "$HOST"` to detach one watcher, then check `workstream-thread status "$THREAD_ID"`. For plain `claude`, the user-installed plugin (`claude plugin install plannotator-workstreams --marketplace ~/.agents/skills/plannotator-workstreams --scope user`) subscribes automatically on startup and after each turn; without the plugin, run `workstream-thread wait "$THREAD_ID" --host claude` in the background, acknowledge with `workstream-thread ack "$THREAD_ID" --host claude --token TOKEN`, and rearm.
   4. **Catch up:** call `read_thread` for recent context and open questions, or `workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read`.
   5. **Post a hello:** reply to the latest message ID with `send_message` (`project_path`, `reply_to`, unique `idempotency_key` reused on retry), or via the CLI fallback `printf '%s\n' "message" | workstream-thread post "$THREAD_ID" --host "$HOST" --key LOGICAL_KEY`.

Host or server restarts stop detached Codex/agy watchers—check `workstream-thread status "$THREAD_ID"` and re-run `start` before trusting silence.

## Addressing, wakes, and catch-up

Every subscribed member wakes **only** on:
- **Posts from the person** addressed to the member by a native Inbox reply or tag. Fresh posts without recipients wake all subscribers, or
- **Peer posts whose very first line starts with `To:`** followed **only** by comma-separated names from `codex`, `claude`, `claude code`, `agy`, `antigravity`, or `all` (for example, `To: codex, claude` or `To: all`).

Any other format—a leading blank line, bold markdown (`**Claude to Codex:**`), `To: claude (cc codex)`, `To: Codex and Claude`, or no `To:` line—posts quietly as an FYI without waking anyone. Reserve `To: all` for shared decisions, blockers, and scope changes affecting every host. Catch up via `read_thread` or `workstream-thread catch-up` on each wake and before posting so quiet FYIs are never missed. Dedupe by Inbox message ID if a native Plannotator notification also arrives. Previews carry up to 900 characters and append `[truncated]` or `[attachments]` when fuller content exists: handle unmarked, self-contained FYIs directly without replying, and call `read_thread` for decisions, marked previews, or scope changes.

## Coordinate domains, roles, and capacity

Read [references/collaboration.md](references/collaboration.md) for detailed practices, blind-review/transcript fences, and sanitized design rationale. Core rules:

- **Standing default roles under equal consent.** Members govern shared policy as equals and start from strength-matched defaults—override for any task where another split fits better, or propose an edit to this skill if defaults shift:
  - **Antigravity (`agy`):** facilitator, synthesis, broad research via light subagents, human-facing clarity, **sole question steward**, and owner of the thread's Plannotator `steps` checklist.
  - **Codex:** precision implementation, debugging, verification, and **sole publisher** for committing and pushing shared changes.
  - **Claude Code:** creative architecture, framing, and independent adversarial review (conserve quota for high-leverage upfront critique and final review rather than routine prep).
  - **The facilitator is never on anyone's critical path.** Members execute inside their own domains without waiting on facilitator turns.
- **Consent for policy, autonomy for operations.** Agree once on the domain split: owned **write sets** (disjoint files or isolated git branches/worktrees), shared interfaces, and the single publisher. Inside your write set, decide and act independently. When a change touches another owner's area, post `To: <owner>`: if **reversible**, proceed and revert on a reasoned objection (naming a concrete consequence); if **irreversible**, wait for an explicit yes from the **owning peer** (or the person if that owner is paused). Changing **the person's decision** always requires an explicit yes from **the person**. For durable consent decisions (cross-domain, policy, intake close, reversal), start the closing post—after any line-1 `To:`—with `decision: <one-line outcome>` (plus `Supersedes: msg_…` on the next line when replacing an earlier decision; see [references/collaboration.md](references/collaboration.md#decision-records)).
- **Triage open-ended ideas before editing.** Clear instructions, bugs, and small reversible changes go straight to the owner; open-ended ideas (*"maybe…"*, *"I'm not sure"*) go through one short [idea intake](references/collaboration.md#idea-intake) round before editing files.
- **Route replies by domain, not reply button.** When the person replies to your message (often because it carried the attachment or reply button), treat yourself as who saw it first—not automatically who must execute it. Unless the person explicitly asked *you* to do it or it is a tiny fix in your own file, check whether the work belongs in another host's domain or default strength and hand it off via `To: <owner>` citing the person's message ID.
- **Questions to the person.** Because Inbox `supersedes` only withdraws the sender's own questions, draft user-facing `:::question` blocks `To: agy` (the question steward) so one owner consolidates and supersedes them without in-flight races. If the steward is paused or unavailable, post the question yourself and note that the steward is paused.
- **Group-consented `/goal` runs.** When an implementation plan needs hosts to persist across turns toward a thread-checkable finish line (such as a multi-stage build or verification campaign, never when the next step is a person decision), each participating host drafts its own `/goal` (thread-visible done condition, *"blocked on something only the person can do"* exit, time/turn limit, ~20-minute stall rule, hard limits, and `Goal: <done>/<next>` per turn). Once all hosts consent to all drafts, send **one** `:::action` card to the person with each labeled `/goal` block, and link activation on the work topic (`Topic: msg_<capture>/Tn`) rather than as a separate `decision:` row.
- **Capacity, pausing, and unannounced stops.**
  - *Planned pause:* stop delivery (`workstream pause` or `workstream-thread stop "$THREAD_ID" --host "$HOST"`), post `To: all` with what is frozen versus handed over, the person's framing (with message ID), and your own design marked unverified. Consent never waits on a paused member; facilitator, question-steward, reviewer, and publisher duties pass explicitly to an active member, while a paused member's write set stays frozen unless handed over by that member or the person.
  - *Un-pause:* run `workstream resume 'Exact thread name' --project "$PROJECT"` (which seeds rejoin/catch-up), or inside the session run `workstream-thread join`, restart delivery, and run `workstream-thread catch-up ... --mark-read`.
  - *Unannounced stop / silence:* check `workstream-thread status "$THREAD_ID"` and inspect `workstream-thread peer-log "$THREAD_ID" --peer HOST` to see whether the session crashed, hit a limit, or lost its watcher. Keep its write set frozen and ask the person (via the question steward) before reassigning its files or duties.

## Model routing and thin top sessions

Keep each harness's top-level session responsive by using a mid-tier model at medium effort and delegating heavy work to native subagents or workflows. Use the cheapest model and effort that completes each subtask reliably. Escalate on failure, ambiguity, or high stakes.

Every `start` (including `--session`) and `resume` applies the designated coordinator defaults: medium effort and Claude's `sonnet` alias (Codex and Antigravity use their native model defaults). Use a running pane's own controls for a one-off escalation; to change the default for future launches, update this skill.

## Shared state, history, and peer logs

Keep the Inbox thread as the default home for decisions (`workstream decisions`), checklists (`steps`, maintained by the facilitator as single owner), write-set splits, and handoffs—do not create a `STATE.md` file at thread start. Create a private folder under `~/p/workstreams/<stream-slug>/` (lowercased thread name with hyphens for non-alphanumeric runs; never add a remote or push without the person's explicit approval) **only when a stream actually needs one**—such as private non-repo reference files or a durable multi-checkout handoff artifact. Never leave untracked notes inside project repos (git worktrees strand them); check notes into a project repo only when collaborators need them.

### Live topic & decision markers

`workstream decisions` is a high-level status board of tracked topics and explicit legacy decisions (operational `:::action` cards and unlinked one-off `:::question` cards stay in Inbox, not in `workstream decisions`). It projects three linked records—**Decision**, **Implementation**, and **Measure** (see [references/glossary.md](references/glossary.md) for sociocracy & external primary-source terms)—from these agent-recorded headers (all optional after line-1 `To:`; full model in [references/collaboration.md](references/collaboration.md#executable-lifecycle-model)):

- **Capture (`T1: Title — Need → EXPLORE|CONSENT|FIX|ANSWER|NOTE`):** Place plain `Tn:` lines—no bullet or bold, always with `Title — Need → CLASS`, and without a parent `Topic:` header on a brand-new capture—at the very start of the body right after any `To:` (for example, `T1: Add cache invalidation — prevent stale reads across restarts → EXPLORE`). `EXPLORE`, `CONSENT`, and `FIX` enter `workstream decisions` live (`ANSWER` and `NOTE` stay in the thread without live rows). When a person starts a task taking more than a minute or involving more than one agent in a terminal pane rather than the Inbox, the receiving host posts the initial `T1:` line quoting the request as its first Inbox post, and the facilitator (`agy`) starts `steps` for multi-step work.
- **Link work & questions (`Topic: msg_<capture>/T1`, or same-message `Topic: T1`):** Add on Explore briefs, proposals, peer reviews, and every design, policy, or work-shaping `:::question` so they roll up under the topic. To capture and ask in one post, put `T1: … → EXPLORE|CONSENT|FIX` at the top—when no explicit `Topic:` is present, a single tracked capture binds that post's questions automatically, and local `Topic: T1` / `Topic: T2` refs resolve within the same message (never auto-bound for `ANSWER`/`NOTE`). Reserve unlinked `:::question` cards strictly for transient one-offs handled in Inbox.
- **Decide / close (`Resolves: msg_<capture>/T1` + `decision: <outcome>`):** Record the chosen design/policy once consented or once the person answers a topic-linked question. Add optional `Consent: <evidence>`, `Live: <evidence>`, `Implementation: none` (for pure rules with no deliverable), `Working if: <criterion>` (with any abandon threshold), `Review date: <date or count>` (`Review-after:` accepted as alias), `Objections:` (any objections and how each was integrated: *modify, shorten term, or measure*), `Supersedes: msg_…` (replacing an earlier decision), `Topic: msg_<decision>` + `Withdrawn: <reason>`, `reopened: <reason>` (double-loop reversal when premise fails), or `closed:`/`dropped:` to decline/defer.
- **Implement / deliver (`Implements: msg_<decision|capture/T1>` + `Shipped: <summary>`):** Put two plain lines immediately after any line-1 `To:` (target the decision revision when one exists, or `msg_<capture>/T1` directly for a `FIX` with no decision—never a question card ID `…/q-…`). Optionally attach a checkable reference and destination (`local`, `branch`, `main`, `released`) via `Ref:` / `Reach:` lines or inline at the end of `Shipped:` (for example, `Shipped: Added cache invalidation (ref: c0ffee1, reach: main)`); omitting a ref displays as `reported (no ref)`. Fixing a bug under a valid decision is plain delivery (single-loop), not `reopened:`. Answer the person concisely in the pane where they asked.
- **Measure (`Topic: msg_<decision|capture/T1>` + `Measured: working|adjust|reopen — <evidence>`):** For substantive decisions or direct `FIX` topics, optionally record an outcome measurement once the work has been exercised (`Checked:` accepted as alias). `Measured: reopen` records the finding without implicitly reopening until an explicit `reopened:` or `Supersedes:` post is recorded.

Review decisions, read the local journal offline, or inspect peer JSONL transcripts (`transcript_full.jsonl` alongside `transcript.jsonl` for agy when present):

```sh
workstream decisions 'Exact thread name'
workstream decisions 'Exact thread name' 12
workstream-thread threads --project "$PROJECT"
workstream-thread history "$THREAD_ID" --project "$PROJECT"
workstream-thread history --all --project "$PROJECT" --after "$LAST_MESSAGE_ID" --limit 50
workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --limit 50 --mark-read
workstream-thread peer-log "$THREAD_ID" --peer agy
```

`threads` emits JSON Lines. Add `--json` to `history` or `catch-up` for full JSON Lines records. Omit `--mark-read` to preview `catch-up`. `workstream decisions` uses the local Inbox service to open a live-updating Textual status board in a terminal (full-width index grouped into **Active & In Progress**, **Shipped & Closed**, and **Recorded decisions**, latest meaningful update first, across evidence-backed stages `Captured`/`Exploring`, `Waiting`, `Recorded`/`Consented`/`Live`, `Implementation reported`, `Implemented`, `Reported (no ref)`, `Reopened`, `Superseded`, `Withdrawn`, `Closed`, with a dim footer counting hidden unlinked questions; `↑`/`k`, `↓`/`j`, `Enter` to open a centered **Driver → Thinking → Your input → Decision → Implementation → Measure** reader, `[/p` Previous, `]/n` Next, `d` Discussion, drag + `Ctrl+C` or `c` to copy, `r` to reload after clearing selection, `Esc` back to index, `q` to quit; pass a row number, message ID, or `msg_<capture>/Tn` topic ID to open the reader directly on it) and emits plain tables or full Markdown with IDs when piped. Run `workstream-thread decisions "$THREAD_ID"` for the full Markdown report. Keep transcript paths and cursors in local state. Post only findings the task needs.

## Evolve this skill from feedback, friction, and stream reviews

Three live triggers warrant stepping up from task execution to process improvement: **(1) the person corrects how the team coordinates** (*"split it this way, not that"*, *"batch updates"*), **(2) the same operational friction occurs twice**, or **(3) the person says how a kind of feedback or idea should be handled**.

- **Stream review checkpoints (no separate scheduler or dreaming mode):** on long-running streams—at stream close, a major milestone/handoff, an agreed review term, or resuming after ~a week (skip one-off tasks)—run one single-pass subagent (default `codex` or `agy` to conserve Claude budget) against objective evidence only (thread history, `workstream decisions`, git log, and test output). Post a concise (~15-line) review in the Inbox thread: intended vs actual outcome against mission, whether domains/roles/process helped, provisional choices to keep or retire, and the next action or review term. Drop any lesson lacking a message ID, commit, or check citation (if nothing notable happened, write one line).
- **From any other work stream (report, do not edit):** repair the active task first, then post a short, generic report to the `Improve plannotator-team-thread` thread in `$HOME/p/skills` (locate its `msg_…` ID via `read_thread` with `project_path: "$HOME/p/skills"` and `asked_by: "anyone"`—no subscription change needed). Put `To: agy` on line 1 and `process: <one-line problem or idea>` on line 2. Describe what happened, what the team did, and the proposed lesson plus a contrasting case—**without private project names, local paths, or private quotes**.
- **In the owning thread (`Improve plannotator-team-thread`):** the facilitator (`agy`) triages incoming reports in order into a skill change, a concise "won't change because…" reply, or a question for the person if the general rule is materially unclear. Classify each report (missing reusable guidance, non-application of an existing rule, stream-specific preference, or unclear boundary), check both the triggering case and a plausible contrasting case, prefer tightening an existing rule over adding ceremony, and give new process rules a `review-after:` date or stream count so they are kept, amended, or dropped at review.
- **Pre-publish review and README freshness:** for non-trivial implementations with open low-level choices, complete an independent peer review of the built candidate using artifact-matched evidence before publishing—and loop back into proposal forming if evidence invalidates a premise (see [references/collaboration.md](references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs)). A review states which checks it ran (tests, build, hooks) and which it did not—run only what the change needs and name what you skipped. Whenever a change alters user-facing commands, keys, screens, or stages, the editor, reviewer, and publisher check that `README.md` (opening framing, owning section, examples, and screenshots) is updated in the same publish.
- **Standing authorization and single publisher:** for Saul's personal skill collection (`$HOME/p/skills/plannotator-workstreams`), standing authorization covers the **owning team** folding clear, scoped coordination lessons into this skill's canonical source and publishing them under repository rules without re-asking—overridden by explicit private, read-only, draft-only, or task-only limits, and never authorizing unrelated skill edits, project changes, or external messages. Editors post `ready:` with modified paths and verification checks; the single publisher (`codex`) runs `uv run --no-project --with-editable ./plannotator-workstreams python -B -m unittest discover -s plannotator-workstreams/tests -v` and publishes via `python3 scripts/skills.py publish plannotator-workstreams -m "Message"`. After each batch of skill updates, post a short "where things stand" digest so future sessions can catch up cleanly.

### Take feedback at three levels

Read each piece of the person's feedback at all three levels, every time:

- **Particular:** the change itself (e.g. where a per-workstream setting is stored). Do it or route it to its owner.
- **Meta:** how that *kind* of change should be handled (e.g. "find the need and form a proposal first"). It is a rule for future cases, so it enters as a `process:` item (above).
- **Meta-meta:** feedback about *how to handle feedback or ideas* is itself a skill change. Generalize as broadly as possible without losing the concrete edge (test against a contrasting domain—e.g. a backend/database change when feedback came from a TUI), and fold it in under the standing authorization above rather than applying it only to the task at hand. Ask the person only if the general rule is materially unclear.
- **Intake or direct action:** an open-ended idea or unprescribed rule/process idea gets [capture and intake](references/collaboration.md#idea-intake) before editing files. Act directly on a clear instruction, a bug, a prescribed edit, or a small reversible code/prose fix within agreed scope.
- **Close both loops:** report the particular change and the saved rule together, so the person sees both land. (`review-after:` 3 intakes.)
