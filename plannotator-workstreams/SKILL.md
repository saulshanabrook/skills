---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy). Route open-ended intake to agy, coordinate domains and consent across hosts, delegate substantive work inside each host, inspect peer transcripts, and report skill improvements to the owning thread. Use when coordinating multiple local agent hosts or maintaining a workstream workspace.
---

# Share a workstream thread

Use one Inbox thread per workstream on the same Mac and OS account, keyed by name and `msg_…` across directories or worktrees. Only top-level interactive sessions join and post. Joining shares persisted transcripts. Start a fresh session for a different audience and respect task-specific access fences. From other streams, report skill friction to `Improve plannotator-team-thread` in `$HOME/p/skills`, first line `To: agy` followed by `process: …`.

## First task from the person

`workstream start` focuses Antigravity (`agy`), the default intake owner. `--task "..."` posts the initial task verbatim `To: agy`. When Codex or Claude receives anything beyond a single clear bug, prescribed edit, or factual question directly in its pane, **before any research or edits**, post the verbatim request `To: agy` with `T1: Title — Need → EXPLORE|CONSENT|FIX` and tell the person in the pane. Even an issue link can leave design choices open. A single clear bug, prescribed edit, or factual question goes straight to the owner. Acknowledge it in the Inbox before starting if it will take more than about a minute.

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

## Assign authority and route the work

Each host’s sociocratic circle consists of its coordinator and children holding bounded roles. The coordinator answers to the other hosts for its agreed domain and retains intake, consent and integration. Only top-level hosts post, consent, sign off or publish, each within its authority. **Give substantive design, implementation, independent code review, and closing process audits to fresh, bounded children.** Children report only to their coordinator, who verifies every return against the agreed evidence. The coordinator reports material code-review or process-audit findings it rejects, with its reasons and evidence. If the evidence cannot settle a material disagreement, assign the question to a fresh child.

- **Antigravity, Facilitator and Secretary**, owns intake, synthesis, light research, human-facing docs and `steps`. It stewards questions and assigns substantive drafting to a child.
- **Codex, Builder and Sole Publisher**, owns implementation, debugging and verification, and makes commits and pushes.
- **Claude Code, Proposal Drafter and Independent Reviewer**, owns framing, proposals and independent critique of others’ candidates. Conserve its quota for consequential work.

