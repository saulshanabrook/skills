# Checking a document against an implementation

## Start from a claim

Choose a promise whose failure would change a reader's decision. Pin the document and implementation revisions, relevant configuration, and version or release boundary. A proposal can differ from shipped behavior by design. For a draft, check its account of today and whether its proposed rules imply its examples.

Translate the claim into an input, preconditions, and an observable result. Derive the expected result from the applicable contract, an independent example, or a decision with known scope. Say when the expectation is a hypothesis. A test generated from the same mistaken premise can agree with the patch.

Trace the input through dispatch, defaults, conversion, and storage as applicable. Follow the result to the first caller that uses it. Check what a test actually observes, including anything a mock bypasses. Where safe and within scope, run the smallest distinguishing case and a control. Report commands and conditions precisely enough to repeat. Separate static inference, prior results, and fresh runs.

## Start again from the implementation

Set the document's outline aside. Read the changed entry points, their callers, and nearby alternatives. Look for a second route to the same result, such as a batch API beside a single operation, an old format, or a fallback used only on error. Check unchanged consumers of a changed default. Trace each reader-visible effect back to the applicable promise or procedure.

Explain the mapping. Which public operations correspond to which internal paths? Which versions, generated adapters, or external systems did you exclude? Check that two similarly named operations actually share the contract before calling a difference a defect.

## Example finding

> **A blank label survives direct entry but disappears on import.** In this hypothetical editor, saving an empty string clears the displayed label. Importing the same value leaves the old label visible. Both paths report success. The importer skips empty strings before calling the editor. A test for successful import misses the stale label.

If the accepted rule says both paths clear the label, the importer is suspect. If the guide explicitly promises only direct entry, the import path may deserve a warning. If nobody has settled what blank means on import, report the decision needed. Compare an absent field with an empty field before recommending a change.

## Optional private worksheet

For a large review, keep one short row per consequential difference. Record enough to avoid rechecking paths. Leave it out of reader documents unless requested.

| Reader's expectation and basis | Path, revision, limits | Observation or missing check | Consequence and next step |
| --- | --- | --- | --- |

Report the smallest supported finding first, with a precise source location. Distinguish wrong prose, a possible implementation defect, an omitted case, a deliberate abstraction, and insufficient evidence. If nothing conflicts, summarize the scope checked and residual gaps. Avoid edits that merely repeat internals.
