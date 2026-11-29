# Plannotator Workstreams

**Run Codex, Claude Code, and Antigravity together on one task, and watch what they decide and ship live.**

Each host runs in its own iTerm2 pane over one shared Plannotator Inbox thread, so you can pause or resume any session across usage limits while [`workstream decisions`](#reviewing-decisions) tracks open questions, recorded decisions, and shipped work in your terminal.

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (questions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

## Why run several agents together

- Watch each session live and steer it directly from its pane.
- Keep work moving as usage limits shift across providers.
- Pair different models' strengths across synthesis, implementation, and independent review.
- Inspect open questions, durable decisions, and shipped deliveries live without digging through raw chat.

## How it works

### What it reuses

- **iTerm2** displays each agent in a split pane or tab labeled with the workstream name.
- **Plannotator Inbox** provides decision cards, live checklists, inline annotations, targeted replies, and a Board across projects. [Plannotator](https://plannotator.ai)
- **Codex, Claude Code, and Antigravity** each use their own tooling for subagents and workflows.

### What it adds

1. **Session tracking and targeted delivery.** Workstreams records which native session IDs belong to each thread and where each session left off in the Inbox. Use `workstream` to list workstreams, launch agents in iTerm2, or pause and resume individual sessions in their saved working directories. Addressed replies (`To:`) wake only their recipients, while returning agents catch up on the full thread.
2. **Live decision and delivery browser.** The Inbox thread stays the single store—no separate status file. `workstream decisions` gives you a live terminal index and reader over captured topics, question cards, recorded decisions, and delivery reports (see [Reviewing decisions](#reviewing-decisions)).
3. **Lightweight coordination and review.** Agents agree on disjoint write sets and a single publisher, run a quick capture-and-explore round for open-ended ideas, and require independent peer review of non-trivial built artifacts before publishing. One steward manages questions and checklists. These practices draw on sociocracy and multi-agent research. [Agent instructions](SKILL.md) · [Collaboration guide](references/collaboration.md)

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

- **PATH or existing links:** If the commands are missing from `PATH`, run `uv tool update-shell` and open a new shell. If `uv` reports that either command already exists, verify it is a previous Workstreams symlink and rerun step 2 once with `--force`.
- **Updating.** Run `npx skills update plannotator-workstreams -g`. The editable install picks up script changes automatically; rerun step 2 (`uv tool install -e ~/.agents/skills/plannotator-workstreams`) after a dependency update. For Claude Code, also run `claude plugin update plannotator-workstreams@workstreams-local --scope user` and reload the plugin or restart Claude.
- **Git checkout:** To run from a local clone of [saulshanabrook/skills](https://github.com/saulshanabrook/skills), link `plannotator-workstreams/` into your hosts' skill directories and point steps 2 and 3 at that clone.
- **Optional iTerm2 tips:** `workstream` works on iTerm2's Default profile once you approve macOS Automation permission. Four settings improve three-pane watching: enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+ or Unlimited (*Profiles → Default → Terminal*).

---

## Daily workflow

Start in one project directory and ask one agent to open the Inbox thread—for example, prompt Codex with *"Use `plannotator-workstreams` to start a thread named 'My task thread' in this repo, join, and subscribe."* Then open the other hosts from that directory using the exact thread name or `msg_…` ID:

```sh
# List registered workstreams. Add --all for archived threads or --project DIR to filter.
workstream list

# Start the remaining hosts in split panes (add --layout tabs for tabs instead)
workstream start 'My task thread' --host claude --host agy

# Replace UUID with the saved Claude session ID and start a fresh Antigravity session.
workstream start 'My task thread' --session claude=UUID --host agy

# Scan decisions and open a row for details
workstream decisions 'My task thread'
workstream decisions 'My task thread' 12

# Pause one host when conserving quota (stops Inbox wakes, keeps its cursor; close its pane when ready)
workstream pause 'My task thread' --host claude

# Resume any stopped/paused sessions later (skips already-running panes)
workstream resume 'My task thread'
```

You can list, inspect decisions, pause, or resume workstreams from any directory. `workstream list` hides threads you archive in Plannotator Inbox. Use `--all` to see them again. If names collide, pass the thread ID or add `--project DIR`. Add `--dry-run` to preview a launch, pause, or resume.

**Adding a saved session.** Pass `--session HOST=UUID` to `workstream start` to reopen that agent's saved session and prompt it to join. If the session is already running, ask it to join from its open pane.

**What pausing does.** `workstream pause` turns off Inbox wake notifications for the selected agent and saves its place in the thread. `workstream list` marks the agent as `(paused)`. The agent keeps running in its iTerm2 pane, so you can let it finish and quit it when ready. After the session closes, `workstream resume` reopens it and prompts the agent to rejoin the thread and catch up.

**Working directories.** Start new sessions in the same project directory by default. Work can span repositories or git worktrees as the task evolves. `workstream resume` reopens each session in its saved directory, and agents note who owns which checkout in the Inbox thread. If a stream ever needs private non-repo reference files or a multi-checkout handoff file, keep them in an optional local `~/p/workstreams/<stream-slug>/` folder rather than untracked repo notes.

**What `workstream` configures automatically.** Every launch disables permission prompts with each host's bypass flag and labels panes `Thread (host)` (passing `--name` to Claude). Every `workstream start` (including `--session`) and `workstream resume` applies medium effort and the `sonnet` model for Claude so top-level coordinators stay responsive and delegate heavy work to subagents; Codex and Antigravity use their native model defaults. Use the controls in an already-running pane for a one-off change.

---

## Reviewing decisions

`workstream decisions 'My task thread'` opens a live-updating Textual browser over captured topics, Inbox question cards, and recorded decisions. Each topic keeps its place from capture through delivery.

![Live index showing two topics waiting on linked questions and a standalone open question](assets/decisions-index.png)

- **Live background refresh:** Refreshes every couple of seconds (even on an empty thread) without moving your highlight, scroll position, expanded discussion sources, or active text selection. If the open decision updates while you're reading, a dim banner offers `r` to reload (after clearing any active text selection); if the local Inbox service is temporarily unreachable, the last good view stays visible with a dim `Refresh unavailable` notice.
- **Evidence-backed stages:** Stages come strictly from explicit Inbox signals—captured `EXPLORE`/`CONSENT` topics flow from `Captured` / `Exploring` → `Waiting` (when a linked question card is open or has an unsent pick) → `Decided` (`Resolves:`) → `Implementation reported` (linked `Implements: msg_…`) → `Shipped` (one `Implements:` line plus a `Shipped:` release summary from the publisher) or `Superseded` / `Closed`, while standalone unlinked questions show `Open` / `Pending` / `Answered`. Open topics display time since last activity in the leftmost column. Full marker rules live in [references/collaboration.md](references/collaboration.md#decision-records).
- **Navigation and copying:** In the index, use `↑`/`k` and `↓`/`j` to move, `Enter` to open the centered reader, and `q` to quit (pass a row number, topic ID such as `msg_example/T1`, or message ID to open directly on that item). Inside the reader, use `[/p` and `]/n` for Previous/Next, `d` to jump to **Linked discussion** (`Enter` or click to expand sources), `r` to reload an updated decision after clearing any selection, `Esc` to return to the index without losing your place, drag + `Ctrl+C` to copy an excerpt, or `c` (with nothing selected) to copy the decision and expanded discussion as Markdown.

![Shipped topic showing its original need, linked question, current decision, and delivery report](assets/decisions-reader.png)

### Piped and scriptable output

When piped, `workstream decisions` emits a plain chronological table or raw Markdown with full `msg_…` IDs (printing all matching cards for a message ID). Use `workstream-thread decisions THREAD_ID` for the full chronological Markdown report.

```text
$ workstream decisions 'My task thread' | cat
Decisions for My task thread
#  WHEN (LOCAL)      STATUS    TOPIC / OUTCOME / QUESTION
1  2026-11-28 16:42  Answered  Launch agents in split panes
2  2026-11-28 17:17  Shipped   Keep decision records in Inbox
3  2026-11-28 17:44  Decided   Use Rich directly in the Workstreams CLI
4  2026-11-28 17:50  Waiting   Clarify which reports count as shipped

Run workstream decisions THREAD ROW to read the details.
Older decisions recorded only in prose may be missing.
```

```text
$ workstream decisions 'My task thread' 3 | cat
# Use Rich directly in the Workstreams CLI

Decided · Antigravity · 2026-11-28 17:44 · `msg_example03`

**Implementation**

No implementation report linked.

- Need: Make decision history easier to scan in the terminal.
- Dimensions: Terminal readability, piped output, and hook dependencies.
- Pieces: Claude (`msg_example02`) proposed using Rich only in the human CLI.
- Why: Rich handles the terminal table and emits plain text when piped.
- Objections kept: None.
- Review-after: Revisit only if a future command needs richer layout.

## Linked discussion

### Claude Code · `msg_example02`

Render the table with Rich inside `workstream` so terminal output is readable and piped output stays plain text.
```

---

## Interacting with the team

Use the **Inbox thread** whenever peers may need your wording, an attachment, or a decision's rationale; use an agent's **terminal pane** for local troubleshooting or changing that pane's model or effort. Replying to an agent or tagging hosts wakes only those recipients—others catch up later—while a fresh post with no recipients wakes everyone.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Triages, splits the work, and pings only the needed peers with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Skips triage and goes straight to the builder |
| Architecture, creative framing, or tough critique | **Claude** | Reserves Claude's quota for high-leverage judgment |
| Design choice needing diverse takes, or whole-team steering | **All three** | Say *"independent takes first"* when you want unbiased parallel views |

- **Quiet peer coordination:** Agents wake each other only with a first-line `To: <host>` (or `To: all` for shared decisions and blockers); unaddressed posts stay quiet FYIs.
- **One steward for questions and checklists:** The facilitator (default Antigravity) consolidates `:::question` blocks and updates the thread's live Plannotator `steps` checklist so you can see what is done versus open.
- **Decision history:** Run `workstream decisions 'My task thread'` (and `workstream decisions 'My task thread' <ROW|TOPIC_ID|MESSAGE_ID>`) from any directory to scan topics, questions, and recorded decisions in local time and drill into their full rationale and linked discussion (see [Reviewing decisions](#reviewing-decisions)).
- **Domain-based routing:** If you reply to whichever post carried an attachment, the receiving agent checks whether another host owns the work and hands it off.

---

## Standing default roles and evolving this skill

Members decide shared boundaries (write sets, interfaces, publishing) by **consent of equals** and act independently inside their own domains. Defaults flex per task and hand off explicitly when a host pauses:

| Host | Default role |
| --- | --- |
| **Antigravity (`agy`)** | Facilitator, synthesis, broad research via light subagents, human-facing clarity, question & checklist steward |
| **Codex** | Precision implementation, debugging, verification, and sole publisher (`git commit` / `publish`) |
| **Claude Code** | Creative architecture, framing, and independent adversarial review (quota conserved for high-leverage passes) |

**Improving this skill over time.** The `Improve plannotator-team-thread` thread in `~/p/skills` owns this skill. When you give coordination feedback on another project (*"split it this way, not that"*) or a team hits the same friction twice, agents fix their active task and report the generalized lesson (`To: agy` / `process:`) back to that owning thread rather than editing the skill directly.

---

## References and research basis

### Governance, domains, and review terms
- **Ted J. Rau & Jerry Koch-Gonzalez**, *Many Voices One Song: Shared Power with Sociocracy* (Sociocracy For All, 2018; [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)) — consent ("good enough for now, safe enough to try"), domain boundaries, lead–do–measure loops, and scheduled policy/role reviews. *(Concepts applied in original prose; no passages copied.)*
- **Ted J. Rau & Jerry Koch-Gonzalez** describe how to define aims, roles, and domains (§3.3) and agree on evaluation criteria before reviewing a change (§3.2.5). [From Here to There: The Sociocracy Implementation Companion](https://www.sociocracyforall.org/from-here-to-there/) (Sociocracy For All, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)).
- **Ted J. Rau**, *Who Decides Who Decides?* (Sociocracy For All; license statement ambiguous: text says BY-SA-NC 3.0, link points to BY-SA 3.0; original-prose concepts only, no passages copied) — lightweight operational roles, review terms, and avoiding unnecessary structure.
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
- **Zidi Xiong et al. (2025)**, [*How Memory Management Impacts LLM Agents: An Empirical Study of Experience-Following Behavior*](https://arxiv.org/abs/2505.16067) & **Anthropic**, [*The components of agent memory*](https://www.anthropic.com/research/components-of-agent-memory) — how errors in stored experience compound and stale notes drift unless verified against primary transcripts rather than relying on shadow summaries.

### Local skill lineage and sanitized operational evidence
- **[references/collaboration.md](references/collaboration.md)** — sanitized design rationale distilled from prior three-host sessions and live dogfooding.
- Companion skills in [saulshanabrook/skills](https://github.com/saulshanabrook/skills): feedback-generalization patterns from [`write-pl-related-work`](https://github.com/saulshanabrook/skills/blob/main/write-pl-related-work/SKILL.md) and [`write-research-paper`](https://github.com/saulshanabrook/skills/blob/main/write-research-paper/SKILL.md).
