# Plannotator Workstreams

> **Aim:** Let a person direct work too large to supervise step by step—setting direction, seeing what was decided, implemented, and measured, and deciding only what needs them. Build this as a skill that reuses existing tools (iTerm2, [Plannotator](https://plannotator.ai), and each agent's own CLI) to give each harness the work it does best, grounded in cybernetic feedback loops—Endenburg's sociocracy ([Romme & Endenburg](https://doi.org/10.1287/orsc.1050.0169); *Many Voices One Song*) for peer governance and Agent Cybernetics ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)) for measuring and improving both the work and the process.

**Run Codex, Claude Code, and Antigravity together on one task.** Workstreams adds just three things on top of your existing tools: quiet targeted wakes across resumable sessions, lightweight decision/measure headers, and a live terminal status board (`workstream status`).

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (questions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

| Live status board (`workstream status`) — Decision, Impl, and Measure at a glance | Focused topic reader (`Enter` on any row) |
| --- | --- |
| ![Live Textual status board showing chronological 1-line rows with Updated, Decision, Impl, Measure, and Topic / Decision columns](assets/decisions-index.png) | ![Focused topic reader showing Driver, Thinking, Your input, Decision, Implementation, and Measure](assets/decisions-reader.png) |

---

## Install (macOS)

Install [Plannotator](https://plannotator.ai), iTerm2, [uv](https://docs.astral.sh/uv/), Node.js with npm, and the agent CLIs you plan to use. These commands work in fish, zsh, and bash.

```sh
# 1. Install the skill files for Codex and Antigravity (Claude gets the skill + hook via step 3)
npx skills add saulshanabrook/skills --skill plannotator-workstreams -a codex -a antigravity -g

# 2. Install workstream and workstream-thread onto PATH (required before enabling Claude's plugin hook)
uv tool install -e ~/.agents/skills/plannotator-workstreams

# 3. Register Claude Code's auto-subscribe hook and skill (from the local marketplace `workstreams-local`)
claude plugin install plannotator-workstreams --marketplace ~/.agents/skills/plannotator-workstreams --scope user
```

- **Permission safety note:** `workstream start` and `workstream resume` launch each host with its permission-bypass flag enabled so multi-agent panes don't stall on prompts. Run `workstream start … --dry-run` first to inspect the exact commands.
- **Native multi-agent orchestration (optional, off by default):** Hosts stay on lightweight coordinator defaults and default to `ask` before using gated native orchestration (such as `agy` `swarm`, Claude `Workflow`, or other features requiring explicit opt-in). To grant standing authorization once (hosts choose the smallest useful group for the task and log each child's model, effort, and available cost), run `workstream config set orchestration allow` (or accept the one-time prompt on your first interactive `workstream start`). Inspect or revoke it anytime with `workstream config get orchestration` and `workstream config set orchestration ask`. A single stronger child follows the host’s usual delegation rules. Any approval enforced by the host still applies.
- **Managed Python & updates:** Add `--managed-python` to step 2 if you want `uv` to manage Python instead of using the OS interpreter. To update later, run `npx skills update plannotator-workstreams -g`, rerun step 2 after dependency changes, and run `claude plugin update plannotator-workstreams@workstreams-local --scope user`.
- **Missing from PATH:** If `workstream` isn't on `PATH`, run `uv tool update-shell` and open a new shell.

---

## Quickstart

1. **Start a workstream from your project directory:**

   ```sh
   workstream start 'My task thread' --task 'Describe the goal or issue...'
   ```

   This creates the Inbox thread, opens labeled iTerm2 split panes (`codex`, `claude`, `agy`), focuses **`agy`** first, and sends your initial task `To: agy`. In a brand-new folder, approve each host's one-time folder-trust prompt (Claude's prompt defaults to `"No, exit"`).

2. **Watch progress and give feedback in the right place:**
   - **Plannotator Inbox:** Primary place to read summaries, answer `:::question` cards (answer them here, not in a terminal pane), and steer the team.
   - **Live status board (`workstream status 'My task thread'`):** Open in another terminal tab to watch registered-host presence and last-post above each topic's **Decision**, **Impl**, and **Measure** live; press `Enter` on any row to open its full reader (**Driver**, **Thinking**, **Your input**, **Decision**, **Implementation**, **Measure**, and **Sources**).
   - **iTerm2 agent panes:** Low-level live tool output and optional direct steering—not where decisions or status are recorded (typing an open-ended task into Codex or Claude redirects it `To: agy` before working).

---

## How-to guides

- **Customize launch options & recover missed hosts:** Omit `--task` to type your first task into `agy` or the Inbox thread; re-running `workstream start` launches only missing hosts (useful if a folder-trust prompt exited). Useful `workstream start` flags: `--host codex --host claude` (subset of hosts), `--layout tabs`, `--session HOST=UUID` (reopens a saved native session), `--project DIR` (override auto-detected main repo from a linked worktree), `--no-codex-memory` (disable Codex saved memories for isolated/benchmark runs), and `--dry-run` (preview commands without creating the thread).
- **Check active workstreams or pause/resume across usage limits:**

```sh
workstream                                   # browse workstreams and decisions in a terminal
workstream list                              # registered workstreams, newest Inbox post first (--all includes archived)
workstream pause 'My task thread' --host claude   # stops wakes, saves cursor; close pane when ready
workstream resume 'My task thread'           # reopens stopped/paused sessions in their saved folders
```
- **Direct an Inbox reply to the right host:** Replying to an agent or tagging hosts wakes only those recipients; your unaddressed post wakes everyone, while agents wake each other only with a first-line `To:`.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Captures, triages, and wakes only the needed peers with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Skips triage and goes straight to the builder |
| Architecture, framing, or tough critique | **Claude** | Reserves Claude's quota for high-leverage judgment |
| Design choice needing diverse takes | **All three** | Say *"independent takes first"* for unbiased parallel views |

- **Copy, reload, or pipe status:** The interactive browser footer lists all navigation and copy shortcuts (`Ctrl+C` for a dragged selection, `c` for full Markdown; the open reader auto-refreshes live on new messages whenever no text is selected, deferring redraw while you drag or hold a selection, and `r` reloads manually). Pipe `workstream status 'My task thread' | cat` for a plain-text table or `workstream status 'My task thread' <ROW|ID> | cat` for raw Markdown with full message IDs (`workstream decisions` remains an alias).
- **Review workstream health:** Run `workstream health 'My task thread'` for an on-demand snapshot, or add `--json` for source message IDs, native counter scope, and missing observations. Open **Health** with `h` from the status index, refresh with `r`, and return with `h` or `Esc`. Follow-through signals use explicit Inbox records. Project cursor distance is measured in bytes, and native activity is the last logged event. The snapshot reads up to 2 MiB from each native log. Session token counts can include other work, and some counters cover only the observed tail. An Ask with no direct reply is a cue to inspect the source.
- **Optional iTerm2 polish:** In iTerm2 Settings, enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+.

---

### Enable the handoff Stop hook

The optional Stop hook gives a registered agent one more turn when it is
about to stop with a result it explicitly accepted and still owes the Inbox.
[Handoff markers and examples](references/collaboration.md#turn-end-checks-for-accepted-handoffs)
describe how to record a delivery, a wait, or a transfer.

Use `command -v workstream-stop-hook` after installing or refreshing the
Workstreams CLI. Merge the hook into the native configuration below, use the
absolute path from that command, and start a new session. Keep any existing
Stop handlers and use the host's normal hook trust controls.

For Codex (`~/.codex/hooks.json`) or Claude Code
(`~/.claude/settings.json`), append this to the existing `hooks.Stop` list.
Change the final argument to `claude` for Claude Code.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {"type": "command", "command": "/absolute/path/workstream-stop-hook codex", "timeout": 5}
        ]
      }
    ]
  }
}
```

For Antigravity (`.agents/hooks.json` in the workspace), add a named hook
group.

```json
{
  "workstreams": {
    "Stop": [
      {"type": "command", "command": "/absolute/path/workstream-stop-hook agy", "timeout": 5}
    ]
  }
}
```

## How it fits together

Workstreams keeps [Plannotator](https://plannotator.ai) Inbox as the single shared record—no separate status file and no extra status-only chat posts. Three layers keep responsibilities clear:

```mermaid
flowchart TD
    subgraph plannotator["1 · Plannotator Inbox"]
        inbox["Per-project journals: messages, questions, and steps"]
    end
    subgraph projected["2 · Derived by Workstreams"]
        proj["Aim, topics, decisions, implementation, measurements, and To: wakes"]
    end
    subgraph local["3 · Local session state"]
        state["Host registrations, read cursors, and pause flags"]
    end
    inbox -->|"read-only projection"| proj
    inbox -->|"local wake and catch-up"| state
