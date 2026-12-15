---
name: rfc-and-docs
description: Write from scratch, edit, or audit RFCs, ADRs, design docs, specifications, and technical documentation such as how-to guides and API references. Ground the work in project decisions, code, tests, and observed behavior. Use for collaborative design and checking docs against a diff. Exclude general copyediting, unrelated code review, and implementation.
---

# RFC & Technical Docs

Start with what a specific reader needs to do. What should they be able to predict, challenge, or decide? Use the questions here privately. Skip whatever cannot affect this task. Respect the requested output and any read-only boundary.

## Find the case that matters

Inspect the request, project conventions, and relevant evidence before asking for input. For a small correction, check the affected claim and examples, make the local edit, and stop. For a settled how-to, go straight to prerequisites, steps, observable results, and recovery from likely errors. Verify the procedure where possible.

When several changes interact, follow one concrete scenario through them. Who starts it, what crosses each boundary, and who first depends on the result? Change one condition. What breaks, for whom, and who pays for compatibility or migration? Use the same case to connect the explanation, trade-offs, and checks.

## Check what the evidence supports

Separate what happens today from what the project has agreed should happen, what you propose, and what remains open. Check the relevant version. Source shows possible paths, tests show what they assert, and a reproduction establishes behavior under its conditions. Trace accepted intent to the actual decision and check for successors. Discussion can explain a choice without settling it. Cite consequential claims where readers can check them. Keep conflicts visible.

For an audit, lead with the smallest counterexample and its consequence. Follow each material promise through the implementation to the first affected consumer. Independently start from the code or diff and look for omitted behavior, including sibling paths and changed defaults. State what each comparison covers. Check behavior against an independently justified expectation. Missing coverage alone establishes neither a contradiction nor which side needs fixing. Open [audit and verification](references/audit-and-verification.md) only for deeper comparisons, ambiguous mappings, or a private worksheet.

## Write what the reader needs

Keep the project's format when it works. Make a proposal stand alone, preserving the mechanism, interfaces, invariants, and compatibility paths even when replacing a messy draft. Explain the proposed experience before detailed rules. Mark uncertainties near their consequences. Keep internal working notes out of the deliverable.

If the design is unsettled, offer editable wording grounded in what you found. Compare viable choices on the same criteria, recommend one, and give the strongest objection and the assumption that would reverse your recommendation. Ask a focused question only when an unresolved choice materially changes the result and needs the user's judgment. Keep writing unaffected parts. Carry the answer through examples, constraints, migration, and checks.

For a decision, distinguish who can settle it, what was agreed, and what work is authorized. Document acceptance alone grants no permission to implement. Open [rationale and governance](references/rationale-and-governance.md) only for contested choices, decision history, or unclear authority.

Use a template only when a starting structure helps. Adapt the [RFC](templates/rfc.md) for a proposal or the [ADR](templates/adr.md) for one durable choice. Open the [implementation brief](templates/implementation-brief.md) only for an explicitly authorized handoff. Consult the [source pack](references/source-pack.md) only for questions about writing methods or their evidence.

## Check the result

Use the finished text alone to predict the changed case or perform the task. Compare with evidence or the proposed contract. Repair any missing premise. Invite reader feedback when useful, without requiring a quiz. For a lasting commitment, identify the event that should trigger revision, contraction, or retirement. Deliver the requested artifact or findings and briefly distinguish checks run from remaining uncertainty.
