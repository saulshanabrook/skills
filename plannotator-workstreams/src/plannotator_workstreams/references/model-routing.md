# Choose a model and effort

*Read before dispatching a child or escalating.*

Honor person-specified model, effort, review, or spend limits. Report if unavailable and leave open. Workstreams leaves model and effort to Codex on every launch. Medium effort is guidance for the Codex coordinator. Only new Claude Code sessions get `sonnet` at medium effort. Antigravity defaults to `gemini-4-neon-high`.

## Route a task

Skip children for trivial fixes ([route the request](../../../SKILL.md#route-the-request)); pick the lowest defensible leaf:

| Leaf | When to use |
| --- | --- |
| **Mechanical** | Known mechanical op with inspectable result (manifest diff, exact-key match, scripted checks). |
| **Bounded** | Concrete check rejects wrong results/omissions without multi-component interactions (scoped edit + test, single-caller probe, checklist). |
| **Deep** | Concrete check exists, requiring interacting causes, conflicting evidence, or multiple hypotheses (cross-component bug, divergent replay). |
| **Frontier** | Important errors/omissions could pass concrete checks (open design, architectural/cross-domain review, ambiguous audit). |

- **Missing inputs:** Recover output, inputs, or acceptance check first (or ask the person via `agy` for a user choice).
- **Spend:** Run mechanical checks by script or Mechanical child before spending Frontier; justify moving above lowest leaf.
- **Escalation:** On first verified unresolved material failure, send failing input, observed result, and expected result to a fresh child one tier up (`Mechanical → Bounded → Deep → Frontier`). At Frontier, report unverified with the gap.
- **Oversized inputs:** Partition by repeatable key, retain source locations, and reconcile partitions before concluding.

## Candidate review routing

Explanatory docs, typos and version bumps: the owner reads the diff and CI runs. Instructions that change what agents do are behavior, even in Markdown. For behavior changes, commission one fresh Codex reviewer (record `same-family review` in `Shipped:` if Codex-only). Add Claude (or another family) when:
1. Diff touches delivery, stall nudges, consent, publishing or a new host, adds surface outside the proposal, or changes a public default/shared policy.
2. Architectural, cross-domain, or hard-to-test Frontier risk could change the finding.
3. Core mechanism is redesigned or a specific reviewer is requested.

Core multi-domain redesigns keep both non-author clearances. Follow [candidate review](review.md#candidate-review) handoff and pin rules.

## Starting choices by host

Route table pin 2026-12-14 (`post`/`piece` auto-stamp when omitted) requires a Neon-high Antigravity parent for Frontier `inherit`. Use the primary setting. Use a listed fallback only if the primary is unavailable, and record why in `Delegation:`. Report any proposed budget reduction explicitly and honor person-required settings.

| Leaf | Codex `spawn_agent` (`fork_turns="none"`, `model`, `reasoning_effort`) | Claude `Agent` (explicit `model` alias + `effort`) | Antigravity `invoke_subagent` (`tier`; no per-call effort) |
| --- | --- | --- | --- |
| Mechanical | `gpt-6-luna` high | `haiku` medium | `flash_lite` if offered, otherwise `flash` |
| Bounded | `gpt-6.2-sol` medium | `sonnet` medium | `flash` |
| Deep | `gpt-6.3-astra` high | `opus` high | `pro` |
| Frontier | `gpt-6.3-astra` xhigh | `fable` high | `inherit` (verified Neon-high parent only) |

### Codex
Documentation checked 2026-12-21. Fallbacks: Mechanical → `gpt-6.2-sol` medium. Bounded → `gpt-6.3-astra` medium. Deep → `gpt-6.2-sol` high. Frontier → `gpt-6.2-astra` high. If neither Astra setting is available for Frontier, use `gpt-6.2-sol` xhigh.

Default the coordinating root to `medium`. It handles Inbox and approvals, verifies and integrates returns, commissions independent review and owns publication. For bounded objectives spanning turns, use goal tools when available. Otherwise track progress in the thread. Honor the person's chosen settings throughout. Never reset a running root automatically.

For substantial coupled implementation or debugging, Codex assigns one fresh builder child exclusive write access to the agreed paths. This needs no separate delegation approval. Honor explicit delegation restrictions and host or capacity limits. Choose its model and effort by the task's leaf. Use `ultra` only with explicit delegation authority because it can delegate automatically.

Give Astra executable checks that can fail. Keep scripts first and noisy logs in children. The audit recognizes Codex `effort=max` above `xhigh` and below `ultra`. Effort labels do not imply equal budgets. On Cognition FrontierCode 2.0 at high, 6.3 Astra used 11.1k output tokens vs 24.5k for 6.2 Astra.

Reserve `gpt-6.3-astra` at `persistent` for explicit escalation in a fresh child on a scoped task with long, repeated build/test/fix cycles and an automated check that can falsify the result. Keep it out of coordinator sessions and unchecked design work. The audit treats this adaptive single-turn effort as incomparable with fixed efforts.

### Claude Code
Documentation checked 2026-12-23. Different-model children do not inherit parent effort; start Fable at `high` (`max` only with explicit request or measured reason). Fallbacks: Mechanical → `sonnet` medium. Bounded → `opus` medium. Deep → `sonnet` xhigh. Frontier → `opus` xhigh.

### Antigravity
Checked 2026-12-21 on Antigravity CLI 1.6.1. Use abstract tiers by default and request named child models such as Gemini Helium only when the person explicitly asks. Mechanical falls back to `flash` and Bounded to `pro`. Deep uses `pro`. Frontier uses `inherit` only with a verified `gemini-4-neon-high` coordinator.

### DeepSeek Harness (`dsh`)

Use `luminal/deepseek-slow` for the root and at most two concurrent fresh `subagent` children. Delegate only Mechanical or Bounded work. Use checks, counterexamples and disjoint edits. Escalate harder work to the relevant host. Report `model=luminal/deepseek-slow` and the child UUID without an effort field. DSH participates in consent and proposal rounds. Its reviews supplement required independent clearance. Never use a fork for independent work. Do not use agent teams, nested delegation or an alternate backend. Report unobserved usage as unknown.

### Never request
- Full-history fork (Codex or Claude) with model/effort overrides.
- Full Claude model ID instead of alias in `Agent`.
- Per-call effort on native Antigravity children.

*(Historical probes, benchmarks, and upgrade SOP live in `docs/rationale.md` and `docs/evidence.md`.)*
