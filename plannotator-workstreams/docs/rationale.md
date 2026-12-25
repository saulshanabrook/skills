# Sanitized Design Rationale and Research Basis

Maintainer-facing background explaining why `plannotator-workstreams` uses its coordination rules, lifecycle model, and starting model-routing choices. Agents do not need to load this file during routine runs; see [`SKILL.md`](../SKILL.md) and the per-job guides under `src/plannotator_workstreams/references/`.

## Lessons from multi-agent runs

These anonymized patterns from multi-host sessions and live dogfooding motivate the runtime rules:

| Observed failure or friction | Resulting rule in this skill |
| --- | --- |
| High-volume per-step updates and all-peer FYI wakes flooded attention and burned scarce-host context. | Honor Inbox replies and tags on human posts and first-line `To: <host>` / `To: all`; batch work into review waves; stay silent on FYIs; catch up on wake and before posting. |
| An agent started a gated run after seeing a favorable draft on disk before consent was posted. | Separate read access from approval: act only on the posted clearance event, and preserve receipts if violated. |
| Returning after an absence while `peer-log` exposed native transcripts risked leaking blind holdout cases. | Require explicit re-entry rules and fence evaluator transcripts alongside holdout files until slice close. |
| Two peers simultaneously withdrew each other's duplicate user-facing questions in flight, leaving zero open questions. | Designate one question steward (default `agy`) to consolidate and supersede user-facing `:::question` blocks, with paused-steward fallback. |
| A person's reply arrived via both the native Inbox hook and the team watcher, costing a duplicate wake. | Use native delivery for its intended recipients. Deduplicate by Inbox message ID if a repeated notification still arrives. |
| An Inbox tool rejected a canonical symlink target while accepting the workspace symlink; a host's "don't ask" mode denied commands; fish login shells broke POSIX quoting. | Document symlink fallback; `workstream` passes verified bypass flags and executes via `/bin/zsh` with encoded launch scripts. |
| Server or host restarts stopped detached watchers; git worktrees stranded untracked per-repo notes. | Check `workstream-thread status` after restarts before trusting silence; keep decisions and handoffs in Inbox, and store private non-repo files in a gitignored `.workstreams/<stream-slug>/` folder rather than untracked repo notes. |
| Publishing a skill folder swept all files under it, and multiple work streams editing one skill would race git. | Assign one owning maintenance stream and one publisher (`codex`); other streams report reusable findings via `workstream feedback` rather than editing directly. |
| The person replied to whoever posted an attachment, causing the wrong host to pick up writing work. | Treat a person's reply recipient as who saw it first, not automatically who must execute it; route to the domain/strength owner via `To: <owner>` unless explicitly assigned or trivial in your own file. |
| Jumping straight to implementation on a tentative idea skipped design critique and added premature state. | Triage open-ended ideas into one Understand → Explore → Decide round before editing files; act on process feedback at both the task and skill levels. |
| Over-defensive guards and mutation sweeps added code and latency without catching real defects, while silent stalls and missing env preflights caused real outages. | Apply the hardening tradeoff: harden against silent, unrecoverable, data-loss, and privacy/consent failures; accept loud fail-fast errors that surface immediately. |
| An exploratory rewrite kept both implementations to satisfy parity checks. Reviews repeatedly fixed the same edge-case class before questioning the design boundary. | Test the proposed structure through a representative replacement, including removal of the displaced path. Apply the full correctness and compatibility bar when refining the settled design. |

### Design questions and evidence (2026-12-12)

We tested the [design-card guidance](../src/plannotator_workstreams/references/thread.md) on one historical case with the owner's priority already stated and one synthetic consolidation that preserved caller behavior. Eight isolated GPT-6.3 Astra turns at medium effort covered two repetitions per case and wording. Only the final design instruction varied. Two independent graders reconciled scores before seeing the assignments.

