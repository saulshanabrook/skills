# Domains, Consent, and Idea Intake

*Read when shaping an open design or changing the shared aim.*

## Domains, consent, and clear ownership

Follow [authority](../../../SKILL.md#authority). Before parallel edits, agree on acceptance checks; use isolated worktrees only for parallel writers or rollback isolation.

Agree on the shared aim in the owning thread. Test objections to proposed changes against that aim. Follow [change discipline](../../../SKILL.md#change-discipline) for the person’s decision, record consent and a review date, and update mirrored overviews in that release. A reasoned objection names a concrete risk to the shared aim. Integrate it in step 5 below. Preferences inform without blocking.

## Idea intake

[Route each request](../../../SKILL.md#route-the-request) by need. Explain what keeps two or more user-visible outcomes viable. Hold edits for that choice until a decision is posted. Continue read-only inspection, probes and independent fixes.

The first host to describe the need in Inbox owns intake and offers synthesis to active `agy`. Combine duplicate requests. If the route changes, explain why and let the person settle disputes. Serialize design rounds that share a decision, write set or reviewer. Track agreed multi-step work on `steps` (compact completed steps before 12).

## One time-boxed round

1. **Driver.** 1–2 sentences: need, affected users, constraints, non-goals, contributors, synthesis owner. Leave the solution open.
2. **Dimensions.** Questions a proposal must answer; invite peers `To: all` (for visuals, name reader's task).
3. **Open discussion.** Hosts add different perspectives (Codex: feasibility/cost; Claude: alternatives/critique; `agy`: user clarity) as replies to the Driver, and may read each other's. State your own view and evidence before agreeing. Test the riskiest assumption; for shared abstractions, list affected/excluded siblings, trace a caller, and justify added surface over reuse. Save primary outside-research texts and a source index in [private storage](thread.md#private-artifacts).

   Each contributor addresses the synthesis owner (`To: <host>`), who checks the roster before synthesizing.

4. **Shape.** Claude proposes the smallest solution covering each dimension and explains exclusions. Cut extra modes and wrappers when the core meets approved outcomes. Prefer a fitting locked library when it cuts maintained code without breaking contracts. Finish approved deliverables and cleanup before consequential handoffs even if work was split up. Diagnose live legacy paths before reopening design over unexpected size.
5. **Consent and choice.** Collect reasoned objections first. Explain how you addressed each, for example by amending the proposal, shortening the review term or measuring the concern. Seek [explicit consent from every active, non-paused host](../../../SKILL.md#authority) to the revised proposal. If public surface, dependencies or real user-facing trade-offs warrant a person decision, obtain unanimous host consent first. Then follow the [person card protocol](thread.md#person-cards) via `:::question` with one concrete form per choice and a [caller story and side-by-side comparison](thread.md#high-signal-thread-hygiene). Otherwise settle by host consent. Before editing, announce the decision in prose [on the main thread](thread.md#decisions-and-answers). Include the owner, acceptance checks, [stage and displaced paths](../../../SKILL.md#change-discipline), expected outcome, when to abandon the change and when to review it.
