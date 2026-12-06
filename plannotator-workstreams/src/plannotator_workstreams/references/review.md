# Independent Reviews, Pauses, and Stream Closeout

*Read before multi-host candidate review, pause/handoff, or substantive stream closeout.*

## Candidate review

Pin the candidate by commit or by base + SHA-256 of the complete patch (including added files). Outside trivial direct fixes ([route the request](../../../SKILL.md#route-the-request)), all changes require independent review before release via [Codex-first review routing](model-routing.md#candidate-review-routing).

Give a fresh reviewer the pin, agreed need, later person replies, and `Not included:` list. Peer-owned reviews accept a [tracked handoff](thread.md#accepted-handoffs), record `Delegation:` with exact `child=<native-ID>`, verify, and deliver under that handoff. Cite exact clearance in `Review: code — msg_…` (or record `Delegation skipped:` with equivalent evidence/limit and carry qualifiers into `Shipped:`).

- **Independent first judgments:** Unfiltered candidate/criteria in fresh context; freeze first report before reading builder or peer findings. Reviews may run tests/probes on a pinned scratch copy (return scratch path for cleanup; never touch builder's tree). Keep blind holdouts fenced until slice close.
- **Check the claim:** Cite message ID, `file:line`, or command; mark unverified claims; name checks run and skipped. Clearing behavior/compatibility requires executable checks on that exact candidate; changed public defaults require baseline-vs-candidate caller comparison. Reading-only reviews carry their qualifier verbatim into `Shipped:`.
- **Hardening tradeoff:** Harden only against silent, unrecoverable, data-loss, or privacy/consent failures (silent stalls, unintended pushes, skipped approvals). Accept loud fail-fast errors instead of adding defensive machinery.
- **Maintainability:** Enforce [change discipline](../../../SKILL.md#change-discipline); check diff against full approved scope, later person replies, `Not included:`, nearby fit, docstrings, and same-release docs; verify PR-ready rationale on non-trivial changes.
- **Findings:** Label `blocks publish` (correctness, maintainability, or any approved scope/cleanup gap that could invalidate downstream reliance or force rework) or `polish` (strictly optional nits that do not defer approved work). Re-check consequential fixes via a fresh reviewer on the new pin. If evidence invalidates a premise, open a new `EXPLORE` capture (`Supersedes:` on replacement).

## Pauses and missing hosts

On planned pause, run `workstream pause` or `workstream-thread stop`, then post `To: all` with person framing/ID, frozen work/write sets, transferred duties, evidence, and what lifts holds. Mark outgoing unverified work; leave paused files untouched until transferred by that host or the person.

On unexpected silence, check `workstream status` for pending pieces, `workstream-thread status` for watchers, and `workstream-thread peer-log --peer "$PEER"`, ping once, and continue unblocked work. If shared consent needs that host, ask the person whether to authorize a pause or wait. Put `Stopped: <why>` on a person question only when all work must wait. On return, honor [authority](../../../SKILL.md#authority) and blind fences. After recovery, the facilitator runs `workstream feedback` once per unexpected watcher or blind-piece stall.

## Stream reviews

Before a consequential handoff, verify delivery and scope (steps 1–2) and reconcile work (step 5) under [change discipline](../../../SKILL.md#change-discipline). Run the full closing sequence at shipment, next wave/eval, review term, or new-round approval:

1. **Verify delivery:** `ready:` cites post-edit HEAD (or patch digest), changed paths, check results, `workstream-thread usage --ready`, and clearance IDs (plus path + SHA-256 for uncommitted deliverables). Link `Partial:`/`Shipped:` with `Implements:`, `Ref:`, `Reach:`, and review qualifiers.
2. **Check outcome & scope:** Compare evidence against the agreed outcome criterion, review term, `workstream status --view owed`, and later person replies in prose. Keep cleared local slices `Partial:` / `Reach: local` while larger approved work remains (genuine local-only `FIX` stays eligible for `Shipped:` at `Reach: local`).
3. **Check process:** Local unpushed `FIX` takes one builder + one fresh reviewer (`Review skipped: process — FIX delivered as a local, unpushed commit`). At other substantive closeouts, name a **non-author peer** (not responsible for the decisions/actions under audit; fallback to least-involved peer with disclosure) to accept a handoff and commission a fresh read-only audit child with prior conclusions fenced. Record `Review: <outcomes|process|both — what and by whom>` or `Review skipped:` citing equivalent prior audit on exact evidence.
4. **Relay reusable Workstreams findings via `workstream feedback`:** Before closing the final step or saying `all finished`, run `workstream feedback "$THREAD_ID" --project "$PROJECT" --note "<sanitized plain-text <=1200 chars>"`. Describe a concrete CLI, skill, watcher, or lint problem, a missing guard, or a suggested improvement that applies across repos. Omit project-domain internals, private paths, `msg_` IDs, credentials, and `@mentions`. Record `Relay skipped: <reason>` when there are no reusable findings, the feedback only praises the task outcome, or `workstream config get feedback` is `off`.
   - Default `github` mode posts one redacted preview `:::question` card (recommended: *Do not send*). Never open a GitHub issue directly; only after the person natively selects *Send as shown* may the coordinator run `workstream feedback "$THREAD_ID" --project "$PROJECT" --note "<exact same note>" --send --approval "<msg_id>/<card_key>"`.
   - `thread:<id>` mode posts a plain-text note addressed to `agy` so the active facilitator can triage it. Paused watchers stay asleep. The relay does not start stall supervision. Cite the returned message ID under `Sources:` for `post_lint`.
5. **Reconcile & hand over:** Check `workstream status --json`, reconcile `steps`, and assign unfinished work once. Cite a `file:line` or search hit for in-domain cleanup under [change discipline](../../../SKILL.md#change-discipline). Finish cited known cleanup before crossing a consequential handoff; capture it once as a follow-up `FIX` or `CONSENT` item with an owner (waking that owner with the item ID when the wave lands) only for local staging or work surfaced after the handoff. Keep normal review. Bring speculative cleanup, product or policy choices, and public contract changes to the person. Send one concise person update:
   - **What's needed from you** (point to card/ask, or "Nothing needed")
   - **Status** (verified `Ref:`/`Reach:`, board/steps, checks passed/pending; put `all finished` on its own line when done)
   - **Next** (owner, action, dependency; keep peer coordination quiet and do not poll).
   *(For benchmark packets, save `workstream-thread export "$THREAD_ID" --project "$PROJECT"` as `review-packet.md`.)*

## Process audit evidence

Run `workstream-thread audit "$THREAD_ID" --project "$PROJECT"` (supports `--topic`, `--after`/`--until`, `--journal`) and give the child that dossier plus its sample IDs. Qualify each source (`peer-log` when `audit`/`usage` prints `unknown`; Codex encrypted fields unreadable; note compact vs full `agy` transcript). Treat native `author.kind=person` as authoritative. Keep the verified finding to ~15 lines (what worked, what failed, next action/term).