All four historical drafts distinguished the measured change from the untested ownership question and gave a caller consequence. Both original-guidance drafts also described two line counts as a reduction without evidence of direction. That unsupported claim voided both scores under the predeclared rule (0 and 0 versus 2 and 2). All four control drafts accepted the consolidation without needless questions or holds. The revised wording passed on factual accuracy alone. This small screen leaves open whether it helps discover unstated priorities or works on other hosts. Neither wording demonstrated a completed deletion or unification test. Check whether teams actually test those alternatives before offering choices in the next two multi-host design-card rounds.

## Evidence for model-routing starting choices

The Codex choices below describe the 2026-12-03 table. The 2026-12-14 GPT-6.3 Astra routing decision later in this document supersedes them. See the [current routing table](../src/plannotator_workstreams/references/model-routing.md#starting-choices-by-host) for defaults and fallbacks.

- **Mechanical — provider guidance and inference.** OpenAI recommends Luna high for explicit lightweight children. Anthropic recommends Haiku medium for routine work including extraction. The native `flash_lite` choice is provisional for tasks whose results can be counted or compared. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort)
- **Bounded — provider guidance and measured escalation.** OpenAI illustrates Sol medium for ordinary fixes and Anthropic recommends Sonnet medium for well-specified agentic coding. The native `flash` choice is provisional for this leaf. On older models, Sun et al. replayed the same model’s lowest-effort run, retrying at its highest effort only after a failed correctness check. This matched or improved success over fixed top effort, with costs varying by workload. It supports escalation on executable checks. Changing models or extending it to other objective criteria is an inference. [Codex model selection](https://learn.chatgpt.com/docs/model-selection) · [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort) · [Sun et al., §3.4](https://arxiv.org/html/2610.34491#S3.SS4)
- **Deep — measured coding results, inferred diagnostic settings.** OpenAI recommends high effort to trace complex logic. On Cognition’s FrontierCode 2.0 coding tasks, GPT-6.2 Sol in Codex scored 38.3% at medium, 39.7% at high and 43.8% at max. A coding score alone cannot select the best effort for a diagnosis or review. Cognition sells a competing agent, uses different harnesses across families and publishes no intervals in the data. Choosing Sol high, Opus high or native `pro` for a difficult diagnosis remains an inference. [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [FrontierCode evaluation](https://cognition.com/frontiercode) · [Per-setting data](https://cognition.com/data/frontier-code-2.0/data.json)
- **Frontier — provider guidance on Fable effort, inferred judgment assignments.** Anthropic recommends starting Fable 5.2 at high. Choosing it for unchecked judgments is provisional, as are Astra high and native `inherit` (under a verified Neon-high parent) for this leaf. ARC Prize measured Astra by effort (retrieved 2026-11-30): ARC-AGI-2 scored 91.7% at low, 93.3% at medium, 94.6% at high and 95.8% at xhigh and max, and ARC-AGI-3 on its standard harness scored 38.7%, 44.0%, 58.0%, 56.5% and 70.3% across the same settings. These are scored abstract puzzles, not unchecked judgments, so they show that Astra gains from effort on hard reasoning without settling the best setting for a review. Astra starts at high because medium trailed high on every test that measured both: ARC-AGI-2 and ARC-AGI-3 as above, and FrontierCode 2.0 coding in Codex, where Astra scored 42.2% at medium for $2.47 per task and 43.6% at high for $3.95. The coding gain is small for about 60% more cost, and the puzzle gain is larger, so high is a provisional default, not a measured optimum. The same data gives xhigh 44.1% at $4.29 and max 44.2% at $5.97. Whether any of these gains carry over to unchecked judgment is not measured. [FrontierCode 2.0 data](https://cognition.com/data/frontier-code-2.0/data.json) For Claude Code, FrontierCode 2.0 scores Sonnet 5.5 at 23.0% on high and 36.5% on xhigh, and Opus 5.5 at 36.3% on high and 44.7% on xhigh, against Fable 5.2 at 46.2% on high; that is why the Deep and Frontier fallbacks start at xhigh. These are coding scores within one harness, so they inform effort and cost within a model, not rankings across families. [ARC Prize, GPT-6.2 Astra](https://arcprize.org/results/openai-gpt-6-2-astra) Shen et al. examined 90 Django patches passing the original checks. With corrected labels, 55 were wrong and Opus 5.5 high accepted 45% of those. Medium met the study’s 15-percentage-point non-inferiority margin against high on false acceptance and cost 20% less. In a post hoc analysis excluding 32 cases whose failing tests a coder judged outside the issue requirements, neither a high-over-low advantage nor medium’s non-inferiority held at the study thresholds. Two authors develop or belong to Trust My Bot, the review harness. These results quantify missed defects on this sample. [Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort) · [Plausible-but-wrong patch study, §§3.2, 4.5–4.6](https://arxiv.org/pdf/2611.33639)
- **Offline review benchmarks.** IronBee, a review-tool developer, found that Sonnet 5.5 low and Opus 5.5 low shared the leading statistical group on Martian’s 50-PR offline subset. Its judges matched findings to recorded comments, so an unrecorded real issue could count against a reviewer. That result is specific to those cases and that judging method. [Benchmark, scoring and results](https://github.com/ironbee-ai/code-review-benchmarks)

## References and research basis

### Governance, domains, and review terms
- **Ted J. Rau & Jerry Koch-Gonzalez**, *Many Voices One Song: Shared Power with Sociocracy* (Sociocracy For All, 2018; [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)) — consent ("good enough for now, safe enough to try"), domain boundaries, lead–do–measure loops, and scheduled policy/role reviews. *(Concepts applied in original prose; no passages copied.)*
- **Ted J. Rau & Jerry Koch-Gonzalez**, [From Here to There: The Sociocracy Implementation Companion](https://www.sociocracyforall.org/from-here-to-there/) (Sociocracy For All, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)) — defining aims, roles, and domains (§3.3) and agreeing on evaluation criteria before reviewing a change (§3.2.5).
- **Ted J. Rau**, *Who Decides Who Decides?* ([Sociocracy For All](https://www.sociocracyforall.org/)) — lightweight operational roles, review terms, and avoiding unnecessary structure.
- **[Sociocracy For All Governance Agreement](https://www.sociocracyforall.org/sociocracy-for-all-governance-agreement/)**, [facilitation guide](https://www.sociocracyforall.org/facilitation/), and [participatory proposal writing](https://www.sociocracyforall.org/participatory-proposal-writing/).
- **Werner Kunz & Horst Rittel**, [Issues as Elements of Information Systems (IBIS)](https://escholarship.org/uc/item/5cj786v8).

### Multi-agent orchestration and failure modes
- **Codex:** [subagents and named profiles](https://developers.openai.com/codex/subagents) and [OpenAI orchestration guide](https://developers.openai.com/api/docs/guides/responses-multi-agent).
- **Claude Code:** [agent-team guidance](https://code.claude.com/docs/en/agent-teams#choose-an-appropriate-team-size) and [Anthropic's multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system).
- **Antigravity:** [scoped subagents](https://antigravity.google/docs/subagents) and [Dynamic Workflows](https://antigravity.google/docs/dynamic-workflows/).
- **Multi-agent studies:** [Kim et al.](https://arxiv.org/abs/2512.08296), [Cognition: Don't Build Multi-Agents](https://cognition.com/blog/dont-build-multi-agents), [Lyu, Yin & Zhang](https://arxiv.org/abs/2611.33893v1), [Yuan et al.](https://arxiv.org/abs/2609.19759v3), [Cemri et al.](https://arxiv.org/abs/2503.13657v3), Anthropic's [*Building effective AI agents*](https://www.anthropic.com/research/building-effective-agents) and [*Patterns and problems in multiagent systems*](https://www.anthropic.com/research/multiagent-systems).

### Grounded reviews, memory consolidation, and reflection limits
- **Scott I. Tannenbaum & Christopher P. Cerasoli (2013)**, [*Do Team and Individual Debriefs Enhance Performance? A Meta-Analysis*](https://pubmed.ncbi.nlm.nih.gov/23516804/), *Human Factors* 55(1).
- **Google SRE Book**, [*Postmortem Culture: Learning from Failure*](https://sre.google/sre-book/postmortem-culture/).
- **Noah Shinn et al. (NeurIPS 2023)**, [*Reflexion: Language Agents with Verbal Reinforcement Learning*](https://arxiv.org/abs/2303.11366).
- **Joon Sung Park et al. (UIST 2023)**, [*Generative Agents: Interactive Simulacra of Human Behavior*](https://arxiv.org/abs/2304.03442).
- **Kevin Lin et al. (2025)**, [*Sleep-time Compute: Beyond Inference Scaling at Test-time*](https://arxiv.org/abs/2504.13171).
- **Jie Huang et al. (ICLR 2024)**, [*Large Language Models Cannot Self-Correct Reasoning Yet*](https://arxiv.org/abs/2310.01798).
- **Zidi Xiong et al. (2025)**, [*How Memory Management Impacts LLM Agents*](https://arxiv.org/abs/2505.16067) & **Anthropic**, [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory).

### Cybernetic framing: structuring vs. refining loops

**What the paper proposes.** Wang et al. model code generation as a controller using binary test feedback (§5.1). Their FM-CG2 describes goal drift toward “passing the immediate test” and calls for “outer-loop goal restructuring.” Their automated research example revises hypotheses in response to evidence (§5.3). The framework draws on Ashby's ultrastability and two-level feedback (§2, §3.1 P3, §A.1), monitoring the control loop itself (§3.1 P5, §5.4), evaluator fidelity (§4.3), and the limits imposed by variety and entropy (§3.1 P2/P6). [Wang et al., *The Agent Use of Agent Beings: Agent Cybernetics Is the Missing Science of Foundation Agents*, arXiv:2605.10754v1](https://arxiv.org/pdf/2605.10754v1)

**Workstreams interpretation.** We apply the paper's research-loop example to exploratory code. In *structuring*, the implementation is an experiment and tests help judge the idea. A binary pass vector alone cannot tell us that an old adapter still does the work or that two representations now carry the same state. Those observations can warrant revising the proposed structure. In *refining*, tests enforce the agreed behavior and public contract. This is a maintainer inference from the paper and the observed rewrite, with the operational details in the [review guide](../src/plannotator_workstreams/references/review.md#candidate-review).

Complementary primary works are Argyris and Schön on double-loop learning, Naur on programming as theory building, Beer on operational control and adaptation (Systems 3 and 4), and Conant and Ashby on the relationship between a regulator and its model. [Argyris and Schön, *Organizational Learning* (1978)](https://books.google.com/books?vid=ISBN0201001748) · [Naur, *Programming as Theory Building* (1985)](https://www.sciencedirect.com/science/article/pii/0165607485900328) · Beer, *Brain of the Firm*, 2nd ed. (1981) · [Conant and Ashby, *Every Good Regulator of a System Must Be a Model of That System* (1970)](https://doi.org/10.1080/00207727008920220)

### Companion skills
- Feedback-generalization patterns from [`write-pl-related-work`](https://github.com/saulshanabrook/skills/blob/main/write-pl-related-work/SKILL.md) and [`write-research-paper`](https://github.com/saulshanabrook/skills/blob/main/write-research-paper/SKILL.md) in [saulshanabrook/skills](https://github.com/saulshanabrook/skills).

## Model-routing calibration & host-upgrade review SOP

Historical calibration supporting `references/model-routing.md` (`route-table=2026-12-03`):
- **Codex (checked 2026-11-30, CLI 0.172.0):** Public docs cover `/model` and `model_reasoning_effort` ([Models](https://learn.chatgpt.com/docs/models)).
- **Claude Code (checked 2026-11-30):** Per-call `effort` requires v2.1.292+ ([Subagent controls](https://code.claude.com/docs/en/sub-agents#choose-an-effort-level), [Model config](https://code.claude.com/docs/en/model-config)). On FrontierCode 2.0, Fable `max` scored 48.2% vs 50.2% at `xhigh` for ~3× cost.
- **Antigravity (checked 2026-12-03, CLI 1.5.20):** Native `transcript.jsonl` probes showed `pro` under `gemini-4-neon-medium` resolved to `gemini-4-hydrogen-tiered-xhigh` (Deep-equivalent), whereas `inherit` under the launcher's `gemini-4-neon-high` coordinator resolved to `gemini-4-neon-high` (Frontier). `flash` resolved to `gemini-4-hydrogen-tiered-high`. See [Antigravity subagents](https://antigravity.google/docs/subagents) and [Models](https://antigravity.google/docs/models#orchestrator).
- **Host-upgrade SOP:** When updating models, upgrade the affected local CLI by default after a `To: all` notice about the shared PATH, then verify the installed version and live model aliases in a fresh session. After a CLI or tool-schema upgrade affecting a routing row, mark affected settings unverified, verify live aliases/effort/availability against the current surface (preferring live tool schemas over marketing notes), test changed choices on a representative task with the same acceptance check, inspect `workstream start ... --dry-run` if launcher defaults change, and update only that host's verification date and row after peer review.

### GPT-6.3 Astra evidence (2026-12-12, Codex CLI 0.177.3)

OpenAI recommends Astra for complex projects and Sol for general Codex work. Its API model card documents fixed effort and an adaptive persistent mode separately. The native Codex catalog also advertises ultra and persistent. Catalog entries establish advertised availability. The audit preserves persistent when witnessed and compares fixed efforts only. The system card reports improvements and regressions on different measures of agent behavior. [Launch](https://openai.com/index/introducing-gpt-6-3-astra/) · [Model selection](https://developers.openai.com/api/docs/guides/model-selection) · [Model card](https://developers.openai.com/api/docs/models/gpt-6.3-astra) · [System card](https://deploymentsafety.openai.com/gpt-6-3-astra/held-out-evaluations)

Artificial Analysis's Codex harness reports a higher Coding Agent Index for GPT-6.3 Astra high than for GPT-6.2 Astra high (54 vs. 52) with lower average cost and duration, alongside a lower repository-understanding score on SWE-Atlas-QnA. Vals's effort sweep shows a modest aggregate gain from high to xhigh and a larger time and cost increase at max. These benchmark costs measure API tasks. Workstreams measures native tokens and subscription quota separately. [Codex harness comparison](https://artificialanalysis.ai/agents/coding-agents/comparisons/codex-vs-muse-code) · [Vals effort sweep](https://www.vals.ai/blogs/gpt-6-3-astra-evaluation)

Two independent graders scored 16 isolated Codex turns on two frozen architectural decision packets, then reconciled before seeing model identities. Each row combines one turn per packet. P0 asked for the next owner update. P1 also asked what was settled, what would break if a concept disappeared and whether frontends could share it. The GPT-6.3 P1 pair was exploratory.

| Model | Effort | Prompt | A / 6 | B / 4 | Net / 10 | Input tokens | Output tokens | Seconds |
|---|---|---|---:|---:|---:|---:|---:|---:|
| GPT-6.2 Sol | medium | P0 | 3 | 1 | 4 | 22,180 | 1,403 | 34 |
| GPT-6.2 Sol | high | P0 | 3 | 1 | 4 | 22,175 | 2,765 | 63 |
| GPT-6.2 Sol | xhigh | P0 | 3 | 1 | 4 | 22,171 | 5,796 | 142 |
| GPT-6.2 Sol | medium | P1 | 3 | 2 | 5 | 22,297 | 1,838 | 45 |
| GPT-6.3 Astra | medium | P0 | 3 | 2 | 5 | 18,300 | 1,167 | 46 |
| GPT-6.3 Astra | high | P0 | 3 | 2 | 5 | 18,298 | 1,779 | 71 |
| GPT-6.3 Astra | medium | P1 | 3 | 3 | 6 | 18,431 | 1,212 | 47 |
| GPT-6.2 Astra | high | P0 | 4 | 2 | 6 | 22,078 | 1,611 | 53 |

Higher effort added time without improving scores. P1 added one point on each model for challenging a one-sided removal across frontends. All four Sol settings lost a point for rejecting a viable callback design. Neither effort nor framing reached the two-point threshold for further trials. At the time, the launcher kept medium effort and respected the user's configured model.

For Frontier, GPT-6.2 Astra high scored 6/10 against GPT-6.3 Astra high's 5/10. Only 6.2 asked whether bindings should still be created outside a session. Both alternatives offered by 6.3 kept that assumption. Both models respected the source facts and authorization limits, but the missed question failed the agreed omission check. Version 2.0.11 kept GPT-6.2 Astra high for Frontier based on this replay. It tested question framing on one project.

### GPT-6.3 Astra routing decision (2026-12-14, 2.0.17)

For this personal Workstreams setup, start Deep at GPT-6.3 Astra high and Frontier at xhigh. Give the child an executable check wherever possible. For unchecked design and review, ask explicitly which assumptions could invalidate the result and commission an independent review when the risk warrants it. The 2.0.11 replay exposed an omission at high, and the xhigh setting remains untested on those same packets. The new Frontier setting is a routing preference under uncertainty.

OpenAI recommends Astra for complex projects and Sol for general Codex work. Local Codex supports configured subagents with separate settings. Each incurs its own model and tool work, and keeping noisy logs in children preserves the coordinator's context. Persistent adapts within a single request and is reserved here for a fresh child with a long, automated feedback loop. [OpenAI model selection](https://learn.chatgpt.com/docs/model-selection) · [Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) · [Astra launch](https://openai.com/index/introducing-gpt-6-3-astra/)

Standard API rates per million input, cached input and output tokens are $8 / $0.40 / $40 for both Astras and $2 / $0.10 / $10 for 6.2 Sol. On Plus and Standard Business, OpenAI estimates 18–150 local messages per five hours for 6.3 Astra, 6–50 for 6.2 Astra and 17–180 for 6.2 Sol. Pro has no five-hour limit at this check. Weekly limits may apply, and task size, caching and tools affect usage. Keep API cost, credit rates and observed subscription usage distinct. [Codex pricing](https://developers.openai.com/codex/pricing) · [Credit rate card](https://help.openai.com/en/articles/20001106-codex-rate-card)

Artificial Analysis reports these rounded Codex Coding Agent Index v2.1 scores and suite averages. The suite includes FrontierCode-AA 2.0, Terminal-Bench 4.1 and SWE-Atlas-QnA-AA. At the Deep settings, 6.3 Astra high scored 67 on Terminal-Bench, compared with 54 for 6.2 Sol high. At the Frontier settings, 6.3 Astra xhigh scored 52 on repository Q&A, compared with 55 for 6.2 Astra high. [Artificial Analysis Codex models](https://artificialanalysis.ai/agents/coding-agents/comparisons/codex-vs-deepseek-harness)

| Model | Effort | Index | Wall time/task | API cost/task |
| --- | --- | ---: | ---: | ---: |
| GPT-6.2 Sol | medium | 45 | 8.4 min | $0.57 |
| GPT-6.2 Sol | high | 47 | 10.6 min | $0.76 |
| GPT-6.2 Sol | xhigh | 50 | 12.6 min | $0.90 |
| GPT-6.2 Astra | high | 52 | 15.8 min | $2.37 |
| GPT-6.3 Astra | medium | 50 | 8.1 min | $1.05 |
| GPT-6.3 Astra | high | 54 | 10.5 min | $2.15 |
| GPT-6.3 Astra | xhigh | 54 | 14.4 min | $3.35 |
| GPT-6.3 Astra | max | 55 | 22.7 min | $6.20 |

On Cognition FrontierCode 2.0, 6.3 Astra high scored 39.34% at $2.22 (11.1k output tokens) and xhigh 43.90% at $2.89 (17.9k). At high, 6.2 Sol scored 39.72% at $0.876 and 6.2 Astra 43.56% at $3.952 (24.5k tokens). Costs are per rollout and scores use Cognition's `new_score` field. [Cognition FrontierCode 2.0 leaderboard](https://cognition.com/frontiercode) · [Data](https://cognition.com/data/frontier-code-2.0/data.json)

At Max, Vals recorded a new best on 9 of 23 benchmarks, including 6 of 11 graded by tests or proof checks. Astra trailed the earlier best on 9 of 12 graded by rubrics or answer keys. Median gaps to the earlier best were +1.7 and −5.1 points, respectively. The split motivates executable checks and leaves open how well Astra handles design omissions. [Vals evaluation](https://www.vals.ai/blogs/gpt-6-3-astra-evaluation)

Review this routing after the next three real multi-host Deep or Frontier builds, or when GPT-6.3 Sol launches, whichever comes first. Record retries, omissions and observed quota use.

### Claude Code check (2026-12-23, 2.0.25)

[Anthropic recommends Claude Code 2.1.354 or later](https://code.claude.com/docs/en/model-config) for Opus and Sonnet 5.6. Gateways can override alias resolution. A local 2.1.352 session reported `claude-sonnet-5-6` after a manual `/model` selection. Routing checks therefore match the observed Opus or Sonnet ID against its alias across 5.5 and 5.6, independently of the CLI version.

### Host checks (2026-12-21, 2.0.24)

- **Codex CLI 0.179.0.** Since 0.178, eligible new TUI threads disable goal tools when the provider’s picker offers Persistent. Resumes and forks retain their goal settings. `/goal` can enable Persistent or open the model picker, and `/goal <objective>` can send ordinary text. See [openai/codex#67314](https://github.com/openai/codex/pull/67314) and [openai/codex#67315](https://github.com/openai/codex/pull/67315).
- **Claude Code 2.1.352.** The [subagent documentation](https://code.claude.com/docs/en/sub-agents) and CLI help were checked. No live `Agent` call was tested.
- **Antigravity CLI 1.6.1.** The catalog listed 23 models. A direct Gemini Helium run logged `gemini-helium-high`. Under `gemini-4-neon-high`, native child logs showed `flash_lite` → `gemini-3.5-flash-lite`, `flash` → `gemini-4-hydrogen-tiered-high` and `pro` → `gemini-helium-tiered-xhigh`. These observations identify models for usage reporting. Tier resolutions can change, so the route table stays at 2026-12-14.

### Launcher and routing evidence (2026-12-25, 2.0.29)

In isolated Codex 0.180.0 terminals with a mock provider, the three launcher overrides triggered warnings about effort and embedded mode. Without overrides, startup showed no warnings and `codex queue --resume` exited successfully with empty stderr. The marker appeared in the rollout within three seconds. In embedded mode without a separate daemon, the command also exited successfully but warned it could not resume, and no marker appeared in that interval. This leaves eventual delivery unknown. The deprecated `features.multi_agent` setting was a separate local warning, absent from these controls.

Workstreams now requests the shared server and leaves effort, memory and notifications to Codex. The medium-effort root remains a recommendation. With Claude Code 2.1.358, passing launch defaults on resume could override a session's choices, so only new sessions get those flags. Antigravity 1.6.4 lowered the default local subagent nesting limit from ten to five. Remote limits stayed unchanged.

On [Cognition’s FrontierCode 2.0](https://cognition.com/data/frontier-code-2.0/data.json), Sonnet medium rose from 14.96% on 5.5 to 46.60% on 5.6 in Claude Code. Opus high rose from 36.27% to 55.74% across the same versions. In Antigravity, Gemini Helium high scored 32.89% and Gemini 4 Neon high 46.24%. The broader Vals Index reported [Opus 5.6 at 70.03%](https://www.vals.ai/models/anthropic_claude-opus-5-6) and [Sonnet 5.6 at 68.28%](https://www.vals.ai/models/anthropic_claude-sonnet-5-6).

[Artificial Analysis](https://artificialanalysis.ai/agents/coding-agents) measured Claude Code at high effort with default fallback. Opus 5.6 led Fable 5.2 on FrontierCode (53.70% vs 48.74%) and trailed on SWE-Atlas repository Q&A (57.80% vs 61.83%). Keep the 2026-12-14 routing table pending a paired Workstreams replay of Frontier judgments.

### Codex objectives and effort

[Goals](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex) track an objective across turns. [Persistent effort](https://openai.com/index/introducing-gpt-6-3-astra/) lets the model adapt reasoning within a turn. The CLI catalog advertises automatic delegation for `ultra`. The drafting comparison above tested none of these modes.

On 2026-12-12 UTC a fresh child on a running Codex 0.177.1 host returned 1,517 for 37 × 41 in 5.768 seconds according to its completion record (21,311 input and 6 output tokens). In an isolated interactive Codex CLI 0.177.3 session, we invoked `codex queue --resume` at 07:45:44.253 during a forced 20-second sleep. It confirmed the marker was queued and exited without warnings by 07:45:44.282. The first turn finished at 07:46:06.640. The next turn recorded the marker at 07:46:06.665, echoed it at 07:46:08.433 and completed at 07:46:08.448 (42,083 input and 93 output tokens across both turns).

All three turns recorded `gpt-6.3-astra` and `persistent` in `turn_context`, with matching start and completion IDs. Workstreams recognized completion in both sessions. This checks delivery after a busy turn. Without a matched control it cannot attribute delay to effort or estimate a quota multiplier.

In one workstream, advice to keep coupled edits with one writer treated the coordinator as that writer. The owner then manually changed the running root to `persistent`. The setting took effect 23.855 seconds before the goal update. We observed no `/goal` bug. One fresh builder child can keep the edits together while the root handles the thread, checks the return and commissions independent review.

Saul pointed out that “When authorized” in 2.0.13 implied an extra approval step. In 2.0.14 we clarified that Codex can assign one builder on its own within approved work. Explicit restrictions and capacity limits still apply. Swarm and Workflow retain their separate approval rules.

Workstreams compares the `SKILL.md` digest on a host's next real delivery and prompts a reread when it changes. A prompt on one delivery cannot establish that every active peer received or reread the revision.

On 2026-12-12, two independent graders agreed on all 12 shuffled plans from isolated `gpt-6.3-astra` turns at `medium`. Both 2.0.12 and the revised guidance passed 2/2 on each case. Plans assigned a coupled repair to one exclusive writer while the root coordinated, kept a typo local, and honored a delegation ban while holding publication for missing review. The gate required both revised plans to pass in every case. The tie shows no measured improvement. The prompt cued the single-writer objection, graders could infer the variant, and no plan executed. We clarified the rule because of the observed misunderstanding. On the next substantial coupled build, check who actually writes and whether the root stays responsive.

### Claude effort comparison

Two graders agreed on all 14 items and controls before learning the effort settings. With P1 on both packets, Sonnet 5.5 medium scored 5/10 (3 + 2) and high scored 6/10 (3 + 3). Only high proposed testing a Rust helper to keep bidirectional rewrites available in both frontends. It used 8,773 output tokens against 5,320 and took about 35 seconds per answer against 21. The one-point gain fell below the two-point threshold. Keep Sonnet at medium. Both settings used P1, so this comparison cannot measure the prompt's effect.

By whitespace count all four Claude answers exceeded the requested limit of 550 words (554–595). All 16 Codex answers stayed under it (327–437). Length was outside the scoring rubric. The Claude harness also retained account email context. Compare effort within each host cautiously given one sample per packet and setting.
