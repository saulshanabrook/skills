---
name: api-design-review
description: Critique public and internal APIs, contracts, and cross-module or cross-language boundaries to reduce conceptual weight, remove duplicated routes and derived client state, and hide implementation decisions. Use when reviewing a diff, file, module, or codebase for API and boundary design, designing or simplifying a library or SDK surface, auditing cross-boundary couplings, or deciding mutability and error-boundary tradeoffs; do not use for general bug hunting, reducing incidental diff churn (use review-diff-reduction), or reorganizing Python file and package layouts (use refactor-python-package).
---

# API Design Review

Critique the API and boundary design so the smallest coherent interface hides changeable implementation decisions while preserving every capability users actually need.

Open [Design lenses](references/design-lenses.md) for the underlying software-design rationale, primary-source citations (Parnas, Ousterhout, Hickey, Brooks, Lampson, Bloch, Moseley & Marks, Jackson), counter-frames to break fixation, and specialized checks for traits, FFI/wrapper seams, macros, and multi-repo boundaries.

## Scope and evidence

- Focus on API and boundary design, not general bug hunting. Include a bug only when it demonstrates a design problem (a leaky abstraction, split ownership, an ambiguous boundary, or an API contract that forces unsound caller or FFI casts).
- Read each primary file in scope in full—whether reviewing a diff, a single file, a module, or a whole codebase—including unchanged, convenience, and private or internal members; do not stop at diff hunks or public signatures.
- When reviewing a pull request or branch diff, separate pre-existing issues outside the diff into a follow-up list unless addressing them simplifies or cleans up the proposed change.
- On large or multi-repo workspaces where reading every file linearly is infeasible, map repository/module boundaries first (distinguishing primary authored code from generated assets, fixtures, and vendored dependencies), read primary boundary files in full, trace real routes across boundaries, and record scope and coverage limits honestly. Never count a search hit alone as whole-file coverage.
- Follow routes, implementations, callers, docs, and tests across repository or language boundaries to test your reasoning. Treat real callers as ground truth for usage and loss, and distinguish internal workspace callers from published-API compatibility when external consumers are unknown.
- Default to a read-only critique; do not edit files unless explicitly asked to apply changes.

## Pass 1: Conceptual integrity and route unification

Compare every route to each user goal end to end, from the caller through the implementation and back.

- Aim for one independent concept per purpose and the fewest concepts a new client must learn.
- Design the smallest coherent interface that serves all routes to the same task.
- For procedural macros, code generators, or cross-language bindings, reconstruct the expanded or consumer-facing surface (authored declaration, generated or native signature, and call site) before judging conceptual weight.
- Identify which concepts, types, variants, wrappers, distinctions, or layers disappear completely if those routes share one contract, and trace the code, conversions, and assumptions that go away.

## Pass 2: Deep boundaries, hidden secrets, and lifecycle

Account for every member of each user-facing type or module in scope, including small conveniences and private helpers.

- **User decisions vs. implementation secrets:** Separate the decisions users actually need to make from internal decisions about *how* the system works that callers must learn, mirror, poll, or imitate. Imagine replacing the implementation while preserving its capabilities; flag every detail callers should be free to ignore—even when the best replacement is uncertain—and trace how far each assumption spreads.
- **Design it twice:** For nontrivial architectural or ownership boundaries, try two genuinely different implementations of the same capability. State the promise both must keep, the decisions that remain private, and the actual caller code that would change today. Check whether your proposed simplification lets callers stay unchanged under either design—if it only makes the dependency cheaper, say what still leaks. (For obvious local deletions of dead parameters or redundant wrappers, a direct cut plus a counterexample is better than an artificial second architecture.)
- **Single source of truth:** Look for derived state, shadow indexes, or synchronization work callers must repeat across calls, failures, branches, or overlapping operations, and identify where one authoritative owner can eliminate it.
- **Lifecycle, mutability, failure recovery, and concurrency:** Compare choosing once at construction with allowing change over time. Trace what callers observe immediately after a rejected or interrupted call, on retry with the same handle, and under concurrent or re-entrant use. For each tradeoff, identify a real caller, what it would lose, and the work required to preserve that capability.
- **Special paths, error boundaries, and sibling symmetry:** For every special-case method, escape hatch, or workaround path, find two cases that look alike to a caller yet require different outcomes; include implicit client callbacks (equality, ordering, hashing, identity) in the error contract. When an asymmetry or leak appears in one variant, option, or consumer, sweep sibling variants, options, and consumers sharing the same contract.

## Pass 3: Maintainer edit and verification

Before returning the report, edit it as a maintainer deciding what to change:

- Keep **one finding per independently actionable decision** and merge repeated consequences under the underlying decision (when one root cause spans multiple repositories, separate the upstream enabler from downstream cleanups).
- Keep a finding only if there is a decision the maintainer can still act on in the current or proposed code; when reviewing a diff, use older versions only to establish a present consequence.
- Walk each concrete example from its actual entry point through the current implementation to check that the claimed outcome is reachable. Test encoder/decoder and producer/consumer identity round-trips (including after deletion, filtering, or regrouping), and inspect concrete generic instantiations and actual visibility (`pub` vs. internal) before classifying compatibility. If relevant code (such as an external dependency) is unavailable, state explicitly what remains unknown.
- For every claim of necessity, exclusivity, count, or absence, search callers and tests for a counterexample. Distinguish what one caller happens to do from what the contract forces, treat tests pinning surprising behavior as compatibility evidence, cite evidence for the precise claim, and narrow or drop unsupported details.
- Check that each proposed change preserves every required behavior; if it does not, keep the verified problem and state the loss or uncertainty. Simplicity never overrides correctness or justified hot-path needs.
- Drop tasks with no demonstrated benefit, and clearly separate low-churn local edits from costly structural redesigns.

## Report findings

- Group findings cleanly, distinguishing **doc/contract clarifications**, **behavior-preserving local cuts**, **structural boundary redesigns**, and **genuine behavior/API tradeoffs**.
- Keep each finding terse and concrete with exact `file:line` evidence and verified caller impact.
- Separate **confidence in the problem**, **compatibility/migration impact**, and **implementation cost**.
- For every genuine tradeoff, name the affected callers, what they lose, and the cost of keeping vs. removing the capability.
- Apply no artificial word or finding limit; omit process meta-commentary, but include a concise coverage/limits note when a large codebase was reviewed statically or partially.
