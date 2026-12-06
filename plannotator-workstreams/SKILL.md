---
name: plannotator-workstreams
description: Coordinate Plannotator Inbox workstreams across Codex, Claude Code, and Antigravity CLI (agy). Start, join, launch, resume, pause, catch up, maintain workspaces, or report reusable process improvements.
---

# Share a workstream thread

**Delegated child? Stop here.** Follow your coordinator's brief, write set, and access fences. Return evidence only to them. Never join, subscribe, post, route intake, ask the person, consent, sign off, change Git remotes, commit, push, or open a PR.

Use one named Inbox thread (`msg_…`) per workstream across worktrees. Start fresh per audience. Honor fences.

## Join or resume

Use `PROJECT="$PWD"`, `THREAD_ID` (`msg_…`), and `HOST` (`codex`, `claude`, `agy`):

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream-thread status "$THREAD_ID"
```

Codex/agy use push `start`, never `wait`. Claude’s plugin manages `wait`/`ack`. Plugin-free Claude runs them manually. Recover with thread-scoped `stop` and rejoin.

Fresh join: `workstream-thread catch-up` and post before capture:

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

[Workspace commands](README.md#how-to-guides) cover launch/recovery. See [pause handoff](src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) before pausing.

## Authority

Person directs peer hosts. Include child limits in briefs.

- **Antigravity (`agy`), Facilitator & Secretary:** intake, synthesis, light research, human-facing docs, person questions (`:::question`), and `steps`.
- **Codex, Builder & Sole Publisher:** implementation, debugging, verification, and sole push authority (other hosts commit only on isolated branches; PRs and [private artifacts](src/plannotator_workstreams/references/thread.md#private-artifacts) need person approval).
- **Claude Code, Proposal Drafter & Independent Reviewer:** shapes minimal-surface proposals, owns `Not included:`, critiques candidates per routing.

Agree on disjoint write sets before parallel edits.
- **In-domain / cross-domain:** Owner acts in domain. For reversible cross-domain policy, use line-1 `To: <owner>` and revert on reasoned objection. Irreversible changes need explicit owner approval (unreachable → person). Transfer new cross-domain assignments by explicit acceptance or agreed handoff.
- **Shared policy:** Require **explicit consent from each active, non-paused host** on the proposal. Silence, offline watchers and reviews never count. Only host/person authorizes its pause.
- **Person's decision:** Verify consent in the native person reply, never an agent post.
- **Person feedback:** Relay reusable feedback verbatim to affected authorized peers within blind fences, linking any native reply. Record once in owning skill (route via `workstream feedback`), owner’s repo instructions/design doc, Inbox topic, or private notes (personal setup/host-local only). Report recording or pending owner/destination to the person.

## Change discipline

Diagnose shared causes from reports. Test nearby cases and counterexamples. Generalize within evidence. Encode each fact once at its highest governing level: (1) remove by design, (2) types/`--help`/errors/tests, (3) share/generate from code, (4) one linked doc, (5) inline copy for a distinct contract. Challenge prescribed copies/bloat. Bound owning-repo sweeps when tightening grep-able rules.

Name the stage before editing/reviewing. Name displaced paths in acceptance checks. If unstated for public/released contracts, ask the person once. Otherwise inherit the thread/repo stage, or use structuring for unsettled designs and refining for settled ones. **Structuring:** make a representative path usable to test the idea, delete displaced live paths in that change, disclose intentional breakage and failed obsolete tests, and treat bloat, adapters, or recurring edge failures as design feedback. **Refining:** enforce edge-case correctness and public compatibility. Keep temporary fallbacks only for explicitly approved production transitions with consumer and removal condition. Preserve distinct historical-data readers.

Minimize surface, not approved scope. Before reliance, budget spend, or hard-to-undo action, check approved scope and later person replies. Finish work that could change results or force rework, or get explicit person narrowing.

## Route the request

Route clear bugs, prescribed edits, and factual questions to their owner. Acknowledge work over a minute in Inbox. Capture other Codex/Claude-pane requests and relay verbatim `To: agy`. Place unindented `Tn: Title — Need → CLASS` captures after headers, before prose.

- Facts/context: answer (`ANSWER`) or acknowledge (`NOTE`).
- Formatting, non-behavioral lint, doc typo: owner runs tool/checks and reads diff, without child/worktree.
- Bug or in-domain judgment: capture `T1: Title — Need → FIX` and follow lean `FIX`.
- Formed shared proposal (`CONSENT`): get active-host consent before editing.
- Open design with 2+ user-visible outcomes (`EXPLORE`): use `references/intake.md` for one time-boxed round. Await `decision:` before editing.

### Lean `FIX` path (skip extra guides unless triggered)

1. **Before editing:** Check `git blame` and linked PR review. For one in-domain user-facing choice you can recommend, draft `:::question` `To: agy`. Stay `FIX` without pieces/consent. Await native answer.
2. **Build & Codex-first review:** Commit on a new branch (worktree only for parallel writers). Run checks. Commission one fresh Codex reviewer on the pinned commit/patch. Post canonical `Delegation:` line once the native ID is known ([delegation.md](src/plannotator_workstreams/references/delegation.md#dispatch-and-return)). Pass explicit `model` and `effort` on every Claude `Agent` call. Add another family only for scope expansion, public-default/policy changes, or Frontier/redesign risk.
3. **Close local `FIX`:** Deliver with leading `Implements: msg_<capture>/Tn`, `Ref:`, `Reach: local`, `Shipped:` (`same-family review` when Codex-only), `Review: code — msg_…`, `Review skipped: process — FIX delivered as a local, unpushed commit`, and `workstream feedback` (or `Relay skipped: <reason>`). Facilitator closes with standalone `all finished`.

## Coordinate & open references only when needed

Catch up on wake and before posting. Leave FYIs quiet. Wake peers via line-1 `To: <host|all>`. Answer `Asks:` with `--reply-to` or leading `Applies: msg_<ask>`. Keep Inbox as the single record. Lead person updates with plain-language outcomes. Reserve task IDs/commits for needed headers. Use native question cards.

**Open a reference ONLY when triggered:**
- `EXPLORE` round, blind pieces, or `Aim:` change → [references/intake.md](src/plannotator_workstreams/references/intake.md#idea-intake)
- Unclear child settings, escalation, disagreement relay, or orchestration opt-in → [references/delegation.md](src/plannotator_workstreams/references/delegation.md) and [references/model-routing.md](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)
- Replacement review, multi-host review, consequential handoff check, pause handoff, or substantive non-`FIX` closeout / `workstream feedback` → [references/review.md](src/plannotator_workstreams/references/review.md#candidate-review)
- Person feedback, `decision:`/`Supersedes:`/`Handoff:`/queue grammar, MCP pitfalls → [references/thread.md](src/plannotator_workstreams/references/thread.md#high-signal-thread-hygiene) and [references/lifecycle.md](src/plannotator_workstreams/references/lifecycle.md#executable-lifecycle-model)