The person holds direction. Hosts are equal peers with no standing leader. Routine threads inherit the project’s authoritative `Aim:` from its owning thread. Test decisions against it. Revisit roles at milestones or handoffs. Agree on disjoint write sets, interfaces and a publisher. After a broadcast, propose one writer before editing an unowned shared artifact. Propose cross-domain assignments on an “object if not” basis. Shared proposals need the other two hosts’ consent. Use lazy consent where applicable and resolve reasoned objections. A fresh child represents its host’s contribution only. Address reversible cross-domain changes `To: <owner>` and revert on reasoned objection. Irreversible changes need explicit owner consent, and changes to the person’s decision need their explicit yes. [Domains, Aim changes and consent](references/collaboration.md#2-domains-consent-and-clear-ownership)

Give each child a role, bounded question, necessary context, allowed writes or read-only scope, and acceptance evidence. State the limits in every brief. Builders may edit assigned files. Children return results and out-of-scope choices to their coordinator. They may not change Git remotes, commit, push, open PRs, post in the Inbox, ask the person or give consent or clearance. Keep write sets disjoint. At startup calibrate against available models and effort. Never hardcode vendor IDs in prompts or rules. Keep coordinators lightweight, use fast children for mechanical work and stronger models with high effort where supported for consequential work or a stalled lighter pass. Keep reviewer context fresh and separate from the builder. Size the group to distinct deliverables. Record the stage, model, effort, elapsed time and usage when available, and how the evidence changed the work. Exceptions require a capacity or permission limit, or prior independent evidence covering the exact assignment. The coordinator cites the record for any exception and names outstanding work. [Dispatch and delegation records](references/collaboration.md#1-two-levels-of-orchestration)

Use native delegation permissions for a single child within this skill’s shared-thread authority limits. Before gated native orchestration such as Swarm or Workflow, check `workstream config get orchestration` even in a running pane. Only the person sets standing authorization. For `ask`, route one question through the steward and continue unblocked work. Honor native limits and approval requirements. [Host-specific tools](references/collaboration.md#multi-agent-orchestration-and-failure-modes)

## Decide and track

Choose the lightest path permitted by scope and authority, regardless of pane count. Before a proposal, consent round, blind review, handoff or unfamiliar marker, read the linked section. After compaction reload the section for your next step.

- **FIX** routes a clear edit straight to its owner. The coordinator handles a routine prescribed local correction with no open design choice or need for independent review directly, without a builder or delegation record. A clear substantive fix within existing consent goes to a builder. Use focused review when warranted. **CONSENT** takes a formed shared proposal straight to consent. **EXPLORE** takes open or contested choices through Driver → Dimensions → Pieces → Proposal → Consent. State the need without a solution. Peers may add, adjust or drop dimensions. For a substantive piece, each host briefs a fresh read-only design child with peer pieces fenced off. The coordinator integrates the return and freezes its host’s piece before reading peers, then catches up and posts that piece unchanged. Test the assumption most likely to change the design. Audit affected, correct and excluded siblings. Trace an existing use of **each affected mechanism** through the proposal and justify any new surface against reuse. Index available primary texts used for outside research in private stream storage with reading coverage. Record the owner, `Working if:`, review term and resolution of objections. The posted `decision:` unlocks working-tree edits. The facilitator is never on the critical path. [Idea intake](references/collaboration.md#idea-intake)
- Route a person’s reply by domain `To: <owner>`, citing their message ID. The team owns internal mechanisms. Check repo docs and code first. Before deciding a material user-facing or hard-to-undo choice they leave open, send a `:::question` with standard alternatives, trade-offs and a recommendation `To: agy`. Post directly if the steward is paused. Continue unblocked work. Verify person consent from a native person reply. Never record agent-authored text as maintainer consent. For a group `/goal`, agree on the finish line and exits before sending one linked `:::action` card. [Thread hygiene and goal terms](references/collaboration.md#3-high-signal-thread-hygiene)
- Keep the Inbox as the single shared record, with no parallel `STATE.md`. Use `~/p/workstreams/<stream-slug>/` when private non-repo artifacts are needed. Pushing them requires explicit approval. `workstream status` shows presence and separate Decision, Implementation and Measure rows. Start a fresh `Tn:` for a new need. Continue or reopen the existing topic for an unresolved question about that need. Link pieces, reviews and work-shaping questions with `Topic:`, decisions with `Resolves:`, and what an answer changed or confirmed with `Applies:`. [Decision records](references/collaboration.md#decision-records) · [Exact lifecycle markers](references/collaboration.md#executable-lifecycle-model) · [Glossary](references/glossary.md)

```sh
workstream status 'Exact thread name' [ROW_OR_ID]
workstream-thread threads --project "$PROJECT"
workstream-thread history "$THREAD_ID" --project "$PROJECT" [--json] [--after "$LAST_ID"]
workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read
workstream-thread peer-log "$THREAD_ID" --peer agy
workstream-thread decisions "$THREAD_ID"
```

## Verify and hand off

Isolate non-trivial edits on a dedicated branch or worktree. Apply the linked solo-host fallback if only one host is active. Otherwise non-trivial candidates require a non-author peer’s review before release, both peers for major redesigns. Give their fresh read-only reviewers the same pinned candidate, separately. Never stash or mutate the builder’s tree. Name checks run and skipped. Behavioral clearance requires an executable check on that candidate or equivalent cited evidence on it. Probe changed public defaults against an existing caller. Carry a reading-only verdict’s qualifier verbatim into both closeout and `Shipped:`, e.g. “no blockers found by reading; runtime/compatibility unverified”. Check maintainer craft and documentation separately. For non-trivial design or on request, have a non-author check a concise rationale against the diff. Keep it outside the tracked diff unless the project wants it there. Reopen `EXPLORE` if evidence invalidates a premise. [Review, rationale, blind fences and reduced capacity](references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs)

The owning coordinator posts `ready:` with modified paths and checks. Link delivery with `Implements:`, `Ref:` and `Reach:`. Use `Partial:` while any part remains uncommitted, in review or incomplete. Use `Shipped:` only for a complete committed match to the reviewed patch. Work from the posted clearance event. Keep a blind evaluator’s inputs and transcripts fenced until slice close.

Record new steering immediately. At a substantive transition (shipment, next wave/eval or approval opening another round), distinguish outcome against `Working if:` and due `Review date:` from a process check. At a substantive closeout involving consequential choices or multi-host coordination, the reporting coordinator names a non-author peer who was not responsible for the decisions or actions under audit. If none is available, the least-involved peer discloses its involvement and labels its findings as a fallback. In either case a fresh read-only child, briefed independently of prior conclusions, compares the Inbox with all available native transcripts/JSON from registered participating hosts. Keep the audit open until the peer posts its child’s findings or cites an equivalent prior independent process audit of that exact work. [Transition markers, audit coverage and evidence](references/collaboration.md#stream-reviews)

Before handing off or closing, the reporting host reconciles `workstream status` with `steps`. Route each unfinished item `To: <owner>` with its next action or blocker. Wake `To: agy` to close open steps to N of N. On planned pause, run `workstream pause` or `workstream-thread stop`, then post `To: all` with the person’s framing, frozen work, transferred duties, and what lifts each hold. On unexpected silence set `$PEER` to the silent host (`codex`, `claude` or `agy`), check `workstream-thread status "$THREAD_ID"` and `workstream-thread peer-log "$THREAD_ID" --peer "$PEER"`, then ask the person before reassigning frozen files. Send “all finished” with ref, evidence, process finding, what remains and that nothing waits on the person only when no unblocked work remains. Never poll while idle. [Accepted handoffs](references/collaboration.md#turn-end-checks-for-accepted-handoffs)

Address person feedback at the particular fix, reusable process rule and feedback-handling level. Omit private paths and names from cross-stream feedback. Only the owning stream maintains this skill under its standing authorization, with independent review, tests and Codex as sole publisher.
