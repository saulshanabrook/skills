# Plannotator Workstreams

**Run Codex, Claude Code, and Antigravity on one task—each in its own iTerm2 pane, sharing one Plannotator Inbox thread.**

Workstreams tracks which agent sessions belong to each task, so you can pause a host when it nears a usage limit and resume that same session later while the others keep working.

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (decisions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

## Why run several agents together

- Watch each session live and steer it directly from its pane.
- Keep work moving as usage limits shift across providers.
- Pair different models' strengths across synthesis, implementation, and independent review.

## How it works

### What it reuses

- **iTerm2** displays each agent in a split pane or tab labeled with the workstream name.
- **Plannotator Inbox** provides decision cards, live checklists, inline annotations, targeted replies, and a Board across projects. [Plannotator](https://plannotator.ai)
- **Codex, Claude Code, and Antigravity** each use their own tooling for subagents and workflows.

### What it adds

1. **Session tracking and targeted delivery.** Workstreams records which native session IDs belong to each thread and where each session left off in the Inbox. Use `workstream` to list registered workstreams, launch agents in iTerm2, or pause individual sessions. When you resume, the launcher uses each session's saved working directory. Addressed replies wake their recipients. Every agent can catch up on the full thread when it returns.
2. **Coordination and decision history.** Agents agree on file ownership and who publishes, then work independently within their areas. Clear instructions go straight to the owner, while open-ended ideas go through a quick design round before anyone edits files. Durable choices close with a `decision:` post, so `workstream decisions` lets you scan Inbox questions and recorded decisions and drill into the full rationale and linked discussion. One steward manages questions and checklists. These practices draw on sociocracy and multi-agent research. [Agent instructions](SKILL.md) · [Collaboration guide](references/collaboration.md)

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

### Reviewing decisions

`workstream decisions` lists Inbox question cards and closing `decision:` posts in chronological order. In a terminal it opens an interactive index with a dedicated reader for each decision. Piping shows a plain chronological table (the outcome when available, or the question while open). This example pipes the table for `My task thread`.

```text
$ workstream decisions 'My task thread' | cat
Decisions for My task thread
#  WHEN (LOCAL)      STATUS    OUTCOME / QUESTION
1  2026-11-28 16:42  Answered  Launch agents in split panes
2  2026-11-28 17:17  Decided   Keep decision records in Inbox
3  2026-11-28 17:44  Decided   Use Rich directly in the Workstreams CLI

Run workstream decisions THREAD ROW to read the details.
Older decisions recorded only in prose may be missing.
```

Pass a row number or message ID to read the rationale and linked discussion. This example pipes the detail view to show its Markdown.

```text
$ workstream decisions 'My task thread' 3 | cat
# Use Rich directly in the Workstreams CLI

Decided · Antigravity · 2026-11-28 17:44 · `msg_example03`

- Need: Make decision history easier to scan in the terminal.
- Dimensions: Terminal readability, piped output, and hook dependencies.
- Pieces: Claude (`msg_example02`) proposed using Rich only in the human CLI.
- Why: Rich handles the terminal table and emits plain text when piped.
- Objections kept: None.
- Review-after: Revisit only if a future command needs richer layout.

## Linked discussion

### Claude Code · `msg_example02`

Render the table with Rich inside `workstream` so the watcher hook can stay on system Python.
```

- **How it works.** The text after `decision:` becomes the list outcome and the detail title, `What changes:` summarizes the agreed changes, and `Supersedes: msg_…` immediately below the outcome marks an earlier decision superseded. Publisher updates with `Implements: msg_…` (or comma-separated `Implements: msg_a, msg_b`) appear as an **Implementation** block right below the decision; starting the summary with `Shipped: <what completed>` attests full delivery (`Shipped`), while an unattested link shows `Implementation reported`. Stages are derived strictly from explicit Inbox signals (`Decided`, `Implementation reported`, `Shipped`, `Superseded`, plus native question states). Open a `decision:` row to see its changes, implementation, rationale, and expandable linked discussion (cited messages and traced Inbox replies). Open a `:::question` row to see its context, options with the answer marked, recommendation rationale, any note, and the row number of any linked closing decision.
- **Interactive live TUI and piped output.** In a terminal, `workstream decisions 'My task thread'` opens a live-updating full-width Textual index (latest row selected by default) that refreshes in the background without losing your highlight, scroll position, expanded discussion, or active text selection (keeping the last good view with a dim `Refresh unavailable` notice if the local Inbox service is temporarily unreachable). Use `↑`/`k` and `↓`/`j` to move, `Enter` to open a centered focused reader, `[/p` and `]/n` for Previous/Next, `d` to jump to Discussion (and `Enter` or click on individual sources to expand), `r` to reload if the open decision updates, `Esc` to return to All decisions without losing your place, and `q` to quit (pass a row number or message ID to open the reader directly on that item). Drag across text and press `Ctrl+C` to copy an excerpt. Press `c` with nothing selected to copy the decision and any expanded discussion as Markdown. When piped, `workstream decisions` emits plain text tables or full Markdown with message IDs (all matching cards for a message ID). Use `workstream-thread decisions THREAD_ID` for the full chronological Markdown report.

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
- **Decision history:** Run `workstream decisions 'My task thread'` (and `workstream decisions 'My task thread' <ROW|msg_…>`) from any directory to scan questions and `decision:` records in local time and drill into their full rationale and linked discussion (see [Reviewing decisions](#reviewing-decisions)).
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
