---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy). Use when coordinating multiple local agent hosts, maintaining a workstream workspace, or reporting reusable process improvements to its owning thread.
---

# Share a workstream thread

**If you are a delegated child, stop here.** This includes native children with full-history forks and non-interactive review sessions commissioned by a host. Work only on the brief from your coordinator, within its write set and access fences. Return evidence and out-of-scope choices directly to that coordinator. Use Inbox evidence only if the brief authorizes a read-only snapshot or cursor-neutral history. Never join, subscribe, post, route intake, ask the person, consent, sign off, change Git remotes, commit, push or open a PR. The remaining instructions are for top-level interactive hosts.

Each workstream shares one named Inbox thread (`msg_…`) and persisted transcripts across worktrees on the same Mac and OS account. Use a fresh session for a different audience and honor task-specific access fences.

## Join or resume

For manual joins, set `PROJECT="$PWD"` (dir path, defaults to cwd—not a short name), `THREAD_ID` (`msg_…`) and `HOST` (`codex`, `claude`, `agy`).

```sh
# workstream: list | status [ROW] [--json] | quota [--host HOST] | start | resume | pause | config
# workstream-thread: threads | join | start | status | catch-up | history --json (NDJSON) | post/piece | pull/release | decisions | usage | audit/export
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream-thread status "$THREAD_ID"
```

Claude’s plugin manages `wait`/`ack`; `session-managed` marks registration. Check for a loaded plugin or existing manual wait first and leave plugin waits alone; otherwise keep one background `workstream-thread wait "$THREAD_ID" --host claude`, run `workstream-thread ack "$THREAD_ID" --host claude --token "$TOKEN"` per batch, and restart. Recover via thread-scoped `stop` + rejoin (never `pkill`).

On a fresh join, run `workstream-thread catch-up` and post this hello once via stdin with `--key` before any capture (host label counts):

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

