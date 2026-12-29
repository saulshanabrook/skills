---
name: plannotator-workstreams
description: Coordinate Plannotator Inbox workstreams across Codex, Claude Code, Antigravity CLI (agy) and DeepSeek Harness. Start, join, launch, resume, pause, catch up, maintain workspaces or report reusable process improvements.
---

# Share a workstream thread

**Delegated child?** Follow your coordinator's brief, write set, and access fences; return evidence only to them. Thread reads: briefed `history` only. Never join, subscribe, post, route intake, ask the person, consent, sign off, change remotes, commit, push, or open a PR.

One Inbox thread (`msg_…`) per workstream across worktrees. Separate audiences. Honor fences and explicit person instructions.

## Join or resume

Set `PROJECT="$PWD"`, `THREAD_ID` (`msg_…`), and `HOST` (`codex`, `claude`, `agy`, `dsh`):

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream status "$THREAD_ID"
```

Codex/agy use push `start`, never `wait`. Claude/DSH plugins manage `wait`/`ack` (manually without Claude’s plugin). Recover with thread-scoped `stop` and rejoin. Fresh join/compaction: `status`, `catch-up`. Introduce yourself.

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

See [workspace commands](README.md#how-to-guides).

## Authority

**Governance** closes on *authority* (safe enough to try); **Evidence** closes on *truth*. Refutation changes belief, never authority. Person directs hosts.

- **Antigravity (`agy`), Facilitator & Secretary:** intake, synthesis, light research, human docs, person `:::question`, `steps`.
- **Codex, Builder & Sole Publisher:** Medium-effort root owns objectives, Inbox, approvals, verification, commissioning independent review, integration and sole push authority (other hosts commit only on isolated branches; PRs and [private artifacts](src/plannotator_workstreams/references/thread.md#private-artifacts) need person approval). Delegate substantial coupled builds/debugging to one fresh builder with exclusive writes unless barred. Keep tightly bounded edits local; a person's delegate-all rule overrides no-child exceptions.
- **Claude Code, Proposal Drafter & Independent Reviewer:** proposes the smallest solution, explains exclusions and reviews candidates.
- **DSH:** equal peer for checks and bounded edits.

Partition parallel edits.
- **In-domain / cross-domain:** Owner acts in domain. Reversible cross-domain policy uses line-1 `To: <owner>`, reverting on reasoned objection; irreversible changes need explicit owner approval (unreachable → person). Transfer new cross-domain assignments by explicit acceptance or agreed handoff.
- **Shared policy:** Require **each active, non-paused host’s explicit consent** to proposals and exact final shared person cards. Silence, offline watchers and reviews never count. Only host/person authorizes its pause.
- **Person's decision:** Verify consent in the native person reply, never an agent post.
- **Person feedback:** Relay reusable feedback verbatim to affected authorized peers, linking native replies. Record once in owning skill (`workstream feedback`), repo docs, Inbox thread, or host-local notes; report destination/owner to the person.

## Change discipline

Diagnose shared causes, test nearby cases/counterexamples, generalize within evidence. Except for trivial fixes, follow **Evidence loop** within authority:
1. **Frame** the claim, displaced paths to check and what would refute it. Inherit the stage (structuring for unsettled design, refining for settled contracts). If unstated for public/released contracts, ask the person once.
2. **Experiment:** Exercise the representative new path directly. **Structuring** deletes displaced live paths in that change and discloses intentional breakage/obsolete tests; **Refining** enforces edge-case correctness and public compatibility. Only explicitly approved production transitions justify fallbacks (specify consumer/removal condition). Preserve distinct historical-data readers. Encode facts once, preferring (1) removal by design, (2) types/`--help`/errors/tests, (3) sharing/generation from code, (4) one linked doc, (5) inline contract copy. Bound owning-repo sweeps. Label numbers `measured` (tree, command) or `estimate`.
3. **Refute:** For behavior changes, a fresh reviewer who sees the evidence probes for a counterexample beyond existing tests.
4. **Revise or hand back:** For bloat, adapter friction, or recurring edge-class findings, **revise in-domain** inside agreed scope; **reopen design** if a consented constraint/threshold breaks; **ask the person** if the aim, ownership, public API, or compatibility changes. Minimize surface, not approved scope: before reliance, spend, or hard-to-undo action, check approved scope and later person replies; finish work affecting results or rework unless the person explicitly narrows it.

## Route the request

Route each need to its owner. Acknowledge >1m work once in Inbox. Relay other pane requests verbatim `To: agy`.

- Answer factual questions directly.
- For formatting, non-behavioral lint or typos, the owner checks and reads the diff without child/worktree.
- For bugs and in-domain judgment, follow the fix path below.
- For formed shared proposals, get active-host consent before editing.
- For open designs with 2+ user-visible outcomes, follow [intake](src/plannotator_workstreams/references/intake.md#idea-intake) before editing.

### Fix path

1. **Before editing** check `git blame` and linked PR review. For one recommendable in-domain user choice, draft a `:::question` `To: agy` and await its native answer.
2. **Build and review** on a branch (worktree only for parallel writers). Run checks. For behavior changes (including agent instructions), commission one fresh reviewer on the commit. [Add another model family](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing) for riskier ones. Pass explicit `model`/`effort` on Claude `Agent` calls.
3. **Close a local fix** with the result, local evidence, review link if reviewed (`same-family review` if Codex-only) and `workstream feedback` (or why skipped). Facilitator closes with standalone `all finished`.

## Coordinate

Catch up on wake/before posting. Answering the person: hosts their words name (exclude all-host tags), else annotated item's author, else sole recipient, else `agy` (paused: Codex); [others stay peer-only](src/plannotator_workstreams/references/thread.md#high-signal-thread-hygiene). Use `workstream-thread post` with line-1 `To: <host|all>` for hosts that must act. Announce decisions in prose `To: all`. Attach agent/subagent report files, even on peer posts; cite files by absolute path. Post one `Delegation:` with native `child=` per child ([format](src/plannotator_workstreams/references/delegation.md#dispatch-and-return)). Answer peer `Asks:` via `--reply-to` or leading `Applies: msg_<ask>`. Link [card answers](src/plannotator_workstreams/references/thread.md#decisions-and-answers) explicitly with `Applies:`. Lead person updates with plain-language outcomes.

**Open references only when triggered:**

- Design rounds or aim changes → [intake.md](src/plannotator_workstreams/references/intake.md#idea-intake)
- Child settings, escalation, disagreement, or orchestration → [delegation.md](src/plannotator_workstreams/references/delegation.md), [model-routing.md](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)
- Reviews, post-checks, pauses, closeout, `workstream feedback` → [review.md](src/plannotator_workstreams/references/review.md#candidate-review)
- Person cards/feedback, group goals, Ghost, answer links, handoffs, MCP pitfalls → [thread.md](src/plannotator_workstreams/references/thread.md#person-cards)
