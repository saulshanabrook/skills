# Choose a model and effort

*Read at session start, before child dispatch, and on escalation.*

Honor a person's specified model, effort and review requirements. For “strongest model,” use the host's Frontier setting when its capability is established. Report the limit if the host cannot verify that choice. If they also request maximum effort, use the highest effort the current host offers for that model. If a required setting is unavailable, report the limitation and leave that assignment open. For other assignments, choose the child's starting settings from the task. The coordinator remains responsible for checking the returned evidence. `workstream start` requests medium effort on Codex (local model) and Claude Code (`sonnet`). For Antigravity, the launcher selects the plain `gemini-4-neon-high` coordinator model, whose ID includes its effort. [Launcher](../workspace.py)

## Route a task

First establish who owns the request and whether it needs delegation. When a prescribed edit meets the direct `FIX` row, the owner makes and checks it directly. Use these questions only when choosing a model. [Authority](../../../SKILL.md#authority) · [Route the request](../../../SKILL.md#route-the-request)

1. **Can you name the output, the material to inspect and what would count as an acceptable result?** Yes → 2. No → recover the missing facts from the request, source material or prior decision. Resolve technical choices the person explicitly delegated within scope. If the evidence leaves a material user-facing or hard-to-undo choice reserved to the person, ask through the question steward before dispatch. Then restart at 1. A judgment can have a clear purpose even when its correctness is hard to check. [Request routing](../../../SKILL.md#route-the-request)
2. **Is this a known mechanical operation with an inspectable result?** Yes → **Mechanical**. Comparing two manifests by identifier is mechanical. No → 3. Split out factual collection before a judgment only if the coordinator can state a repeatable rule for which inputs and fields to collect and the result materially helps the judgment. If deciding what matters is itself the task, keep that decision with the child making the judgment.
3. **Could a concrete check reject a materially wrong result for this particular assignment, including a material omission?** Yes → 4. No → **Frontier**. For Yes, identify the specific wrong outcome, the check you can apply, and what observation would reject that outcome. If an important error could still pass as “all good,” choose Frontier.

   - A passing suite exercises a one-file refactor only on the behavior its assertions cover. If the assignment is to find behavioral regressions, an unexamined behavior change can survive every assertion. Choose Frontier unless a separate check covers that risk. The same reasoning applies to a cross-component ownership decision that individual component tests cannot settle.
   - To check a change against a free-text checklist, account for every supplied item, record its disposition and verify the cited evidence for each. A missing item or unsupported disposition fails the check. If this check can reject the material errors, continue to question 4. Straightforward matching is Bounded. Reconciling conflicting evidence can be Deep. If two plausible readings of an item would change the verdict and both pass this check, the remaining interpretation needs Frontier judgment, subject to question 1.
   - When auditing a thread against native logs, checking citations can expose a false reported claim. It cannot reveal an omitted material finding. If an independent list defines the required events, reconcile each one against both sources, including its disposition. If a missing event or unsupported disposition would fail that check, continue to question 4. If a material omission can still pass, choose Frontier.

4. **Does getting to that check require tracing interacting causes, reconciling conflicting evidence or testing multiple plausible explanations?** Yes → **Deep**. No → **Bounded**. A reproducible failure across several components can justify Deep on the first pass. A scoped change with a decisive regression test can start Bounded.

Apply the same tree to design, candidate review and process audit. Start with the smallest brief that covers the material risks, then route it by the available checks. A designer comparing two layouts can start **Bounded** when a named reader task and a check, such as fitting every required field at the target width, distinguish the viable layouts. A reviewer reproducing one compatibility case against an agreed caller can also start **Bounded**. A process auditor matching a fixed list of message IDs to events by exact key starts **Mechanical**. Investigating divergent histories that can be reconciled by replay starts **Deep**. An open-ended design, review or audit where a material omission could pass its checks starts **Frontier**. Record the task-specific reason for moving above the lowest defensible leaf.

**Spend.** Treat a person's stated usage limit as a requirement, like a model they name. Prioritize the host’s highest tier for open-ended design. Before dispatching a review, run its mechanical checks (patch hash, apply, tests, replay of saved runs, planted mutants) with scripts or a Mechanical child, then give a higher tier only the judgment questions those checks leave open. Recheck a small delta directly. A mechanical fix such as a formatter or an autofix needs no child: the coordinator runs the tool and reads the diff.

Run the acceptance check. On the first verified material failure that remains unresolved, give the failing input, observed result, expected result and remaining question to a fresh child at the next level (Mechanical → Bounded → Deep → Frontier). Advance again only if the fresh child at the higher level also returns a verified material failure that remains unresolved. At Frontier, report the unresolved result as unverified with the remaining evidence gap. If the check itself cannot distinguish the material alternatives, revisit question 3 immediately.

When the material exceeds the active context window, partition it by a repeatable key and retain source locations. Reconcile the merged results against the full input. For the ten most frequent build failures, use the same failure key throughout, count every key in every partition, sum counts globally, then select the top ten. Grouping free-text errors by an inferred root cause is a separate judgment. Where evidence crosses partitions, inspect the relevant sources together before accepting a conclusion.

## Candidate review routing

For a consequential candidate, run mechanical checks and commission a fresh Codex reviewer to look for material defects and omissions with executable probes. A clean brief keeps a fresh Codex review independent when Codex built the diff. Record `same-family review` in the delivery when no second family reviewed it. Keep a named reviewer requirement.

Add Claude or another model family for one of three reasons:

1. The diff adds surface outside the proposal or changes a public default or shared policy.
2. Architectural, cross-domain or hard-to-test Frontier risk could change the finding.
3. A core mechanism is being redesigned or a specific reviewer is requested.

Keep both non-author peer clearances for a core redesign that replaces a mechanism or changes how several domains work together. If that gate has two active hosts, review each other's candidate and disclose missing requested coverage. Report the reason for adding a family and the evidence actually supplied. Follow the [candidate review](review.md#candidate-review) handoff and final-pin rules.

## Starting choices by host

Dispatch children through the coordinator’s native delegation tool. These are provisional choices for all four leaves. Check the actual account inventory and native controls. Use the primary setting when callable. If it is unavailable, use the leaf’s callable fallback on the same surface, within the assignment’s limits. A fallback is an availability substitute: it keeps the leaf’s capability as far as the surface allows, may cost more, and the `Delegation:` record names it and why. A cheaper, weaker setting chosen to save quota is a recorded budget lowering with its own reason, not a fallback. If the person required the unavailable setting, leave the assignment open unless they authorize the substitution. Report the substitution. If neither setting is usable, record the missing capability and leave the assignment open. Route table pin 2026-12-03 requires a Neon-high Antigravity coordinator for Frontier inheritance. The 2026-12-02 pin keeps the prior Antigravity rows and the Codex Frontier high setting. `workstream-thread post` and `workstream-thread piece` record the current pin for canonical `Delegation:` lines that omit it. A dispatch with `route-table=2026-11-30` keeps that earlier table. Without a recognized recorded pin, audit reports the policy as unverified. The dated dispatch notes below identify when each host’s documentation was checked, which is separate from the table pin. The rationale for each leaf identifies what the evaluations actually measured.

| Leaf | Codex fresh child | Claude Code non-fork child | Antigravity native child tier |
|---|---|---|---|
| Mechanical | `gpt-6-luna` high | `haiku` medium | `flash_lite` if offered, otherwise `flash` |
| Bounded | `gpt-6.2-sol` medium | `sonnet` medium | `flash` |
| Deep | `gpt-6.2-sol` high | `opus` high | `pro` |
| Frontier | `gpt-6.2-astra` high | `fable` high | `inherit` (verified Neon-high parent only) |

### Codex

Documentation checked 2026-11-30.

- **Dispatch.** In the locally observed CLI 0.172.0 tool description, `spawn_agent` takes `fork_turns="none"`, `model` and `reasoning_effort` for a fresh brief. Check the live tool schema for available models and effort levels, including Luna’s. The public docs cover the CLI’s `/model` picker and the agent TOML key `model_reasoning_effort`. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Models and context windows](https://learn.chatgpt.com/docs/models)
- **Luna effort.** The general guide illustrates low for field extraction. The subagent guide starts an explicitly selected Luna child at high. [Model selection](https://learn.chatgpt.com/docs/model-selection) · [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- **Fallbacks.** Mechanical → `gpt-6.2-sol` medium. Bounded or Deep → `gpt-6.2-astra` medium. Frontier → `gpt-6.2-sol` xhigh.

### Claude Code

Documentation checked 2026-11-30.

- **Dispatch.** Check `/model` for availability and alias resolution. Explicitly set a callable `model` alias and `effort` on every non-fork `Agent` dispatch. For Deep use `model="opus", effort="high"`. For Frontier use `model="fable", effort="high"` or, if Fable is unavailable, `model="opus", effort="xhigh"`. Per-call `effort` is available from v2.1.292. On earlier clients use a supported subagent `effort` field to set effort explicitly. `CLAUDE_CODE_EFFORT_LEVEL` overrides both. A child on a different model does not inherit the parent’s session effort. [Subagent controls](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level)
- **Availability.** For Haiku 5.5 use v2.1.293+, Sonnet 5.5 v2.1.284+, Opus 5.5 v2.1.280+ and Fable 5.2 v2.1.321+. Where Fable bills to usage credits, `claude -p` and Agent SDK apps without the prompt can incur those charges without asking. [Versions, aliases and credits](https://code.claude.com/docs/en/model-config)
- **Fallbacks.** Mechanical → `sonnet` medium. Bounded → `opus` medium. Deep → `sonnet` xhigh. Frontier → `opus` xhigh.
- **Fable effort.** Start Fable at high. Request max only on an explicit request or with a measured reason: on FrontierCode 2.0, Fable max scored 48.2% against 50.2% at xhigh for about three times the cost.

### Antigravity

Checked 2026-11-30 on Antigravity CLI 1.5.20.

- **Dispatch.** The live `invoke_subagent` schema accepted `inherit`, `flash_lite`, `flash` and `pro`. It exposed no per-call effort control. Check the live schema before dispatch. A single child uses normal delegation permissions. Gated orchestration still requires the applicable authorization. [Custom subagents](https://antigravity.google/docs/subagents) · [Orchestration permissions](delegation.md#gated-orchestration-authorization)
- **Observed resolution.** With the plain `gemini-4-neon-medium` parent, all five sampled `pro` child records in `transcript.jsonl` reported `gemini-4-hydrogen-tiered-xhigh` (IDs `311289d5`, `f9fa552a`, `10194a9c`, `97be693c`, `226c7213`). Both sampled `inherit` children used the parent model at its effort, `gemini-4-neon-medium` (`ddeb7376`, `1c1785fd`). Separately, `flash` resolved to `gemini-4-hydrogen-tiered-high` in five observed runs (including R6); resolution for other parents and `flash_lite` remain unverified. Under a `gemini-4-neon-medium` parent, `pro` is surface-capped at `gemini-4-hydrogen-tiered-xhigh` (Deep-equivalent, not a distinct Frontier tier): Google’s Hydrogen model card designates Gemini 4 Carbon and Argon for deep long-horizon reasoning and Hydrogen for rapid execution, and FrontierCode 2.0 puts `Neon` high (46.24%) above `Hydrogen` xhigh (38.87%). A December 2 native probe confirmed that `inherit` under the launcher’s `gemini-4-neon-high` coordinator resolves to `gemini-4-neon-high` (parent `8028b4f0`, child `0974d7c2`). Record the requested tier in `Delegation:`; `workstream-thread usage` and `audit` report the resolved model from each child's native record.
- **Fallbacks and limits.** Mechanical falls back to `flash` and Bounded to `pro` when the assignment permits. Deep uses `pro`. Frontier uses `inherit` only with a verified `gemini-4-neon-high` coordinator. Audit reports an unknown verdict when the native tier or parent/child model evidence is missing. Record the requested tier and reason. If no callable tier meets the assignment, record the gap and leave it open. Repeating `pro` with a fresh child provides another judgment at the same tier.
- **Optional Orchestrator preset (2026-11-30).** On eligible paid plans Orchestrator pairs a planner and an executor in one coordinator conversation. Supported plans expose per-role settings in `settings.json`. The local CLI 1.5.20 rejected `--effort` with the Orchestrator preset. Child resolution under that preset is unverified. [Antigravity models and plans](https://antigravity.google/docs/models#orchestrator) · [CLI effort](https://antigravity.google/docs/cli/commands/effort)

### Never request these combinations

- A Codex full-history fork with a model or effort override. The native tool specifies that a full-history fork inherits both.
- A full model ID as the Claude Code `Agent` call's `model` argument. Use a supported alias on that surface. [Subagent model selection](https://code.claude.com/docs/en/sub-agents#choose-a-model)
- A per-call effort on a native Antigravity child. [Custom subagents](https://antigravity.google/docs/subagents)

## Review a host after a change

Recheck the affected host after a CLI or tool-schema upgrade, a deprecation or change in availability, or a release affecting a row. Mark affected settings unverified until checked. Verify claims in the release body and check access, aliases, effort, context and retired entries against the current surface. Update that host’s date, choices and fallbacks only when reviewed. Each other host keeps its own verification date.

The active tool schema and the account’s capability inventory determine which controls and settings can be used. For dispatch defaults, follow the applicable host documentation over general release guidance. Record discrepancies and the surface on which they occur. For a performance disagreement, compare the workload, settings, harness and acceptance evidence. A provider’s authorship cannot settle that question.

Record what was read and limit each claim to that evidence. Where the workstream keeps a private archive or catalog, agree on one archive writer to save the primary text and refresh its index. [Research ownership](intake.md#one-time-boxed-round) Test changed choices on a representative task with the same acceptance check and have an independent peer verify the source and route. If a peer is unavailable, mark the proposed change provisional pending that review. If launcher defaults change, inspect `workstream start ... --dry-run`, then check the resolved settings in a bounded native run before publishing.
