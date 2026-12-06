---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy). Use when coordinating multiple local agent hosts, maintaining a workstream workspace, or reporting reusable process improvements to its owning thread.
---

# Share a workstream thread

**If you are a delegated child, stop here.** Work only on your coordinator's brief, write set, and access fences. Return evidence directly to that coordinator. Never join, subscribe, post, route intake, ask the person, consent, sign off, change Git remotes, commit, push, or open a PR.

One named Inbox thread (`msg_…`) per workstream across local worktrees. Use a fresh session per audience and honor access fences.

## Join or resume

Set `PROJECT="$PWD"`, `THREAD_ID` (`msg_…`), and `HOST` (`codex`, `claude`, `agy`):

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream-thread status "$THREAD_ID"
```

Codex/agy receive pushes via `start` (never `wait`). Claude’s plugin handles `wait`/`ack` (`session-managed`); only plugin-free Claude runs them manually. Recover via thread-scoped `stop` + rejoin.

On a fresh join, run `workstream-thread catch-up` and post once via stdin with `--key` before any capture:

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

See [workspace commands](README.md#how-to-guides) for launch/recovery and [pause handoff](src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) when pausing.

## Authority

Person holds direction; hosts are peers. Children report only through their coordinator (include child limits above in every brief).

- **Antigravity (`agy`), Facilitator & Secretary:** intake, synthesis, light research, human-facing docs, person questions (`:::question`), and `steps`.
- **Codex, Builder & Sole Publisher:** implementation, debugging, verification, and sole push authority (other hosts commit only on isolated branches; PRs and [private artifacts](src/plannotator_workstreams/references/thread.md#private-artifacts) need person approval).
- **Claude Code, Proposal Drafter & Independent Reviewer:** shapes minimal-surface proposals, owns `Not included:` cuts, and critiques candidates per review routing.

Agree on disjoint write sets before parallel edits.
- **In-domain / cross-domain:** Owner acts in domain; reversible cross-domain policy actions need line-1 `To: <owner>` and revert on reasoned objection. Irreversible ones need explicit owner yes (unreachable → person). New cross-domain assignments transfer only on explicit acceptance or agreed handoff.
- **Shared policy:** Needs **explicit consent from every active, non-paused host** on the adopted proposal (silence, offline watchers, and reviews are not consent). Only that host or the person authorizes pausing.
- **Person's decision:** Verify from the native person reply; never record an agent post as person consent.
- **Durable feedback:** When the person gives one host reusable feedback, relay it to the affected hosts with the native reply ID and record it at the level it governs. Put workflow and communication guidance in the owning skill and project-specific technical rules in the repo's instructions or governing design doc. Reserve private notes for context specific to the person's setup. If recording requires approval, name the intended destination and owner in the handoff. Tell the person where the feedback was recorded.

## Change discipline

Treat reports and examples as evidence, not the rule: diagnose the shared cause, check a nearby case and counterexample, and generalize only as far as causal evidence supports. Encode each fact once at the highest governing level: (1) remove by design; (2) types, `--help`, errors, or tests; (3) share/generate from code; (4) one doc, others link; (5) inline copy only for a distinct contract. Challenge copies/bloat even when prescribed; bounded owning-repo sweep when tightening a grep-able rule.

For a replacement, name the old path in the acceptance criteria and delete it in the same change that makes the new path usable. Review the deletion alongside behavior; a green parity suite can still exercise the old path. A local prototype can report intentional behavior changes and their failing tests. Bring an API obstacle to the person before keeping an adapter. Keep a temporary fallback only for an explicitly approved production transition, with a condition for removing it.

Minimize surface, not approved scope. Before anyone relies on, spends budget on, or cannot easily undo a result, check approved scope (including later person replies): finish work that could change it or force rework, or get explicit person narrowing.

## Route the request

Route clear bugs, prescribed edits, and factual questions to their owner; acknowledge in Inbox if work exceeds a minute. Relay other Codex/Claude-pane requests verbatim `To: agy` with a capture first. Place unindented `Tn: Title — Need → CLASS` captures after leading headers, before prose.

| Request type | Action |
| --- | --- |
| Factual question or context | Reply directly (`ANSWER`) or acknowledge (`NOTE`). |
| Formatting, non-behavioral lint, doc typo | Owner runs tool + checks, reads diff (no child/worktree). |
| Bug or in-domain fix needing judgment (`FIX`) | Capture `T1: Title — Need → FIX` and follow lean `FIX` below. |
| Formed shared proposal (`CONSENT`) | Get explicit consent from active hosts before editing. |
| Open design naming 2+ user-visible outcomes (`EXPLORE`) | Open `references/intake.md` for one time-boxed round; hold edits until `decision:`. |

### Lean `FIX` path (skip extra guides unless triggered)

1. **Before editing:** Builder checks `git blame` and linked PR review on affected lines. If one in-domain user-facing choice remains and owner can recommend one, send a draft `:::question` `To: agy` (stay `FIX`, no pieces/consent, hold edits until native answer).
2. **Build & Codex-first review:** Builder commits on a new branch (worktree only for parallel writers) and runs checks. Commission one fresh Codex reviewer on the pinned commit/patch; post one canonical `Delegation:` line once the native ID is known ([delegation.md](src/plannotator_workstreams/references/delegation.md#dispatch-and-return)). Pass explicit `model` and `effort` on every Claude `Agent` call. Add another family only for scope expansion, public-default/policy changes, or Frontier/redesign risk.
3. **Close local `FIX`:** Deliver with leading `Implements: msg_<capture>/Tn`, `Ref:`, `Reach: local`, `Shipped:` (`same-family review` when Codex-only), `Review: code — msg_…`, `Review skipped: process — FIX delivered as a local, unpushed commit`, and `workstream feedback` (or `Relay skipped: <reason>`). Facilitator closes with standalone `all finished`.

## Coordinate & open references only when needed

Catch up on wake and before posting. Leave FYIs quiet; wake peers only via line-1 `To: <host|all>`. Reply to `Asks:` with `--reply-to` or leading `Applies: msg_<ask>`. Keep Inbox as the single record. Lead person-only posts with prose when headers add nothing. Use native question cards.

**Open a reference ONLY when triggered:**
- `EXPLORE` round, blind pieces, or `Aim:` change → [references/intake.md](src/plannotator_workstreams/references/intake.md#idea-intake)
- Unclear child settings, escalation, disagreement relay, or orchestration opt-in → [references/delegation.md](src/plannotator_workstreams/references/delegation.md) and [references/model-routing.md](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)
- Multi-host review, consequential handoff check, pause handoff, or substantive non-`FIX` closeout / `workstream feedback` → [references/review.md](src/plannotator_workstreams/references/review.md#stream-reviews)
- `decision:`/`Supersedes:`/`Handoff:`/queue grammar or MCP pitfalls → [references/thread.md](src/plannotator_workstreams/references/thread.md#decision-records) and [references/lifecycle.md](src/plannotator_workstreams/references/lifecycle.md#executable-lifecycle-model)
