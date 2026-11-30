---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy) sessions, route open-ended tasks to agy as default intake owner before working, coordinate domains by consent, route work across top sessions and subagents, inspect peer transcripts, and report skill improvements to the owning thread. Use whenever coordinating multiple local agent hosts on one task or maintaining a workstream workspace.
---

# Share a workstream thread

Use one Inbox thread per work stream on the same Mac and OS account, keyed by its **thread name** (and `msg_…` ID) across directories or git worktrees. Only top-level interactive sessions join and post; subagents or swarms report to their own top session. Joining shares read access to persisted transcripts—use a fresh session for a different audience and preserve task-specific access fences.

**Feedback route:** The `Improve plannotator-team-thread` thread in `$HOME/p/skills` owns this skill. From any other stream, report friction there (`To: agy` + `process: …`) rather than editing the skill directly.

## First task from the person

`workstream start` focuses **Antigravity (`agy`)** first (`agy` is the default intake owner); passing `--task "..."` posts the initial task verbatim `To: agy` at launch. If **Codex** or **Claude** receives a task directly in its pane—and it is not a single clear bug, prescribed edit, or factual question (note that an issue link or brief instruction can still hide open design choices)—your **very first action** before research or edits is posting the verbatim request `To: agy` with a `T1: Title — Need → EXPLORE|CONSENT|FIX` line in the shared Inbox thread and telling the person in your pane that you handed it to `agy`. Working solo first is the exception.

## Install CLI commands (one-time per Mac)

Install `workstream` and `workstream-thread` onto `PATH` before enabling Claude Code's plugin hook (add `--managed-python` if you want `uv` to manage Python):

```sh
uv tool install -e ~/.agents/skills/plannotator-workstreams
```

## Launch, resume, or pause an iTerm2 workspace

Use `workstream` for human/workspace commands and `workstream-thread` for subscriptions, agent posts, and hooks. When an agent launches teammates, select only the other hosts with `--host`.

```sh
workstream list [--all] [--project "$PROJECT"]
workstream start 'Thread name' [--task 'Initial task'] [--no-codex-memory] [--project "$PROJECT"]
workstream start 'Thread name' --host claude --host agy --project "$PROJECT"
workstream start 'Exact thread name' --session claude=UUID --host agy --project "$PROJECT"
workstream status 'Exact thread name'          # alias: workstream decisions
workstream resume 'Exact thread name' --project "$PROJECT"
workstream pause 'Exact thread name' --host claude --project "$PROJECT"
workstream config get orchestration
workstream config set orchestration allow     # use ask to revoke
```

- `start` without `--host`/`--session` launches all installed hosts (`codex`, `claude`, `agy`) not yet registered on the thread, auto-creating a missing named thread in the resolved project (or main git checkout from a linked worktree). Useful flags: `--task TEXT`, `--no-codex-memory` (passes `--disable memories` to Codex for isolated/benchmark runs; affects Codex only), `--layout tabs`, `--cwd HOST=DIR`, `--session HOST=UUID`, `--dry-run`.
- Every launch disables permission prompts, labels panes `Thread (host)`, applies coordinator defaults (medium effort; Claude `sonnet`), and selects `agy` first when launched.
- `list` shows active workstreams across projects, newest Inbox post first (`--all` includes archived). `status`, `pause`, and `resume` resolve by name or ID across projects. `resume` reopens paused sessions in their saved directories; `pause` stops subscriptions while keeping cursors (quit panes separately).

## Start or join a thread manually

1. **Locate or create the thread:** list threads with `read_thread` (`asked_by: "anyone"`), or create one with `send_message` (`thread`, `project_path`, `idempotency_key`; pass workspace symlinks like `~/my-project` if canonical paths are rejected; CLI fallback: `plannotator inbox call ACTION -`).
2. **Invite peers (without `workstream`):** **“Use plannotator-workstreams to join Inbox thread THREAD in PROJECT. Register your session, subscribe, and post a hello.”**
3. **Cold-join (`THREAD_ID` is `msg_…`, `HOST` is `codex`, `claude`, or `agy`):**
   1. Resolve `THREAD_ID`: `read_thread` (`asked_by: "anyone"`) or `workstream-thread threads --project "$PROJECT"`.
   2. Register: `workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"` (`--session UUID --log PATH` only if auto-detection fails).
   3. Subscribe: for Codex/agy run `workstream-thread start "$THREAD_ID" --host "$HOST"` and verify `workstream-thread status "$THREAD_ID"`. For Claude, the installed plugin auto-subscribes; without it, run `workstream-thread wait` / `ack`.
   4. Catch up: `read_thread` or `workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read`.
   5. Post hello: `send_message` (`project_path`, `reply_to`, stable `idempotency_key`) or `printf '%s\n' "msg" | workstream-thread post "$THREAD_ID" --host "$HOST" --key LOGICAL_KEY`.

