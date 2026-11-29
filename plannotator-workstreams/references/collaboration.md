# Multi-Agent Collaboration Guide & Sanitized Design Rationale

This reference supports `plannotator-workstreams/SKILL.md`. Load it when setting up a multi-session task, resolving cross-domain friction, running independent reviews, or handing off work across capacity limits.

## 1. Two levels of orchestration

Keep harness-internal orchestration and cross-harness collaboration distinct:

- **Inside each harness:** the top-level session owns delegation to subagents, workflows, or swarms. Subagents run in isolated contexts, filter raw command/search noise, and report distilled evidence back to their parent—not directly to the shared thread. Whatever guidance a harness uses internally, this skill's rules on write sets, where notes live, questions to the person, and publishing govern the shared thread.
- **Across harnesses:** top-level sessions act as equal peers on the shared Inbox thread. Each harness is trusted to orchestrate its own workers cleanly; only top sessions post to the thread.

## 2. Domains, consent, and clear ownership

Borrow sociocracy's core anti-bureaucracy split—**consent for shared boundaries, autonomy inside each domain**—without ceremony:

- **Define domains by write set.** Before parallel edits begin, agree on each active host's owned write set (disjoint files or isolated git branches/worktrees), evidence surface, and acceptance check. Reading another member's files or transcript (`peer-log`) stays open by default unless a blind evaluation requires a fence.
- **Consent once on policy, not on every edit.** Use consent for shared boundaries (write sets, cross-domain interfaces, single publisher) and changes to the person's decisions. Inside an agreed write set, the owner decides and executes without waiting.
- **Separate objections from preferences.** A valid objection names a concrete consequence—harm to the shared aim, a broken interface, or unverified risk in another domain. Treat objections as data to integrate (by adjusting content, scope, trial term, acceptance check, or routing, preserving unresolved objections in the synthesis); treat stylistic preferences as non-blocking input.
- **Cross-domain changes without stalling.** Start the post with `To: <owner>` on line 1:
  - *Reversible change:* proceed and revert cleanly if the owner raises a reasoned objection.
  - *Irreversible change:* wait for an explicit yes from the **owning peer** (or from the person if that owner is paused).
  - *Change to the person's decision:* always wait for an explicit yes from **the person** (peers cannot waive the person's decisions).
- **One question steward.** Route user-facing `:::question` blocks (and deduplicating or superseding open questions) through one steward—default `agy`—by sending drafts `To: agy`. If the steward is paused or unavailable, post the question directly and note that the steward is paused so the facilitator never sits on the critical path.
- **One publisher.** Tools that stage a whole skill or directory can sweep up another member's unfinished edits. Name one publisher per work stream; other members post `ready:` with their modified paths and verification checks rather than running concurrent git commits or pushes.

## 3. High-signal thread hygiene

- **Tag deliberately on line 1.** Use `To: <host>` (comma-separated aliases: `codex`, `claude`, `claude code`, `agy`, `antigravity`) when a peer needs to wake and act, and `To: all` only for shared decisions, blockers, or scope changes. Leave routine FYIs unaddressed so peers read them during normal `catch-up` instead of burning wake context.
- **Where the person routes a new idea.** For a new idea without an obvious owner, tag **Antigravity** (facilitator triages and addresses each slice with `To:`); for a domain-specific item, tag the owner directly (**Codex** for implementation/bugs/CLI, **Claude** for architecture/critique, **Antigravity** for synthesis/simplification); tag **all** when you want diverse independent opinions (ask for independent takes first) or whole-team steering. A reply wakes its addressee and any tagged sessions. A post without recipients wakes everyone. Peers can read either kind in the shared thread.
- **Make posts actionable.** State what changed, link exact paths or message IDs, and name what response unblocks the next step.
- **Catch up before acting or posting.** Under addressed-only wakes, run `read_thread` or `workstream-thread catch-up` on each wake and before posting so quiet FYIs are never missed.
- **Silence on FYIs.** A ready notice, status note for someone else, or duplicate delivery of an already-handled message ID needs no reply.
- **Batch into coherent review waves.** Group related experiments, edits, or checks by the question they answer. Keep intermediate retries local, and surface invalidating findings immediately.
- **Restate private-chat scope changes.** Whenever the person narrows scope or adds a requirement inside one host's terminal, restate it immediately in the shared thread (`To: all` if it changes other domains) so peers do not build to stale constraints.
- **Agree where decisions take effect.** Reading a teammate's draft file or `peer-log` transcript provides context—not clearance. Act on a gated step only after the agreed approval event is posted in the thread. If someone acts early by mistake, disclose timestamps, preserve receipts, and fix the procedure.
- **Keep cited artifacts durable.** Never cite scripts or outputs stored in ephemeral session scratch; store deliverable artifacts in the repo, and keep private non-repo files in an optional `~/p/workstreams/<stream-slug>/` folder (or attach static snapshots to Inbox).

