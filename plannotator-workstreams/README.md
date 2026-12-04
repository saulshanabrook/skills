# Plannotator Workstreams

> **Aim:** Let a person direct work too large to supervise step by step—setting direction, seeing what was decided, implemented, and measured, and deciding only what needs them. Build this as a skill that reuses existing tools (iTerm2, [Plannotator](https://plannotator.ai), and each agent's own CLI) to give each harness the work it does best, grounded in cybernetic feedback loops—Endenburg's sociocracy ([Romme & Endenburg](https://doi.org/10.1287/orsc.1050.0169); *Many Voices One Song*) for peer governance and Agent Cybernetics ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)) for measuring and improving both the work and the process.

**Run Codex, Claude Code, and Antigravity together on one task.** Workstreams adds just three things on top of your existing tools: quiet targeted wakes across resumable sessions, lightweight decision and delivery headers, and a live terminal status board (`workstream status`).

| Split iTerm2 workspace (`agy`, `codex`, `claude`) | Shared Plannotator Inbox thread (questions, `To:` wakes & live checklist) |
| --- | --- |
| ![Antigravity, Codex, and Claude Code running together in a split iTerm2 window](assets/iterm-workstream.png) | ![Shared Plannotator Inbox thread showing an answered decision card, To: peer coordination, and the live steps checklist](assets/plannotator-inbox-thread.png) |

| Live status board (`workstream status`, earlier screenshot) | Focused topic reader (`Enter` on any row, earlier screenshot) |
| --- | --- |
| ![Live Textual status board showing chronological 1-line rows with Updated, Decision, Impl, Measure, and Topic / Decision columns](assets/decisions-index.png) | ![Focused topic reader showing Driver, Thinking, Your input, Decision, Implementation, and Measure](assets/decisions-reader.png) |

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

Check `workstream --version` once installed. (Developing from a local checkout instead of Homebrew? Run `uv tool install -e ./plannotator-workstreams --managed-python --python 3.15.2`.)

### 2. Link skills and turn on Plannotator Inbox

```sh
workstream setup
plannotator inbox --open
```

- `workstream setup` symlinks `plannotator-workstreams` into `~/.agents/skills/` for Codex/Antigravity (refusing to overwrite an existing skill) and installs the Claude Code plugin (`plannotator-workstreams@workstreams-local`).
- `plannotator inbox --open` starts the local Inbox server and wires `plannotator-inbox` MCP for Codex and Antigravity. If you use Claude Code, install Plannotator's Claude plugin once: `claude plugin install plannotator --marketplace backnotprop/plannotator --scope user` (see [plannotator.ai](https://plannotator.ai)).

### 3. Verify your setup

```sh
workstream doctor
```

`workstream doctor` is strictly read-only—it checks `uv`, `workstream`, `workstream-thread`, `plannotator`, your installed agent CLIs, skill/plugin wiring, the local Inbox listener, and iTerm2 without starting servers or requesting macOS permissions.

### 4. Start your first workstream

From your project directory:

```sh
workstream start 'My task thread' --task 'Describe the goal or issue...'
```

This creates the Inbox thread, opens labeled iTerm2 split panes for your installed CLIs, opens the live `workstream status` window and Plannotator Inbox thread automatically, focuses **`agy`** (or the first launched host when `agy` isn't installed), and sends `--task` to that host.

- **First-run prompts & permission safety:** `workstream start` and `workstream resume` launch each host with its permission-bypass flag enabled so multi-agent panes do not stall on interactive prompts. Run `workstream start … --dry-run` first to inspect exact commands (or to launch manually in Ghostty, Warp, Terminal.app, or tmux).
  - On first iTerm2 launch, approve macOS Automation permission (*System Settings → Privacy & Security → Automation*).
  - In a brand-new folder, approve each host's one-time folder-trust prompt. Claude Code's `--dangerously-skip-permissions` also shows a separate first-run warning defaulting to `"No, exit"`—confirm it once, or opt in globally with `"skipDangerousModePermissionPrompt": true` in `~/.claude/settings.json`.
  - Antigravity defaults to `gemini-4-neon-high`; pass `--agy-model default` (or another model name) if your account uses a different model.
- **Notification hygiene (one alert surface):** `workstream start` and `resume` pass session-scoped flags to silence per-pane CLI turn notifications (Codex `--config tui.notifications=false --config notify=[]`, Claude `--settings '{"preferredNotifChannel":"notifications_disabled"}'`, Antigravity `--settings '{"notifications":false}'`) without touching your global CLI settings. Keep **Plannotator Inbox** as your single actionable alert surface for `:::question` cards and handovers; in Inbox settings (or `~/.plannotator/config.json`), set `"inboxSound": {"when": "asks"}` to mute sound on routine peer coordination while keeping questions and new threads loud.
- **Watch progress in the right place:**
  - **Plannotator Inbox:** Primary place to read summaries, answer `:::question` cards (answer them here, not in a terminal pane), and steer the team.
  - **Live status board (`workstream status 'My task thread'`):** Shows registered-host presence, observed turn state, quota pace, and Inbox quiet time above each topic's **Decision** and **Impl** live; press `Enter` on any row to open its full reader (**Driver**, **Thinking**, **Your input**, **Decision**, **Implementation**, and **Sources**).
  - **iTerm2 agent panes:** Low-level live tool output and optional direct steering—not where decisions or status are recorded.
- **Closeout feedback (`workstream feedback`):** At stream closeout, the coordinator offers sanitized process feedback via `workstream feedback`. By default (`github`), it posts a redacted preview `:::question` card (recommended: *Do not send*) and only creates a GitHub issue (or prints a pre-filled link if `gh` isn't signed in) after you natively select *Send as shown* in Inbox. Use `workstream config set feedback thread:<thread-id>` to relay to that Inbox thread and wake its active Antigravity facilitator, or `workstream config set feedback off` to disable feedback.
- **Native multi-agent orchestration (optional, off by default):** Hosts stay on lightweight coordinator defaults and default to `ask` before using gated native orchestration (such as `agy` `swarm` or Claude `Workflow`). Grant standing authorization once with `workstream config set orchestration allow` (or accept the one-time prompt on your first interactive `workstream start`), and inspect or revoke it anytime with `workstream config get orchestration` / `workstream config set orchestration ask`.

### Updating & uninstalling

To upgrade after a Homebrew update, run `brew upgrade plannotator-workstreams` and rerun `workstream setup` if Claude's plugin changed. To remove Workstreams cleanly:

```sh
brew uninstall plannotator-workstreams
# Remove the skill symlink only if workstream setup created a symlink there
test -L ~/.agents/skills/plannotator-workstreams && rm ~/.agents/skills/plannotator-workstreams
claude plugin uninstall plannotator-workstreams@workstreams-local --scope user
# Optional, if you do not use any other formula from this tap:
brew untap saulshanabrook/skills
```

- **Contributor validation (from a checkout):** Run `uv run pytest`, `uv run pytest -n 0`, `uv run ty check`, `uv run ruff check`, `uv run ruff format --check`, and `uv run python -B -m plannotator_workstreams.workstream_model --check`. For branch coverage, run `uv run coverage run -m pytest`, `uv run coverage combine`, then `uv run coverage report`.

---

## How-to guides

### Launch, pause and resume

`workstream` controls the human workspace. `workstream-thread` handles agent registration, subscriptions, posts and hooks. Running `start` without host or session flags launches installed hosts missing from the thread. It creates a missing named thread in the resolved project (the main checkout by default when launched from a linked worktree). An agent launching teammates selects only the other hosts.

```sh
workstream list --all --project "$PROJECT"
workstream start 'My task thread' --host claude --host agy --project "$PROJECT"
workstream start 'My task thread' --session claude=UUID --host agy --project "$PROJECT"
workstream pause 'My task thread' --host claude --project "$PROJECT"
workstream resume 'My task thread' --project "$PROJECT"
```

`list` sorts active streams by latest Inbox post; `--all` includes archived streams. Status, pause and resume resolve names or IDs across projects. Pause stops wakes and preserves the read cursor. A participating host records the [pause handoff](src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) and closes its pane separately. Resume reopens paused sessions in their saved directories. For launch, use `--cwd HOST=DIR` to set a host's directory, `--layout tabs` for separate tabs, `--agy-model MODEL` (`default` to use your account default), and `--dry-run` to preview commands without creating the thread. `--no-codex-memory` passes `--disable memories` only to Codex for isolated runs. The launcher labels panes `Thread (host)`, uses lightweight coordinator defaults, silences per-pane CLI notifications, and focuses `agy` (or the first launched host) when started. See the [model and effort guide](src/plannotator_workstreams/references/model-routing.md) for host choices. Omit `--task` to type the request in a pane or the Inbox.

In the Workstreams Hub (`workstream`), highlight a registered stream and press `p` to pause or `u` to review and confirm a resume in iTerm2. Both actions use the CLI defaults. Press Esc to cancel a resume or `r` to refresh the Hub.

### Join manually or recover a subscription

Only a top-level host joins. Start a new session for a different audience because registration shares persisted transcripts. From another host, invite a peer with “Use plannotator-workstreams to join Inbox thread THREAD in PROJECT. Register your session, subscribe and post a hello.”

1. Resolve the thread's `msg_…` ID with `read_thread` (`asked_by: "anyone"`) or `workstream-thread threads --project "$PROJECT"`. To create a missing thread, call `send_message` with `thread`, `project_path` and a stable `idempotency_key`. Use the workspace symlink if the canonical project path is rejected. The CLI fallback is `plannotator inbox call ACTION -`.
2. Set `HOST` to `codex`, `claude` or `agy` and register with `workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"`. Add `--session UUID --log PATH` only if auto-detection fails.
3. For Codex or agy, run `workstream-thread start "$THREAD_ID" --host "$HOST"`, then `workstream-thread status "$THREAD_ID"`. A `stale` Antigravity watcher still holds its lock but points at a changed or unreachable server. From the current Antigravity session, run `start` to replace it while retaining its cursor and any pending batch. After a delivery or CSRF failure, check whether the batch reached the destination before retrying. For an older watcher without server metadata, run `stop`, wait for it to exit, then rejoin and start from the current session. Claude's installed plugin subscribes automatically. Only plugin-free Claude sessions use `workstream-thread wait` and `ack`.
4. Catch up with `read_thread` or `workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read`. For read-only history, use `workstream-thread history "$THREAD_ID" --project "$PROJECT"` (`--compact`, `--json`, `--after "$LAST_ID"`, `--tail 10` for the newest ten matches).
5. Post a hello with `send_message` using `project_path`, `reply_to` and a stable `idempotency_key`, or pipe the message to `workstream-thread post "$THREAD_ID" --host "$HOST" --key LOGICAL_KEY`.

Use `workstream-thread lint --body-file message.md` to check record syntax before sending. Pass `--body-file message.md` to `post` to send the file, `--reply-to MSG_ID` to link a message in the same thread, and `--quiet` to suppress the successful receipt on stdout. `post` reports lint errors on stderr and rejects the message before append. Use `--force` when the exact body is intentional.

### Read and navigate

- **Direct an Inbox reply to the right host:** Replying to an agent or tagging hosts wakes only those recipients; your unaddressed post wakes everyone, while agents wake each other only with a first-line `To:`.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Captures, triages, and wakes only the needed peers with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Assigns the fix to Codex, which applies the direct-edit or builder criteria |
| Architecture, framing, or tough critique | **Claude** | Reserves Claude's quota for high-leverage judgment |
| Design choice needing diverse takes | **All three** | Say *"independent takes first"* for unbiased parallel views |

- **Browse and copy status.** Run `workstream` to choose a stream, or `workstream status 'My task thread'` to open its index. The index starts grouped by lane. Press g for recent-first order, h to toggle Done in the grouped index, and w to toggle Warnings. Use ↑/↓ or k/j to select a record, Enter to open it, and a for the full Aim. In the reader, use PgUp/PgDn to scroll, [ or p / ] or n for previous/next, d for discussion, and Enter or click to expand a source. Drag-select and Ctrl+C to copy, or c for the selection or current Markdown. The reader refreshes live, preserving selection and scroll; r reloads, Esc returns to the index and q quits. Pipe `workstream status 'My task thread' | cat` for the plain-text table, or `workstream status 'My task thread' <ROW_OR_ID> | cat` for Markdown with full message IDs. The table’s `#` follows capture order and stays fixed as rows move with activity. When the cursor-bounded project journal matches the window, numbering also survives edits to earlier captures.
- **Open the counted status rows.** Run `workstream status THREAD --view you` or choose `doing`, `queued`, `done`, `owed`, or `warnings`. Needs you lists open native questions and picks awaiting submission. Doing lists current claims and accepted, undelivered handoffs. Queued lists explicit offers available to pull, with counts for decide and build work. Done lists topics and decisions with explicit terminal evidence. Owed lists unapplied native replies, claims that need release, and available coordination findings. Warnings lists every observed rejected record, including new rejections. Use `--view warnings` to see its source, any known owner, and the next action. Each text row starts with its exact ID. In the interactive index, lane-only records use their kind and ID together, such as `question:msg_card/q-choice`. Add `--json` for the same lane in the v2 `rows` array.
- **Use the workstream in this directory.** Omit `THREAD` from `workstream status`, `start`, `resume`, `pause`, `monitor`, or `feedback` when the current directory (or `--project DIR`) has exactly one open workstream. If several match, pass its name or ID. To create a workstream, pass a name to `workstream start`. Resume uses the native session's launch directory when available, then the saved join directory or project. Pass `--cwd HOST=DIR` to override it.
- **Read status from scripts or a terminal.** Bare `workstream` lists streams when either stdin or stdout is non-interactive. Use `workstream status THREAD --plain` (or `--no-tui`) for text from an interactive terminal. Use `workstream status THREAD --aim` for just the current aim.
- **Observe all-idle advisories.** Run `workstream monitor THREAD` to sample Health every 60 seconds. Each JSON line on stdout reports unresolved work with affirmative idle evidence for every expected host, including the source message, relevant input IDs and observed native completions. Repeated evidence stays quiet. Missing evidence stays unknown, and read failures go to stderr. Use `--interval SECONDS` (5–3600) to change the delay, `--samples 1` for one sample, or Ctrl+C to stop a foreground run. For background observation, run `nohup workstream monitor THREAD >monitor.jsonl 2>monitor.err &` and keep the PID so you can stop it later. The monitor reads the local Inbox window and host evidence and emits advisories only to its own output.
- **Recover stalled work.** Workspace `start` and `resume` launch or reuse one background supervisor per Inbox thread. It samples every 30 seconds and can send one nudge per source after two samples, at least 30 seconds apart, both following 60 seconds without progress. That normally takes about 90–120 seconds. Every expected session must be verifiably idle with delivery caught up and no pending child. An exact handoff routes to its owner. Unassigned work goes to the uniquely registered, live and enabled agy session. Only Codex and agy have a supported watcher for nudges. Claude-owned work stays quiet. A whole-thread `All finished.` or an open `Stopped:` card holds supervision while it is the last real message and comes from the registered agy coordinator. If no agy is registered, any registered host may post the stop. A later person or agent message lifts it. The supervisor’s own nudge leaves it in effect. Ordinary questions, `Holds up:` cards and unanswered steering can coexist with a nudge. A scoped shipment can still receive one nudge if the thread ends without a whole-thread closeout or an explicit stop. Attempts stay at least 15 minutes apart. A source keeps its first attempted recipient, and an unconfirmed send retries with the same key while it still qualifies. Workspace `pause` disables supervision even when pausing one host. Resolving the Inbox thread ends its supervisor. Check the thread's `stall.log` in Workstreams state for sampling or delivery errors.
- **Inspect one child.** Run `workstream-thread usage THREAD --child CHILD_ID` with the Codex or agy child UUID or the Claude agent ID. The result uses the selected usage window.
- **Export review evidence.** Run `workstream-thread export THREAD` for a portable Markdown packet, or add `--json` and redirect stdout to save JSON. Use `--journal saved-messages.jsonl` to read an archive. `--topic REF` selects one topic. `--after MSG_ID` narrows the timeline and displayed questions, while lifecycle and waiting counts describe the prefix. `--until MSG_ID` fixes the message and question cutoff. With the latest cutoff, the question journal can include card updates made after the last message. The packet contains source IDs, typed lifecycle facts, and verified question state when available. Use `workstream-thread history --json` for authorized local transcript inspection.
- **Pull an explicit offer.** Take the item and predecessor from `workstream status THREAD --view queued`. Run `workstream-thread pull THREAD --host HOST --item ITEM --expect PREDECESSOR --key KEY --json` in your registered native session. Start editing once read-back returns `accepted`. Return the item with `release`, the accepted claim source as `--expect`, and a fresh key. See the [queue markers and retry rules](src/plannotator_workstreams/references/lifecycle.md#explicit-queue).
- **Inspect Status, Usage, and Audit evidence.** Run `workstream status THREAD --json` for the complete topic board, lane counts and rows under `projection`, and fuller observations under `observation`. A null count marks incomplete evidence, such as missing native cards or unverified queue history. A null `projection.journal_cursor` means numbering used the current window because journal history was unavailable. Status lanes use a shared 25 ms native-read budget. The screen shows observed working or idle, presence, delivery pause, and Inbox quiet time. It omits the turn state when evidence is missing or the budget runs out. Use `workstream-thread usage THREAD --project DIR` for scoped token and child counts and `workstream-thread audit THREAD --project DIR` for the repeatable closing dossier and routing-compliance check. Both commands accept message or topic bounds. Use `--journal` with archived runs. Matching sibling question journals can verify the count awaiting the person at the same append cutoff. An Ask with no direct reply is a cue to inspect the source.
- **Check whether active work has stalled:** Status JSON cites a native person message or unresolved tracked work. Before the first tracked topic or accepted handoff, a thread with only agent posts has unknown activity. A prose-only finding from a delivered audit needs a tracked follow-up to reactivate work. The displayed all-idle finding requires a known launch roster and a later native idle boundary for every expected session, with delivery caught up and no recorded pending child or open person question. The JSON `observation.sessions` lists each host’s idle evidence and latest post. Claude’s root turn boundary can report pending agents and workflows. Every reported pending count must be zero. Background shell commands and Monitor tasks can outlive that boundary without a counter. Codex checks the registered rollout and each spawned descendant for a terminal turn, and checks their native prompt queues. An open spawn edge can point to a child whose turn has finished. Codex can report a late child completion on a previously completed parent turn. The event keeps the parent's terminal boundary when the completed turn is visible in the observed rollout and the child is verified as a direct descendant. agy checks the registered conversation and its linked descendants for a fully idle, non-killed native summary. Each host’s own boundary must follow its latest relevant Inbox input. Missing or conflicting evidence leaves idleness unknown. That includes a killed agy descendant or a concurrent commit detected during a native database read. Bounded status observations cap the native tree at 64 sessions. Full Codex and agy observations check every linked descendant. Verified descendant progress can defer a stall nudge while the root boundary still determines which Inbox input was observed. Codex background terminals can outlive the turn without appearing in this check. The SQLite connection is read-only and may initialize WAL side files.
- **Optional iTerm2 polish:** In iTerm2 Settings, enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+.

---

## Inspect provider quota

```sh
workstream quota
workstream quota --host codex --host agy --json
workstream quota --host claude --claude-cache "$CACHE" --json
```

Quota is an on-demand snapshot for the current provider logins. Repeat `--host` to choose providers. Codex uses the app-server's rate-limit read and keeps the provider's limit names and window lengths. agy uses `agy usage --json`. Text shows the host and window, rounded usage and elapsed percentages, local reset time, and sample age. Untouched pools share one row. JSON retains the native bucket fields and precision. Each live read has a three-second timeout plus a short subprocess cleanup.

The snapshot compares percent used with percent elapsed at capture time when a fresh sample has a known duration and usable reset. Usage more than 10 percentage points above elapsed is ahead of linear pace. Usage more than 10 points below is behind. The band between them is on pace. For agy, recognized weekly and five-hour buckets use seven-day and five-hour durations. The reset must fall within the matching window for elapsed time to be available. Pace describes a single measurement. Estimating future usage requires measurements over time.

The status board and plain overview read the latest local cache. Active workspace supervisors share one Codex and agy refresh attempt about every five minutes per local state directory. A failed or unusable periodic sample preserves the previous cache. Use `workstream quota` to refresh Codex or agy on demand. The optional Claude capture below refreshes the Claude file. The cache files live in `${XDG_STATE_HOME:-$HOME/.local/state}/plannotator-workstreams/quota/` and use owner-only permissions and atomic replacement.

Status shows the worst actionable reading per host. Green means behind or on pace, yellow means ahead, and red means a fresh, valid window is over 90% used. The labels carry the same information in plain text. Five-hour windows go stale after 15 minutes and weekly windows after one hour. Other windows use the 15-minute limit. A missing, expired or future-dated sample gives no badge reading for that window. A fresh agy window with a future reset can qualify for red even when its pace is unknown.

Run `workstream status THREAD --json` to see sample time, age, and each window's usage, elapsed, reset and assessment under `observation.quota`. The `badge.window` field is the zero-based index of the window that determined the badge. A null index means no actionable reading was available. Quota JSON also retains the provider source and the individual window assessments.

### Optional Claude status line cache

Preview the exact user settings change before opting in.

```sh
workstream config claude-status-line
workstream config claude-status-line --write --expect REVISION
```

The first command prints the settings path, revision, file mode, and JSON patch for `~/.claude/settings.json`. Use that revision in the second command to apply the patch and save a private backup if the file exists. The revision binds the target and proposed command to the reviewed settings. An empty patch means the command is already configured. Applying the patch preserves the existing permission mode and the bytes outside the edited JSON member. Workstreams serializes its own setup writes and verifies the reviewed bytes and mode just before backup and replacement. Another editor can still save after the final check of an existing file.

On macOS, an extended access control list on the settings file or its directory blocks setup writes. Private quota refresh also skips files that would inherit an extended ACL.

Setup uses the current Workstreams Python installation and wraps an existing user status line command, passing it the original input and keeping its output and options. If there is no command, the capture helper displays one short quota line when native rate-limit data is available. Run setup again if the Workstreams Python installation moves. Claude project or managed settings can override the user status line. [Claude Code status line configuration](https://code.claude.com/docs/en/statusline)

The helper keeps the native `rate_limits.five_hour` and `rate_limits.seven_day` windows, capture times, and up to 32 hashed session IDs with their last cumulative API duration. Each window stores `used_percentage`, its `resets_at` time, and its own `captured_at` time in Unix seconds. An unchanged window refreshes only when it appears in a sample whose session has a higher cumulative API duration than previously observed. Idle redraws and absent windows preserve their age. The native input lacks a provider sample timestamp, so capture keeps the higher usage observed for the same reset and ignores an earlier reset after a later one has been observed. Missing windows keep their prior age until their reset. The status board reads the default file. Use `--claude-cache FILE` with `workstream quota` to read another file. A legacy cache with just a top-level `captured_at` uses that time for each window. [Claude Code rate-limit fields](https://code.claude.com/docs/en/statusline#rate-limit-usage)

---

## How it fits together

Workstreams keeps [Plannotator](https://plannotator.ai) Inbox as the single shared record—no separate status file and no extra status-only chat posts. Three layers keep responsibilities clear:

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
| **Workspace** | iTerm2 split panes and tabs | `workstream start/pause/resume` launches and reopens each host in its saved directory |
| **Agent harnesses** | Codex, Claude Code, and Antigravity's native subagents and tools | Disjoint write sets, single publisher, and quiet `To:` peer wakes |
| **Shared record** | Plannotator Inbox threads, `:::question` cards, attachments, and `steps` | Sociocratic topic → decision → implementation → measure conventions and the live `workstream status` board |

**Key terms:** a **workstream** is one shared Inbox thread spanning one or more repos; a **host** is one top-level agent session (`codex`, `claude`, or `agy`); a **wake** (`To:`) notifies addressed peers while leaving other posts quiet FYIs. See [docs/glossary.md](docs/glossary.md) for the full glossary of sociocracy, cybernetics, and workstream terms.

### How a topic moves from decision to implementation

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
    con -->|"decision:"| dec["Decided"]
    dec -->|"shipped / partial"| impl
    dec -.->|"Supersedes: + decision:"| dec
    dec -.->|"closed:"| cls["Closed"]
```

See the [lifecycle model](src/plannotator_workstreams/references/lifecycle.md#executable-lifecycle-model) for the full diagram and stage precedence table.

- **Specialized roles without bureaucracy:** Hosts coordinate disjoint writes, publication, questions and `steps` through the [standing roles](SKILL.md#authority).
- **Lightweight coordinators, right-sized subagents:** Codex and Claude Code use medium effort for intake and coordination. Antigravity starts on `gemini-4-neon-high`, and a native child requested with `inherit` can use that model. Choose child settings for the assignment using the [routing guide](src/plannotator_workstreams/references/model-routing.md).
- **Candidate review and closeout.** Reviewers inspect the pinned change before publication. At substantive closeout, a peer commissions a separate process audit against Inbox history and available native transcripts. See the [review and closeout rules](src/plannotator_workstreams/references/review.md#candidate-review) for reduced-capacity cases.
- **Evidence-backed status:** `workstream status` shows compact host presence, observed turn state, and Inbox quiet time above chronological 1-line rows with separate **Decision** and **Impl** columns derived strictly from Inbox signals, refreshing live without disturbing scroll or selection. Operational prompts and one-off questions stay in Plannotator Inbox.

---

## Reference pointers

- **CLI flags & subcommands:** Run `workstream --help` (human launcher and live status board) or `workstream-thread --help` (agent subscription, catch-up, and peer-log plumbing).
- **Executable lifecycle model & exact marker grammar:** See [references/lifecycle.md](src/plannotator_workstreams/references/lifecycle.md#executable-lifecycle-model) for the drift-checked entity model, stage precedence table, and marker reference. See [docs/evidence.md](docs/evidence.md) for the sanitized decision ledger and [docs/rationale.md](docs/rationale.md) for design rationale and research citations.
- **Agent runbook & standing roles:** See [SKILL.md](SKILL.md) for the instructions each host loads at session start (including the skill feedback loop and single-publisher rules).

## Credits and licenses

Workstreams draws on two branches of cybernetic systems design:
- **Sociocracy (peer governance):** Adapted in original prose from Sociocracy For All's CC-licensed guides—*Many Voices One Song* (Rau & Koch-Gonzalez, 2018, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)), *From Here to There* (Rau & Koch-Gonzalez, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)), and *Who Decides Who Decides?* (Rau, [Sociocracy For All](https://www.sociocracyforall.org/)), grounded in Endenburg's cybernetics-informed circular organization ([Romme & Endenburg, 2006](https://doi.org/10.1287/orsc.1050.0169)).
- **Agent Cybernetics (feedback, variety & self-regulation):** Informed by Wang et al., *The Agent Use of Agent Beings: Agent Cybernetics Is the Missing Science of Foundation Agents* ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)).

See [docs/rationale.md](docs/rationale.md#references-and-research-basis) for the complete bibliography.