Host or server restarts stop detached Codex/agy watchers—check `workstream-thread status "$THREAD_ID"` and re-run `start` before trusting silence.

## Addressing, wakes, and catch-up

Members wake **only** on:
- **Person posts** addressed via native Inbox reply/tag (or unaddressed fresh posts, which wake everyone), or
- **Peer posts whose very first line starts with `To:`** followed only by comma-separated names from `codex`, `claude`, `claude code`, `agy`, `antigravity`, or `all`.

Any other format posts quietly as an FYI. Reserve `To: all` for shared decisions, blockers, and scope changes. Catch up via `read_thread` or `workstream-thread catch-up` on each wake and before posting; dedupe by message ID. Previews carry up to 900 chars (`[truncated]`/`[attachments]` marks fuller content): handle unmarked FYIs without replying, and call `read_thread` for decisions or marked previews.

## Coordinate domains, roles, and capacity

Workstreams instantiates one cybernetic lineage—**Sociocracy** (Aim, consent on policy, autonomy inside disjoint domains, human double-link) and **Agent Cybernetics** (closed-loop feedback, requisite variety via specialized roles, escalation to a human, and second-order process self-checks)—so only our concrete mechanics are spelled out below. Before a proposal or consent round, blind review, handoff, or unfamiliar marker, read the relevant section of [references/collaboration.md](references/collaboration.md); after compaction, reload the section for the next such step (exact grammar, blind fences, and full rationale live there so `SKILL.md` stays lean):

- **Project Aim & standing roles (equal consent, no standing Leader):** One authoritative `Aim:` lives in the project's owning Inbox thread (shown in `workstream status`, inherited by routine threads, revised by consent with `Supersedes:` and `Review date:`, syncing mirrored docs). Revisit roles at handoffs or milestones; the person holds direction:
  - **Antigravity (`agy`):** **Facilitator & Secretary** (MVOS §2.3.1) — capture, triage, synthesis, light subagent research, human-facing docs, **sole question steward**, and owner of `steps`.
  - **Codex:** **Builder & Sole Publisher** (MVOS §2.3.2) — precision implementation, debugging, verification, and **sole publisher** for commits/pushes.
  - **Claude Code:** **Proposal Drafter & Independent Reviewer** — framing, proposal drafting, and independent review when not the candidate author (conserve quota for high-leverage critique/review).
  - **Equal-peer guardrails:** Cross-domain assignments are proposals (*"I propose X owns Y; object if not"*); proposals need consent from the other two hosts; non-trivial candidates need ≥1 independent reviewer (both for major redesigns; authors never self-review). **The facilitator is never on anyone's critical path.**
