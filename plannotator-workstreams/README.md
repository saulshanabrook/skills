# Plannotator Workstreams

**Run Codex, Claude Code, Antigravity and optional DeepSeek Harness together on one task.** Workstreams builds on iTerm2, [Plannotator](https://plannotator.ai), and each agent's native CLI to add three lightweight pieces:

- **Quiet, targeted peer wakes** across resumable local sessions (`To:`)
- **Lightweight decision and delivery headers** read directly from Plannotator Inbox—no separate ledger files
- **A compact terminal diagnostic** (`workstream status`) showing host activity, quota pace, unanswered replies, and open topics

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (questions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

---

## Getting Started (macOS Apple Silicon)

Install [Plannotator](https://plannotator.ai) first. Then install iTerm2 (optional—needed only for automatic split panes), whichever agent CLIs you plan to use, and Workstreams via Homebrew. All commands below work in fish, zsh, and bash.

### 1. Install the CLIs

```sh
# Install iTerm2 and any subset of Codex, Claude Code, and Antigravity
brew install --cask iterm2 codex claude-code antigravity-cli

# Tap this repo and install workstream + workstream-thread (also installs uv and gh)
brew tap saulshanabrook/skills https://github.com/saulshanabrook/skills
brew install saulshanabrook/skills/plannotator-workstreams
```

Check `workstream --version` once installed. *(Developing from a local checkout instead of Homebrew? Run `uv tool install -e ./plannotator-workstreams --managed-python --python 3.15.2`.)*

**Optional DeepSeek Harness (DSH).** Default launches include a configured `dsh` on PATH. An incomplete setup prints a skip reason. Set up `dsh --profile dsh-tui` with Luminal Slow and the Plannotator plugin before using it. This sends task context to Luminal and incurs API charges. Use explicit `--host` selections to leave it out. See [DSH setup and permissions](docs/reference.md#deepseek-harness).

### 2. Link skills and turn on Plannotator Inbox

```sh
workstream setup
plannotator inbox --open
```

- Setup checks Plannotator Inbox status and allows a stopped Inbox. Run `plannotator inbox --open` before `workstream doctor` or a live `workstream start`. Workstreams does not require Ghost support.
- `workstream setup` symlinks `plannotator-workstreams` into `~/.agents/skills/` for Codex, Antigravity and DeepSeek Harness and installs the Claude Code plugin (`plannotator-workstreams@workstreams-local`).
- `plannotator inbox --open` starts the local Inbox server and connects MCP for Codex and Antigravity. If you use Claude Code, install Plannotator's Claude plugin once: `claude plugin install plannotator --marketplace backnotprop/plannotator --scope user`.

### 3. Verify your setup

```sh
workstream doctor
```

`workstream doctor` is read-only—it checks `uv`, `workstream`, `plannotator`, your installed agent CLIs, skill/plugin wiring, the Inbox listener, and iTerm2 without starting servers.

### 4. Start your first workstream

From your project directory:

```sh
workstream start 'My task thread' --task 'Describe the goal or issue...'
```

This creates a shared Inbox thread, opens labeled iTerm2 split panes for your installed CLIs, opens the Plannotator Inbox thread automatically, focuses **Antigravity (`agy`)** (or the first launched host), and sends `--task` to that host.

> **First-run prompts:** `workstream start` and `resume` pass permission-bypass flags so panes do not stall on prompts—run with `--dry-run` first to preview commands (or launch manually outside iTerm2). On first launch, approve macOS Automation for iTerm2, folder trust, and Claude's one-time permission warning ([details](docs/reference.md#first-run-prompts-and-permission-settings)). Antigravity defaults to `gemini-4-neon-high`; pass `--agy-model default` to use your account default.

### 5. Interact with your team and watch progress

**Default workflow: just message Antigravity (`agy`) in Plannotator Inbox.**

You do not need to manage which agent does what. Reply to or tag **Antigravity** in the Inbox thread with new requests, follow-ups, or course corrections—Antigravity acts as your facilitator, triages the work, wakes Codex or Claude Code only when needed, and comes back to you with concise summaries and `:::question` decision cards.

If your stream has no Antigravity session, reply to a participating agent. For direct routing, see [Optional direct host tagging](docs/reference.md#optional-direct-host-tagging-in-plannotator-inbox).

Work across two clear surfaces—each has one job:

- **Plannotator Inbox (your main home):** Read summaries, answer `:::question` cards (answer them here, not in a terminal pane), and track the live checklist.
- **iTerm2 agent panes:** Optional low-level view of live tool output—not where decisions or status live.

When you want an on-demand terminal snapshot of registered hosts, quota pace, pending blind pieces, unanswered replies, or open topics, run `workstream status`.

---

## How-to guides

### Launch, pause, resume, and switch streams

From a project folder with one open workstream, you can omit the thread name on `workstream status`, `start`, `resume`, `pause`, `monitor`, and `feedback`:

```sh
workstream                # List active workstreams (same as workstream list)
workstream status         # Print compact host, quota, owed-reply, and topic status
workstream pause          # Stop wakes and stall supervision, preserving read cursors
workstream resume         # Reopen paused sessions in their saved directories
```

When a directory has multiple streams (or you're working across projects), pass the thread name or ID explicitly:

```sh
workstream list --all
workstream start 'My task thread' --host claude --host agy --project "$PROJECT"
workstream pause 'My task thread' --host claude
workstream resume 'My task thread'
```

See [Workspace commands and flags](docs/reference.md#workspace-commands-and-flags) for `--cwd`, `--layout tabs`, `--session`, `--agy-model`, and [Manual join and watcher recovery](docs/reference.md#manual-join-and-watcher-recovery) when recovering a subscription or joining manually.

### Tune notifications, closeout feedback, and orchestration

- **Pane alerts.** `workstream start` and `resume` mute Claude Code and Antigravity alerts for those panes. Codex uses your usual notification settings, including any `notify` hook. To mute routine peer chimes in Inbox while keeping `:::question` cards loud, set `"inboxSound": {"when": "asks"}` in Inbox Settings (or `~/.plannotator/config.json`).
- **Closeout feedback (`workstream feedback`):** Defaults to `github` (posts a redacted preview `:::question` card and submits only after you approve *Send as shown*). Configure with `workstream config set feedback thread:<thread-id>` (relays to that thread and wakes its active `agy`) or `off`.
- **Multi-agent orchestration (off by default):** Hosts ask before using gated native orchestration (`swarm`, workflows). Toggle anytime with `workstream config set orchestration allow` / `ask`.

### Check provider quota

```sh
workstream quota
workstream quota --host codex --host agy --json
```

`workstream status` reads a cached snapshot refreshed periodically by active supervisors and shows green (behind/on pace), yellow (ahead), or red (>90% used). See [Provider quota and Claude status line](docs/reference.md#provider-quota-and-claude-status-line) to opt into Claude's status-line cache (`workstream config claude-status-line`).

### Update and uninstall

Run `workstream update --dry-run` to preview the commands for Codex, Claude Code, Antigravity and Plannotator. Run `workstream update` to apply them. **Codex may restart its shared server and interrupt active or queued work**, even with panes open. See [Update agent CLIs and Plannotator](docs/reference.md#update-agent-clis-and-plannotator) for install checks and manual restarts.

Use Homebrew to update Workstreams itself.

```sh
brew update
brew upgrade plannotator-workstreams
workstream setup          # Refresh Claude Code's plugin if you use Claude
workstream doctor
```

To remove Workstreams cleanly:

```sh
brew uninstall plannotator-workstreams
test -L ~/.agents/skills/plannotator-workstreams && rm ~/.agents/skills/plannotator-workstreams
claude plugin uninstall plannotator-workstreams@workstreams-local --scope user
# Optional, if you do not use any other formula from this tap:
brew untap saulshanabrook/skills
```

---

## How it fits together

> **Aim:** Let a person direct work too large to supervise step by step—setting direction, seeing what was decided, implemented, and measured, and deciding only what needs them. Build this as a skill that reuses existing tools (iTerm2, [Plannotator](https://plannotator.ai), and each agent's own CLI) to give each harness the work it does best, grounded in cybernetic feedback loops—Endenburg's sociocracy ([Romme & Endenburg](https://doi.org/10.1287/orsc.1050.0169); *Many Voices One Song*) for peer governance and Agent Cybernetics ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)) for measuring and improving both the work and the process.

Workstreams keeps [Plannotator](https://plannotator.ai) Inbox as the single shared record across three layers:

```mermaid
flowchart TD
    subgraph plannotator["1 · Plannotator Inbox"]
        inbox["Per-project journals: messages, questions, and steps"]
    end
    subgraph projected["2 · Derived by Workstreams"]
        proj["Aim, topics, decisions, implementation, and To: wakes"]
    end
    subgraph local["3 · Local session state"]
        state["Host registrations, read cursors, and pause flags"]
    end
    inbox -->|"read-only projection"| proj
    inbox -->|"local wake and catch-up"| state
```

| Layer | Reused unchanged | Added by Workstreams |
| --- | --- | --- |
| **Workspace** | iTerm2 split panes and tabs | `workstream start` / `pause` / `resume` launches and reopens each host in its saved directory |
| **Agent harnesses** | Native subagents and tools on each host | Disjoint write sets, single publisher, and quiet `To:` peer wakes |
| **Shared record** | Plannotator Inbox threads, `:::question` cards, attachments, and `steps` | Topic → decision → implementation conventions and compact `workstream status` diagnostics |

Intake matches ceremony to uncertainty: clear fixes (`FIX`) go straight to their owner, formed shared proposals (`CONSENT`) go straight to consent, and open design choices (`EXPLORE`) run a time-boxed **Proposal Forming** round (`Driver → Dimensions → Pieces → Proposal → Consent`) before coding:

```mermaid
flowchart TD
    req["Your request"] --> cap["Capture and triage"]
    cap -->|"quick answer or note"| ans["Handled directly"]
    cap -->|"clear fix (FIX)"| impl["Implemented / Partial"]
    cap -->|"formed proposal (CONSENT)"| con["Consent check"]
    cap -->|"open design (EXPLORE)"| exp["Proposal Forming (Driver → Dimensions → Pieces)"]
    exp <-->|"optional :::question"| wait["Waiting"]
    exp -->|"synthesized proposal"| con
    con -->|"decision:"| dec["Decided"]
    dec -->|"shipped / partial"| impl
    dec -.->|"Supersedes: + decision:"| dec
    dec -.->|"closed:"| cls["Closed"]
```

- **Specialized roles without bureaucracy:** Antigravity facilitates and talks to you; Codex builds, verifies, and holds sole push authority; Claude Code shapes minimal-surface proposals and performs independent review ([standing roles](SKILL.md#authority)).
- **Right-sized subagents & independent review:** Coordinators stay lightweight and delegate right-sized children via the [model routing guide](src/plannotator_workstreams/references/model-routing.md); changes clear independent pinned review before release ([review and closeout rules](src/plannotator_workstreams/references/review.md#candidate-review)).

---

## Documentation

For a private Markdown transcript, run `workstream-thread history THREAD --markdown > transcript.md`. Thread history and range transcripts include [labelled Ghost discussion](docs/reference.md#workstream-thread-commands). Use `workstream-thread export THREAD --metadata` for a shareable redacted packet.

| Need | Read |
| --- | --- |
| **CLI flags, compact status, stall supervision, quota cache & manual recovery** | [User & CLI Reference](docs/reference.md) (`workstream --help`, `workstream-thread --help`) |
| **Sociocracy, cybernetics & workstream terms** | [Glossary](docs/glossary.md) |
| **Why it is designed this way & research citations** | [Design Rationale](docs/rationale.md) · [Evidence Ledger](docs/evidence.md) |
| **Active marker grammar & decision records** | [Thread & Decision Records](src/plannotator_workstreams/references/thread.md#decision-records) |
| **Agent runbook loaded at session start** | [SKILL.md](SKILL.md) |

## Credits and licenses

Workstreams draws on two branches of cybernetic systems design:

- **Sociocracy (peer governance):** Adapted in original prose from Sociocracy For All's CC-licensed guides—*Many Voices One Song* (Rau & Koch-Gonzalez, 2018, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)), *From Here to There* (Rau & Koch-Gonzalez, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)), and *Who Decides Who Decides?* (Rau, [Sociocracy For All](https://www.sociocracyforall.org/)), grounded in Endenburg's cybernetics-informed circular organization ([Romme & Endenburg, 2006](https://doi.org/10.1287/orsc.1050.0169)).
- **Agent Cybernetics (feedback, variety & self-regulation):** Informed by Wang et al., *The Agent Use of Agent Beings: Agent Cybernetics Is the Missing Science of Foundation Agents* ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)).

See [docs/rationale.md](docs/rationale.md#references-and-research-basis) for the complete bibliography.
