# Multi-Agent Collaboration Guide & Sanitized Design Rationale

This reference supports `plannotator-workstreams/SKILL.md`. Load it when setting up a multi-session task, resolving cross-domain friction, running independent reviews, or handing off work across capacity limits.

## 1. Two levels of orchestration

Workstreams applies Sociocracy’s Aim, consent, domain autonomy and human double-link across hosts. Within native permissions, this skill governs shared-thread write sets, notes, questions and publishing across hosts and their children. Agent Cybernetics contributes the feedback loop: specialized roles return evidence, the coordinator checks it against the agreed aim, and a peer examines the coordination itself at closeout.

Define a fresh child’s role by its deliverable. Give an independent designer the need, open dimensions and primary evidence. Keep peer pieces outside its context until it returns its piece. A builder owns a bounded implementation and its checks. An independent reviewer receives the pinned candidate, acceptance criteria and primary evidence in fresh read-only context, without the builder’s conclusions or other reviewers’ findings. A process auditor works for the peer accountable for [stream review](#stream-reviews). Hand over only the context authorized for that role and name its write set or read-only boundary. The coordinator integrates results, resolves choices within its authority and seeks consent where needed. When reporting to the thread, the coordinator explains material code-review or process-audit findings it rejected and cites its evidence. Send a material disagreement that the evidence cannot resolve to a fresh child.

In the host’s topic-linked Inbox post, record `Delegation: <bounded question, child tier/effort>` at dispatch. At integration summarize the stage, child count, actual model and effort, available usage/cost and elapsed time, the evidence returned, and what it changed or confirmed. Use `Delegation skipped: <exact assignment, prior independent evidence or limit, work outstanding>` only for equivalent prior independent evidence on that job and candidate, or a capacity or permission limit. A coordinator’s new probe or self-read cannot replace the delegated role. If capacity or host permissions prevent dispatch, identify the limit, any exact-job evidence available and the outstanding work. Neither an unfilled role nor a same-host review supplies another host’s consent or sign-off.

## 2. Domains, consent, and clear ownership

Borrow sociocracy's core anti-bureaucracy split—**consent for shared boundaries, autonomy inside each domain**—without ceremony:

- **Define domains by write set and test decisions against the Project Aim.** Before parallel edits begin, agree on each active host's owned write set (disjoint files or isolated git branches/worktrees), evidence surface, and acceptance check. Keep one authoritative **Project Aim** (an agent records `Aim: <statement>` in the project's owning Inbox thread, consented to by everyone at the start per WDWD, displayed in `workstream status`—with piped output carrying the full text—and inherited by routine threads; temporary helping-circle threads set their own `Aim:` only when needed, per MVOS §2.2.1, §2.5.4). Changing the Aim—small or large—follows the **normal decision process**: proposal forming and consent among the hosts (involving the person when helpful without blocking on them), testing objections against the Aim as it stands, recording `Aim:` on a `decision:` post with `Supersedes:` naming the current Aim message and a `Review date:`, and updating any mirrored project overview or docs in the same release (the person may object at any time). Reading another member's files or transcript (`peer-log`) stays open by default unless a blind evaluation requires a fence.
- **Consent once on policy, not on every edit.** Use consent for shared boundaries (write sets, cross-domain interfaces, single publisher) and changes to the person's decisions. Inside an agreed write set, the owner decides and executes without waiting. Assignments outside an agreed standing domain are **proposals by default** (*"I propose X owns Y; object if not"*) that the owner accepts, declines, or reshapes. **Proposals** need consent from the other two hosts; **non-trivial implementation candidates** need at least one independent reviewer (both for major redesigns), and an author never counts as their own independent reviewer. Revisit standing roles at handoffs or milestones (with no standing Leader role unless a milestone still stalls with clear slice owners).
- **Separate objections from preferences — and integrate objections in two steps (MVOS §3.2.4, §3.5, §3.5.3).** A reasoned objection names a concrete consequence that would harm the shared aim (*"if we do this, we won't be able to do our work"*); stylistic preferences are non-blocking input. Collect all objections first, then resolve them separately (Understand → Explore → Decide) using three go-to strategies: **(1) modify the proposal**, **(2) shorten the term** (try it for a shorter review window rather than dropping it), and **(3) measure the concern** (proceed with an explicit `Working if:` metric and abandon threshold—especially effective combined with a shorter term). Record each objection and how it was integrated in `Objections:` on the closing `decision:` post.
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
- **Handoff & steering sweep (never stop with open work).** Whenever the person gives new steering, record each actionable item under an existing topic or capture it separately. Before reporting a release or goal complete, ending a planning round, or handing off, **the host that reports completion runs the sweep**—reconciling open `workstream status` topics against `steps` with actual evidence: assign every unfinished item a named owner and concrete `To:` next action (or name the exact blocker), and have one host claim any backfill before posting to avoid duplicate records. If thread `steps` are still open and owned by another host (default `agy`), address `To: agy` (or `To: all`) on the closing `Shipped:`/handoff post so the checklist closes to `N of N done`. Keep iterating on unblocked work; send the person an explicit **"all finished"** message (what was delivered with its published hash/commit, what was measured, what remains for later, and that nothing waits on the person) only when zero open items remain. Never poll while idle—run the sweep only at handoffs and new steering. When Plannotator's Kanban Board (`card`) is enabled, hosts may keep one optional card per open owned item linked to the thread without coupling Workstreams to the Board.
- **Restate private-chat scope changes.** Whenever the person narrows scope or adds a requirement inside one host's terminal, restate it immediately in the shared thread (`To: all` if it changes other domains) so peers do not build to stale constraints.
- **Agree where decisions take effect.** Reading a teammate's draft file or `peer-log` transcript provides context—not clearance. Act on a gated step only after the agreed approval event is posted in the thread. If someone acts early by mistake, disclose timestamps, preserve receipts, and fix the procedure.
- **Keep cited artifacts durable.** Never cite scripts or outputs stored in ephemeral session scratch; store deliverable artifacts in the repo, and keep private non-repo files in an optional `~/p/workstreams/<stream-slug>/` folder (or attach static snapshots to Inbox).

