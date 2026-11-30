# Choose a model and effort

Honor a person's specified model, effort and review requirements. Read “strongest model” as the Frontier model at the effort shown for that host. If they also request maximum effort, use the highest effort the current host offers for that model. If a required setting is unavailable, report the limitation and leave that assignment open. For other assignments, choose the child's starting settings from the task. The coordinator remains responsible for checking the returned evidence. `workstream start` requests medium effort on all three hosts, selects `sonnet` on Claude Code and leaves the model to local selection on Codex and Antigravity. [Launcher](../scripts/workspace.py)

## Route a task

First establish who owns the request and whether it needs delegation. A prescribed typo normally goes directly to the owner to fix and check. Use these questions only when choosing a model. [Authority](../SKILL.md#authority) · [Route the request](../SKILL.md#route-the-request)

1. **Can you name the output, the material to inspect and what would count as an acceptable result?** Yes → 2. No → recover the missing facts from the request, source material or prior decision. If a missing choice belongs to the person and changes acceptance, send it through the [workstream question steward](../SKILL.md#route-the-request). Then restart at 1. A judgment can have a clear purpose even when its correctness is hard to check.
2. **Is this a known mechanical operation with an inspectable result?** Yes → **Mechanical**. Examples include correcting a prescribed typo and comparing two manifests by identifier. No → 3. Split out factual collection before a judgment only if the coordinator can state a repeatable rule for which inputs and fields to collect and the result materially helps the judgment. If deciding what matters is itself the task, keep that decision with the child making the judgment.
3. **Could a concrete check reject a materially wrong result for this particular assignment, including a material omission?** Yes → 4. No → **Frontier**. For Yes, identify the specific wrong outcome, the check you can apply, and what observation would reject that outcome. If an important error could still pass as “all good,” the lightweight coordinator needs stronger judgment up front.

   - A passing suite exercises a one-file refactor only on the behavior its assertions cover. If the assignment is to find behavioral regressions, an unexamined behavior change can survive every assertion. Choose Frontier unless a separate check covers that risk. The same reasoning applies to a cross-component ownership decision that individual component tests cannot settle.
   - When auditing a thread against native logs, checking citations can expose a false reported claim. It cannot reveal an omitted material finding. Choose Frontier unless a separately specified coverage check can reveal such omissions, for example by reconciling every required event class across both sources against an independently defined expectation.

4. **Does getting to that check require tracing interacting causes, reconciling conflicting evidence or testing multiple plausible explanations?** Yes → **Deep**. No → **Bounded**. A reproducible failure across several components can justify Deep on the first pass. A scoped change with a decisive regression test can start Bounded.

Run the acceptance check. On the first verified material failure that remains unresolved, give the failing input, observed result, expected result and remaining question to a fresh child at the next level (Mechanical → Bounded → Deep → Frontier). Advance again only if the fresh child at the higher level also returns a verified material failure that remains unresolved. At Frontier, report the unresolved result as unverified with the remaining evidence gap. If the check itself cannot distinguish the material alternatives, revisit question 3 immediately.

When the material exceeds the active context window, partition it by a repeatable key and retain source locations. Reconcile the merged results against the full input. For the ten most frequent build failures, use the same failure key throughout, count every key in every partition, sum counts globally, then select the top ten. Grouping free-text errors by an inferred root cause is a separate judgment. Where evidence crosses partitions, inspect the relevant sources together before accepting a conclusion.

## Starting choices by host

These are provisional choices for all four leaves. Check the actual account inventory and native controls. Use the primary setting when callable. If it is unavailable, use the leaf’s callable fallback on the same surface, within the assignment’s limits. If the person required the unavailable setting, leave the assignment open unless they authorize the substitution. Report the substitution. If neither setting is usable, record the missing capability and leave the assignment open. The dated dispatch notes below identify when each host’s documentation was checked. The rationale for each leaf identifies what the evaluations actually measured.

| Leaf | Codex fresh child | Claude Code non-fork child | Antigravity native child tier | Antigravity adjustable CLI session |
|---|---|---|---|---|
| Mechanical | `gpt-6-luna` high | `haiku` medium | `flash` | `gemini-4-hydrogen-low` |
| Bounded | `gpt-6.2-sol` medium | `sonnet` medium | `flash` | `gemini-4-hydrogen-medium` |
| Deep | `gpt-6.2-sol` high | `opus` high | `pro` | `gemini-4-neon-high` |
| Frontier | `gpt-6.2-astra` medium | `fable` high | `pro` | `gemini-4-carbon-high` |

### Codex

Documentation checked 2026-11-30.

- **Dispatch.** In the locally observed CLI 0.172.0 tool description, `spawn_agent` takes `fork_turns="none"`, `model` and `reasoning_effort` for a fresh brief. Check the live tool schema for available models and effort levels, including Luna’s. The public docs cover the CLI’s `/model` picker and the agent TOML key `model_reasoning_effort`. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Models and context windows](https://learn.chatgpt.com/docs/models)
- **Luna effort.** The general guide illustrates low for field extraction. The subagent guide starts an explicitly selected Luna child at high. [Model selection](https://learn.chatgpt.com/docs/model-selection) · [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
- **Fallbacks.** Mechanical → `gpt-6.2-sol` medium. Bounded or Deep → `gpt-6.2-astra` medium. Frontier → `gpt-6.2-sol` xhigh.

### Claude Code

Documentation checked 2026-11-30.

- **Dispatch.** Check `/model` for availability and alias resolution. A non-fork `Agent` call takes a model alias and, from v2.1.292, per-call `effort`. Earlier clients can use a supported subagent `effort` field. `CLAUDE_CODE_EFFORT_LEVEL` overrides both. A child on a different model does not inherit the parent’s session effort. [Subagent controls](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level)
- **Availability.** For Haiku 5.5 use v2.1.293+, Sonnet 5.5 v2.1.284+, Opus 5.5 v2.1.280+ and Fable 5.2 v2.1.321+. Where Fable bills to usage credits, `claude -p` and Agent SDK apps without the prompt can incur those charges without asking. [Versions, aliases and credits](https://code.claude.com/docs/en/model-config)
- **Fallbacks.** Mechanical → `sonnet` medium. Bounded → `opus` medium. Deep → `sonnet` high. Frontier → `opus` high.

### Antigravity

Documentation checked 2026-11-30.

- **Native child.** Call `invoke_subagent` with a role configured for `flash` or `pro`. The tool has no per-call effort control. The resolved model and effort are unknown unless the native record exposes them. Deep and Frontier both request `pro`. Report a capability limit if the assignment requires a stronger setting than this surface can select. [Custom subagents](https://antigravity.google/docs/subagents)
- **Native fallbacks.** `flash` → `pro`. For `pro`, use `inherit` only when the parent’s known model meets the capability requirement. Otherwise report the missing capability.
- **CLI session.** For a separately authorized session, run `agy models` and prefer the offered effort-specific ID, such as `--model gemini-4-neon-high`. Inspect the model’s levels with `/effort`. Use a separate `--effort` only for a documented adjustable model. Neon and Hydrogen offer xhigh, Carbon tops out at high, and Neon has up to 512K context here. [Antigravity models and plans](https://antigravity.google/docs/models) · [CLI effort](https://antigravity.google/docs/cli/commands/effort)
- **CLI fallbacks.** Mechanical → `gemini-4-neon-low`. Bounded → `gemini-4-neon-medium`. Deep → `gemini-4-hydrogen-high`. Frontier → `gemini-4-neon-high`. On a Hydrogen-only account, report the capability limit for Frontier.

### Never request these combinations

- A Codex full-history fork with a model or effort override. The native tool specifies that a full-history fork inherits both.
- A full model ID as the Claude Code `Agent` call's `model` argument. Use a supported alias on that surface. [Subagent model selection](https://code.claude.com/docs/en/sub-agents#choose-a-model)
- Adjustable effort on Antigravity CLI Orchestrator, or per-call effort on a native Antigravity child. The former has a fixed budget and the latter exposes only model tiers. [CLI effort](https://antigravity.google/docs/cli/commands/effort) · [Custom subagents](https://antigravity.google/docs/subagents)

## Evidence for the starting choices

- **Mechanical — provider guidance and inference.** OpenAI recommends Luna high for explicit lightweight children. Anthropic recommends Haiku medium for routine work including extraction. Google recommends Hydrogen for straightforward work. Hydrogen low and the native `flash` assignment are inferences for tasks whose results can be counted or compared. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort) · [Antigravity models](https://antigravity.google/docs/models)
- **Bounded — provider guidance and measured escalation.** OpenAI illustrates Sol medium for ordinary fixes and Anthropic recommends Sonnet medium for well-specified agentic coding. Both Antigravity settings are provisional for this leaf. On older models, Sun et al. replayed the same model’s lowest-effort run, retrying at its highest effort only after a failed correctness check. This matched or improved success over fixed top effort, with costs varying by workload. It supports escalation on executable checks. Changing models or extending it to other objective criteria is an inference. [Codex model selection](https://learn.chatgpt.com/docs/model-selection) · [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort) · [Sun et al., §3.4](https://arxiv.org/html/2610.34491#S3.SS4)
- **Deep — measured coding results, inferred diagnostic settings.** OpenAI recommends high effort to trace complex logic. On Cognition’s FrontierCode 2.0 coding tasks, GPT-6.2 Sol in Codex scored 38.3% at medium, 39.7% at high and 43.8% at max. A coding score alone cannot select the best effort for a diagnosis or review. Cognition sells a competing agent, uses different harnesses across families and publishes no intervals in the data. Choosing Sol high, Opus high, Neon high or native `pro` for a difficult diagnosis remains an inference. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [FrontierCode evaluation](https://cognition.com/frontiercode) · [Per-setting data](https://cognition.com/data/frontier-code-2.0/data.json)
- **Frontier — provider guidance on Fable effort, inferred judgment assignments.** Anthropic recommends starting Fable 5.2 at high. Choosing it for unchecked judgments is provisional, as are Astra medium, Carbon high and native `pro` for this leaf. Shen et al. examined 90 Django patches passing the original checks. With corrected labels, 55 were wrong and Opus 5.5 high accepted 45% of those. Medium met the study’s 15-percentage-point non-inferiority margin against high on false acceptance and cost 20% less. In a post hoc analysis excluding 32 cases whose failing tests a coder judged outside the issue requirements, neither a high-over-low advantage nor medium’s non-inferiority held at the study thresholds. Two authors develop or belong to Trust My Bot, the review harness. These results quantify missed defects on this sample. [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort) · [Plausible-but-wrong patch study, §§3.2, 4.5–4.6](https://arxiv.org/pdf/2611.33639)

IronBee, a review-tool developer, found that Sonnet 5.5 low and Opus 5.5 low shared the leading statistical group on Martian’s 50-PR offline subset. Its judges matched findings to recorded comments, so an unrecorded real issue could count against a reviewer. That result is specific to those cases and that judging method. [Benchmark, scoring and results](https://github.com/ironbee-ai/code-review-benchmarks)

## Review a host after a change

Recheck the affected host after a CLI or tool-schema upgrade, a deprecation or change in availability, or a release affecting a row. Mark affected settings unverified until checked. Verify claims in the release body and check access, aliases, effort, context and retired entries against the current surface. Update that host’s date, choices and fallbacks only when reviewed. Each other host keeps its own verification date.

The active tool schema and the account’s capability inventory determine which controls and settings can be used. For dispatch defaults, follow the applicable host documentation over general release guidance. Record discrepancies and the surface on which they occur. For a performance disagreement, compare the workload, settings, harness and acceptance evidence. A provider’s authorship cannot settle that question.

Record what was read and limit each claim to that evidence. Where the workstream keeps a private archive or catalog, agree on one archive writer to save the primary text and refresh its index. [Research ownership](collaboration.md#idea-intake) Test changed choices on a representative task with the same acceptance check and have an independent peer verify the source and route. If a peer is unavailable, mark the proposed change provisional pending that review. If launcher defaults change, inspect `workstream start ... --dry-run`, then check the resolved settings in a bounded native run before publishing.
