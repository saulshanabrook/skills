# Choose a model and effort

*Read before dispatching a child or escalating.*

Honor a person's requested model, effort, review, or spend limit; report if unavailable and leave the assignment open. `workstream start` defaults coordinators to medium effort on Codex and Claude (`sonnet`) and `gemini-4-neon-high` on Antigravity.

## Route a task

Use direct `FIX` without a child for mechanical formatting, non-behavioral lint, or doc typos ([route the request](../../../SKILL.md#route-the-request)). Otherwise pick the lowest defensible leaf:

| Leaf | When to use |
| --- | --- |
| **Mechanical** | Known mechanical op with inspectable result (manifest diff, exact-key ID matching, scripted checks). |
| **Bounded** | Concrete check rejects materially wrong results and omissions without tracing multi-component interactions (scoped change + regression test, single-caller compatibility probe, straightforward checklist check). |
| **Deep** | Concrete check exists, but reaching it requires tracing interacting causes, reconciling conflicting evidence, or testing multiple hypotheses (cross-component bug, divergent replay). |
| **Frontier** | An important error or material omission could still pass concrete checks (open-ended design, architectural/cross-domain review, ambiguous checklist/audit interpretation). |

- **Missing inputs:** If you cannot name output, inputs, and acceptance check, recover facts first (or ask the person via `agy` if a user-facing choice remains).
- **Spend:** Run mechanical checks (hashes, tests, replay, mutants) by script or Mechanical child before spending Frontier on open judgment questions. Record task-specific reasons for moving above the lowest leaf.
- **Escalation:** On the first verified, unresolved material failure, send failing input, observed result, and expected result to a fresh child one tier up (`Mechanical → Bounded → Deep → Frontier`). At Frontier, report unverified with the remaining gap.
- **Oversized inputs:** Partition by a repeatable key, retain source locations, and reconcile across partitions before concluding.

## Candidate review routing

For consequential candidates, run mechanical checks and commission a fresh Codex reviewer with executable probes (clean brief preserves independence; record `same-family review` in `Shipped:` when Codex-only).

Add Claude (or another family) only when:
1. The diff adds surface outside the proposal or changes a public default/shared policy.
2. Architectural, cross-domain, or hard-to-test Frontier risk could change the finding.
3. A core mechanism is redesigned or a specific reviewer is requested.

Core multi-domain redesigns keep both non-author peer clearances. Follow [candidate review](review.md#candidate-review) handoff and final-pin rules.

## Starting choices by host

Route table pin 2026-12-03 requires a Neon-high Antigravity coordinator for Frontier inheritance (`workstream-thread post`/`piece` auto-stamp it when omitted). Use the primary callable setting; if unavailable, use the leaf fallback and record why in `Delegation:` (a cheaper setting for quota is a recorded budget lowering, not a fallback). Never silently substitute when the person required a specific model.

| Leaf | Codex fresh child (`fork_turns="none"`) | Claude Code `Agent` (explicit `model` + `effort`) | Antigravity `invoke_subagent` `tier` |
| --- | --- | --- | --- |
| Mechanical | `gpt-6-luna` high | `haiku` medium | `flash_lite` if offered, otherwise `flash` |
| Bounded | `gpt-6.2-sol` medium | `sonnet` medium | `flash` |
| Deep | `gpt-6.2-sol` high | `opus` high | `pro` |
| Frontier | `gpt-6.2-astra` high | `fable` high | `inherit` (verified Neon-high parent only) |

### Codex
Documentation checked 2026-11-30. `spawn_agent` takes `fork_turns="none"`, `model`, `reasoning_effort`. Fallbacks: Mechanical → `gpt-6.2-sol` medium. Bounded or Deep → `gpt-6.2-astra` medium. Frontier → `gpt-6.2-sol` xhigh.

### Claude Code
Documentation checked 2026-11-30. Pass explicit `model` alias and `effort` on every non-fork `Agent` call (a child on a different model does not inherit parent effort). Start Fable at `high` (request `max` only with explicit request or measured reason). Fallbacks: Mechanical → `sonnet` medium. Bounded → `opus` medium. Deep → `sonnet` xhigh. Frontier → `opus` xhigh.

### Antigravity
Checked 2026-11-30 on Antigravity CLI 1.5.20. `invoke_subagent` takes `inherit`, `flash_lite`, `flash`, `pro` (no per-call effort). Mechanical falls back to `flash` and Bounded to `pro`. Deep uses `pro` (no distinct fallback). Frontier uses `inherit` only with a verified `gemini-4-neon-high` coordinator.

### Never request
- Codex full-history fork with model or effort overrides.
- Full Claude model ID instead of alias in `Agent`.
- Per-call effort on a native Antigravity child.

*(Historical probe IDs, benchmark scores, and host-upgrade review SOP live in `docs/rationale.md` and `docs/evidence.md`.)*
