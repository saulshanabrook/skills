# `plannotator-workstreams` — Human Guide

Run **Codex**, **Claude Code**, and **Antigravity (`agy`)** together on one local [Plannotator](https://plannotator.ai) Inbox workstream—each in its own iTerm2 pane or tab, with clear roles, low chatter, and easy pause/resume as usage limits shift.

*(For agent-facing rules and CLI reference, see [SKILL.md](SKILL.md) and [references/collaboration.md](references/collaboration.md).)*

## Goals

- **Watch and steer each agent transparently:** run each host in its own visible terminal pane or tab under one synced work-stream name so you can observe, redirect, pause, or resume any agent at will.
- **Smooth usage limits across providers:** stop and restart individual hosts as capacity or weekly quotas shift—without losing cursors, working directories, or blocking the remaining active hosts.
- **Combine strengths and diversity of opinion:** pair heterogeneous model families for sharper designs and independent adversarial review, while trusting each harness to run its own native subagents, workflows, and swarms cleanly instead of forcing one wrapper over all three.
- **Maximize throughput, minimize bureaucracy:** use consent only at shared boundaries (file/worktree write sets, interfaces, publishing), keep top-level coordinators thin and responsive with task-matched subagents, and wake peers only when addressed (`To:`).
- **Reuse [Plannotator](https://plannotator.ai)'s built-in collaboration UI:** instead of inventing a custom dashboard, build directly on Plannotator Inbox—interactive decision cards (`:::question`) with recommendations, live per-thread `steps` checklists so you can see what's done versus open at a glance, inline text/code/file annotations, recipient-targeted replies, and global Board cards across projects.
- **Keep durable state clean and improve the process over time:** store multi-session state outside project checkouts (`~/p/workstreams`) so git worktrees never strand untracked notes, run brief evidence-grounded stream reviews, and fold recurring lessons back into the skill through its owning maintenance thread.

## What it looks like

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (decisions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

The maintenance thread still uses its original name, **Improve plannotator-team-thread**.

---

## 1. One-time setup (new Mac)

Install Plannotator, iTerm2, Python 3.9 or later, and the agent CLIs you plan to use. The Skills CLI uses Node.js and npm. Make sure `~/.local/bin` is on your `PATH`. Each block below works independently in fish, zsh, and bash.

1. **Install the skill for Codex and Antigravity.** The [Skills CLI](https://github.com/vercel-labs/skills) stores the files in `~/.agents/skills/plannotator-workstreams` for Codex and links them into Antigravity's global skill directory, `~/.gemini/config/skills/`. Claude Code gets its copy in step 3.
   ```sh
   # Install only this skill for Codex and Antigravity (Claude gets both the skill and hook via the plugin below)
   npx skills add saulshanabrook/skills --skill plannotator-workstreams -a codex -a antigravity -g
   ```
   For a live git checkout, clone [the skills collection](https://github.com/saulshanabrook/skills) and link the `plannotator-workstreams/` folder into the skill directories above.
2. **Symlink the CLI commands** into `~/.local/bin` (must be symlinks, not copies, so sibling imports resolve; omits `-f` so a conflicting command is reported rather than overwritten):
   ```sh
   # Expose workstream and workstream-thread on PATH (npx skills installs skill folders, not binaries)
   chmod +x ~/.agents/skills/plannotator-workstreams/scripts/team.py ~/.agents/skills/plannotator-workstreams/scripts/workspace.py
   mkdir -p ~/.local/bin
   ln -s ~/.agents/skills/plannotator-workstreams/scripts/team.py ~/.local/bin/workstream-thread
   ln -s ~/.agents/skills/plannotator-workstreams/scripts/workspace.py ~/.local/bin/workstream
   ```
3. **Install the Claude Code plugin** once so plain `claude` loads both `SKILL.md` and the auto-subscribe hook:
   ```sh
   # Register Claude Code's auto-subscribe hook and skill (npx skills installs skills, not Claude plugins)
   claude plugin install plannotator-workstreams --marketplace ~/.agents/skills/plannotator-workstreams --scope user
   ```
4. **Optional — private workstream repo** for per-workstream `STATE.md` files (keeps notes out of project git checkouts and safe across git worktrees):
   ```sh
   mkdir -p ~/p/workstreams && git -C ~/p/workstreams init
   ```

To update this skill later, run `npx skills update plannotator-workstreams -g`, then run `claude plugin update plannotator-workstreams@workstreams-local --scope user` if you use Claude Code. If your existing command links point into `claude-plugin/scripts/`, replace those links with the `scripts/` paths in step 2. Re-run `chmod +x` if needed.

---

## 2. Launching, pausing, and resuming a workstream

Ask one agent in your project to open the Inbox thread first. This example starts with Codex. Prompt it with “Use `plannotator-workstreams` to start a thread named ‘My task thread’ in this repo, join, and subscribe.” Then run `workstream` from that directory to open the other hosts. Use the exact thread name or its `msg_…` ID. For `workstream start`, pass `--project DIR` when launching from another directory.

```sh
# List registered workstreams across projects (add --project DIR to filter)
workstream list

# Start the remaining hosts in split panes (add --layout tabs for tabs instead)
# If you created the thread yourself with no running agent yet, include all three --host flags.
workstream start 'My task thread' --host claude --host agy

# Pause one host when conserving quota (stops Inbox wakes, keeps its cursor; close its pane when ready)
workstream pause 'My task thread' --host claude

# Resume any stopped/paused sessions later (skips already-running panes)
workstream resume 'My task thread'
```

Useful flags: `--layout split|tabs`, `--cwd HOST=DIR` (if a host works in a different repo or worktree), `--session HOST=UUID` (if a host has multiple registrations), and `--dry-run` (preview commands without opening iTerm2).

Run `workstream pause` or `workstream resume` from any directory. They look up registered workstreams across projects by name or ID. If two workstreams share a name, use the thread ID or add `--project DIR`.

### How directories and worktrees work
A workstream is tied together by its **thread name**, not limited to a single folder:
- **Inbox project (`--project DIR`, default current directory):** the folder where the Inbox thread was created—used by Plannotator and `workstream` to locate the thread's journal.
- **Per-host working directory (`--cwd HOST=DIR`):** on `workstream start`, each newly launched host starts in your current directory unless you override it for that host. For example, to look up a thread in `~/p/repo-a` while starting Claude in a separate worktree or repo:
  ```sh
  workstream start 'My task thread' --project ~/p/repo-a --host claude --cwd claude=~/p/repo-b
  ```
- **Resuming later:** `workstream resume` reads each host's native session metadata and reopens every pane in its own saved checkout or worktree automatically. For multi-day or multi-repo streams, `~/p/workstreams/<stream-slug>/STATE.md` records each host's checkout/worktree and write set so resumed agents know where to work without guessing.

**What the launcher handles automatically:**
- Starts every host with permission prompts disabled (using each host's real bypass flag).
- Names iTerm2 panes `Thread (host)` and passes `--name` to Claude so sessions match the Plannotator thread name.
- Starts fresh top-level sessions at **medium effort** (with Claude on the `sonnet` family alias) so coordinators stay responsive and delegate heavy work to subagents. If you want a different model or reasoning level after startup, set it directly in that pane's TUI.
- On `resume`, preserves each session's native working directory and whatever model/effort you set in its TUI, and seeds a rejoin/catch-up prompt when resuming a paused host.

---

## 3. How to interact with the team

### Who to tag on a new idea
Use the Inbox when peers may need to see your wording, an attachment, or the reasoning behind a decision. Reply to an agent or tag the people you want to wake. Other agents can read the same post during catch-up. A fresh post with no recipients wakes everyone. Use a terminal for quick troubleshooting or context you want to keep with one session.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Triages, splits the work, and pings only the peers needed with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Skips triage and goes straight to the builder |
| Architecture, creative framing, or tough critique | **Claude** | Uses Claude's quota where high-level judgment pays off most |
| Design choice needing diverse takes, or whole-team steering | **All three** | Say *"independent takes first"* when you want unbiased parallel views |

### How agents talk to each other (and stay quiet)
- Agents wake each other **only** by starting a post with `To: <host>` (or `To: all` for shared decisions and blockers). Posts without a `To:` line are quiet FYIs that peers pick up during normal `catch-up` without burning wake turns—and you can read everything in the thread any time.
- **Let agents route questions through one steward:** Agents draft `:::question` blocks to the question steward (default Antigravity) so you don't get duplicate questions in the Inbox.
- **Private terminal nudges:** If you narrow scope or add a requirement inside one host's terminal, it will restate that update in the shared thread so the other hosts don't build to stale constraints.

### Checking and managing capacity
- **See registered workstreams.** Run `workstream list` for names, Inbox projects, joined hosts, and thread IDs. Add `--project DIR` to filter the list. A host marked `(paused)` has notifications disabled. Run `workstream-thread status THREAD_ID` for per-session details.
- **Pause or resume a host:** run `workstream pause 'My task thread' --host HOST` whenever a host nears its usage limit, then close its pane. Its files stay frozen until handed off or resumed, consent never waits on a paused member, and roles pass explicitly to an active peer. Run `workstream resume 'My task thread'` when capacity returns.

---

## 4. Standing default roles (and how they flex)

Members govern shared boundaries (file/worktree write sets, interfaces, publishing) by **consent of equals**, then work autonomously inside their own write set without micro-syncing:

| Host | Default role |
| --- | --- |
| **Antigravity (`agy`)** | Facilitator, synthesis, broad research via light subagents, human-facing clarity, and question steward |
| **Codex** | Precision implementation, debugging, verification, and sole publisher (`git commit` / `publish`) |
| **Claude Code** | Creative architecture, framing, and independent adversarial review (quota conserved for high-leverage passes) |

These are defaults—override them on any task when a different split fits better, or hand roles off explicitly when a host pauses. The facilitator is never on anyone's critical path.

---

## 5. State, checklists, and improving this skill

- **Live checklist in Plannotator:** The facilitator (default Antigravity) keeps the thread's built-in Plannotator `steps` checklist current as your feedback arrives, so you always have one live view of what's done versus still open (and optional Board `card` entries track whole workstreams across repos).
- **One state folder per workstream:** Any thread that more than one agent works on gets a small `~/p/workstreams/<stream-slug>/STATE.md` (committed locally in your private `~/p/workstreams` repo—ordinary one-off single-agent Inbox questions don't need one), created at thread start and rewritten only at domain splits, pauses, handoffs, or grounded milestone/close reviews. Repo-local notes are checked into a project only when other collaborators need them.
- **Improving this skill over time:** The `Improve plannotator-team-thread` thread in `~/p/skills` owns this skill. When you give coordination feedback on any other project (*"split it this way, not that"*) or a team hits the same friction twice, agents fix their active task and report the generalized lesson (`To: agy` / `process:`) back to that owning thread rather than editing the skill directly.

---

## 6. References and research basis

This workflow adapts ideas from sociocracy, multi-agent engineering literature, empirical team/memory research, and local multi-host runs:

### Governance, domains, and review terms
- **Ted J. Rau & Jerry Koch-Gonzalez**, *Many Voices One Song: Shared Power with Sociocracy* (Sociocracy For All, 2018; CC BY-SA 3.0) — consent ("good enough for now, safe enough to try"), domain boundaries, lead–do–measure loops, and scheduled policy/role reviews. *(Concepts applied in original prose; no passages copied.)*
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
