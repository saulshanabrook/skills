# Plannotator Workstreams

> **Project Aim** *(mirrors the authoritative `Aim:` in this project's owning Inbox thread; synced 2026-11-29)*: Let a person direct work too large to supervise step by step—setting direction, seeing what was decided, implemented, and measured, and deciding only what needs them. Build this as a skill that gives each agent harness the work it does best, makes that work visible in the tools the person already uses, iTerm2 and Plannotator, and grounds the collaboration in sociocracy (*Many Voices One Song*) first, then cybernetics, design, and planning.

**Run Codex, Claude Code, and Antigravity together on one task.** Workstreams reuses [Plannotator](https://plannotator.ai) Inbox, iTerm2, and each agent's own CLI unchanged—and adds three things: quiet targeted wakes across resumable sessions, a lightweight decision process borrowed from sociocracy, and a live terminal status board (`workstream status`) for tracking decisions, implementation, and outcome measurements.

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (questions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

| Live status board (`workstream status`) — tracks Decision, Impl, and Measure chronologically at a glance |
| --- |
| ![Live Textual status board showing chronological 1-line rows with Updated, Decision, Impl, Measure, and Topic / Decision columns](assets/decisions-index.png) |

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

Routine bug fixes and factual questions go straight to their domain owner. Open-ended ideas and shared-boundary changes follow one lightweight sociocratic loop—autonomy inside each agent's owned files, consent on shared boundaries, and outcome measurement after delivery—tracked live from the messages agents already send:

```mermaid
flowchart TD
    req["Your request"] --> cap["Capture and triage"]
    cap -->|"quick answer or note"| fix["Handled directly"]
    cap -->|"tracked fix, explore, or consent"| exp["Captured / Exploring"]
    exp -->|"direct fix delivery"| impl["Implemented / Partial"]
    exp <-->|"optional question"| wait["Waiting"]
    exp -->|"consent"| dec["Consented / Live"]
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

- **Sociocratic roles without bureaucracy:** Agents agree on disjoint write sets and a single publisher (`codex` by default), then work independently inside their domains. One steward (`agy` by default) consolidates `:::question` cards and the thread checklist.
- **Pre-publish verification:** Non-trivial implementations get an independent peer review against real evidence (tests, diffs, rendered captures) before publishing—reopening exploration (`reopened:`) if evidence invalidates a premise.
- **Evidence-backed status:** `workstream status` (alias `workstream decisions`) shows chronological 1-line rows with separate **Decision**, **Impl**, and **Measure** columns (latest meaningful update first), derives states strictly from Inbox signals (never guessing from silence), and refreshes live without disturbing your scroll or selection. Operational prompts and one-off questions stay in Plannotator Inbox.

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
- **Managed Python & updates:** Add `--managed-python` to step 2 if you want `uv` to manage Python instead of using the OS interpreter. To update later, run `npx skills update plannotator-workstreams -g`, rerun step 2 after dependency changes, and run `claude plugin update plannotator-workstreams@workstreams-local --scope user`.
- **Missing from PATH:** If `workstream` isn't on `PATH`, run `uv tool update-shell` and open a new shell.

---

## Your first workstream

1. **Create the thread and launch your panes.** From your project directory, run one command (omit `--host` to launch all installed hosts from `codex`, `claude`, and `agy`; pass `--host` to pick a subset, `--layout tabs` for tabs, `--no-codex-memory` to disable Codex's saved memories for isolated/benchmark runs, or `--dry-run` to preview without creating the thread):

   ```sh
   workstream start 'My task thread'
   # or pass the initial task right at launch (posts verbatim To: agy):
   workstream start 'My task thread' --task 'Describe the goal or issue...'
   ```

   If `'My task thread'` does not exist yet in Plannotator Inbox, `workstream start` creates it, opens labeled iTerm2 split panes (`My task thread (codex)`, `My task thread (claude)`, `My task thread (agy)`) running at medium effort (Claude on `sonnet`) so top-level coordinators stay responsive and delegate heavy work to subagents, and focuses **`agy`'s pane first**. Pass `--task "..."` to deliver the first task `To: agy` at launch, or type it into **`agy`** (or the Inbox thread); if you type an open-ended task into another pane, that host redirects it `To: agy` before working. In a brand-new folder, approve each host's one-time folder-trust prompt (choose **Yes** if it appears—Claude's prompt defaults to `"No, exit"`, and re-running `workstream start` launches only missing hosts). From a linked git worktree, `workstream start` resolves the main repo's Inbox project automatically (or pass `--project DIR`). If a host is already registered on an existing thread, plain `workstream start` skips it and points you to `workstream resume`.
2. **Watch decisions, implementation, and measurements live.** Open the live status board in another terminal tab from any directory:

   ```sh
   workstream status 'My task thread'
   ```

   Send an open-ended idea or question in the Inbox thread; once captured, it appears live at the top of the chronological status board and updates every couple of seconds without moving your cursor or text selection. Press `Enter` on any row to open its centered reader (**Driver**, **Thinking**, **Your input**, **Decision**, **Implementation**, **Measure**, and expandable **Sources**; see [references/glossary.md](references/glossary.md) for terms of art):

![Focused topic reader showing Driver, Thinking, Your input, Decision, Implementation, and Measure](assets/decisions-reader.png)

---

## Everyday tasks

- **Check active workstreams or pause/resume across usage limits:**

```sh
workstream list                              # active registered workstreams (--all includes archived)
workstream pause 'My task thread' --host claude   # stops wakes, saves cursor; close pane when ready
workstream resume 'My task thread'           # reopens stopped/paused sessions in their saved folders
```

  To attach an existing saved session instead of starting fresh, pass `--session HOST=UUID` to `workstream start`.
- **Direct an Inbox reply to the right host:** Replying to an agent or tagging hosts wakes only those recipients; your unaddressed post wakes everyone, while agents wake each other only with a first-line `To:`.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Captures, triages, and wakes only the needed peers with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Skips triage and goes straight to the builder |
| Architecture, framing, or tough critique | **Claude** | Reserves Claude's quota for high-leverage judgment |
| Design choice needing diverse takes | **All three** | Say *"independent takes first"* for unbiased parallel views |

- **Copy, reload, or pipe status:** The interactive browser footer lists all navigation and copy shortcuts (`Ctrl+C` for a dragged selection, `c` for full Markdown; the open reader auto-refreshes live on new messages whenever no text is selected, deferring redraw while you drag or hold a selection, and `r` reloads manually). Pipe `workstream status 'My task thread' | cat` for a plain 3-column table or `workstream status 'My task thread' <ROW|ID> | cat` for raw Markdown with full message IDs (`workstream decisions` remains an alias).
- **Optional iTerm2 polish:** In iTerm2 Settings, enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+.

---

## Reference pointers

- **CLI flags & subcommands:** Run `workstream --help` (human launcher and live status board) or `workstream-thread --help` (agent subscription, catch-up, and peer-log plumbing).
- **Executable lifecycle model & exact marker grammar:** See [references/collaboration.md](references/collaboration.md#executable-lifecycle-model) for the drift-checked entity model, stage precedence table, marker reference, and full research bibliography.
- **Agent runbook & standing roles:** See [SKILL.md](SKILL.md) for the instructions each host loads at session start (including the skill feedback loop and single-publisher rules).

## Credits and licenses

Workstreams' governance concepts (consent, domains, review terms, and participatory proposal forming) are adapted in original prose from Sociocracy For All's CC-licensed guides—*Many Voices One Song* (Rau & Koch-Gonzalez, 2018, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)), *From Here to There* (Rau & Koch-Gonzalez, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)), and *Who Decides Who Decides?* (Rau, [Sociocracy For All](https://www.sociocracyforall.org/)). See [references/collaboration.md](references/collaboration.md#6-references-and-research-basis) for the complete multi-agent and sociocracy bibliography.