For a group-consented `/goal`, each participating host drafts a thread-checkable done condition, exit on a human blocker, time/turn limit, ~20-minute stall rule, hard limits and progress line `Goal: <done>/<next>`. Once all hosts consent, send the person one `:::action` linked via `Topic: msg_<capture>/Tn`. Use this for multi-turn persistence only when the work can advance without a human decision.

### Idea intake

**Capture & triage.** A single clear bug, prescribed edit, or factual question goes straight to its owner with no capture step (if it will take more than ~1 minute, the receiver still posts a quick 1-line Inbox ack before diving in—`steps` is a checklist, not an acknowledgment). Whenever more than one reasonable design exists, a substantive API/storage/trait choice is still open, or the person expresses uncertainty (for example *"might require refactoring"*, *"IDK"*, *"multiple ways"*), or on any mixed, multi-part, or open-ended/meta post—including changes that alter public framing, shared meaning, or reusable rules—peers allow read-only inspection and scratch probes outside the working tree while holding **working-tree edits** until the `EXPLORE` round completes and `decision:` is recorded. When a non-facilitator receives such a task in a terminal pane rather than the Inbox, its first Inbox post **must** address `To: agy` (or `To: all`), quote the request verbatim, and capture `T1: Title — Need → EXPLORE` so the facilitator wakes and starts `steps` without sitting on the critical path. Explicitly captured `EXPLORE`, `CONSENT`, and `FIX` topics enter `workstream status` live (keyed `msg_<capture>/Tn`); `ANSWER` and `NOTE` stay out to prevent zombie rows. [SoFA facilitation guide](https://www.sociocracyforall.org/facilitation/) · [Kunz and Rittel on IBIS](https://escholarship.org/uc/item/5cj786v8)
- `FIX` / `ANSWER`: clear defect, prescribed edit, or factual question — runs immediately (`To: <owner>`). The coordinator handles a routine prescribed local correction with no open design choice or need for independent review directly, without a builder or delegation record.
- `CONSENT`: a formed shared-boundary proposal ready for a quick consent check.
- `EXPLORE`: an open-ended design or unprescribed rule/process question — runs one time-boxed round below (one wake per member; for visual/readability feedback, name the reader's task and design dimensions).
- `NOTE`: context or observation needing no action.

Anyone may reclassify a topic (`Topic: msg_<capture>/Tn` plus a restated `Tn: Title — Need → CLASS` line; latest class wins, and the person's word settles it). Working posts and every design, policy, or work-shaping `:::question` attach to a topic (`Topic: msg_<capture>/Tn`, a same-message single tracked `Tn:` capture, or a same-message local `Topic: Tn` slot ref; for mixed-topic question posts, put `Topic:` first in each applicable card's context). Linked questions roll up into their topic row (`Waiting` while open/picked) and render under **Your input** in the topic reader; operational `:::action` cards and unlinked one-off `:::question` cards stay in Plannotator Inbox and do not appear as rows in `workstream decisions`. New topics raised mid-discussion get a new `Tn` and join the queue. Independent `FIX`/`ANSWER` items run in parallel; serialize `EXPLORE` rounds that share a decision, write set, or reviewer. The Inbox capture post is the queue—put only agreed multi-step work on `steps` (compacting old `done` rows before 12). When an active `EXPLORE` closes or moves to `waiting` on the person, the router automatically pulls the next unblocked queued item (if paused, the closing peer pulls in Inbox). (`review-after:` 3 multi-item posts.)

**One round.**
1. **Understand.** The router posts a 1–2 sentence **needs statement** containing no solution: the need behind the idea, who is affected, constraints, and non-goals when helpful. The person can correct it.
2. **Explore.** The router lists a few dimensions as open questions (peers can add to them) and wakes peers together in one message (`To: codex, claude`). Each member writes an independent proposal piece grounded in primary inspection/research before reading the others' replies (write, then catch up, then post unchanged), challenging the premise rather than assuming the stated options are exhaustive: Codex on feasibility and cost, Claude on alternatives and design critique, `agy` on clarity for the person. When a task names one example of a bug or behavior on a shared abstraction, pieces cover: **(a) sibling-case audit**—list the sibling members on that path (other types, endpoints, tables, or call sites) marked *affected / already correct / deliberately excluded* with evidence; and **(b) simplicity & reuse before adding surface**—compare a smaller reuse/refactor sketch against any added public API, trait method, dependency, or mechanism, naming the observed requirement that earns any extra surface and its cost to maintainers and implementers (when existing abstractions meet the requirements, recording that is enough).
   - Check the assumption most likely to change the design against the best available evidence. Include mechanisms and flags in the sibling audit. For every affected mechanism, trace an existing use through the design and say where it fits or fails. Save available primary-source text used in a piece in private stream storage and index the source with the extent read.
   - If the person explicitly asks for all three, report a missing piece as incomplete rather than silently dropping it.
3. **Decide.** The router synthesizes **one** proposal with owner, acceptance checks, and review term. Before recording consent, integrate each reasoned objection and record how it was addressed. It stands by lazy consent unless a concrete objection is raised. Before sending a `:::question` to the person, verify repo docs/code don't already settle it and that the option set covers all standard idioms/alternatives; always distinguish **verified person input** (native person reply in Inbox) from **peer consent**. After consent, the router closes with a `decision:` post. [Decision records](#decision-records)
4. **Do and review.** The owning host integrates its builder’s work. The team reviews at the term.

**Guardrails.** One round max: unresolved conflicts go to the person, not a second round. Keep pieces short and apply the [internal role assignments](#1-two-levels-of-orchestration) within each host. (`review-after:` 3 intakes, or earlier on a concrete authority conflict or stall.)

**Example.** The person asks whether decisions should live in structured data or loose chat. The team explores existing Inbox primitives, cold-reader legibility, and ledger drift. The facilitator proposes one design with an owner, checks, and a review term. Peers raise concrete objections before implementation.

Adapted from [Sociocracy For All participatory proposal writing](https://www.sociocracyforall.org/participatory-proposal-writing/) (our one-wake time box and lazy consent are local adaptations).

### Decision records

Keep the Inbox thread as the **single store**—do not maintain a separate decision ledger or classify routine messages (instructions, reviews, handoffs, and FYIs stay loose).

- **In-domain choices and one-off logistical questions:** write nothing extra—they stay in Plannotator Inbox and out of `workstream decisions`. Any `:::question` that shapes design, policy, or tracked work attaches to a topic (`Topic: msg_<capture>/Tn`, same-message single tracked `Tn:` capture, or same-message local `Topic: Tn`), and once answered the receiving agent closes the loop with `Resolves: msg_<capture>/Tn` + `decision: <outcome>` (or `Implements:` + `Shipped:` for a direct `FIX`).
- **Durable consent decisions.** For a cross-domain choice, policy, intake close, or reversal, an agent starts the closing post after any line-1 `To:` with `decision: <one-line outcome>` (or `closed:` / `dropped:` when declining or deferring a topic without a decision). Plain or backticked markers work; all structured lifecycle markers are recorded by agents (the person steers naturally in prose or answers native questions). Keep the post focused on the decision (avoid mixing `ready:` handoffs into it), add a brief rationale, and list cited message IDs in a `Sources: msg_…, …` footer (instead of inline in prose) so linked discussion stays reliable without cluttering readability. When closing one or more captured topics, include `Resolves: msg_<capture>/T1[, …]` (record headers are accepted in any leading order after line-1 `To:`). When replacing an earlier recorded decision, put `Supersedes: msg_…` immediately below the outcome on its own line.
- **Proposal-formed decisions (intake close):** include compact labels in that closing post so both the person arriving cold and later reviewing agents can see what changed and how the team got there (see [glossary.md](glossary.md) for primary-source definitions): `What changes:` (2–4 concrete bullets first), `Need:`, `Dimensions:`, `Pieces:` (one consolidated line per member), `Why:`, `Consent: <evidence>`, `Live: <evidence>` / `Implementation: none` (for pure rules with no deliverable), `Working if:` (outcome criterion and any abandon threshold, per MVOS §3.4.1 / §3.5.3), `Objections:` (any objections raised and how each was integrated—*modify, shorten term, or measure*—per MVOS §3.2.5 / §3.5.3; legacy `Objections kept:` lines remain readable), `Review date:` (`Review-after:` accepted as alias), and `Sources: msg_…, …`. To withdraw a specific decision revision while keeping its implementation and measurement history readable, post `Topic: msg_<decision>` + `Withdrawn: <reason>`.
- **Pending follow-through in status:** Link work-shaping cards when you send them so the notice can find them. On a subsequent decision or tracked capture, use a leading `Applies: msg_<answer>` for the whole reply or `Applies: msg_<question>/q-<key>` for a single card. A post can apply several references and can open a different topic. If the answer confirms the status quo, record that in the decision and apply the answer. Use `Sources:` for evidence and background.
- **Linking implementation & measurements (Implementation and Measure):** before editing code on a non-trivial task, isolate edits on a dedicated feature branch or git worktree rather than modifying the default/base branch directly. When publishing or shipping work that implements one or more recorded decisions—or a captured `FIX` topic with no decision—an agent puts `Implements: msg_…` (or comma-separated `Implements: msg_a, msg_b`, targeting decision revisions when present or `msg_<capture>/Tn` directly for a `FIX`) on its own line before the summary (right after any optional `To:` line). Start with **`Partial: <what is done>`** while work remains, is uncommitted, or is still in review (records progress and reach while leaving the parent open) and **`Shipped: <what completed>`** only when every listed target is committed (matching the reviewed patch) and fully delivered (never combine both leading lines in one post; a linked report without `Shipped:` or `Partial:` displays as `Reported`, and the reader lists all linked reports). Optionally record a checkable reference (commit SHA, PR, URL, Plannotator Board card, or path) and destination (`local`, `branch`, `main`, `released`) via `Ref:` / `Reach:` lines or inline at the end of `Shipped:`/`Partial:` (for example, `Shipped: Added the cache (ref: c0ffee1, reach: branch)`); references and reach are author-reported (not auto-resolved), and a `Shipped:` without a ref displays as `Reported (no ref)` (`Done: main`, `Partial: local`, `Done: ref only` when ref/reach are present). Implementation resolves to a topic through its current decision revision when one exists (so a late release on a superseded decision never marks a reopened topic `Done`), and fixing a bug under a valid decision is plain delivery (single-loop) rather than `reopened:`. For substantive decisions or direct fixes, record an optional outcome measurement via `Topic: msg_<decision|capture/Tn>` + `Measured: working|adjust|reopen — <evidence>` (`Checked:` accepted as alias; `reopen` records the observation without implicitly reopening until an explicit `reopened:` or `Supersedes:` post is recorded). `ready:` remains a handoff.
- **Missing records.** Backfill missed decision markers at stream review. When correcting an unlinked delivery, post a linked report with its ref and name the original report under `Sources:` to clear its warning. The publisher can ask for the approval message ID when a gated `ready:` post omits it.
- **Reading status & decisions:** run `workstream status 'Exact thread name' [ROW_OR_MSG_ID] [--project DIR]` (alias `workstream decisions`; accepts a registered thread name, `msg_…` ID, or `msg_<capture>/Tn` topic ID across projects). In an interactive terminal it opens a live-updating full-width Textual status board (`↑`/`k`, `↓`/`j`, `Enter` to open, `a` to open the full scrollable Aim, `q` to quit; chronological 1-line rows ordered by latest meaningful update descending with separate **Updated**, **Decision**, **Impl**, **Measure**, and **Topic / Decision** columns, first row highlighted on load, and a dim footer counting hidden unlinked questions) that transitions into a centered **Driver → Thinking → Your input → Decision → Implementation → Measure** reader (`↑`/`↓` or `PgUp`/`PgDn` to scroll, `[/p` Previous, `]/n` Next, `d` Discussion, `Enter` or click on individual sources to expand, drag + `Ctrl+C` to copy a selection or `c` to copy the selection / current Markdown, automatic live refresh when no text is selected (deferring redraw during mouse-down or an active selection; `r` reloads manually), `Esc` Back to status, `q` to quit; passing a row number or ID opens the reader directly on that item). States and records are derived strictly from explicit Inbox evidence (`Captured`, `Exploring`, `Waiting`, `Recorded`, `Consented`, `Live`, `Reported`, `Partial: <reach>`, `Done: <reach>`, `Done: ref only`, `Reported (no ref)`, `Reopened`, `Superseded`, `Withdrawn`, and `Closed`, plus independent Decision, Implementation, and Measure facts)—never inferred from `reply_to`, silence, or loose chat. Background refreshes preserve highlight, scroll, expanded sources, and active text selection (keeping the last good view with a dim `Refresh unavailable` notice on error). Piped output keeps the full Aim and a plain 1-line 3-column table (in the exact same order as the TUI so row numbers agree) or raw Markdown detail with full `msg_…` IDs; `workstream-thread decisions THREAD_ID` prints the full Markdown report. Superseded and withdrawn revisions remain inspectable, standalone `decision:` posts without a completed stage stay addressable without implying unfinished work, and pre-convention free-text history is labeled as partial. (`review-after:` 3 multi-decision streams.)

<!-- workstream-model:begin -->

### Executable lifecycle model

**How work moves over time**

```mermaid
flowchart TD
    request["Person raises a request"] -.-> triage["Agent captures and triages"]
    triage -. "ANSWER / NOTE" .-> direct["Answer or note"]
    triage -->|"EXPLORE / CONSENT / FIX"| captured["Captured"]
    direct -->|"Reclassify as tracked work"| captured
    captured -->|"Direct FIX: Implements: + Shipped:"| fixed["Shipped (direct fix)"]
    captured -->|"Linked contribution"| exploring["Exploring"]
    exploring -->|"Open or picked question"| waiting["Waiting"]
    waiting -->|"Answer sent"| exploring
    exploring -->|"decision: + Resolves:"| decided["Decision recorded"]
    decided -->|"Implements:"| reported["Implementation reported"]
    decided -->|"Implements: + Shipped:"| shipped["Shipped"]
    reported -. "Later attested report" .-> shipped
    reported -->|"Supersedes: + decision:"| decided
    shipped -->|"reopened: + Topic: or Resolves:"| reopened["Reopened"]
    reopened -->|"Supersedes: + decision:"| decided
    decided -->|"closed: / dropped: + Resolves:"| closed["Closed"]
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
```

Solid arrows have replay coverage. Dotted arrows show other possible workflow paths.
Any topic with a current decision can reopen, including before delivery. Closing a topic
clears its current decision. A replaced decision revision is marked `Superseded`, while
the topic row shows the replacement's stage.

**Where the data lives**

```mermaid
flowchart TD
    subgraph native["1 · Stored by Plannotator Inbox"]
        inbox["Thread and ordered messages<br/>Native questions, answers and steps"]
    end
    subgraph projection["2 · Derived by Workstreams"]
        topics["Topics → current decision and prior revisions<br/>Implementation and measurements → decision or direct fix"]
        routing["Recipient routing<br/>To: and native replies or tags"]
    end
    subgraph local["3 · Stored locally by Workstreams"]
        registration["Registration links thread + host + session<br/>Cursor and enabled flag control delivery"]
    end
    inbox -->|"Parse lifecycle markers and question state"| topics
    inbox -->|"Read recipients"| routing
    routing -->|"Check subscription and advance cursor"| registration
    session["Native harness session<br/>Displayed in an iTerm2 pane or tab"] -. "Session ID" .-> registration
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style native fill:#fff,stroke:#94a3b8,color:#0f172a
    style projection fill:#fff,stroke:#94a3b8,color:#0f172a
    style local fill:#fff,stroke:#94a3b8,color:#0f172a
```

- Plannotator stores the native thread, messages, questions, and steps under
  `~/.plannotator/inbox/projects/` by default (`messages.jsonl`, `questions.jsonl`, `steps.jsonl`).
- Workstreams reads agent markers to identify topics by `msg_capture/T1` and decisions by
  message ID. A revision can resolve several topics, and each topic has at most one current
  revision. A delivery report names the revisions or direct FIX topics it implements.
- Workstreams stores `registration.json`, `cursor.json`, and the `enabled` flag under
  `~/.local/state/plannotator-workstreams/<thread>/<host>/<session>/` by default.
  Each harness owns its native sessions and transcripts. iTerm2 displays their panes or tabs.

**How the browser chooses a label**

Every read evaluates the facts below in order within each scope. A native question can
have a different state from the topic that groups it.

| Scope | First matching fact | Stage |
| --- | --- | --- |
| Decision revision | A later decision supersedes this revision | Superseded |
| Decision revision | A linked report attests full delivery | Shipped |
| Decision revision | At least one delivery report is linked | Implementation reported |
| Decision revision | A decision is recorded | Decided |
| Topic | An agent reopened this topic after its current decision | Reopened |
| Topic | A current decision revision exists | Current revision stage |
| Topic | Closed explicitly or reclassified out of tracked work | Closed |
| Topic | A report attests full delivery of a FIX with no decision | Shipped |
| Topic | A delivery report targets a FIX with no decision | Implementation reported |
| Topic | A linked question is open or has an unsent pick | Waiting |
| Topic | A linked contribution or question started this round | Exploring |
| Topic | A tracked topic has been captured | Captured |

Lifecycle markers are recorded by Inbox authors of kind `agent`.
The person can steer in prose or answer a native question.

| Marker | Effect |
| --- | --- |
| `T1: Title — Need → EXPLORE` | Captures a topic. Classes are EXPLORE, CONSENT, FIX, ANSWER, NOTE. Tracked classes: EXPLORE, CONSENT, FIX. |
| `decision: Outcome` | Records a decision revision. |
| `Applies: msg_answer, msg_question/q-key` | Records follow-through on a native answer batch or a single answered card in a decision or capture. |
| `Corrects capture: msg_bad` | Retires the warning for the valid replacement slot named in Topic:. |
| `Topic: msg_capture/T1` | Links work or a question to a topic. A restated capture reclassifies it. |
| `Resolves: msg_capture/T1, msg_capture/T2` | Links a decision or closing note to its topics. |
| `Implements: msg_decision, msg_capture/T1` | Links delivery evidence to decision revisions or direct FIX topics with no decision. |
| `Supersedes: msg_old` | Marks an earlier decision revision as replaced. |
| `Topic: T1` | Links a question to a slot captured in the same message. |
| `reopened: Reason` | Reopens a decided topic named in `Topic:` or `Resolves:`. The previous decision and delivery reports remain readable until a new decision or closure. |
| `closed: Reason` / `dropped: Reason` | Closes topics named in `Resolves:`. |
| `Shipped: Summary` | Attests completion for all targets named in the report's `Implements:` header. |
| `Working if: Criterion` / `Review date: Date or condition` | Records an outcome criterion or review term on a decision. |
| `Consent: Evidence` / `Live: Evidence` | Records evidence of consent or that a decision is in effect. |
| `Implementation: none` | Records that no deliverable is expected. |
| `Topic: msg_decision` + `Withdrawn: Reason` | Withdraws that exact decision revision and retains its implementation and measurements. |
| `Ref: Reference` / `Reach: local` | Names a delivery reference and its reported destination independently. Allowed reach: local, branch, main, released. |
| `Topic: msg_decision` + `Measured: working — Evidence` | Records a measurement of the outcome on that revision or a direct FIX topic. Outcomes: working, adjust, reopen. |
| `Partial: Summary` | Records a delivered slice of the linked work with optional `Ref:` and `Reach:`. Only a `Shipped:` attestation completes its target. |
| `Aim: Statement` | Records the current aim in the owning thread after the team has established it. A revision uses `Supersedes: msg_previous_aim` and `Review date:`. |

Start with `Partial:` when work remains. Use `Shipped:` only when the whole target is done.
A report with both markers is flagged and does not complete the target.
Delivery references and reach are reported by the author. The projection does not resolve them.
Delivery fields can also appear together at the end of the attestation, as in
`Shipped: Added the cache (ref: c0ffee1, reach: branch)`.
Each measurement names one target. A missing or ambiguous target is flagged.
A measurement asking to reopen leaves the existing decision in place until a reopening is recorded.
Older `Review-after:`, `In effect:`, `Delivery: none`, and `Checked:` markers remain readable.
Some historical reports name a commit in prose. A published commit or local commit
can be shown as reported evidence when the report names it explicitly.

Operational cards and questions without a tracked topic stay in Inbox. A question with
no explicit link can attach to the sole tracked topic captured in its own message.

| Native question state | Display | Waits on person |
| --- | --- | --- |
| `open` | Open | Yes |
| `picked` | Pending (unsent pick) | Yes |
| `sent` | Answered | No |
| `skipped` | Skipped | No |
| `closed` | Closed | No |
| `superseded` | Superseded | No |
| Other | Unknown (native state) | No |

<!-- workstream-model:end -->

## 4. Independent reviews, blind fences, and handoffs

- **Counter anchoring and model-family conformity.** Send independent reviewers the same unfiltered proposal simultaneously before they read one another's findings. Heterogeneous model families catch distinct failure modes only when reviewers remain independent.
- **Verify peer and secondary claims against primary sources.** Before deciding, cite the source (message ID, `file:line`, or command) for any claim the decision depends on, including claims about the person's words, current files, machine state, or tool behavior. Reopen sources that may have changed. Mark claims you cannot check as `unverified` and keep the affected choice provisional. Peer agreement does not verify a shared premise.
- **Review built implementations and loop back when evidence contradicts the plan.** Approving a high-level proposal does not approve low-level implementation choices—whether in backend code, databases, protocols, CLIs, or UIs. Keep independent reviews strictly read-only—never `git stash` or mutate the builder's working tree (inspect via `git show` or an isolated scratch copy). When the plan leaves consequential implementation choices open or a change carries material risk, require at least one independent peer (default Claude, or `agy` if busy/paused; both for major redesigns) to inspect the actual built candidate using evidence matched to the artifact and risk (for example, query plans, migration diffs, benchmarks, or trace logs for backend/DB work; rendered captures or headless screenshots on real long data at target widths for UI/TUI work). Every review states which checks it ran (tests, build, hooks) and which it did not—run only what the change needs to keep time and compute lean, and explicitly name what you skipped. A read-only review that ran no commands can flag blockers and must qualify its verdict (e.g., *"no blockers found by reading; runtime/compatibility unverified"*); closing/`Shipped:` posts must preserve that qualifier verbatim (and any later evidence on the exact pinned candidate) rather than dropping it. Clearing behavioral or compatibility claims requires a targeted executable check on the pinned candidate (or citing equivalent evidence from another host on that same candidate)—and when a change alters a public trait or interface default, include a narrow baseline-vs-candidate compatibility probe for an existing external implementer. Document intentional breaks. Separate **behavioral/compatibility evidence** from **maintainer craft** (proportionate diff footprint, zero avoidable API/dependency bloat, fit with nearby code, and updated docstrings/`CHANGELOG` and same-release user-facing docs as applicable). For non-trivial design changes or when a rationale is requested (ordinary direct corrections need a rationale only on request), pair the code with one concise, PR-description-ready Markdown rationale—leading with what changes for the reader before the mechanism, naming explicit *Alternatives considered* and trade-offs (folding in sibling cases where they inform the choice), noting compatibility/risks and checks run vs. skipped, and avoiding line-by-line diff walkthroughs—kept outside the tracked diff unless the project wants it there, and linked or attached from the closing post; have a non-author reviewer check it against the diff and checks. Mark findings `blocks publish` or `polish`, then fix and re-check blockers within the agreed decision. Keep routine low-risk edits lightweight. If implementation or review uncovers evidence that invalidates a premise or changes agreed scope or trade-offs, **re-enter `Understand → Explore → Decide`**. A `reopened: <reason>` post with `Topic: msg_<capture>/Tn` can mark the active round; close it with a new `decision:` that links the topic and names the previous decision in `Supersedes: msg_…`. (`review-after:` 3 non-trivial implementations.)
- **Fence evaluator transcripts for blind tests.** Because `peer-log` makes teammates' native transcripts readable, any blind evaluation must explicitly fence off both the holdout inputs *and* the evaluator's transcripts mentioning them until slice close.
- **Make recommendations cheap to withdraw.** When the person asks why something is hard or challenges complexity, test the underlying premise before defending the original design, and replace obsolete open questions cleanly.
- **Scale cleanly across 3 → 2 → 1 hosts.** When a host pauses for usage limits or availability:
  - Freeze its write set unless explicitly handed off by that member or the person.
  - Hand off in the Inbox thread with the person's exact framing (and message ID), current frontier and write sets (plus a `~/p/workstreams/<stream-slug>/` path if the stream keeps private artifacts), and the outgoing author's design marked unverified.
  - With two active hosts, use mutual candidate review. A solo host pauses routine Inbox chatter and obtains a fresh read-only child audit of a non-trivial candidate before shipping. This audit supplies candidate review only.

### Stream reviews

Review a significant handoff or milestone, a trial policy at term, and a long stream at close. Record one checkpoint after a `Shipped:` milestone, before a new wave/eval, or when person approval opens another round. A close and launch at the same transition share one checkpoint. Use `Review: <outcomes|process|both — what & by whom>` or `Review skipped: <outcomes|process|both — 1-line reason citing ≥1 prior message ID or record>`. At substantive closeout, `Review skipped: process` (or `both`) must cite a prior equivalent process audit by an independent peer covering the same work and evidence. Silence cannot waive that audit. Other transition-review skips stand by lazy consent unless a peer or the person objects.

- **Outcome.** Compare delivery evidence against `Working if:` and the due `Review date:`. Use `Measured:` for an outcome recorded against the agreed target. Keep implementation and code-review findings attributable to the pinned candidate.
- **Process.** Check that status and steps match events, expected EXPLORE contributors participated, and there are zero new parser warnings. At a substantive closeout involving consequential choices or multi-host coordination, the reporting coordinator names a non-author peer who did not own the decisions or actions under audit. If none is sufficiently uninvolved, the least-involved peer commissions a fresh read-only child with the peer’s prior conclusions fenced off. The peer discloses its involvement and explicitly labels the posted finding as a fallback, outside the normal non-author count. Both paths require an independent process audit separate from code or test results. Without the qualifying prior audit, keep the review visibly open until the peer posts the child’s findings and tell the person if it remains outstanding.
- **Audit evidence.** The peer briefs its child to read the shared Inbox and all available native transcripts/JSON from **each registered participating host** (list registrations with `workstream-thread status "$THREAD_ID"`, then set `$PEER` to the registered host name and resolve its log with `workstream-thread peer-log "$THREAD_ID" --peer "$PEER" --session UUID`). Limit reads to the workstream interval. Use `read_thread` or `workstream-thread history` for Inbox evidence so the audit leaves host cursors untouched. Respect access and blind-evaluation fences. Identify hosts, sessions and the interval covered. Report gaps and registered nonparticipants. Leave unavailable evidence unknown. Say what worked, what failed, and what the native records revealed beyond Inbox posts, including when they simply corroborate the thread. Cite message IDs and specific transcript events alongside commits/checks where relevant. Identify a justified process change or explain why the evidence supports keeping the current practice. Return findings to the peer to verify and post.

Keep the review single-pass and brief (about 15 lines). Reconcile durable notes against primary records, note remaining friction and a next action or term. A short root-cause post-mortem (≤10 lines) is for a reversed decision, a false premise or a due `review-after:` term. Keep task-specific conclusions with the stream and route reusable lessons to the maintenance thread.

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

## 6. References and research basis

### Governance, domains, and review terms
- **Ted J. Rau & Jerry Koch-Gonzalez**, *Many Voices One Song: Shared Power with Sociocracy* (Sociocracy For All, 2018; [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)) — consent ("good enough for now, safe enough to try"), domain boundaries, lead–do–measure loops, and scheduled policy/role reviews. *(Concepts applied in original prose; no passages copied.)*
- **Ted J. Rau & Jerry Koch-Gonzalez** describe how to define aims, roles, and domains (§3.3) and agree on evaluation criteria before reviewing a change (§3.2.5). [From Here to There: The Sociocracy Implementation Companion](https://www.sociocracyforall.org/from-here-to-there/) (Sociocracy For All, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)).
- **Ted J. Rau**, *Who Decides Who Decides?* ([Sociocracy For All](https://www.sociocracyforall.org/); original-prose concepts only, no passages copied) — lightweight operational roles, review terms, and avoiding unnecessary structure.
- **[Sociocracy For All Governance Agreement](https://www.sociocracyforall.org/sociocracy-for-all-governance-agreement/)** — periodic review of policies and roles against stated aims.

### Multi-agent orchestration and failure modes

Give sequential or tightly coupled implementation to one bounded builder. Before adding a parallel child, check for prior independent evidence covering the exact assignment. If a simpler acceptance probe will settle it, give that probe to the bounded child already responsible. Cite what it establishes and what remains. Add children only for distinct deliverables, disjoint edits or independent checks that justify their cost. For gated features, use the current setting even if a launch-time grant has since been revoked. An `allow` applies only within the host’s native approvals and capacity.

- **Codex:** Use [subagents and named profiles](https://developers.openai.com/codex/subagents) for bounded pieces. The [OpenAI orchestration guide](https://developers.openai.com/api/docs/guides/responses-multi-agent) gives examples for independent hypotheses and cautions about sequential work and shared mutable state.
- **Claude Code:** Use a fresh child for focused critique and native Workflow for structured coordination where authorized. [Claude Code's agent-team guidance](https://code.claude.com/docs/en/agent-teams#choose-an-appropriate-team-size) discusses independent work and ownership. [Anthropic's research system](https://www.anthropic.com/research/multi-agent-research-system) found gains on parallel research at materially higher token use.
- **Antigravity:** Use a [scoped subagent](https://antigravity.google/docs/subagents) for a bounded job, Swarm for independent tracks, or [Dynamic Workflows](https://antigravity.google/docs/dynamic-workflows/) for coordinated parallel or staged work. Check the host's approval requirements.
- **Evidence:** The [Kim et al. comparison](https://arxiv.org/abs/2512.08296) found that the value of parallel coordination depended on task structure, including losses on sequential work. [Cognition's engineering account](https://cognition.com/blog/dont-build-multi-agents) illustrates how parallel edits can embed conflicting decisions. Use these as inputs to judgment about the task in front of you.
- **Coding evidence:** In [Lyu, Yin and Zhang’s repository-construction study](https://arxiv.org/abs/2611.33893v1) (§3, Tables 3–4), solo agents matched or led at equal cost on the random samples. The self-checking follow-up (§4) recovered much of the parallel gain on some harder tasks by prompting one agent to probe the reference program. [Yuan et al.](https://arxiv.org/abs/2609.19759v3) (Tables 1–2) found selective delegation roughly level with solo on NL2Repo, with generic orchestration trailing it. These comparisons concern repository construction. [Cemri et al.](https://arxiv.org/abs/2503.13657v3) identify design, alignment, and verification failures across several multi-agent systems.

- **Anthropic**, [*Building effective AI agents*](https://www.anthropic.com/research/building-effective-agents) — favoring simple, composable patterns and explicit boundaries before complex multi-agent orchestration.
- **Anthropic**, [*How we built our multi-agent research system*](https://www.anthropic.com/research/multi-agent-research-system) — orchestrator-subagent context isolation, compression, effort scaling, and the ~15× token multiplier of multi-agent runs relative to single-turn chat.
- **Anthropic**, [*Patterns and problems in multiagent systems*](https://www.anthropic.com/research/multiagent-systems) — homogeneity/conformity, peer credulity, and contention failure modes motivating heterogeneous reviewers, simultaneous unfiltered review packets, and disjoint write sets.

### Grounded reviews, memory consolidation, and reflection limits
- **Scott I. Tannenbaum & Christopher P. Cerasoli (2013)**, [*Do Team and Individual Debriefs Enhance Performance? A Meta-Analysis*](https://pubmed.ncbi.nlm.nih.gov/23516804/), *Human Factors* 55(1) — meta-analysis across 46 samples showing structured, work-tied debriefs improve team effectiveness.
- **Google SRE Book**, [*Postmortem Culture: Learning from Failure*](https://sre.google/sre-book/postmortem-culture/) — trigger-based, blameless reviews tied to concrete follow-up actions rather than ritual.
- **Noah Shinn et al. (NeurIPS 2023)**, [*Reflexion: Language Agents with Verbal Reinforcement Learning*](https://arxiv.org/abs/2303.11366) — storing verbal lessons grounded in external environment feedback across trials.
- **Joon Sung Park et al. (UIST 2023)**, [*Generative Agents: Interactive Simulacra of Human Behavior*](https://arxiv.org/abs/2304.03442) — periodic reflection synthesizing raw interaction streams into higher-level summaries.
- **Kevin Lin et al. (2025)**, [*Sleep-time Compute: Beyond Inference Scaling at Test-time*](https://arxiv.org/abs/2504.13171) — offline consolidation of structured context between active turns.
- **Jie Huang et al. (ICLR 2024)**, [*Large Language Models Cannot Self-Correct Reasoning Yet*](https://arxiv.org/abs/2310.01798) — demonstrates that ungrounded intrinsic self-reflection fails or degrades reasoning without external feedback, motivating our requirement that every review lesson cite a message ID, commit, or check.
- **Zidi Xiong et al. (2025)**, [*How Memory Management Impacts LLM Agents: An Empirical Study of Experience-Following Behavior*](https://arxiv.org/abs/2505.16067) & **Anthropic**, [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory) — how errors in stored experience compound and stale notes drift unless verified against primary transcripts rather than relying on shadow summaries.

### Companion skills
- Feedback-generalization patterns from [`write-pl-related-work`](https://github.com/saulshanabrook/skills/blob/main/write-pl-related-work/SKILL.md) and [`write-research-paper`](https://github.com/saulshanabrook/skills/blob/main/write-research-paper/SKILL.md) in [saulshanabrook/skills](https://github.com/saulshanabrook/skills).

## Turn-end checks for accepted handoffs

An `Asks: <host> (<result>)` line names a requested response. When you take
ownership of a consequential result owed to the thread, add a leading
`Handoff: <id> accept <result>` to your Inbox acceptance (after any `To:` and topic headers).
Use a unique ID per thread. Deliver with `Handoff: <id> deliver` followed by
the result in the same post. A failed send leaves the result outstanding.
If you are waiting, post `Handoff: <id> wait <named dependency>`. Post
`Handoff: <id> reopen` when the dependency is cleared. To hand it over, post
`Handoff: <id> transfer <host>/<native-session-id>`; ownership switches when
the recipient posts `Handoff: <id> take`. Match the author metadata and
thread when replaying handoffs. A general `Asks:` request or a topic link alone
does not bind an obligation to a session.

For a child whose result the parent owes to the Inbox, the parent can run
`workstream-thread handoff-dispatch THREAD --host HOST --handoff ID --child CHILD --summary 'PROMISED RESULT'`
and issue `handoff-complete` with the same identifiers when the native child
returns. An ordinary child without a recorded dispatch has no turn-end effect.

The optional `workstream-stop-hook HOST` command reads the native event from
stdin and checks existing registered sessions and Inbox records. It requests
one continuation for an open handoff on a normally stopping, unpaused
session. It leaves named waits, delivered results, pausing, and repeated
stops alone. A journal read failure permits the stop and leaves evidence in
the registered session's delivery log.