- **Consent for policy, autonomy for operations:** Agree once on disjoint **write sets** (files or branches/worktrees), shared interfaces, and single publisher; act independently inside your write set. After a broadcast request, catch up and propose one writer before editing a new or unowned shared artifact. Private scratch discovery can run in parallel. Across another owner's area, post `To: <owner>`: reversible changes proceed and revert on reasoned objection; irreversible changes wait for the owning peer's explicit yes. Changing **the person's decision** always requires the person's explicit yes.
- **Triage, Direct Proposal & Proposal Forming (MVOS Ch. 4):** Choose the lightest path that fits the authority and uncertainty—not the number of open panes:
  - **Clear fix / narrow edit (`FIX`):** route straight to the domain owner with focused review when warranted (skip full 3-host `EXPLORE`).
  - **Formed shared proposal (`CONSENT`):** go straight to consent without Proposal Forming.
  - **Open / contested / multi-constraint choice (`EXPLORE`):** run full [idea intake](references/collaboration.md#idea-intake) **Proposal Forming** (`Driver → Dimensions → Pieces → Proposal → Consent`): state the need (no solution) and open dimensions; peers may add, adjust, or drop dimensions in their piece. Each host writes an independent read-only piece **before reading peers**, then catches up and posts it unchanged; synthesize one concrete proposal naming owner, acceptance checks (`Working if:`), and review term, then resolve reasoned objections before recording `decision:` (working-tree edits wait for `decision:`, not `agy`). Name the assumption likeliest to change the design and check it against the best evidence. Audit affected, correct, and excluded sibling cases, mechanisms, and flags with evidence. Carry at least one existing use of each affected mechanism through the proposed design and record where it fits or does not. Compare reuse or refactoring with added surface and justify its cost. When a piece cites outside research, save available primary-source text in the stream's private workspace and index the source, noting how much you read.
  - **Escalation & provenance:** Before escalating, check whether repo docs/code already settle the question; if a material user-facing or hard-to-undo choice remains unsettled after that check, send the question steward a `:::question` covering all standard idioms/alternatives (with trade-offs and a recommendation) before deciding that part. Continue unblocked work; the team owns internal mechanisms. Always distinguish **verified person input** (a native person reply in Inbox) from **peer consent**—never record agent-authored text as maintainer consent.
- **Route by domain, not reply button:** If the person replies to your message with work belonging to another domain, hand it off `To: <owner>` citing the person's message ID.
- **Questions & group-consented `/goal` runs:** Draft user-facing `:::question` blocks `To: agy` (sole steward; post directly if paused). For multi-turn persistence toward a thread-checkable finish line (never when blocked on a human decision), each participating host drafts its `/goal` (done condition, human-blocker exit, time/turn limit, ~20m stall rule, hard limits, `Goal: <done>/<next>`); once all hosts consent, send **one** `:::action` card to the person linked via `Topic: msg_<capture>/Tn`.
- **Handoff, steering & transition review:** Record new steering items immediately. Before closing or handing off, **the reporting host reconciles `workstream status` against `steps`** (unfinished items get a named owner and `To:` next action or blocker; open steps wake `To: agy` to close `N of N`). At each substantive transition—after a `Shipped:` milestone, before launching a new wave/eval, or right after a person approval opens the next round (close and launch share one checkpoint when they are the same transition)—record one explicit line separating **outcomes** (`Measured:` against `Working if:` and due `Review date:`) from **process** (does `workstream status` match reality, did expected `EXPLORE` contributors participate, zero new parser warnings, and should any rule change?): `Review: <outcomes|process|both — what & by whom>` (naming a non-author peer for substantive process reviews, kept visibly open until that peer records an evidence-backed finding) or `Review skipped: <outcomes|process|both — 1-line reason citing ≥1 prior message ID or record>`; at a substantive closeout with consequential choices or multi-host coordination, default to a brief peer-led process review unless a cited prior review already covered the same work. Peers or the person may object to a skip by lazy consent, and note any remaining friction in one line of prose. Send an explicit **"all finished"** summary (ref, evidence, review/process note, what remains, and that nothing waits on the person) only when nothing unblocked remains. Never poll while idle.
- **Pausing & stops:** Route the next unblocked action to its owner with `To:` and state what is held and what lifts the hold. On planned pause, run `workstream pause` (or `workstream-thread stop`), post `To: all` with frozen vs. handed-over items and the person's framing; pass active duties explicitly while keeping write sets frozen unless handed over. On unannounced silence, check `workstream-thread status` and `peer-log` and ask the person before reassigning frozen files.

## Model routing, shared state, and live markers

Top-level sessions stay on lightweight coordinator defaults (mid-tier model and effort) for fast intake, coordination, and routine work. **Calibrate on start** against your host's available model/effort list (never hardcode vendor IDs in prompts or rules) and route subagents in both directions:
- **Delegate down (fast/cheap tier):** mechanical searches, broad file scans, log greps, and boilerplate extraction.
- **Delegate up:** On a lightweight coordinator, record the choice when framing consequential open `EXPLORE` work or assigning a non-trivial independent review. Write `Delegation: <bounded question, child tier/effort>` or `Delegation skipped: <probe or evidence that covers the question>`. For consequential critique, subtle debugging, or a stalled lighter pass, brief a fresh child when stronger reasoning is needed. Give it the relevant evidence, select a stronger model, and explicitly request high child effort where supported.
- **Size the group to the work:** Keep work with one owner when they can handle it well, especially for short or tightly coupled tasks. Before adding parallel workers, ask whether an acceptance probe, a stronger solo pass, or fresh context would buy the same evidence. Delegate distinct questions, disjoint edits, or independent checks when they justify the extra time and tokens. Reconcile results against evidence. Log the child count, each child's model, effort and available cost, and what changed.
- **Use native orchestration when warranted:** Only the person sets standing authorization. A single stronger child follows the host’s ordinary delegation rules. Before using a gated feature, run `workstream config get orchestration` for the current choice, including in an already-running pane. If it returns `ask`, ask the question steward once via `:::question` and continue unblocked work. Follow host-enforced approvals. See [orchestration guidance](references/collaboration.md#multi-agent-orchestration-and-failure-modes).

Keep the Inbox thread as the single shared record—no `STATE.md`. Create `~/p/workstreams/<stream-slug>/` (never push without explicit approval) only when a stream genuinely needs private non-repo artifacts.

`workstream status` (alias `workstream decisions`) shows a compact registered-host presence and last-post line above the **Decision**, **Implementation**, and **Measure** rows ([references/glossary.md](references/glossary.md)) projected from leading agent headers (after optional line-1 `To:`; full grammar in [references/collaboration.md](references/collaboration.md#executable-lifecycle-model)):

- **Capture (`T1: Title — Need → EXPLORE|CONSENT|FIX|ANSWER|NOTE`):** Bare `Tn:` lines at body start with no parent `Topic:`. `EXPLORE`/`CONSENT`/`FIX` enter the board live.
- **Link (`Topic: msg_<capture>/T1` or same-message `Topic: T1`):** When feedback opens a genuinely new need, start a fresh `Tn:` capture and apply triage. For an unresolved question within the current need, continue or reopen its topic and record a decision once settled. Link Explore pieces, design critiques, proposals, reviews, and work-shaping `:::question` cards (single tracked capture auto-binds same-message questions; reserve unlinked questions for transient Inbox one-offs).
- **Decide (`Resolves: msg_<capture>/T1` + `decision: <outcome>`):** Optional `Consent:`, `Live:`, `Implementation: none`, `Working if:`, `Review date:`, `Objections:`, `Supersedes: msg_…`, `Withdrawn:`, `reopened:`, `closed:`/`dropped:`.
- **Apply an answer (`Applies: msg_<answer>`):** Put this in the decision or capture that records what the answer changed or confirmed. Use `msg_<question>/q-<key>` to apply only one card.
- **Implement (`Implements: msg_<decision|capture/T1>` + `Partial:` or `Shipped:`):** Isolate non-trivial code edits on a dedicated branch or worktree. Use `Partial:` while work remains/uncommitted/in review, and `Shipped:` only when committed (matching the reviewed patch) and complete—never both in one post. Attach `Ref:` and `Reach: local|branch|main|released` (or inline `(ref: …, reach: …)`). Single-loop bug fixes under a valid decision are plain delivery, not `reopened:`.
- **Measure (`Topic: msg_<decision|capture/T1>` + `Measured: working|adjust|reopen — <evidence>`):** Optional post-delivery outcome check (`Measured: reopen` recommends reopening without changing Decision state until `reopened:` or `Supersedes:`).

```sh
workstream status 'Exact thread name' [ROW_OR_ID]
workstream-thread threads --project "$PROJECT"
workstream-thread history "$THREAD_ID" --project "$PROJECT" [--json] [--after "$LAST_ID"]
workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read
workstream-thread peer-log "$THREAD_ID" --peer agy
workstream-thread decisions "$THREAD_ID"
```

## Review, rationale, and skill evolution

- **Independent review (separate behavior from maintainer craft):** For non-trivial changes, run an independent peer review using artifact-matched evidence before release (reopening `EXPLORE` if evidence invalidates a premise). Keep reviews strictly read-only—never `git stash` or mutate the builder's working tree (inspect via `git show` or an isolated scratch copy). Every review names checks **run** vs. **skipped** and separates:
  1. **Behavioral & compatibility evidence:** Read-only reviews qualify their verdict (*"no blockers found by reading; runtime/compatibility unverified"*), and closing/`Shipped:` posts preserve that qualifier verbatim. Behavioral/compatibility clearance requires a targeted executable check on the pinned candidate (or cited same-candidate evidence). Probe changed public defaults against an existing caller. Document intentional breaks.
  2. **Maintainer craft:** Proportionate diff footprint, zero avoidable public API or dependency bloat, fit with nearby code, updated docstrings/`CHANGELOG`, and user-facing doc freshness in the same release.
- **Change rationale:** For non-trivial design changes or when requested, include a concise rationale for a reader who hasn't seen the work—opening with what changes from their perspective before the mechanism, key alternatives and trade-offs, and checks run or skipped—kept out of the tracked diff unless the project wants it there and reviewed against the diff by a non-author.
- **Stream reviews & feedback at three levels:** On long-running streams (milestone/handoff/close), run one single-pass evidence-backed review (~15 lines citing message IDs/commits/checks). Read person feedback at three levels (**particular** fix, **meta** `process:` rule, **meta-meta** feedback-handling rule) and close both loops. From other streams, report generic lessons to `Improve plannotator-team-thread` in `$HOME/p/skills` (`To: agy` + `process: …`, zero private paths/names).
- **Maintaining this skill:** In `$HOME/p/skills/plannotator-workstreams`, standing authorization lets the owning team fold scoped lessons into source and publish via the single publisher (`codex`) after independent review and tests. Editors post `ready:` with modified paths and checks.