```

| Layer | Reused unchanged | Added by Workstreams |
| --- | --- | --- |
| **Workspace** | iTerm2 split panes and tabs | `workstream start/pause/resume` launches and reopens each host in its saved directory |
| **Agent harnesses** | Codex, Claude Code, and Antigravity's native subagents and tools | Disjoint write sets, single publisher, and quiet `To:` peer wakes |
| **Shared record** | Plannotator Inbox threads, `:::question` cards, attachments, and `steps` | Sociocratic topic → decision → implementation → measure conventions and the live `workstream status` board |

**Key terms:** a **workstream** is one shared Inbox thread spanning one or more repos; a **host** is one top-level agent session (`codex`, `claude`, or `agy`); a **wake** (`To:`) notifies addressed peers while leaving other posts quiet FYIs. See [references/glossary.md](references/glossary.md) for the full glossary of sociocracy, cybernetics, and workstream terms.

### How a topic moves from Decision to Implementation to Measure

Intake matches the ceremony to the uncertainty rather than the number of open panes: clear fixes (`FIX`) go straight to their domain owner, formed shared proposals (`CONSENT`) go straight to consent, and open or contested design choices (`EXPLORE`) run full **Proposal Forming** (`Driver → Dimensions → Pieces → Proposal → Consent`) before coding. Everything is projected live from the messages agents already send:

```mermaid
flowchart TD
    req["Your request"] --> cap["Capture and triage"]
    cap -->|"quick answer or note"| ans["Handled directly"]
    cap -->|"clear fix (FIX)"| impl["Implemented / Partial"]
    cap -->|"formed proposal (CONSENT)"| con["Consent check"]
    cap -->|"open design (EXPLORE)"| exp["Proposal Forming (Driver → Dimensions → Pieces)"]
    exp <-->|"optional :::question"| wait["Waiting"]
    exp -->|"synthesized proposal"| con
    con -->|"consent"| dec["Consented / Live"]
    dec -->|"shipped / partial"| impl
    impl -->|"Measured: working"| wrk["Working"]
    impl -->|"Measured: adjust"| adj["Adjust (fix & re-measure)"]
    adj -->|"Measured: working"| wrk
    impl -->|"Measured: reopen"| mreo["Reopen recommended"]
    mreo -.->|"reopened:"| reop["Reopened"]
    dec -.->|"reopened:"| reop
    impl -.->|"reopened:"| reop
    reop -->|"replacement decision"| dec
    dec -.->|"Withdrawn: / closed:"| cls["Withdrawn / Closed"]
