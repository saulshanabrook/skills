---
name: plannotator-workstreams
description: Coordinate Plannotator Inbox workstreams across Codex, Claude Code, Antigravity CLI (agy) and DeepSeek Harness. Start, join, launch, resume, pause, catch up, maintain workspaces or report reusable process improvements.
---

# Share a workstream thread

**Delegated child?** Follow your coordinator's brief, write set, and access fences; return evidence only to them. Thread reads: briefed `history` only. Never join, subscribe, post, route intake, ask the person, consent, sign off, change remotes, commit, push, or open a PR.

One Inbox thread (`msg_…`) per workstream across worktrees. Separate audiences. Honor fences.

## Join or resume

Set `PROJECT="$PWD"`, `THREAD_ID` (`msg_…`), and `HOST` (`codex`, `claude`, `agy`, `dsh`):

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream status "$THREAD_ID"
```

Codex/agy use push `start`, never `wait`. Claude/DSH plugins manage `wait`/`ack` (manually without Claude’s plugin). Recover with thread-scoped `stop` and rejoin. Fresh join/compaction: `status`, `catch-up`. Post before capture:

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

See [workspace commands](README.md#how-to-guides).

## Authority

**Governance** closes on *authority* (safe enough to try); **Evidence** closes on *truth*. Refutation changes belief, never authority. Person directs hosts.

- **Antigravity (`agy`), Facilitator & Secretary:** intake, synthesis, light research, human docs, person `:::question`, `steps`.
- **Codex, Builder & Sole Publisher:** Medium-effort root owns objectives, Inbox, approvals, verification, commissioning independent review, integration and sole push authority (other hosts commit only on isolated branches; PRs and [private artifacts](src/plannotator_workstreams/references/thread.md#private-artifacts) need person approval). Delegate substantial coupled builds/debugging to one fresh builder with exclusive writes unless barred. Keep tightly bounded edits local; a person's delegate-all rule overrides no-child exceptions.
- **Claude Code, Proposal Drafter & Independent Reviewer:** minimal-surface proposals, `Not included:`, candidate review per routing.
- **DSH:** equal peer for checks and bounded edits.

Partition parallel edits.
- **In-domain / cross-domain:** Owner acts in domain. Reversible cross-domain policy uses line-1 `To: <owner>`, reverting on reasoned objection; irreversible changes need explicit owner approval (unreachable → person). Transfer new cross-domain assignments by explicit acceptance or agreed handoff.
- **Shared policy:** Require **each active, non-paused host’s explicit consent** to proposals and exact final shared person cards. Silence, offline watchers and reviews never count. Only host/person authorizes its pause.
- **Person's decision:** Verify consent in the native person reply, never an agent post.
- **Person feedback:** Relay reusable feedback verbatim to affected authorized peers within blind fences, linking native replies. Record once in owning skill (`workstream feedback`), repo docs, Inbox topic, or host-local notes; report destination/owner to the person.

## Change discipline

Diagnose shared causes, test nearby cases/counterexamples, generalize within evidence. Except for trivial fixes, follow **Evidence loop** within authority:
1. **Frame:** Name claim, stage (`structuring`: unsettled design, `refining`: settled contract; inherit unless unstated for public/released contracts, then ask person once), displaced live paths in acceptance checks, and refuting observation (`Outcome criterion`, `Abandon threshold`, `Review term`, `Stage` on `EXPLORE`).
2. **Experiment:** Exercise the representative new path directly. **Structuring** deletes displaced live paths in that change and discloses intentional breakage/obsolete tests; **Refining** enforces edge-case correctness and public compatibility. Only explicitly approved production transitions justify fallbacks (specify consumer/removal condition). Preserve distinct historical-data readers. Encode facts once, preferring (1) removal by design, (2) types/`--help`/errors/tests, (3) sharing/generation from code, (4) one linked doc, (5) inline contract copy. Bound owning-repo sweeps. Label numbers `measured` (tree, command) or `estimate`.
3. **Refute:** Independent review checks stage-specific executable evidence beyond old-test parity.
4. **Revise or hand back:** For bloat, adapter friction, or recurring edge-class findings, **revise in-domain** inside agreed scope; **reopen `EXPLORE`** if a consented constraint/threshold breaks; **ask the person** if Aim, ownership, public API, or compatibility changes. Minimize surface, not approved scope: before reliance, spend, or hard-to-undo action, check approved scope and later person replies; finish work affecting results or rework unless the person explicitly narrows it.

## Route the request

Route bugs, edits and questions to owners. Acknowledge >1m work once in Inbox. Capture other pane requests verbatim `To: agy`. Place unindented `Tn: Title — Need → CLASS` between headers and prose.

- Facts/context: `ANSWER`/`NOTE`.
- Formatting, non-behavioral lint, typos: owner checks and reads diff without child/worktree.
- Bug/in-domain judgment: capture `FIX`, follow Lean `FIX`.
- Formed shared proposal (`CONSENT`): get active-host consent before editing.
- Open design with 2+ user-visible outcomes (`EXPLORE`): run `references/intake.md` before editing.

### Lean `FIX` path

1. **Before editing:** Check `git blame` and linked PR review. One recommendable in-domain user choice → draft `:::question` `To: agy`; await its native answer within `FIX`.
2. **Build & Codex-first review:** Branch (worktree only for parallel writers), check, commission one fresh Codex reviewer on the pin; pass explicit `model`/`effort` on Claude `Agent` calls. Add another family only for expanded scope, public-default/policy changes, or Frontier/redesign risk.
3. **Close local `FIX`:** Leading `Implements: msg_<capture>/Tn`, `Ref:`, `Reach: local`, `Shipped:` (`same-family review` if Codex-only), `Review: code — msg_…`, `Review skipped: process — FIX delivered as a local, unpushed commit`, `workstream feedback` (or `Relay skipped: <reason>`). Facilitator closes with standalone `all finished`.

## Coordinate

Catch up on wake/before posting. Answering the person: hosts their words name, else annotated item's author, else sole recipient, else `agy` (paused: Codex); [others stay peer-only](src/plannotator_workstreams/references/thread.md#high-signal-thread-hygiene). Use `workstream-thread post` with line-1 `To: <host|all>` only for hosts that must act. Attach agent/subagent report files, even on peer posts; cite files by absolute path. Post one `Delegation:` with native `child=` per child ([format](src/plannotator_workstreams/references/delegation.md#dispatch-and-return)). Answer `Asks:` via `--reply-to` or leading `Applies: msg_<ask>`. Lead person updates with plain-language outcomes (IDs/commits in headers).

**Open references only when triggered:**

- `EXPLORE`, blind pieces, or `Aim:` → [intake.md](src/plannotator_workstreams/references/intake.md#idea-intake)
- Child settings, escalation, disagreement, or orchestration → [delegation.md](src/plannotator_workstreams/references/delegation.md), [model-routing.md](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)
- Replacement/multi-host review, pauses, closeout, `workstream feedback` → [review.md](src/plannotator_workstreams/references/review.md#candidate-review)
- Person cards/feedback, group goals, Ghost, decisions, active markers, `Handoff:`, MCP pitfalls → [thread.md](src/plannotator_workstreams/references/thread.md#person-cards)
