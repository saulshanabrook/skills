# Plannotator Workstreams

**Run Codex, Claude Code, and Antigravity on one task, with a pane per agent in iTerm2 and a shared Plannotator Inbox thread.**

Workstreams remembers which sessions belong to the task, so you can pause one agent when it hits a usage limit and resume the same session later while the others keep working.

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (decisions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

The screenshots show the maintenance thread under its original name, **Improve plannotator-team-thread**.

## Why run several agents together

- Watch each session as it works and steer it directly from its pane.
- Keep the task moving as usage limits change across providers.
- Combine different models' strengths in synthesis, implementation, and independent review.

## How it works

### What it reuses

- **iTerm2** shows each agent in a split pane or tab labeled with the workstream name.
- **Plannotator Inbox** gives you decision cards, live checklists, inline annotations, targeted replies, and a Board across projects. [Plannotator](https://plannotator.ai)
- **Codex, Claude Code, and Antigravity** each use their own tooling for subagents and workflows.

### What it adds

1. **Session tracking and delivery.** Workstreams records which native session IDs belong to each thread and where each session left off in the Inbox. The launcher can list workstreams, start agents, and pause or resume individual sessions. On resume, it uses the agent's saved working directory. Addressed replies wake their recipients, and agents can catch up on the full thread when they return.
2. **Coordination and shared task state.** Drawing on sociocracy and multi-agent research, agents agree on file ownership and who publishes, delegate within their own areas, and use one steward for questions and checklists. Each multi-agent task keeps a small shared `~/p/workstreams/<stream-slug>/STATE.md` outside project checkouts, where agents can record ownership and handoffs as work crosses repositories. [Agent instructions](SKILL.md) · [Collaboration guide](references/collaboration.md)

---

## Quick start (macOS)

Install Plannotator, iTerm2, `uv`, Node.js with npm, and the agent CLIs you plan to use. These commands work in fish, zsh, and bash. [Plannotator](https://plannotator.ai) · [uv](https://docs.astral.sh/uv/)

```sh
# 1. Install only this skill for Codex and Antigravity (Claude gets both the skill and hook via the plugin below)
npx skills add saulshanabrook/skills --skill plannotator-workstreams -a codex -a antigravity -g

# 2. Install workstream and workstream-thread onto PATH (npx skills installs skill folders, not CLI commands)
uv tool install -e ~/.agents/skills/plannotator-workstreams

# 3. Register Claude Code's auto-subscribe hook and skill (npx skills installs skills, not Claude plugins)
claude plugin install plannotator-workstreams --marketplace ~/.agents/skills/plannotator-workstreams --scope user
```

Optional—create the local private git repo for per-workstream `STATE.md` files:

```sh
mkdir -p ~/p/workstreams && git -C ~/p/workstreams init
```

If the commands are missing from your `PATH`, run `uv tool update-shell` and open a new shell. If `uv` reports that the commands already exist, confirm they are the previous Workstreams links, then rerun step 2 with `--force` once.

To update, run `npx skills update plannotator-workstreams -g`. The editable install picks up script changes. If you use Claude Code, also run `claude plugin update plannotator-workstreams@workstreams-local --scope user` and reload the plugin or restart Claude. For a live git checkout, link the skill into your hosts' skill directories and point steps 2 and 3 at the checkout. [Skills collection](https://github.com/saulshanabrook/skills)

**Optional iTerm2 tips:** Works out of the box on iTerm2's Default profile (approve macOS Automation permission on first launch). Four settings make 3-pane watching nicer: enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+ or Unlimited (*Profiles → Default → Terminal*).

---

## Daily workflow

Start in one common project directory and ask one agent to open the Inbox thread—for example, prompt Codex with *"Use `plannotator-workstreams` to start a thread named 'My task thread' in this repo, join, and subscribe."* Then open the remaining hosts from that directory using the exact thread name or `msg_…` ID:

```sh
# List registered workstreams across all projects (add --project DIR to filter)
workstream list

# Start the remaining hosts in split panes (add --layout tabs for tabs instead)
workstream start 'My task thread' --host claude --host agy

# Pause one host when conserving quota (stops Inbox wakes, keeps its cursor; close its pane when ready)
workstream pause 'My task thread' --host claude

# Resume any stopped/paused sessions later (skips already-running panes)
workstream resume 'My task thread'
```

Run `workstream list` from any directory to see registered workstreams. From any directory, `workstream pause` and `workstream resume` resolve a unique registered name or thread ID. If names collide, add `--project DIR` or pass the thread ID. Add `--dry-run` to preview a launch, pause, or resume.

**Working directories:** A workstream starts in one common project directory (the Inbox project where the thread was opened). As work evolves, agents may touch multiple repos or git worktrees; `workstream resume` reopens each session in its own saved directory automatically, and `STATE.md` records who is working where.

**What the launcher handles automatically:** disables permission prompts using each host's real bypass flag, names panes `Thread (host)` (and passes `--name` to Claude), starts fresh top-level sessions at **medium effort** (with Claude on the `sonnet` family alias) so coordinators stay responsive and delegate heavy work to subagents, preserves any model/effort you change in a pane's TUI on `resume`, and seeds a catch-up prompt when resuming a paused host.

---

## Interacting with the team

Use the **Inbox thread** when peers may need to see your wording, an attachment, or the reasoning behind a decision; use a host's **terminal pane** for quick local troubleshooting or changing that pane's model/effort. Reply to a specific agent or tag who you want to wake—untagged agents can read the post during catch-up, while a fresh post with no recipients wakes everyone.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Triages, splits the work, and pings only the peers needed with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Skips triage and goes straight to the builder |
| Architecture, creative framing, or tough critique | **Claude** | Uses Claude's quota where high-level judgment pays off most |
| Design choice needing diverse takes, or whole-team steering | **All three** | Say *"independent takes first"* when you want unbiased parallel views |

- **Quiet peer coordination:** agents wake each other only via a first-line `To: <host>` (or `To: all` for shared decisions and blockers); unaddressed posts stay quiet FYIs.
- **One steward for questions and checklists:** the facilitator (default Antigravity) consolidates user-facing `:::question` blocks and keeps the thread's live Plannotator `steps` checklist current so nothing you ask for falls through the cracks.
- **Routing by domain:** if you reply to the post with an attachment, the receiving agent passes the feedback to the relevant owner when needed.

---

## Standing default roles and evolving this skill

Members govern shared boundaries (write sets, interfaces, publishing) by **consent of equals** and work autonomously inside their own domains. Defaults flex on any task or hand off explicitly when a host pauses:

| Host | Default role |
| --- | --- |
| **Antigravity (`agy`)** | Facilitator, synthesis, broad research via light subagents, human-facing clarity, question & checklist steward |
| **Codex** | Precision implementation, debugging, verification, and sole publisher (`git commit` / `publish`) |
| **Claude Code** | Creative architecture, framing, and independent adversarial review (quota conserved for high-leverage passes) |

**Improving this skill over time:** The `Improve plannotator-team-thread` thread in `~/p/skills` owns this skill. When you give coordination feedback on any other project (*"split it this way, not that"*) or a team hits the same friction twice, agents fix their active task and report the generalized lesson (`To: agy` / `process:`) back to that owning thread rather than editing the skill directly.

---

## References and research basis

### Governance, domains, and review terms
- **Ted J. Rau & Jerry Koch-Gonzalez**, *Many Voices One Song: Shared Power with Sociocracy* (Sociocracy For All, 2018; [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)) — consent ("good enough for now, safe enough to try"), domain boundaries, lead–do–measure loops, and scheduled policy/role reviews. *(Concepts applied in original prose; no passages copied.)*
- **Ted J. Rau**, *Who Decides Who Decides?* (Sociocracy For All) — lightweight operational roles, review terms, and avoiding unnecessary structure.
- **[Sociocracy For All Governance Agreement](https://www.sociocracyforall.org/sociocracy-for-all-governance-agreement/)** — periodic review of policies and roles against stated aims.

### Multi-agent orchestration and failure modes
- **Anthropic**, [*Building effective AI agents*](https://www.anthropic.com/research/building-effective-agents) — favoring simple, composable patterns and explicit boundaries before complex multi-agent orchestration.
- **Anthropic**, [*How we built our multi-agent research system*](https://www.anthropic.com/research/multi-agent-research-system) — orchestrator-subagent context isolation, compression, effort scaling, and the ~15× token multiplier of multi-agent runs relative to single-turn chat.
- **Anthropic**, [*Patterns and problems in multiagent systems*](https://www.anthropic.com/research/multiagent-systems) — homogeneity/conformity, peer credulity, and contention failure modes motivating heterogeneous reviewers, simultaneous unfiltered review packets, and disjoint write sets.

### Grounded reviews, memory consolidation, and reflection limits
- **Scott I. Tannenbaum & Christopher P. Cerasoli (2013)**, [*Do Team and Individual Debriefs Enhance Performance? A Meta-Analysis*](https://pubmed.ncbi.nlm.nih.gov/23516804/), *Human Factors* 55(1) — meta-analysis across 46 samples showing structured, work-tied debriefs improve team effectiveness.
- **Google SRE Book**, [*Postmortem Culture: Learning from Failure*](https://sre.google/sre-book/postmortem-culture/) — trigger-based, blameless reviews tied to concrete follow-up actions rather than ritual.
- **Noah Shinn et al. (NeurIPS 2023)**, [*Reflexion: Language Agents with Verbal Reinforcement Learning*](https://arxiv.org/abs/2303.11366) — storing verbal lessons grounded in external environment feedback across trials.
- **Joon Sung Park et al. (UIST 2023)**, [*Generative Agents: Interactive Simulacra of Human Behavior*](https://arxiv.org/abs/2304.03442) — periodic reflection synthesizing raw interaction streams into higher-level summaries.
- **Kevin Lin et al. (2025)**, [*Sleep-time Compute: Beyond Inference Scaling at Test-time*](https://arxiv.org/abs/2504.13171) — offline consolidation of structured context between active turns.
- **Jie Huang et al. (ICLR 2024)**, [*Large Language Models Cannot Self-Correct Reasoning Yet*](https://arxiv.org/abs/2310.01798) — demonstrates that ungrounded intrinsic self-reflection fails or degrades reasoning without external feedback, motivating our requirement that every review lesson cite a message ID, commit, or check.
- **Zidi Xiong et al. (2025)**, [*How Memory Management Impacts LLM Agents: An Empirical Study of Experience-Following Behavior*](https://arxiv.org/abs/2505.16067) & **Anthropic**, [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory) — how errors in stored experience compound and stale notes drift unless verified against primary transcripts and capped by rewriting `STATE.md` rather than appending indefinitely.

### Local skill lineage and sanitized operational evidence
- **[references/collaboration.md](references/collaboration.md)** — sanitized design rationale distilled from prior three-host sessions and live dogfooding.
- Sibling skills in this repository: [`sociocracy`](../sociocracy/SKILL.md) (domain/steering framing) and the feedback-generalization loop from [`write-pl-related-work`](../write-pl-related-work/SKILL.md) and [`write-research-paper`](../write-research-paper/SKILL.md).
