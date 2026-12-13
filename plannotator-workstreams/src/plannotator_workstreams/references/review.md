# Independent Reviews, Pauses, and Stream Closeout

*Read before multi-host candidate review, pause/handoff, or substantive stream closeout.*
*Loop: **Evidence (Falsification & Handback)** — checks claims against Decision Record fields (`Outcome criterion`, `Abandon threshold`, `Review term`, `Stage`) and enforces [change discipline](../../../SKILL.md#change-discipline).*

## Candidate review

Pin the candidate by commit or base + SHA-256 of the complete patch (including added files). Outside trivial fixes ([route the request](../../../SKILL.md#route-the-request)), all changes need independent review before release via [Codex-first review routing](model-routing.md#candidate-review-routing).

Brief a fresh reviewer on pin, agreed need, later person replies, and `Not included:`. Peer-owned reviews accept a [tracked handoff](thread.md#accepted-handoffs), follow [dispatch and return](delegation.md#dispatch-and-return), verify, and deliver under that handoff. Cite clearance in `Review: code — msg_…` (carry `Delegation skipped:` or reading-only qualifiers into `Shipped:`).

- **Independent first judgments:** Fresh context, frozen before reading builder/peer findings ([preserve evidence](delegation.md#preserve-the-childs-evidence)). Probes run on a pinned scratch copy (return path for cleanup; never touch builder's tree). Fence blind holdouts until slice close.
- **Check the claim:** Cite msg ID, `file:line`, or command; mark unverified claims; list checks run/skipped. Behavior/compatibility clearance needs executable checks on that exact pin; changed public defaults need baseline-vs-candidate caller comparison.
- **Hardening & maintainability:** Harden only against silent, unrecoverable, data-loss, or privacy/consent failures; accept loud fail-fast errors. Enforce [change discipline](../../../SKILL.md#change-discipline); check diff against full approved scope, later person replies, `Not included:`, nearby fit, docstrings, same-release docs, and PR rationale. When trimming agent guidance, compare the before-and-after protocol clauses and verify that removed rules still have a clear owner and entry point.
- **Replacement review:** Apply [change discipline](../../../SKILL.md#change-discipline) stage. In local structuring, mark crashes, data loss, wrong representative-path results, unreproducible checks, misleading claims, and unapproved surviving live implementations as `blocks publish`; cite displaced entry point and caller. **A green parity test can still run the old implementation. Check the new path directly.** Report incidental edge failures as old-vs-new notes if structure holds. In refining, also block on reproducible edge-case and public compatibility regressions.
- **Reassess & hand back:** On repeated edge-class findings, bloat, or adapter friction contradicting the plan, recheck structure before patching (revise in-domain inside agreed scope; reopen `EXPLORE` if consented constraints/threshold break). **Bring an API obstacle to the person before keeping an adapter. Escalate ownership or compatibility choices when the person needs to decide.**
- **Findings:** Use `blocks publish` (correctness, maintainability, or approved scope/cleanup gap risking reliance or rework) or `polish` (optional nits never deferring approved work). Route non-blocking operational or behavior trade-offs to the person via `agy` in a [card or handover](thread.md#person-cards), especially when they invited questions. Keep independent authorized work moving while optional questions are open. Re-check consequential fixes via a fresh reviewer on the new pin. Invalidated premises reopen `EXPLORE` (`Supersedes:`).

## Pauses and missing hosts

On planned pause, run `workstream pause` or `workstream-thread stop`, then post `To: all` with person framing/ID, frozen write sets, transferred duties, evidence, and lift conditions. Mark unverified work; leave paused files untouched until transferred by that host or person.

On unexpected silence, check `workstream status`, `workstream-thread status`, and `workstream-thread peer-log --peer "$PEER"`, ping once, and continue unblocked work. If shared consent needs that host, ask the person whether to authorize a pause or wait. Use `Stopped: <why>` only when all work waits. On return, honor [authority](../../../SKILL.md#authority) and blind fences. After recovery, facilitator runs `workstream feedback` once per unexpected watcher or blind-piece stall.

## Stream reviews

Before a consequential handoff, verify delivery and scope (steps 1–2) and reconcile unfinished work (step 5, without sending a person update for internal pins) under [change discipline](../../../SKILL.md#change-discipline). Run all 5 steps at shipment, next wave/eval, review term, or new-round approval:

1. **Verify delivery:** `ready:` cites post-edit HEAD (or patch digest), changed paths, check results and test scope (full suite or named subset), `workstream-thread usage --ready`, and clearances (plus path + SHA-256 for uncommitted deliverables). Report child usage only from `workstream-thread usage` or `audit` output at its stated scope, preserving `unknown` and `incomplete` and leaving unmetered children unverified even when delegation matches. Link `Partial:`/`Shipped:` per [decision records](thread.md#decision-records).
2. **Check outcome & scope:** Compare evidence against `Outcome criterion`, `Review term`, `workstream status --json` (`owed` unapplied answers), and later person replies. Keep cleared local slices `Partial:` / `Reach: local` while larger approved work remains (local-only `FIX` stays eligible for `Shipped:` at `Reach: local`).
3. **Check process:** Local unpushed `FIX` uses `SKILL.md`'s Lean `FIX` exception. Elsewhere, a **non-author peer** (fallback: least-involved peer, disclosed) accepts a handoff and commissions a fresh read-only audit child with prior conclusions fenced. Record `Review: <outcomes|process|both — what and by whom>` or `Review skipped:` citing equivalent prior audit.
4. **Relay reusable findings (`workstream feedback`):** Before closing the final step or saying `all finished`, run `workstream feedback "$THREAD_ID" --project "$PROJECT" --note "<sanitized plain-text <=1200 chars>"` for reusable CLI, skill, watcher, lint, or workflow improvements (separate from verbatim internal relays). Omit project internals, private paths, `msg_` IDs, credentials, and `@mentions`. Record `Relay skipped: <reason>` if none apply, feedback only praises the outcome, or `workstream config get feedback` is `off`.
   - Default `github` mode posts one redacted preview `:::question` card (recommended: *Do not send*). Never open a GitHub issue directly; only after the person natively selects *Send as shown* run `workstream feedback "$THREAD_ID" --project "$PROJECT" --note "<exact same note>" --send --approval "<msg_id>/<card_key>"`.
   - `thread:<id>` mode posts plain text `To: agy` (paused watchers stay asleep; no stall supervision). Cite returned message ID under `Sources:` for `post_lint`.
5. **Reconcile & hand over:** Check `workstream status --json`, reconcile `steps`, assign unfinished work once. Cite `file:line`/hit for in-domain cleanup. Finish cited known cleanup before a consequential handoff; capture follow-up `FIX`/`CONSENT` with an owner (waking them when the wave lands) only for local staging or post-handoff findings. Escalate speculative cleanup, product/policy choices, and public contract changes to the person. Send one plain-language person update per `SKILL.md`:
   - **Status** (verified `Ref:`/`Reach:`, board/steps, checks; standalone `all finished` when done)
   - **What's needed from you** (card/ask, or "Nothing needed")
   - **Next** (owner, action, dependency; quiet peers, no polling).
   *(Benchmark packets: save `workstream-thread export "$THREAD_ID" --metadata --project "$PROJECT"` as `review-packet.md`.)*

## Process audit evidence

Run `workstream-thread audit "$THREAD_ID" --project "$PROJECT"` (see `--help` for scope flags) and pass dossier + sample IDs. With `--journal messages.jsonl` (or `PREFIX-messages.jsonl`), audit reads the sibling `questions.jsonl` (`PREFIX-questions.jsonl`) cut off at `--until MSG_ID`; missing evidence leaves `question_count` null. Qualify sources (`peer-log` when `audit`/`usage` prints `unknown`; encrypted Codex fields unreadable; compact vs. full `agy` transcript). Native `author.kind=person` is authoritative. Keep findings ~15 lines (worked, failed, next action/term).
