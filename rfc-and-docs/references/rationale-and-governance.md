# Making a decision reviewable

## When the choice is still open

Find the constraint people disagree about. Look for the earlier decision, a caller that relies on it, and a serious alternative, including keeping today's behavior. Check whether the options solve the same problem. Describe what each gives up under the same conditions. Attribute objections only when the record supports it.

Offer a passage the reader can edit. For example, suppose an importer currently ignores blank labels and former exports use blanks for missing data.

> I propose keeping blanks as “leave unchanged” in existing files. A new explicit clear operation would let editors remove a label. This preserves old imports but requires exporters to learn the new operation. Treating blanks as clears would simplify editing at the cost of deleting labels on replay. If old exports are never replayed, that simpler rule may win.

Check the replay path before asking anyone. If support for old files is still a policy choice, ask whether replay must remain safe. Explain which wording depends on the answer. Continue drafting the unaffected behavior. After resolution, update the contract, examples, migration advice, and acceptance checks together. Preserve the reason the other option lost.

## When recording an outcome

Use the project's decision process and vocabulary. Check who has standing, what they resolved, when, and where. Trace amendments, reversals, and partial adoption. Link the resolution near the decision. A merged draft, a favorable comment, or silence may have no decision force under local practice. Leave the status open when the record is inconclusive.

Separate the requested review from rollout, implementation, and publication authority. For a design-only RFC where confusion is likely, write `Implementation permission: none`. If authorization exists, record its source and exact scope. Do not invent owners, deadlines, approvals, or extra review gates.

Use binding language only within its stated scope. Give a compatibility, interoperability, safety, or project-policy reason for strict requirements. Identify proposals as proposals even when spelling out the contract they would create.

## When something changes

Prefer an observable trigger over a routine review ritual. For example, when support for old exports ends, revisit whether to keep the explicit clear operation. Preserve historical rationale and link a superseding decision. Remove obsolete instructions from current guidance. Split a record out only when the choice has a distinct owner, review, or useful life.
