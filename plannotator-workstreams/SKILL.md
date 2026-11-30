---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy). Use when coordinating multiple local agent hosts, maintaining a workstream workspace, or reporting reusable process improvements to its owning thread.
---

# Share a workstream thread

**If you are a delegated child, stop here.** This includes native children with full-history forks and non-interactive review sessions commissioned by a host. Work only on the brief from your coordinator, within its write set and access fences. Return evidence and out-of-scope choices directly to that coordinator. Use Inbox evidence only if the brief authorizes a read-only snapshot or cursor-neutral history. Never join, subscribe, post, route intake, ask the person, consent, sign off, change Git remotes, commit, push or open a PR. The remaining instructions are for top-level interactive hosts.

Use one Inbox thread per workstream on the same Mac and OS account, identified by name and `msg_…` across worktrees. Joining shares persisted transcripts. Start a fresh session for a different audience and honor task-specific access fences.

## Join or resume

For a manual join, set `PROJECT` to the Inbox project, `THREAD_ID` to its thread ID and `HOST` to `codex`, `claude` or `agy`.

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream-thread status "$THREAD_ID"
```

Claude’s Workstreams plugin manages `wait` and `ack`. The `session-managed` status describes registration. Check the session for a loaded plugin or an existing manual wait. Leave a plugin-managed wait alone. Without the plugin, keep one manual `workstream-thread wait "$THREAD_ID" --host claude` in the background. After handling its batch, run `workstream-thread ack "$THREAD_ID" --host claude --token "$TOKEN"` and restart that wait. For recovery, scope `stop` to this thread and session, then rejoin to enable delivery. A broad `pkill` can interrupt other sessions.

On a fresh join, catch up, then post this hello on its own before sending any topic capture. Each post takes stdin and a stable retry key.

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

For installation, launch and recovery see the [workspace commands](README.md#how-to-guides). When pausing, follow the [pause handoff](references/collaboration.md#pauses-and-missing-hosts).

## Authority

The person holds direction. The hosts are peers. Children contribute only through their own coordinator, who owns the brief, checks the returned evidence and speaks for that host. Include the child limits above in every brief.

- **Antigravity (`agy`), Facilitator and Secretary**, owns intake, synthesis, light research, human-facing docs, the person's questions and `steps`.
- **Codex, Builder and Sole Publisher**, owns implementation, debugging and verification. Each top-level host may commit its assigned changes on its own isolated branch. Codex alone pushes branches or publishes to `origin/main` unless the person explicitly authorizes another publisher. The person must separately authorize opening a PR or pushing [private stream artifacts](references/collaboration.md#private-artifacts). PR authorization leaves branch-push authority unchanged.
- **Claude Code, Proposal Drafter and Independent Reviewer**, owns framing, proposals and independent critique of others' candidates.

Test choices against the owning thread's `Aim:`. Agree on disjoint write sets and interfaces. After a broadcast, propose one writer for an unowned artifact.

- **Existing authority.** The owner acts within its domain. For a reversible operation already authorized by policy that affects another domain, send first-line `To: <owner>`, stay out of the other host's write set and revert on reasoned objection. For example, correct an example in your own documentation to match a peer's agreed CLI behavior. An irreversible cross-domain operation needs the owner's explicit yes (the person's if the owner is paused). If the owner is unreachable, leave the operation open and route the blocker to the person.
- **New assignment.** Within existing policy, propose cross-domain assignments `To: <owner>`. Treat the assignment as transferred only after the owner explicitly accepts or an agreed handoff applies. Until then, the proposer follows up without acting in the other host's write set.
- **Shared policy.** A change to shared rules, roles or interfaces requires **explicit consent from every active, non-paused host** on the proposal being adopted. A joined, participating host stays active until it pauses itself or the person explicitly authorizes its pause. An offline watcher, silence or another host running the pause command without the person's authorization cannot remove its consent obligation. Use the [recovery and capacity procedure](references/collaboration.md#pauses-and-missing-hosts) if a participant is unreachable. Record who consented and cite the evidence. Silence, a child's return and a review verdict supply no host consent.
- **Person's decision.** Obtain the person's explicit yes to change their decision. Verify it from the native person reply. Never record an agent-authored message as maintainer consent.

A resumed host catches up and applies the decision going forward. It may propose to reopen on new evidence. Do not seek retroactive consent or count the paused host as having signed. [Aim changes and resolving objections](references/collaboration.md#2-domains-consent-and-clear-ownership)

## Route the request

Assign a single clear bug, prescribed edit or factual question directly to its owner. That host uses the table below to decide who does the work. Post a quick Inbox acknowledgment first if the work will take more than about a minute. For other requests received directly in a Codex or Claude pane, **before research or edits**, post the person's verbatim request with first line `To: agy` and a capture such as `T1: Title — Need → EXPLORE`. Put every capture in the leading block, unindented, after any `To:` and structured headers and before all prose. Tell the person in the pane. If no Driver is visible yet, the capturing host opens it without waiting for agy. Continue the [same intake round](references/collaboration.md#idea-intake).

| What can you establish from the request and existing decisions? | Next action |
| --- | --- |
| The owner can answer from facts, or the person is supplying context. | Answer directly (`ANSWER`) or acknowledge as appropriate (`NOTE`). |
| The request prescribes a scoped correction in the owner’s write set. A mechanical check settles acceptance, including an existing executable check or comparing several edited paragraphs to prescribed wording. Behavior, interfaces and shared policy stay as agreed. | Coordinator makes the direct `FIX` and checks it. No delegation record is needed. |
| Expected behavior is settled, but the fix requires implementation judgment, changes behavior across callers, or requires judgment to design or modify an acceptance check. | Route `FIX` to the owner. Isolate the candidate on a branch or worktree, give a fresh bounded builder the implementation and checks, then obtain [independent candidate review](references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs). |
| A shared proposal already specifies the change, owner and acceptance condition. | Route `CONSENT` to the active hosts. |
| Viable alternatives differ in user-visible behavior, shared meaning, ownership, interface, storage or another consequential trade-off. The request or evidence leaves that choice open or contested. | Run one `EXPLORE` round. Each participating host dispatches a fresh read-only designer before forming its piece. Hold working-tree edits until the posted `decision:`; read-only inspection and scratch probes can proceed. [Proposal forming and blind pieces](references/collaboration.md#idea-intake) |

Link work to its existing topic. Open a new `Tn:` for a distinct need. Honor the person's explicit assignment. Otherwise route their reply to the domain owner with its Inbox message ID, or handle a trivial change in your own file. When repo evidence leaves a material user-facing or hard-to-undo choice for the person, send the standard alternatives, trade-offs and a recommendation through the question steward. [Steering, questions and group goals](references/collaboration.md#3-high-signal-thread-hygiene)

## Coordinate the work

- Catch up on wake and before posting, deduplicating by message ID. For blind work, defer catch-up until you freeze your piece or report from the agreed inputs. Address an action on the **first line** with `To: <host>`, or `To: all` for shared decisions, blockers and scope changes. Leave FYIs quiet. [Wake and reading rules](references/collaboration.md#3-high-signal-thread-hygiene)
- Design pieces, builder work, independent candidate reviews and closing process audits go to fresh, bounded children even when the work takes only a few tool reads. Before dispatch, read the [brief, evidence and disagreement protocol](references/collaboration.md#1-two-levels-of-orchestration). Consult the [model and effort guide](references/model-routing.md) at session start, dispatch and escalation. Pass callable model or tier and supported effort in the native dispatch. Record actual settings and any fallback. Keep concrete model IDs in the guide and actual run records. Use roles and capability requirements in reusable prompts and rules. Check current standing authorization before gated [native orchestration](references/collaboration.md#multi-agent-orchestration-and-failure-modes).
- Keep the Inbox as the single shared record. Use the [decision records](references/collaboration.md#decision-records) for topic links, answered questions and delivery, and the [executable lifecycle model](references/collaboration.md#executable-lifecycle-model) for exact grammar. After compaction, reload the section for your next action.
- After a consequential fix, have the review owner dispatch a fresh reviewer on the new pin. Before release, use the [candidate review and blind-evaluation rules](references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs). At shipment, handoff, a new wave or close, follow the [closing sequence](references/collaboration.md#stream-reviews). For an accepted result owed to the thread, use the [handoff markers](references/collaboration.md#turn-end-checks-for-accepted-handoffs).

Only the owning stream maintains this skill under its standing authorization, with independent review and tests. From other streams, send reusable friction to `Improve plannotator-team-thread` in `$HOME/p/skills`, first line `To: agy` followed by `process: …`. Omit private paths and names. Address the specific fix, the reusable rule and how the team handled the feedback. [Glossary](references/glossary.md)