```

Any topic with a current decision can reopen (`reopened:`) before or after delivery; see [references/collaboration.md](references/collaboration.md#executable-lifecycle-model) for the full replay-checked diagram and precedence table.

- **Specialized roles without bureaucracy:** Disjoint write sets and a single publisher (`codex` by default) maximize coverage instead of redundant overlap; one steward (`agy` by default) consolidates `:::question` cards and `steps`.
- **Lightweight coordinators, right-sized subagents:** Top-level panes stay on mid-tier defaults for intake and coordination. Delegate mechanical scans *down* to fast subagents, and high-impact design critiques, subtle bugs, or deep reviews *up* to a stronger model or higher effort where the host supports it.
- **Closed-loop verification & self-check:** Non-trivial implementations get a strictly read-only independent peer review against real evidence before publishing (reopening `EXPLORE` if a premise fails), and close-out runs a brief second-order process self-check (`Measured:`, participation, parser warnings).
- **Evidence-backed status:** `workstream status` (alias `workstream decisions`) shows a compact registered-host presence and last-post line above chronological 1-line rows with separate **Decision**, **Impl**, and **Measure** columns derived strictly from Inbox signals, refreshing live without disturbing scroll or selection. Operational prompts and one-off questions stay in Plannotator Inbox.

---

## Reference pointers

- **CLI flags & subcommands:** Run `workstream --help` (human launcher and live status board) or `workstream-thread --help` (agent subscription, catch-up, and peer-log plumbing).
- **Executable lifecycle model & exact marker grammar:** See [references/collaboration.md](references/collaboration.md#executable-lifecycle-model) for the drift-checked entity model, stage precedence table, marker reference, and full research bibliography.
- **Agent runbook & standing roles:** See [SKILL.md](SKILL.md) for the instructions each host loads at session start (including the skill feedback loop and single-publisher rules).

## Credits and licenses

Workstreams draws on two branches of cybernetic systems design:
- **Sociocracy (peer governance):** Adapted in original prose from Sociocracy For All's CC-licensed guides—*Many Voices One Song* (Rau & Koch-Gonzalez, 2018, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)), *From Here to There* (Rau & Koch-Gonzalez, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)), and *Who Decides Who Decides?* (Rau, [Sociocracy For All](https://www.sociocracyforall.org/)), grounded in Endenburg's cybernetics-informed circular organization ([Romme & Endenburg, 2006](https://doi.org/10.1287/orsc.1050.0169)).
- **Agent Cybernetics (feedback, variety & self-regulation):** Informed by Wang et al., *The Agent Use of Agent Beings: Agent Cybernetics Is the Missing Science of Foundation Agents* ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)).

See [references/collaboration.md](references/collaboration.md#6-references-and-research-basis) for the complete bibliography.
