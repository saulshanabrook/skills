---
name: plannotator-workstreams
description: Start, join, launch, resume, pause, or catch up on a shared Plannotator Inbox workstream across Codex, Claude Code, and Antigravity CLI (agy). Use when coordinating multiple local agent hosts, maintaining a workstream workspace, or reporting reusable process improvements to its owning thread.
---

# Share a workstream thread

**If you are a delegated child, stop here.** Work only on your coordinator's brief, write set, and access fences. Return evidence directly to that coordinator. Never join, subscribe, post, route intake, ask the person, consent, sign off, change Git remotes, commit, push, or open a PR.

Each workstream shares one named Inbox thread (`msg_…`) across local worktrees. Use a fresh session for a different audience and honor access fences.

## Join or resume

Set `PROJECT="$PWD"`, `THREAD_ID` (`msg_…`), and `HOST` (`codex`, `claude`, `agy`):

```sh
workstream-thread threads --project "$PROJECT"
workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"
case "$HOST" in codex|agy) workstream-thread start "$THREAD_ID" --host "$HOST" ;; esac
workstream-thread status "$THREAD_ID"
```

Codex and agy receive pushes via `start`; never also run `wait`. Claude’s plugin manages `wait`/`ack` (`session-managed`). Only plugin-free Claude runs manual `wait`/`ack`. Recover via thread-scoped `stop` + rejoin.

On a fresh join, run `workstream-thread catch-up` and post once via stdin with `--key` before any capture:

```sh
printf '%s\n' 'Hello: registered and subscribed' | workstream-thread post "$THREAD_ID" --host "$HOST" --key "hello-$THREAD_ID"
```

See [workspace commands](README.md#how-to-guides) for launch/recovery and [pause handoff](src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) when pausing.

## Authority

The person holds direction; hosts are peers. Children speak only through their coordinator (include the child limits above in every brief).

- **Antigravity (`agy`), Facilitator & Secretary:** intake, synthesis, light research, human-facing docs, person questions (`:::question`), and `steps`.
- **Codex, Builder & Sole Publisher:** implementation, debugging, verification, and sole push authority (other hosts commit only on isolated branches; PRs and [private artifacts](src/plannotator_workstreams/references/thread.md#private-artifacts) need person approval).
- **Claude Code, Proposal Drafter & Independent Reviewer:** shapes minimum proposals, owns `Not included:` cuts, and critiques candidates when review routing calls for it.

Agree on disjoint write sets before parallel edits.
- **In-domain / cross-domain:** Owner acts in domain; reversible cross-domain policy actions need first-line `To: <owner>` and revert on reasoned objection. Irreversible cross-domain actions need explicit owner yes (route unreachable owners to the person). New cross-domain assignments transfer only on explicit acceptance or an agreed handoff.
- **Shared policy:** Requires **explicit consent from every active, non-paused host** on the adopted proposal (silence, offline watchers, and review verdicts are not consent). Only a host itself or the person authorizes a pause.
- **Person's decision:** Verify from the native person reply; never record an agent post as person consent.

## Route the request

Route clear bugs, prescribed edits, and factual questions to their owner. Acknowledge in Inbox if work exceeds a minute. For other requests typed in a Codex or Claude pane, relay verbatim `To: agy` with a capture first. Place unindented `Tn:` captures after leading headers and before prose.
Include `— Need` in every capture.

| Request type | Action |
| --- | --- |
| Factual question or context | Reply directly (`ANSWER`) or acknowledge (`NOTE`). |
| Formatting, non-behavioral lint, doc typo | Owner runs tool + checks and reads diff (no child/worktree). |
| Bug or in-domain fix needing judgment (`FIX`) | Capture `T1: Title — Need → FIX` and follow the lean `FIX` path below. |
| Formed shared proposal (`CONSENT`) | Route to active hosts for explicit consent before editing. |
| Open design naming 2+ user-visible outcomes (`EXPLORE`) | Open `references/intake.md` for one time-boxed Proposal Forming round; hold edits until `decision:`. |

### Lean `FIX` path (self-contained — skip extra guides unless triggered)

1. **Before editing:** Builder reads `git blame` and linked PR review on affected lines. If one in-domain user-facing choice remains and the owner can recommend one, send a draft `:::question` `To: agy` (stay `FIX`, no pieces/consent, hold edits until native answer).
2. **Build & Codex-first review:** Builder commits on a new branch (use a worktree only with concurrent writers) and runs project checks. Commission one fresh Codex reviewer on the pinned commit/patch; emit one canonical `Delegation: leaf=<Mechanical|Bounded|Deep|Frontier> model=<id> effort=<level> child=<exact-native-ID>; reason=<why>` once the native child ID is known (if dispatch only returns a path or nickname, report it in prose first and post the canonical `Delegation:` line once the native ID is available; for `agy`, use `tier=<setting>`). Pass explicit `model` and `effort` on every Claude Code `Agent` call (Deep `opus` high, Frontier `fable` high). Add a second family only for scope expansion, public-default/policy changes, or Frontier/redesign risk.
3. **Close local `FIX`:** Put `Implements: msg_<capture>/Tn` in the leading headers of `Partial:` and `Shipped:` reports. Deliver with `Ref:`, `Reach: local`, `Shipped:` (include `same-family review` when Codex-only), `Review: code — msg_…`, `Review skipped: process — FIX delivered as a local, unpushed commit`, and `workstream feedback` (or `Relay skipped: <reason>` if no reusable findings or `feedback` is `off`). Put `all finished` on its own line in the facilitator closeout.

## Coordinate & open references only when needed

Catch up on wake and before posting. Leave FYIs quiet; wake peers only with first-line `To: <host|all>`. Reply to `Asks:` with `--reply-to` or leading `Applies: msg_<ask>`. Keep Inbox as the single record. Lead person-only posts with prose when headers are unnecessary. Use native question cards.
Post Markdown containing backticks via `<<'EOF'` or `--body-file` to prevent shell expansion.

**Open a reference file ONLY when taking that branch (routine `FIX` is self-contained above—skip all 6 guides unless a trigger below applies):**
- `EXPLORE` round, blind pieces, or `Aim:` change → [references/intake.md](src/plannotator_workstreams/references/intake.md#idea-intake)
- Unclear child settings, escalation, disagreement relay, or orchestration opt-in → [references/delegation.md](src/plannotator_workstreams/references/delegation.md) and [references/model-routing.md](src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)
- Multi-host review, pause handoff, or non-`FIX` substantive closeout / `workstream feedback` → [references/review.md](src/plannotator_workstreams/references/review.md#stream-reviews)
- `decision:`/`Supersedes:`/`Handoff:`/queue grammar or MCP pitfalls → [references/thread.md](src/plannotator_workstreams/references/thread.md#decision-records) and [references/lifecycle.md](src/plannotator_workstreams/references/lifecycle.md#executable-lifecycle-model)