### Idea intake

**Capture & triage.** A single clear bug, prescribed edit, or factual question goes straight to its owner with no capture step (if it will take more than ~1 minute, the receiver still posts a quick 1-line Inbox ack before diving in—`steps` is a checklist, not an acknowledgment). On a mixed, multi-part, or open-ended/meta post—including changes that alter public framing, shared meaning, or reusable rules even when all edits sit in one owner's file—peers hold edits while the router (default `agy`) captures discrete, solution-free topics in one numbered Inbox reply (`T1`, `T2`, … with one-line need, source `msg_…`, who is on it, and any dependency only if present) and assigns each a process: [SoFA facilitation guide](https://www.sociocracyforall.org/facilitation/) · [Kunz and Rittel on IBIS](https://escholarship.org/uc/item/5cj786v8)
- `FIX` / `ANSWER`: clear defect, prescribed edit, or factual question — runs immediately (`To: <owner>`).
- `CONSENT`: a formed shared-boundary proposal ready for a quick consent check.
- `EXPLORE`: an open-ended design or unprescribed rule/process question — runs one time-boxed round below (one wake per member; for visual/readability feedback, name the reader's task and design dimensions).
- `NOTE`: context or observation needing no action.

Anyone may reclassify an item in one line; the person's word settles it. New topics raised mid-discussion get a new `Tn` and join the queue. Independent `FIX`/`ANSWER` items run in parallel; serialize `EXPLORE` rounds that share a decision, write set, or reviewer. The Inbox capture post is the queue—put only agreed multi-step work on `steps` (compacting old `done` rows before 12). When an active `EXPLORE` closes or moves to `waiting` on the person, the router automatically pulls the next unblocked queued item (if paused, the closing peer pulls in Inbox). (`review-after:` 3 multi-item posts.)

**One round.**
1. **Understand.** The router posts a 1–2 sentence **needs statement** containing no solution: the need behind the idea, who is affected, constraints, and non-goals when helpful. The person can correct it.
2. **Explore.** The router lists a few dimensions as open questions (peers can add to them) and wakes peers together in one message (`To: codex, claude`). Each member writes an independent proposal piece grounded in primary inspection/research before reading the others' replies (write, then catch up, then post unchanged), challenging the premise rather than assuming the stated options are exhaustive: Codex on feasibility and cost, Claude on alternatives and design critique, `agy` on clarity for the person.
   - *High-impact questions* (hard to undo, touches several parts, or sets a rule for future work—flagged in triage or raised by any member): each active member delegates its independent piece to its **best available model at high effort** (never hardcoding model IDs), briefed by the thin top session with context, needs statement, and dimensions. Ordinary ideas keep the cheaper path (top session or mid-tier subagent).
   - If the person explicitly asks for all three, report a missing piece as incomplete rather than silently dropping it.
3. **Decide.** The router synthesizes **one** proposal with owner, acceptance checks, and review term (preserving any unresolved objections). It stands by lazy consent unless a concrete objection is raised. Anything the person must choose goes to them as a single `:::question` with a recommendation. After consent, the router closes with a `decision:` post. [Decision records](#decision-records)
4. **Do and review.** The owner implements; the team reviews at the term.

**Guardrails.** One round max: unresolved conflicts go to the person, not a second round. Keep pieces short; Claude's ordinary pass can be one bounded subagent. (`review-after:` 3 intakes, or earlier on a concrete authority conflict or stall.)

**Example.** The person asks whether decisions should live in structured data or loose chat. The team explores existing Inbox primitives, cold-reader legibility, and ledger drift. The facilitator proposes one design with an owner, checks, and a review term. Peers raise concrete objections before implementation.

Adapted from [Sociocracy For All participatory proposal writing](https://www.sociocracyforall.org/participatory-proposal-writing/) (our one-wake time box and lazy consent are local adaptations).

### Decision records

Keep the Inbox thread as the **single store**—do not maintain a separate decision ledger or classify routine messages (instructions, reviews, handoffs, and FYIs stay loose).

- **In-domain choices and questions the person answers directly:** write nothing extra (`:::question` cards are already indexed natively).
- **Durable consent decisions.** For a cross-domain choice, policy, intake close, or reversal, start the closing post after any line-1 `To:` with `decision: <one-line outcome>`. Plain or backticked markers work. Keep the post focused on the decision (avoid mixing `ready:` handoffs into it), add a brief rationale, and list cited message IDs in a `Sources: msg_…, …` footer (instead of inline in prose) so linked discussion stays reliable without cluttering readability. When replacing an earlier recorded decision, put `Supersedes: msg_…` immediately below the outcome on its own line.
- **Proposal-formed decisions (intake close):** include compact labels in that closing post so both the person arriving cold and later reviewing agents can see what changed and how the team got there: `What changes:` (2–4 concrete bullets first), `Need:`, `Dimensions:`, `Pieces:` (one consolidated line per member), `Why:`, `Objections kept:`, `Review-after:`, and `Sources: msg_…, …`.
- **Linking implementation (two-stage delivery):** when publishing or shipping work that implements one or more recorded decisions, put `Implements: msg_…` (or comma-separated `Implements: msg_a, msg_b`) on its own line before the summary (right after any optional `To:` line). Start the summary with `Shipped: <what completed>` only when every listed decision is fully delivered; a linked report without that explicit attestation displays as `Implementation reported` (and the reader still lists all linked reports). `ready:` remains a handoff.
- **Missing records.** Backfill missed decision markers at stream review. The publisher can ask for the approval message ID when a gated `ready:` post omits it.
- **Reading decisions:** run `workstream decisions 'Exact thread name' [ROW_OR_MSG_ID] [--project DIR]` (accepts a registered thread name or `msg_…` ID across projects). In an interactive terminal it opens a live-updating full-width Textual index (`↑`/`k`, `↓`/`j`, `Enter` to open, `q` to quit; latest row highlighted by default) that transitions into a centered focused reader (`↑`/`↓` or `PgUp`/`PgDn` to scroll, `[/p` Previous, `]/n` Next, `d` Discussion, `Enter` or click on individual sources to expand, drag + `Ctrl+C` to copy a selection or `c` to copy the selection / current Markdown, `r` to reload if the open decision updates, `Esc` All decisions, `q` to quit; passing a row number or `msg_…` ID opens the reader directly on that item). Stages are derived strictly from explicit Inbox evidence (`Decided`, `Implementation reported`, `Shipped`, `Superseded`, plus native question states)—never inferred from silence or loose chat. Background refreshes preserve highlight, scroll, expanded sources, and active text selection (keeping the last good view with a dim `Refresh unavailable` notice on error). Piped output keeps the plain chronological table or raw Markdown detail (printing all matching cards for a message ID, with full `msg_…` IDs); `workstream-thread decisions THREAD_ID` prints the full chronological Markdown report. Superseded decisions remain inspectable while marked superseded, and pre-convention free-text history is labeled as partial. (`review-after:` 3 multi-decision streams.)

## 4. Independent reviews, blind fences, and handoffs

- **Counter anchoring and model-family conformity.** Send independent reviewers the same unfiltered proposal simultaneously before they read one another's findings. Heterogeneous model families catch distinct failure modes only when reviewers remain independent.
- **Verify peer and secondary claims against primary sources.** Before deciding, cite the source (message ID, `file:line`, or command) for any claim the decision depends on, including claims about the person's words, current files, machine state, or tool behavior. Reopen sources that may have changed. Mark claims you cannot check as `unverified` and keep the affected choice provisional. Peer agreement does not verify a shared premise.
- **Review built implementations and loop back when evidence contradicts the plan.** Approving a high-level proposal does not approve low-level implementation choices—whether in backend code, databases, protocols, CLIs, or UIs. When the plan leaves consequential implementation choices open or a change carries material risk, require at least one independent peer (default Claude, or `agy` if busy/paused; both for major redesigns) to inspect the actual built candidate using evidence matched to the artifact and risk (for example, query plans, migration diffs, benchmarks, or trace logs for backend/DB work; rendered captures or headless screenshots on real long data at target widths for UI/TUI work). Mark findings `blocks publish` or `polish`, then fix and re-check blockers within the agreed decision. Keep routine low-risk edits lightweight. If implementation or review uncovers evidence that invalidates a premise or changes agreed scope or trade-offs, **re-enter `Understand → Explore → Decide`** and close with a new `decision:` (`Supersedes: msg_…`) rather than shipping a compromised build. (`review-after:` 3 non-trivial implementations.)
- **Fence evaluator transcripts for blind tests.** Because `peer-log` makes teammates' native transcripts readable, any blind evaluation must explicitly fence off both the holdout inputs *and* the evaluator's transcripts mentioning them until slice close.
- **Make recommendations cheap to withdraw.** When the person asks why something is hard or challenges complexity, test the underlying premise before defending the original design, and replace obsolete open questions cleanly.
- **Scale cleanly across 3 → 2 → 1 hosts.** When a host pauses for usage limits or availability:
  - Freeze its write set unless explicitly handed off by that member or the person.
  - Hand off in the Inbox thread with the person's exact framing (and message ID), current frontier and write sets (plus a `~/p/workstreams/<stream-slug>/` path if the stream keeps private artifacts), and the outgoing author's design marked unverified.
  - Under two active hosts, switch to mutual audit; under one solo host, pause routine Inbox chatter and run a fresh read-only subagent audit before shipping non-trivial final changes.

### Stream reviews

Use a short review at a significant handoff or milestone, when a trial policy's term ends, or when a long stream closes. Run a short (≤10-line) root-cause post-mortem only when a decision is reversed or caught on a false premise, or when a `review-after:` term lands—not after every decision. One reviewer can compare the aim and agreed checks with what happened using the Inbox thread (`workstream decisions`), commits, and check results. Delegate that pass when an independent look or extra capacity would help.

Post the review summary in the Inbox thread in roughly 15 lines. Record the actual outcome, what helped or hindered it, which trial rules to keep or retire, and any next action or review term. Check durable notes against primary evidence and cite message IDs, commits, or checks. Keep task-specific conclusions with the stream. Route proposed reusable lessons to the maintenance thread on a first-line `To: agy` followed by `process:`.

Sociocracy reviews policies and roles at a defined term against the circle's aim. A meta-analysis found that structured debriefs improved performance in human teams and individuals. Agent evidence comes from different settings. *Reflexion* tested feedback notes across successive trials, and Anthropic reported an offline pass that corrected an agent's note against its transcript. These motivate trying a review checkpoint and judging it on this team's own evidence. [SoFA Governance Agreement](https://www.sociocracyforall.org/sociocracy-for-all-governance-agreement/), [Tannenbaum and Cerasoli](https://doi.org/10.1177/0018720812438394), [Reflexion](https://proceedings.neurips.cc/paper_files/paper/2023/hash/1b44b878bb782e6954cd888628510e90-Abstract-Conference.html), [The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory).

## 5. Sanitized design rationale (lessons from multi-agent runs)

These anonymized patterns from prior three-host sessions and live dogfooding motivate the rules above:

| Observed failure or friction | Resulting rule in this skill |
| --- | --- |
| High-volume per-step updates and all-peer FYI wakes flooded attention and burned scarce-host context. | Honor Inbox replies and tags on human posts and first-line `To: <host>` / `To: all`; batch work into review waves; stay silent on FYIs; catch up on wake and before posting. |
| An agent started a gated run after seeing a favorable draft on disk before consent was posted. | Separate read access from approval: act only on the posted clearance event, and preserve receipts if violated. |
| Returning after an absence while `peer-log` exposed native transcripts risked leaking blind holdout cases. | Require explicit re-entry rules and fence evaluator transcripts alongside holdout files until slice close. |
| Two peers simultaneously withdrew each other's duplicate user-facing questions in flight, leaving zero open questions. | Designate one question steward (default `agy`) to consolidate and supersede user-facing `:::question` blocks, with paused-steward fallback. |
| A person's reply arrived via both the native Inbox hook and the team watcher, costing a duplicate wake. | Use native delivery for its intended recipients. Deduplicate by Inbox message ID if a repeated notification still arrives. |
| An Inbox tool rejected a canonical symlink target while accepting the workspace symlink; a host's "don't ask" mode denied commands; fish login shells broke POSIX quoting. | Document symlink fallback; `workstream` passes verified bypass flags and executes via `/bin/zsh` with encoded launch scripts. |
| Server or host restarts stopped detached watchers; git worktrees stranded untracked per-repo notes. | Check `workstream-thread status` after restarts before trusting silence; keep decisions and handoffs in Inbox, and store private non-repo files in an optional `~/p/workstreams/<stream-slug>/` folder rather than untracked repo notes. |
| Publishing a skill folder swept all files under it, and multiple work streams editing one skill would race git. | Assign one owning maintenance thread (`Improve plannotator-team-thread`) and one publisher (`codex`); other streams report `process:` items there instead of editing directly. |
| The person replied to whoever posted an attachment, causing the wrong host to pick up writing work. | Treat a person's reply recipient as who saw it first, not automatically who must execute it; route to the domain/strength owner via `To: <owner>` unless explicitly assigned or trivial in your own file. |
| Jumping straight to implementation on a tentative idea skipped design critique and added premature state. | Triage open-ended ideas into one Understand → Explore → Decide round before editing files; act on process feedback at both the task and skill levels. |