For installation, launch and recovery see the [workspace commands](README.md#how-to-guides). When pausing, follow the [pause handoff](src/plannotator_workstreams/references/collaboration.md#pauses-and-missing-hosts).

## Authority

The person holds direction. The hosts are peers. Children contribute only through their own coordinator, who owns the brief, checks the returned evidence and speaks for that host. Include the child limits above in every brief.

- **Antigravity (`agy`), Facilitator and Secretary**, owns intake, synthesis, light research, human-facing docs, the person's questions and `steps`.
- **Codex, Builder and Sole Publisher**, owns implementation, debugging and verification, and is the only host that may push without separate authorization (other hosts commit only on isolated branches; PRs and [private stream artifacts](src/plannotator_workstreams/references/collaboration.md#private-artifacts) still need the person's authorization).
- **Claude Code, Proposal Drafter and Independent Reviewer**, owns framing, proposals and independent critique of others' candidates.

Test choices against the owning thread's `Aim:`. Agree on disjoint write sets and interfaces. After a broadcast, propose one writer for an unowned artifact.

- **Existing authority.** The owner acts within its domain. For a reversible operation already authorized by policy that affects another domain, send first-line `To: <owner>`, stay out of the other host's write set and revert on reasoned objection. An irreversible cross-domain operation needs the owner's explicit yes (the person's if the owner is paused). If the owner is unreachable, leave the operation open and route the blocker to the person.
- **New assignment.** Within existing policy, propose cross-domain assignments `To: <owner>`. Treat the assignment as transferred only after the owner explicitly accepts or an agreed handoff applies. Until then, the proposer follows up without acting in the other host's write set.
- **Shared policy.** A change to shared rules, roles or interfaces requires **explicit consent from every active, non-paused host** on the proposal being adopted. A joined, participating host stays active until it pauses itself or the person explicitly authorizes its pause. An offline watcher, silence or another host running the pause command without the person's authorization cannot remove its consent obligation. Use the [recovery and capacity procedure](src/plannotator_workstreams/references/collaboration.md#pauses-and-missing-hosts) if a participant is unreachable. Record who consented and cite the evidence. Silence, a child's return and a review verdict supply no host consent.
- **Person's decision.** Obtain the person's explicit yes to change their decision. Verify it from the native person reply. Never record an agent-authored message as maintainer consent.

A resumed host catches up and applies the decision going forward. It may propose to reopen on new evidence. Do not seek retroactive consent or count the paused host as having signed. [Aim changes and resolving objections](src/plannotator_workstreams/references/collaboration.md#2-domains-consent-and-clear-ownership)

## Route the request

Route a clear bug, prescribed edit or factual question to its owner. Acknowledge in Inbox if work will take more than a minute. Capture a bug report as `T1: Title — Need → FIX`. For other requests received in a Codex or Claude pane, post the verbatim request with first-line `To: agy` and a capture before research or edits. Tell the person in the pane. Put captures unindented after leading headers and before prose. Link to the existing topic or open a new `Tn:` for a distinct need.

| What can you establish from the request and existing decisions? | Next action |
| --- | --- |
| The owner can answer from facts, or the person is supplying context. | Answer directly (`ANSWER`) or acknowledge as appropriate (`NOTE`). |
| Owner-domain formatting, non-behavioral lint or doc typo with established acceptance checks or prescribed wording and stable interfaces and policy. | Coordinator runs the applicable tool and checks and reads the diff for the direct `FIX`, without a worktree or child. |
| Bug or in-domain correction requiring judgment. | Delegate the `FIX` on its own branch, using a worktree only with concurrent writers. The builder owns mechanism, file lifecycle, tests and scope within the request. |
| A proposal grounded in the request or delivered decisions specifies the change, owner and acceptance condition and needs shared assent. | Route `CONSENT` to active hosts. |
| The capture line names two viable outcomes a user would see differently and cites the source keeping each open. | Run one [`EXPLORE` round](src/plannotator_workstreams/references/collaboration.md#idea-intake). Open the Driver if none is visible. Hold edits until the posted `decision:`. |

The builder reads the affected lines’ history (blame and linked PR review) before editing. If one in-domain choice for the person remains and the owner can recommend an option, ask at once through the question steward with one `:::question`. Stay a `FIX` without pieces or a consent round, and hold edits until the answer. Run pieces only when no host can name the options or recommend one, or the choice changes a shared interface or policy. Resolve objections and obtain shared consent before taking a shared choice to the person. Honor explicit assignments and route other replies to the owner with their Inbox IDs. [Intake and questions](src/plannotator_workstreams/references/collaboration.md#idea-intake)

## Coordinate the work

- Catch up on wake and before posting. Freeze blind work first. Deduplicate IDs and leave FYIs quiet. Address actions with first-line `To: <host>`, or `To: all` for shared decisions, blockers and scope changes. Reply to `Asks:` with `--reply-to` for a non-root message or leading `Applies: msg_<ask>` for any ask, including the root. Verified direct replies to addressed asks can wake the asking session. Add `To:` to wake a peer with an `Applies:` acknowledgment. [Wake and reading rules](src/plannotator_workstreams/references/collaboration.md#3-high-signal-thread-hygiene)
- Use fresh, bounded children for design pieces, delegated fixes, independent reviews and process audits. Before dispatch read the [brief and evidence protocol](src/plannotator_workstreams/references/collaboration.md#1-two-levels-of-orchestration). Consult the [routing guide](src/plannotator_workstreams/references/model-routing.md) at session start, dispatch and escalation. Pass callable settings, record any fallback and check authorization for [gated orchestration](src/plannotator_workstreams/references/collaboration.md#multi-agent-orchestration-and-failure-modes). On every Claude Code `Agent` call, pass explicit `model` and `effort` for the selected leaf (Deep `opus` high, Frontier `fable` high), and record the actual arguments in `Delegation:`. Record one unindented canonical `Delegation:` line per child, including re-reviews and audits, with its native ID once known. `Delegation: leaf=Deep model=<alias-or-id> effort=high child=<native-id>; reason=<why this leaf>` Choose Mechanical, Bounded, Deep or Frontier. Put the role in the brief and in `reason=` if recording it on the line. Keep model IDs in the guide and actual run records.
- Keep the Inbox as the single shared record. Use the [decision records](src/plannotator_workstreams/references/collaboration.md#decision-records) for topic links, answered questions and delivery, and the [executable lifecycle model](src/plannotator_workstreams/references/collaboration.md#executable-lifecycle-model) for exact grammar. After compaction, reload the section for your next action.
- After a consequential fix, the review owner dispatches a [fresh reviewer](src/plannotator_workstreams/references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs) on the new pin. A delegated `FIX` ending in a local, unpushed commit takes one builder and one reviewer. Record the process audit skip there. Otherwise follow the [closing sequence](src/plannotator_workstreams/references/collaboration.md#stream-reviews) at shipment, handoff, a new wave or close. Use [handoff markers](src/plannotator_workstreams/references/collaboration.md#accepted-handoffs) for accepted results owed.

Only the owning stream maintains this skill under its standing authorization, with independent review and tests. Relay reusable findings at [stream review](src/plannotator_workstreams/references/collaboration.md#stream-reviews). [Glossary](src/plannotator_workstreams/references/glossary.md)
