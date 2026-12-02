# Multi-Agent Collaboration Guide & Sanitized Design Rationale

This reference supports `plannotator-workstreams/SKILL.md`. Load it when setting up a multi-session task, resolving cross-domain friction, running independent reviews, or handing off work across capacity limits.

## 1. Two levels of orchestration

The [authority and routing rules](../../../SKILL.md#authority) apply at every host. Give a child its role, bounded question, acceptance evidence, allowed writes or read-only scope, and the authority and access limits in the entrypoint. Supply the minimum primary material needed, using a fresh context for independent work. Use one builder for coupled changes. Add children for distinct deliverables, disjoint writes or independent checks. Apply the [model and effort guide](model-routing.md) to the native call. A fresh Codex brief uses `fork_turns="none"` with model and effort overrides. Full-history forks inherit both. Claude takes a supported model alias and effort where callable. Antigravity takes a child tier and has no per-call effort. Record a permitted fallback or an unavailable required setting.

| Role | What the coordinator supplies and verifies |
| --- | --- |
| Design child | The need, open dimensions and primary evidence. May run read-only commands and scratch probes without mutating the repo. Return a frozen piece before exposure to peers' proposals. |
| Builder | Agreed behavior, an isolated write set and acceptance checks. Return changed paths, checks run and remaining choices. |
| Candidate reviewer | The same pinned candidate, acceptance criteria, primary inputs and commands to run. Each reviewer establishes its own result before receiving builder results or peer findings. |
| Process auditor | The audit question, interval, read-only sources and commands for obtaining the Inbox and native evidence. Let the auditor assess those records before reading prior audit conclusions. See the [closing sequence](#stream-reviews) for coverage. |

**Dispatch and return.** In the host's topic-linked Inbox post, record the bounded assignment, candidate or inputs, routing leaf, requested model or tier and effort under `Delegation:`. Give the evidence for escalation and identify any fallback used. Use one top-level line per child, such as `Delegation: leaf=Deep model=<alias-or-id> effort=high child=<native-id>; reason=Check concurrent writes.` For Antigravity use `tier=<setting>` in place of model and effort. Use Mechanical, Bounded, Deep or Frontier for the routing leaf and put the role in the brief. Include the child ID when known. `workstream-thread post` and `workstream-thread piece` add the current route-table pin to canonical records that omit it and preserve supplied pins. `post` warns on stderr about malformed records. Use `Delegation skipped: <exact assignment, prior independent evidence or limit, work outstanding>` only for equivalent prior independent evidence on the same job and candidate or a capacity or permission limit. The coordinator's own probe cannot fill a required independent role.

At integration, identify the return, input pin, stage, findings and disposition. Cite `workstream-thread usage` for child counts, native settings, elapsed time and usage. Audit reports a routing shortfall only when the declaration precedes the witnessed native start. A below-table label posted after a witnessed return is a label mismatch. Between those times, or with insufficient timing evidence, the shortfall is unverified.

**Preserve the child's evidence.** Freeze the raw, unedited child return before summarizing or responding to it. Attribute it to the producing host, child and assignment. Keep a private snapshot or a stable native transcript excerpt identified by session and event range. For a substantive design, review or audit return, or other evidence used to settle a disagreement, cite its durable path and content digest (for example SHA-256 of the saved bytes) in the topic-linked host report, with a short summary and the coordinator’s disposition. Keep the full return at that location. Keep private material in the stream workspace. Where access is fenced, withhold the citation or attachment from excluded readers until release. Freeze all independent first reports before exposing any to one another. Blind-evaluation inputs, answers and transcripts revealing holdouts stay fenced until slice close.

**Check a builder return.** Verify it against the agreed evidence. If a missing artifact or incomplete check makes it unusable, request that specific correction once; keep it out of integration until it is checkable. If a material acceptance failure is verified and unresolved, use the [model and effort escalation rule](model-routing.md#route-a-task) and pass the observed and expected results to the fresh child.

**Disagreement.** Report material findings the coordinator rejects with reasons and checkable evidence. For an unresolved material disagreement within one host, assign the disputed question to a fresh child there and verify its result. When *different hosts* still disagree on a material claim, their coordinators relay the precise disputed claim, attributable frozen evidence and a bounded question to their own children after first reports are fixed. The receiving children work read-only and inspect the frozen raw returns themselves. Coordinator summaries supply context only. Return the resulting evidence through the same coordinators, citing the originating and responding reports. Keep the original findings intact. Routine agreement needs no relay. Coordinators retain consent, sign-off and escalation to the person.

In the first run's process review, check whether the cited material returns can be recovered and attributed, and whether blind fences held. Record the number of relays and whether an exchange exposed evidence or changed a conclusion. If there was no disagreement to relay, record zero.

## 2. Domains, consent, and clear ownership

Use the [authority rules](../../../SKILL.md#authority) for standing roles, branch commits, publication, operations across domains, consent and resumption. At handoff or milestone, revisit the roles. Before parallel edits, agree on each owner's write set, evidence and acceptance check, and use isolated git worktrees only when parallel writers are active or rollback isolation is needed (a single sequential writer may edit directly on `main` or a local branch). An owner may accept, decline or reshape a proposed assignment.

Keep one authoritative `Aim:` in the project's owning Inbox thread, inherited by routine threads. A temporary helping circle can set a separate aim if needed. To change the project aim, test objections against the current aim, record the consented replacement in a `decision:` with `Aim:`, `Supersedes:` naming the previous aim message and a `Review date:`, and update any mirrored overview in that release. The person may object at any time. [Glossary and primary sources](glossary.md)

Use mediated parent obligations for subcircles. Same-project child-thread isolation is deferred until Plannotator routes native recipients by thread membership.

A reasoned objection identifies a consequence for the shared aim. Collect objections first. Resolve each by changing the proposal, shortening its review term or measuring the concern with a `Working if:` criterion and an abandon threshold. Record the resolution in `Objections:`. Seek consent on the resulting proposal. Preferences may inform the design without blocking it.

## 3. High-signal thread hygiene

- **Addressing and wakes.** A person's native reply or tag wakes its recipients. An unaddressed fresh person post wakes everyone. Peer posts wake only the hosts named on a first-line `To:` followed solely by comma-separated names from `codex`, `claude`, `claude code`, `agy`, `antigravity`, or `all`. Use `read_thread` or `workstream-thread catch-up` on wake and before posting, after freezing any independent piece. Previews carry up to 900 characters. Open the thread for a decision, `[truncated]` or `[attachments]`. A routine FYI or previously handled message ID needs no reply.
- **Steering and ownership.** Immediately record each actionable item under its topic or capture a distinct new need. Restate private-pane scope changes in the Inbox and wake affected owners. Honor an explicit assignment from the person; otherwise route the answer by domain and cite their message ID. Use one steward (default agy) to consolidate questions. Send draft `:::question` cards `To: agy`; if paused or unavailable, post directly and note the fallback. The team handles internal mechanisms. Check existing docs and code before asking the person. Keep working on unblocked items while waiting.
- **Clearance and evidence.** Name the check, path or source message and the action needed. Batch retries into evidence for the question they address and surface invalidating findings immediately. Act on a gated step only after its clearance is posted. If someone acts early, disclose the timestamps, preserve receipts and correct the procedure.

For a group `/goal`, each active, non-paused host drafts a thread-checkable done condition, exit on a human blocker, time/turn limit, ~20-minute stall rule, hard limits and progress line `Goal: <done>/<next>`. Once the active hosts [explicitly consent](../../../SKILL.md#authority), send the person one `:::action` linked via `Topic: msg_<capture>/Tn`. Use this for multi-turn persistence only when the work can advance without a human decision.

### Private artifacts

Keep shared decisions in Inbox. Put deliverables in the repo and private non-repo evidence in `~/p/workstreams/<stream-slug>/` or attach an authorized static snapshot to Inbox. Pushing private artifacts requires the person's explicit approval, including when Codex publishes. Never cite ephemeral session scratch as a durable reference.

### Idea intake

Apply the [routing conditions](../../../SKILL.md#route-the-request) to each distinct need in a mixed request. Capture bug reports as `T1: Title — Need → FIX` and use `FIX` for documentation corrections settled by the existing contract. The builder owns mechanism, file lifecycle, tests and scope within the request and delivered decisions. Before editing, read the history of the affected lines with blame and linked PR review. If one in-domain choice remains for the person and the owner can recommend an option, ask immediately through the question steward using one topic-linked `:::question` with alternatives, trade-offs and a recommendation. Keep the `FIX` route and hold edits until the answer. Route new public options or other material expansions for separate approval. Apply shared consent to shared interfaces and policy.

Use `EXPLORE` only when the capture line names two viable outcomes the user would see differently and cites the source keeping each alive. Put implementation questions in the builder’s brief. Run pieces only when no host can name the options or recommend one, or the choice changes a shared interface or policy. A reasoned material objection can reopen a choice settled by peer consent. Hold edits on `EXPLORE` items until a posted `decision:`. Read-only inspection, scratch probes and independent `FIX` items can proceed.

Before opening a round, check its topic for a visible Driver. If none is visible, the capturing host posts the Driver, names itself acting intake owner and starts the round. If another host opens the round, it offers synthesis to an active agy and continues without waiting. Once agy accepts in the thread, it owns synthesis. Otherwise the named acting owner completes it. Join the owner identified by the Driver or its accepted handoff. If openings cross, keep the earliest Driver in Inbox order, link the duplicate to that topic and have its author contribute there. Close any duplicate capture without starting another round. [SoFA facilitation guide](https://www.sociocracyforall.org/facilitation/) · [Kunz and Rittel on IBIS](https://escholarship.org/uc/item/5cj786v8)

Anyone may reclassify a topic (`Topic: msg_<capture>/Tn` plus a restated `Tn: Title — Need → CLASS` line; latest class wins, and the person's word settles it). Working posts and every design, policy, or work-shaping `:::question` attach to a topic (`Topic: msg_<capture>/Tn`, a same-message single tracked `Tn:` capture, or a same-message local `Topic: Tn` slot ref; for mixed-topic question posts, put `Topic:` first in each applicable card's context). Linked questions roll up into their topic row (`Waiting` while open/picked) and render under **Your input** in the topic reader; operational `:::action` cards and unlinked one-off `:::question` cards stay in Plannotator Inbox and do not appear as rows in `workstream status`. Give each distinct deliverable its own short `Tn:` capture, including a separate benchmark round. Keep routine updates on the same topic. To reconsider a decision, post `Topic:` and `reopened:` on its original topic. If a replacement is adopted, link that later decision with `Resolves:` and `Supersedes:`. Mention queued topics in prose without advancing their rows. Independent `FIX`/`ANSWER` items run in parallel; serialize `EXPLORE` rounds that share a decision, write set, or reviewer. Offer eligible captured work explicitly with `Offers:`. Put agreed multi-step work on `steps` (compacting old `done` rows before 12). When an active `EXPLORE` closes or moves to `waiting` on the person, the acting intake owner can pull the next available offer. (`review-after:` 3 multi-item posts.)

**One time-boxed round**

1. **Driver.** The acting intake owner posts one or two sentences describing the need, who is affected, constraints and relevant non-goals. Name the expected contributors and synthesis owner in the Driver. Leave the solution open for the person to correct the framing.
2. **Dimensions.** Name the questions a proposal must answer. Invite peers together in one addressed post. They may add, adjust or drop dimensions. For a visual change, name the reader's task.
3. **Pieces.** Each participating host briefs a fresh read-only designer on the need, dimensions and authorized primary material. Codex examines feasibility and cost, Claude alternatives and design critique, agy clarity for the person. Hosts and designers use the agreed Driver, dimensions and primary inputs to form their pieces. Defer thread catch-up, peer logs and peer drafts until then. Freeze each piece unchanged. Post a short summary with its [full return citation](#1-two-levels-of-orchestration), respecting access fences. Post each frozen piece without a first-line `To:` to keep its preview from waking peers before they freeze. If a preview arrived early, cite the message and report what was visible, to whom and when, or mark exposure unknown. A quiet post remains readable. Report a missing piece when the person requested all three. Test the assumption most likely to change the proposal. For a shared abstraction, list affected, already-correct and deliberately excluded siblings, including flags and mechanisms. Trace an existing use of **each affected mechanism** through the design. Compare a smaller reuse or refactor and justify added surface and maintenance cost. Assign substantive outside research to the host whose domain owns the question. That host briefs a bounded child. Agree on a single writer for a shared archive. Save available primary texts in private stream storage with an index of the sources and extent read.
   After posting your piece, check persisted topic history (`workstream-thread history`), including receipts before your catch-up bookmark. Once every expected contributor’s frozen piece is visible, including the synthesis owner’s if contributing, send a separate wake with first line `To: <synthesis owner>` naming the actual host and a `Topic: msg_<capture>/Tn` line. Omit findings, excerpts and proposal details from the wake. If you own synthesis, proceed directly. The owner checks the receipts and any prior synthesis for this round and advances it once, even if wakes cross.
   For an active tracked topic, a registered session posts the Driver with `Topic: msg_<capture>/Tn`, `Piece round: codex/<UUID>, claude/<UUID>` (the exact contributors), and `Synthesis: agy/<UUID>` in the leading header block. In your registered native session, run `workstream-thread piece THREAD --host HOST --topic CAPTURE/Tn --round DRIVER_ID --frozen return.md < summary.md`. The command snapshots the supplied return before reading the journal, posts the summary quietly, and verifies the recorded pieces before sending a separate, host-addressed wake. The blind fence still applies to every other read. On an uncertain receipt, follow its retry instruction with the same inputs. Use one posting path per round.

4. **Proposal and consent.** Synthesize one proposal naming the owner, acceptance checks and review term. Resolve objections and obtain [shared consent](../../../SKILL.md#authority). Finish unanimous agent consent and integrate peer objections before presenting a decision card to the person. Record the `decision:` before working-tree edits. Take unresolved conflicts after this round to the person. Distinguish verified native person input from peer consent. The owner integrates the builder's result and the team reviews at term. [Decision records](#decision-records)

Review this intake practice after three intakes or earlier on an authority conflict or stall. It adapts [Sociocracy For All participatory proposal writing](https://www.sociocracyforall.org/participatory-proposal-writing/) to a time-boxed round.

### Decision records

Keep the Inbox thread as the **single store**—do not maintain a separate decision ledger or classify routine messages (instructions, reviews, handoffs, and FYIs stay loose).

- **In-domain choices and one-off logistical questions:** write nothing extra—they stay in Plannotator Inbox and out of `workstream status`. Any `:::question` that shapes design, policy, or tracked work attaches to a topic (`Topic: msg_<capture>/Tn`, same-message single tracked `Tn:` capture, or same-message local `Topic: Tn`), and once answered the receiving agent closes the loop with `Resolves: msg_<capture>/Tn` + `decision: <outcome>` (or `Implements:` + `Shipped:` for a direct `FIX`).
- **Durable consent decisions.** For a cross-domain choice, policy, intake close, or reversal, an agent starts the closing post after any line-1 `To:` with `decision: <one-line outcome>` (or `closed:` when declining or deferring a topic without a decision). Use bare lifecycle markers. The `decision:` marker may also be backticked. Agents record lifecycle markers. The person steers in prose or answers native questions. Keep `ready:` handoffs in separate posts. Add a brief rationale, and list cited message IDs in a `Sources: msg_…, …` footer (instead of inline in prose) so linked discussion stays reliable without cluttering readability. When closing one or more captured topics, include `Resolves: msg_<capture>/T1[, …]` (record headers are accepted in any leading order after line-1 `To:`). When replacing an earlier recorded decision, put `Supersedes: msg_…` immediately below the outcome on its own line.
- **Proposal-formed decisions (intake close):** include compact labels in that closing post so both the person arriving cold and later reviewing agents can see what changed and how the team got there (see [glossary.md](glossary.md) for primary-source definitions): `What changes:` (2–4 concrete bullets first), `Need:`, `Dimensions:`, `Pieces:` (one consolidated line per member), `Why:`, `Consent: <evidence>`, `Live: <evidence>` / `Implementation: none` (for pure rules with no deliverable), `Working if:` (outcome criterion and any abandon threshold, per MVOS §3.4.1 / §3.5.3), `Objections:` (any objections raised and how each was integrated—*modify, shorten term, or measure*—per MVOS §3.2.5 / §3.5.3; legacy `Objections kept:` lines remain readable), `Review date:`, and `Sources: msg_…, …`. To withdraw a specific decision revision while keeping its implementation and measurement history readable, post `Topic: msg_<decision>` + `Withdrawn: <reason>`.
- **Pending follow-through in status:** Link work-shaping cards to a topic. Once the person answers, record how you applied the answer in a later post linked to that topic. Use a leading `Applies: msg_<answer>` for the full native reply or `Applies: msg_<question>/q-<key>` for a single card. A post can apply several references. If the answer confirms the status quo, record that result. Use `Sources:` for background. `workstream status THREAD --view owed` lists the outstanding cards by topic and native reply, with the card author when verified.
- **Questions settled in prose.** When the person settles questions in native prose, the steward quotes the decisive words, links that exact person message with `Applies:` and identifies each settled card by message ID and key. Carry the decision forward without asking again. For the sender’s own open questions, first read the reply in that sender’s session with `read_thread`. Then send `answered_in_reply: [{"question":"<message ID>/<key>","quote":"<exact words>","reply":"<person message ID>"}]` with a stable retry key. If the MCP schema omits this field, use `plannotator inbox call --session "$SESSION" send_message -` with the payload on stdin and use the same session for the preceding read. Supply the session in the CLI option only. Use `send_message.supersedes` with an individual card ID only to withdraw a sender-owned open or picked question that became moot. Preserve unrelated cards and report the native states actually returned. If another host owns the cards, send it the IDs. Board `card` operates on separate work items.
- **MCP & isolated-run pitfalls:** `steps` requires `thread_id` and `steps: [{"step": "...", "status": "todo|doing|done|waiting|dropped", "note": "..."}]` (`step`/`note` each `<= 80` chars, single-line, max 12; never `title`/`label`/`detail`). `send_message` requires `body` (never `message`/`to`), `reply_to` (not `thread_id`), and `attachments: ["/abs/path"]` strings. `read_thread` takes `thread_id` (not `id`). Pass the project directory path accepted by the host MCP shim. In isolated `PLANNOTATOR_DATA_DIR` runs, Codex's global stdio MCP writes to default `~/.plannotator/inbox`; use `workstream-thread` or `plannotator inbox call` so `PLANNOTATOR_DATA_DIR` applies.
- **Delivery and measurement.** Address `Implements:` to the decision revision, or to `msg_<capture>/Tn` for a direct fix with no decision. `Partial:` and `Shipped:` are attestations. Use just one and report a checkable reference and the actual destination. Late reports on superseded revisions stay with that revision. `Measured: reopen` records an observation; open a new round with `reopened:` or record a superseding decision. Follow the [closing sequence](#stream-reviews) to apply these records.
- **Marker order.** Start with `To:` when needed, then the leading lifecycle headers and any `decision:`. Put `Tn:` capture lines before prose. For a handoff, put `Handoff:` at the start of the body. Put `Asks:` after the leading structured fields and keep any required delivery or handoff marker in its own opening position. Post `Shipped:` and `Handoff: … deliver` separately and cross-reference the result.
- **Missing records.** Backfill missed decision markers at stream review. When correcting an unlinked delivery, post a linked report with its ref and name the original report under `Sources:` to clear its warning. The publisher can ask for the approval message ID when a gated `ready:` post omits it.
- **Reading status and decisions.** `workstream status 'Exact thread name' [ROW_OR_MSG_ID]` opens the live status board or topic reader. `workstream-thread decisions "$THREAD_ID"` prints the full Markdown report. Use [the README](../../../README.md#how-to-guides) for navigation and piped output. The lifecycle projection below defines the evidence behind its states.
- **Coordination records.** `Delegation:` and `Delegation skipped:` record child dispatch and exceptions in prose. `Review:` and `Review skipped:` record the transition checkpoint in prose. None of these four labels changes lifecycle state. `Handoff:` is parsed separately by the [accepted-handoff tracker](#turn-end-checks-for-accepted-handoffs). Use the generated grammar below for topic, decision, delivery and measurement state.

<!-- workstream-model:begin -->

### Executable lifecycle model

**How work moves over time**

```mermaid
flowchart TD
    decided["Decided"]
    superseded["Superseded"]
    implementation_reported["Implementation reported"]
    shipped["Shipped"]
    withdrawn["Withdrawn"]
    captured["Captured"]
    exploring["Exploring"]
    waiting["Waiting"]
    reopened["Reopened"]
    closed["Closed"]
    answer_or_note["Answer or note"]
    capture_and_triage["Capture and triage"]
    person_raises_a_request["Person raises a request"]
    decided -->|"Supersedes: + decision:"| superseded
    implementation_reported -->|"Supersedes: + decision:"| superseded
    shipped -->|"Supersedes: + decision:"| superseded
    decided -->|"Withdrawn:"| withdrawn
    implementation_reported -->|"Withdrawn:"| withdrawn
    shipped -->|"Withdrawn:"| withdrawn
    decided -->|"Implements: + Shipped:"| shipped
    implementation_reported -->|"Later attested report"| shipped
    decided -->|"Implements:"| implementation_reported
    captured -->|"decision: + Resolves:"| decided
    exploring -->|"decision: + Resolves:"| decided
    waiting -->|"decision: + Resolves:"| decided
    reopened -->|"decision: + Resolves:"| decided
    decided -->|"reopened: + Topic: or Resolves:"| reopened
    implementation_reported -->|"reopened: + Topic: or Resolves:"| reopened
    shipped -->|"reopened: + Topic: or Resolves:"| reopened
    captured -->|"closed: + Resolves:"| closed
    decided -->|"closed: + Resolves:"| closed
    shipped -->|"closed: + Resolves:"| closed
    reopened -->|"closed: + Resolves:"| closed
    captured -->|"Direct FIX: Implements: + Shipped:"| shipped
    captured -->|"Direct FIX: Implements:"| implementation_reported
    exploring -->|"Open or picked question"| waiting
    captured -->|"Linked contribution"| exploring
    waiting -->|"Answer sent or recorded from a reply"| exploring
    answer_or_note -->|"Reclassify as tracked work"| captured
    capture_and_triage -->|"EXPLORE / CONSENT / FIX"| captured
    person_raises_a_request --> capture_and_triage
    capture_and_triage -->|"ANSWER / NOTE"| answer_or_note
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
```

Arrows show common authoring paths. Any topic with a current decision can reopen, including
before delivery. Closing a topic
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
| Decision revision | An agent withdraws the exact revision | Withdrawn |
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
| `Applies: msg_answer, msg_question/q-key` | Records follow-through on an exact native answer batch or answered card in a linked topic record. |
| `Corrects capture: msg_bad` | Retires the warning for the valid replacement slot named in Topic:. |
| `Topic: msg_capture/T1` | Links work or a question to a topic. A restated capture reclassifies it. |
| `Resolves: msg_capture/T1, msg_capture/T2` | Links a decision or closing note to its topics. |
| `Implements: msg_decision, msg_capture/T1` | Links delivery evidence to decision revisions or direct FIX topics with no decision. |
| `Supersedes: msg_old` | Marks an earlier decision revision as replaced. |
| `Topic: T1` | Links a question to a slot captured in the same message. |
| `reopened: Reason` | Reopens a decided topic named in `Topic:` or `Resolves:`. The previous decision and delivery reports remain readable until a new decision or closure. |
| `closed: Reason` | Closes topics named in `Resolves:`. |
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
Each measurement names one target. A missing or ambiguous target is flagged.
A measurement asking to reopen leaves the existing decision in place until a reopening is recorded.
Linked discussion stays visible after completion. Ordinary posts on shipped, no-delivery, or closed
work leave its activity timestamp and stage alone. A measurement after delivery can still qualify.
Measurements after explicit closure, supersession, or withdrawal remain visible as late evidence.
Late measurements and deliveries stay with their exact targets and leave the flow clocks unchanged.
Flow clocks use the first qualifying dated events in append order.
The `current_decision_to_delivery` field includes past revisions with dated decisions and deliveries.
Older `dropped:`, `Review-after:`, `In effect:`, `Delivery: none`, and `Checked:` markers
and inline delivery fields remain readable. Post lint advises on the current spelling.
Some historical reports name a commit in prose. A published commit or local commit
can be shown as reported evidence when the report names it explicitly.

Operational cards and questions without a tracked topic stay in Inbox. A question with
no explicit link can attach to the sole tracked topic captured in its own message.

| Native question state | Display | Waits on person |
| --- | --- | --- |
| `open` | Open | Yes |
| `picked` | Pending (unsent pick) | Yes |
| `sent` | Answered | No |
| `answered_in_reply` | Answered (in reply) | No |
| `skipped` | Skipped | No |
| `closed` | Closed | No |
| `superseded` | Superseded | No |
| Other | Unknown (native state) | No |

### Explicit queue

| First body line | Effect |
| --- | --- |
| `Offers: ITEM SCOPE — Result` | Offers work under a direct topic or exact active decision. |
| `Claims: ITEM PREDECESSOR KEY` | Claims a currently available offer at the named predecessor. |
| `Releases: ITEM PREDECESSOR KEY` | The exact claim owner returns the item to the queue. |
| `Cancels: ITEM PREDECESSOR — Reason` | The exact offer author retires the item at that predecessor. |

Post the offer from the registered native session that authored the original topic capture or
applicable decision. A direct EXPLORE or CONSENT topic queues under decide. A direct FIX or an
active decision revision requiring delivery queues under build. An explicit offer applies only to
its named scope. Queue admission requires an offer. Standing domain authority still applies.

Use `workstream status THREAD --view queued` to read the item and its current predecessor. Run
`workstream-thread pull THREAD --host HOST --item ITEM --expect PREDECESSOR --key KEY --json`
from that host's registered native session. The journal's first appends determine winners across
items and hosts. Each host can hold 2 claims per thread across its sessions. Begin edits
only after the command verifies an accepted, current claim against the journal. On conflict it
reports the competing claim when one exists. After an unknown result retry the same key and fields.

Use `release` with the claim's source as `--expect` and a new key. A release frees the slot
and becomes the next predecessor. An inactive scope removes an unclaimed item from the queue.
When a held claim's scope becomes inactive, the board lists it under Owed with a release action.
It holds its slot until an exact owner release or authorized cancellation. A claim retry can
authorize editing only while the scope remains active. Final delivery uses the linked lifecycle
report. Edits can update display text on lifecycle
records. Queue transitions and the records that authorized them use their first appends.
The read-only thread board uses the same replay.

### Saved question evidence

`workstream-thread audit THREAD --journal messages.jsonl` reads the sibling `questions.jsonl`
from the same project. A saved `PREFIX-messages.jsonl` uses `PREFIX-questions.jsonl`.
`--until MSG_ID` stops both streams at that message's first append. The interval's `question_count`
counts verified open and picked cards. Missing or incomplete evidence yields a null count.

<!-- workstream-model:end -->

## 4. Independent reviews, blind fences, and handoffs

### Candidate review

Pin the actual candidate by commit or by base and digest of the complete patch (including added files). Mechanical formatting, non-behavioral lint autofixes and doc typos handled via direct `FIX` need only running the bare project tool, reading the diff and running existing Tier 0 checks (no AST script, worktree or multi-round review); any lint fix that can change behavior is reviewed. All non-trivial changes require independent review before release. This includes builder fixes, changes to observable behavior or a public default, and changes to a shared interface, policy or design. The candidate owner addresses the review request to the named non-author host (normally Claude, with agy as cover) and supplies the pin. The named peer accepts each substantive review or re-review with a [tracked handoff](#turn-end-checks-for-accepted-handoffs), commissions a fresh reviewer and delivers its verified result under that handoff. Other hosts need no duplicate review unless assigned a distinct one. A redesign that replaces a core mechanism or changes how several domains work together goes to **both** non-author peers. If only two hosts are active, use mutual candidate review and disclose any missing requested coverage. With one active host, pause routine Inbox chatter and obtain a fresh child review on the pinned candidate before shipping. This supplies candidate review only.

- **Keep first judgments independent.** Give each reviewer the same unfiltered candidate, criteria, primary inputs and commands in a fresh context. Each fixes its own first report before reading builder results or another reviewer's findings. For an independent evaluation, restrict access to its holdout inputs and evaluator transcripts through slice close, even after first reviews are frozen. All reviews may run code, tests and probes on a pinned scratch copy by default. Keep the builder’s tree intact. Return any scratch path to the coordinator for cleanup.
- **Check the claim.** Cite a message ID, file and line, or command for critical premises. Recheck sources that may have changed. Mark unverified claims and keep affected choices provisional. Name checks run and skipped. Clearing behavior or compatibility needs a targeted executable check on that candidate or equivalent cited evidence on it. For a changed public default, compare an existing external caller or implementer on baseline and candidate, and document intentional breaks. Match other evidence to the artifact, such as query plans, migration diffs, timings or rendered real data at target widths. A reading-only review may flag blockers. Carry its verdict qualifier verbatim into closeout and `Shipped:`, for example “no blockers found by reading; runtime/compatibility unverified”, alongside any later exact-candidate evidence.
- **Review maintainability separately.** Check diff scope, fit with nearby code, unnecessary API or dependencies, and applicable docstrings, changelog and same-release docs. For non-trivial design changes or on request, have a non-author check a concise PR-ready rationale against the diff and checks. Lead with what changes for the reader, alternatives and trade-offs, sibling cases when relevant, compatibility risks and checks run or skipped. Attach or link the rationale from closeout; keep it outside the tracked diff unless the project wants it there.
- **Resolve findings.** Mark findings `blocks publish` or `polish`. Fix and re-check blockers. For a consequential fix, send the resulting pin to the non-author review owner for a fresh reviewer to re-check the affected behavior and its callers. Cite the new pin and verdict before publishing. If evidence invalidates the premise or changes agreed scope or trade-offs, post `reopened:` with the topic, return to `EXPLORE`, and link the replacement decision with `Supersedes:`. Re-examine a challenged premise and retire obsolete questions. Review this practice after three non-trivial implementations.

### Pauses and missing hosts

On planned pause, use `workstream pause` or `workstream-thread stop`, then post `To: all` with the person's framing and message ID, frozen work and write sets, transferred duties, current evidence and what lifts each hold. Mark the outgoing author's design unverified. Leave the paused host's files untouched until that host or the person transfers their ownership. On unexpected silence check `workstream-thread status "$THREAD_ID"` and `workstream-thread peer-log "$THREAD_ID" --peer "$PEER"` (where `PEER` is the silent host). Address the outstanding request to the peer once and continue unblocked work. If the shared decision still needs that host's consent, ask the person whether to authorize a pause so the others can proceed or keep waiting with the peer active. Only the host itself or the person's explicit authorization can change that participant's status.

If the person authorizes the pause, the coordinator handling the consent round runs it and records the authorization in the pause handoff.

Ask the person before reassigning held files. On return, honor the [resumption and consent rule](../../../SKILL.md#authority) and existing blind fences.

### Stream reviews

Follow this closing sequence at shipment, a significant handoff, the next wave/evaluation, a policy's review term, or person approval opening another round. One checkpoint covers a close and launch at the same transition.

1. **Verify the handoff and delivery.** The owner’s `ready:` cites the exact post-edit HEAD (and complete patch digest for an uncommitted candidate), changed paths, check commands and results, `workstream-thread usage --ready` and required clearance IDs. For required uncommitted deliverables, include the path and digest of the actual bytes. Act on posted clearance. Link every `Partial:` and `Shipped:` delivery with `Implements:` (exact decision revision or direct-FIX capture), `Ref:` and `Reach:`. Keep `Partial:` until all required deliverables are at their agreed destinations, required commits exist and review matches the delivered candidate. Prior clearance covers an unchanged artifact when its exact identity matches and the reviewer clears the delta on the final pin. Carry review qualifiers into `Shipped:`. For an accepted result owed to the thread, record its [handoff state](#turn-end-checks-for-accepted-handoffs).
2. **Check the outcome.** Compare evidence against the agreed `Working if:` and due `Review date:`. Use `Measured:` for an observation against that target. If evidence will only exist later, name the owner and term. Keep implementation and code-review findings attributable to their candidate.
3. **Check the process.** A delegated `FIX` ending in a local, unpushed commit takes one builder and one fresh candidate reviewer. Record `Review skipped: process — FIX delivered as a local, unpushed commit`. For other closeouts, record `Review: <outcomes|process|both — what and by whom>` or `Review skipped: <outcomes|process|both — reason and prior message ID or record>`. At a substantive closeout involving consequential choices or multi-host coordination, the reporting coordinator names a **non-author peer who was not responsible for the decisions or actions under audit**. Participation in the discussion or ordinary consent alone does not make a peer responsible for that work. Examine who authored the substantive decision or directed or carried out the action being audited. If no peer qualifies, name the least-involved available peer. That peer discloses its involvement and labels its finding as a fallback outside the normal non-author count. In either case that peer commissions a fresh read-only child, with prior conclusions fenced off.

   A process skip at other substantive closeouts must cite a prior equivalent independent process audit of this exact work and evidence. The peer records `Handoff: <id> accept <audit>` when taking the audit and `Handoff: <id> deliver` with its verified finding or equivalent prior audit citation. Keep an accepted audit open until that delivery reaches the thread. If no peer is available or evidence is still fenced, report the outstanding coverage to the person. A solo candidate review cannot close a process audit. At other transitions a host may record a reasoned skip with its source. A peer or the person may request the check.
4. **Reconcile and hand over.** At a substantive shipment, new hold for the person, blocker needing their decision, or a completed run or audit report, the facilitator checks `workstream status` (with `--json` for native findings) against the latest steering and delivery records. Reconcile Inbox `steps` in the same turn and close completed steps. Address unfinished work to its owner with the next action or exact blocker. Assign each needed backfill once. The acting owner covers the report when the facilitator is unavailable and wakes the steps owner if the list still needs attention. Combine a close and launch at the same transition. Send one separate update to the person in this order:

   - **What's needed from you** — Point to the existing decision card or state the exact ask. Say “Nothing needed” when no action is required.
   - **Status** — Give the verified ref and reach, the state of the board and steps, and the checks that passed or remain pending. Say “all finished” once the agreed work and reviews are complete, with the measured evidence, process finding and deferred work.
   - **Next** — Name the owner, next action and dependency or blocker. Continue unblocked work, keep routine peer coordination quiet, and do not poll while idle.

   For benchmark review, include the thread transcript, exact code diff and a Decisions export together. Save `workstream-thread decisions "$THREAD_ID" --project "$PROJECT"` as `decisions.md` while the run's Inbox is selected, or render the same report from its frozen journal. Keep the source IDs so readers can trace each decision.

**Process audit evidence.** Run `workstream-thread audit "$THREAD_ID" --project "$PROJECT"` (with `--topic`, `--after`/`--until`, and `--journal` for archived threads) to collect the deterministic dossier (timeline, decisions, handoffs, native usage, routing compliance and coverage). Supply the child that dossier plus the exact sample by IDs or a reproducible selection and count. The child inspects the cited primary events for its sample and reports gaps, inaccessible records and registered nonparticipants. Both respect access and blind fences. (`workstream-thread history --json` emits NDJSON: one `{"cursor": N, "message": {...}}` object per line.)

Qualify what each source establishes. Codex encrypted fields provide no readable content. For agy, identify the compact or full transcript inspected when opening raw logs. If `workstream-thread audit` or `usage` prints `unknown` for a needed field, inspect the native store directly via `workstream-thread peer-log`. Treat native `author.kind=person` as authoritative for Inbox provenance, including when its idempotency key looks scripted. Use run records to distinguish an operator replay from live input.

The child compares the records for participation, status and steps against events, and any new parser warnings. Cite Inbox IDs and specific native events, and distinguish additional findings from corroboration. Say what worked, what failed, and which process change the evidence supports, including keeping the practice. The accountable peer verifies and posts the finding. Keep it to about 15 lines, with a next action or term. A reversed decision, false premise or due review term may warrant a short root-cause note (up to ten lines). When closing feedback from the person, distinguish the specific fix, any reusable rule, and how the team handled the feedback. For reusable lessons from another stream, the coordinator responsible for closeout sends one nonblocking `process:` relay addressed first-line `To: agy` to the existing `Improve plannotator-team-thread` in `$HOME/p/skills`. Resolve the exact project, name and thread ID within the active Inbox. If absent, skip the relay. Use native `send_message` with the destination `project_path`, `reply_to` ID and a stable `idempotency_key` tied to the source closeout, or a registered owner-thread session’s `workstream-thread post` with a stable key. Keep task-specific evidence private and include a local pointer only when the audience may access it. A relay requires no new registration or reply.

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

For one bounded child use the host's native delegation permissions. Before gated orchestration such as Swarm or Workflow, check `workstream config get orchestration` in the current pane. Only the person sets standing authorization. For `ask`, route one question through the steward and continue unblocked work. Even `allow` stays within native approval and capacity limits. For a simpler acceptance probe, use the bounded child already responsible. [Model and effort guide](model-routing.md)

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

An `Asks: <host> (<result>)` line names a requested response. As the requested
host, pass `--reply-to msg_<ask>` to `workstream-thread post` for a non-root
post, or put the exact `Applies: msg_<ask>` in your leading headers. Use
`Applies:` when the ask is on the thread root. When you take
ownership of a consequential result owed to the thread, add a leading
`Handoff: <id> accept <result>` to your Inbox acceptance (after any `To:` and topic headers).
Keep the promised result on the acceptance line and use a unique ID per thread. Deliver with `Handoff: <id> deliver` followed by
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
returns. For Codex, `--child` requires the native child session UUID (e.g., from `~/.codex/state_5.sqlite` or `rollout-...-<UUID>.jsonl`), not `spawn_agent`'s `/root/<task_name>`. An ordinary child without a recorded dispatch has no turn-end effect.

The optional `workstream-stop-hook HOST` command reads the native event from
stdin and checks existing registered sessions and Inbox records. It requests
one continuation for an open handoff on a normally stopping, unpaused
session. It leaves named waits, delivered results, pausing, and repeated
stops alone. A journal read failure permits the stop and leaves evidence in
the registered session's delivery log.
