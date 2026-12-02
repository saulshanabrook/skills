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

## Install (macOS)

Install [Plannotator](https://plannotator.ai), iTerm2, [uv](https://docs.astral.sh/uv/), Node.js with npm, and the agent CLIs you plan to use. These commands work in fish, zsh, and bash.

```sh
# 1. Install the skill files for Codex and Antigravity (Claude gets the skill + hook via step 3)
npx skills add saulshanabrook/skills --skill plannotator-workstreams -a codex -a antigravity -g

# 2. Install workstream and workstream-thread onto PATH (required before enabling Claude's plugin hook)
uv tool install -e ~/.agents/skills/plannotator-workstreams --managed-python --python 3.15.2

# 3. Register Claude Code's auto-subscribe hook and skill (from the local marketplace `workstreams-local`)
claude plugin install plannotator-workstreams --marketplace ~/.agents/skills/plannotator-workstreams --scope user
```

- **Permission safety note:** `workstream start` and `workstream resume` launch each host with its permission-bypass flag enabled so multi-agent panes don't stall on prompts. Run `workstream start … --dry-run` first to inspect the exact commands.
- **Native multi-agent orchestration (optional, off by default):** Hosts stay on lightweight coordinator defaults and default to `ask` before using gated native orchestration (such as `agy` `swarm`, Claude `Workflow`, or other features requiring explicit opt-in). To grant standing authorization once (hosts choose the smallest useful group for the task and log each child's model, effort, and available cost), run `workstream config set orchestration allow` (or accept the one-time prompt on your first interactive `workstream start`). Inspect or revoke it anytime with `workstream config get orchestration` and `workstream config set orchestration ask`. A single stronger child follows the host’s usual delegation rules. Any approval enforced by the host still applies.
- **Managed Python & updates:** Workstreams uses Python 3.15. The install command uses a uv-managed interpreter and downloads one if needed. To update later, run `npx skills update plannotator-workstreams -g`, rerun step 2 after packaging or dependency changes, and run `claude plugin update plannotator-workstreams@workstreams-local --scope user`.
- **Checkout validation:** From the skill folder, run `uv run pytest` for the parallel suite, `uv run pytest -n 0` for a serial run, and `uv run ty check` to check the Python package. Run `uv run ruff check` and `uv run ruff format --check` for linting and formatting. Run `uv run python -B -m plannotator_workstreams.workstream_model --check` to verify the generated lifecycle reference. For branch coverage, run `uv run coverage run -m pytest`, `uv run coverage combine` to gather the worker data, then `uv run coverage report`.
- **Missing from PATH:** If `workstream` isn't on `PATH`, run `uv tool update-shell` and open a new shell.

---

## Quickstart

1. **Start a workstream from your project directory:**

   ```sh
   workstream start 'My task thread' --task 'Describe the goal or issue...'
   ```

   This creates the Inbox thread, opens labeled iTerm2 split panes (`codex`, `claude`, `agy`), focuses **`agy`** first, and sends your initial task `To: agy`. The Antigravity launcher selects `gemini-4-neon-high`. In a brand-new folder, approve each host's one-time folder-trust prompt (Claude's prompt defaults to `"No, exit"`).

2. **Watch progress and give feedback in the right place:**
   - **Plannotator Inbox:** Primary place to read summaries, answer `:::question` cards (answer them here, not in a terminal pane), and steer the team.
   - **Live status board (`workstream status 'My task thread'`):** Open in another terminal tab to watch registered-host presence, observed turn state, and Inbox quiet time above each topic's **Decision** and **Impl** live; press `Enter` on any row to open its full reader (**Driver**, **Thinking**, **Your input**, **Decision**, **Implementation**, and **Sources**).
   - **iTerm2 agent panes:** Low-level live tool output and optional direct steering—not where decisions or status are recorded (typing an open-ended task into Codex or Claude redirects it `To: agy` before working).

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

`list` sorts active streams by latest Inbox post; `--all` includes archived streams. Status, pause and resume resolve names or IDs across projects. Pause stops wakes and preserves the read cursor. A participating host records the [pause handoff](src/plannotator_workstreams/references/collaboration.md#pauses-and-missing-hosts) and closes its pane separately. Resume reopens paused sessions in their saved directories. For launch, use `--cwd HOST=DIR` to set a host's directory, `--layout tabs` for separate tabs, and `--dry-run` to preview commands without creating the thread. `--no-codex-memory` passes `--disable memories` only to Codex for isolated runs. The launcher labels panes `Thread (host)`, uses lightweight coordinator defaults and focuses agy first when launched. See the [model and effort guide](src/plannotator_workstreams/references/model-routing.md) for host choices. Omit `--task` to type the request in agy or the Inbox.

In the Workstreams Hub (`workstream`), highlight a registered stream and press `p` to pause or `u` to review and confirm a resume in iTerm2. Both actions use the CLI defaults. Press Esc to cancel a resume or `r` to refresh the Hub.

### Join manually or recover a subscription

Only a top-level host joins. Start a new session for a different audience because registration shares persisted transcripts. From another host, invite a peer with “Use plannotator-workstreams to join Inbox thread THREAD in PROJECT. Register your session, subscribe and post a hello.”

1. Resolve the thread's `msg_…` ID with `read_thread` (`asked_by: "anyone"`) or `workstream-thread threads --project "$PROJECT"`. To create a missing thread, call `send_message` with `thread`, `project_path` and a stable `idempotency_key`. Use the workspace symlink if the canonical project path is rejected. The CLI fallback is `plannotator inbox call ACTION -`.
2. Set `HOST` to `codex`, `claude` or `agy` and register with `workstream-thread join "$THREAD_ID" --project "$PROJECT" --host "$HOST"`. Add `--session UUID --log PATH` only if auto-detection fails.
3. For Codex or agy, run `workstream-thread start "$THREAD_ID" --host "$HOST"`, then `workstream-thread status "$THREAD_ID"`. An Antigravity watcher that encounters a stale connection or CSRF failure exits with its batch pending. Check whether the batch reached the destination before running `start` from the current Antigravity session, which supplies the current address and token. If the old watcher is still idle, run `stop` and wait for it to exit before rejoining and starting it from the current session. Rejoining the same registered session preserves its pending cursor. Claude's installed plugin subscribes automatically. Without it, use `workstream-thread wait` and `ack`.
4. Catch up with `read_thread` or `workstream-thread catch-up "$THREAD_ID" --project "$PROJECT" --host "$HOST" --mark-read`. For read-only history, use `workstream-thread history "$THREAD_ID" --project "$PROJECT"` (`--compact`, `--json`, `--after "$LAST_ID"`).
5. Post a hello with `send_message` using `project_path`, `reply_to` and a stable `idempotency_key`, or pipe the message to `workstream-thread post "$THREAD_ID" --host "$HOST" --key LOGICAL_KEY`.

Use `workstream-thread lint --body-file message.md` to check record syntax before sending. Pass `--body-file message.md` to `post` to send the file, `--reply-to MSG_ID` to link a message in the same thread, and `--quiet` to suppress the successful receipt on stdout. Warnings remain on stderr.

### Read and navigate

- **Direct an Inbox reply to the right host:** Replying to an agent or tagging hosts wakes only those recipients; your unaddressed post wakes everyone, while agents wake each other only with a first-line `To:`.

| What you're sending | Tag | Why |
| --- | --- | --- |
| New idea with no obvious owner | **Antigravity (`agy`)** | Captures, triages, and wakes only the needed peers with `To:` |
| Implementation, CLI, or bug fix | **Codex** | Assigns the fix to Codex, which applies the direct-edit or builder criteria |
| Architecture, framing, or tough critique | **Claude** | Reserves Claude's quota for high-leverage judgment |
| Design choice needing diverse takes | **All three** | Say *"independent takes first"* for unbiased parallel views |

- **Browse and copy status.** Run `workstream` to choose a stream, or `workstream status 'My task thread'` to open its index. The index starts grouped by lane. Press g for recent-first order, h to toggle Done in the grouped index, and w to toggle Warnings. Use ↑/↓ or k/j to select a record, Enter to open it, and a for the full Aim. In the reader, use PgUp/PgDn to scroll, [ or p / ] or n for previous/next, d for discussion, and Enter or click to expand a source. Drag-select and Ctrl+C to copy, or c for the selection or current Markdown. The reader refreshes live, preserving selection and scroll; r reloads, Esc returns to the index and q quits. Pipe `workstream status 'My task thread' | cat` for the plain-text table, or `workstream status 'My task thread' <ROW_OR_ID> | cat` for Markdown with full message IDs. The table’s `#` follows capture order and stays fixed as rows move with activity. When the cursor-bounded project journal matches the window, numbering also survives edits to earlier captures. `workstream-thread decisions "$THREAD_ID"` prints the full report.
- **Open the counted status rows.** Run `workstream status THREAD --view you` or choose `doing`, `queued`, `done`, `owed`, or `warnings`. Needs you lists open native questions and picks awaiting submission. Doing lists current claims and accepted, undelivered handoffs. Queued lists explicit offers available to pull, with counts for decide and build work. Done lists topics and decisions with explicit terminal evidence. Owed lists unapplied native replies, claims that need release, and available coordination findings. Warnings lists every observed rejected record, including new rejections. Use `--view warnings` to see its source, any known owner, and the next action. Each text row starts with its exact ID. In the interactive index, lane-only records use their kind and ID together, such as `question:msg_card/q-choice`. Add `--json` for the same lane in the v2 `rows` array.
- **Read status from scripts or a terminal.** Bare `workstream` lists streams when either stdin or stdout is non-interactive. Use `workstream status THREAD --plain` (or `--no-tui`) for text from an interactive terminal. Use `workstream status THREAD --aim` for just the current aim.
- **Observe all-idle advisories.** Run `workstream monitor THREAD` to sample Health every 60 seconds. Each JSON line on stdout reports unresolved work with affirmative idle evidence for every expected host, including the source message, relevant input IDs and observed native completions. Repeated evidence stays quiet. Missing evidence stays unknown, and read failures go to stderr. Use `--interval SECONDS` (5–3600) to change the delay, `--samples 1` for one sample, or Ctrl+C to stop a foreground run. For background observation, run `nohup workstream monitor THREAD >monitor.jsonl 2>monitor.err &` and keep the PID so you can stop it later. The monitor reads the local Inbox window and host evidence and emits advisories only to its own output.
- **Recover stalled work.** Workspace `start` and `resume` launch or reuse one background supervisor per Inbox thread. After two active, all-idle samples at least a minute apart and five minutes without observed progress, it can send one nudge per unresolved source. Nudge attempts are at least 15 minutes apart. An exact open handoff can direct the nudge to its owner. Unassigned work goes to the uniquely registered, live and enabled agy session. A nudge requires a running Codex or agy watcher for the exact recipient. Claude handoffs, ambiguous owners, person waits and missing delivery evidence keep the supervisor quiet. A source keeps its first attempted recipient. While that source still qualifies, the supervisor can retry an unconfirmed send with the same key and recipient after each cooldown. Workspace `pause` disables supervision even when pausing only one host. Resolving the Inbox thread ends its supervisor. Check the thread's `stall.log` in Workstreams state for sampling or delivery errors.
- **Inspect one child.** Run `workstream-thread usage THREAD --child CHILD_ID` with the Codex or agy child UUID or the Claude agent ID. The result uses the selected usage window.
- **Export review evidence.** Run `workstream-thread export THREAD` for a portable Markdown packet, or add `--json` and redirect stdout to save JSON. Use `--journal saved-messages.jsonl` to read an archive. `--topic REF` selects one topic. `--after MSG_ID` narrows the timeline and displayed questions, while lifecycle and waiting counts describe the prefix. `--until MSG_ID` fixes the message and question cutoff. With the latest cutoff, the question journal can include card updates made after the last message. The packet contains source IDs, typed lifecycle facts, and verified question state when available. Use `workstream-thread history --json` for authorized local transcript inspection.
- **Pull an explicit offer.** Take the item and predecessor from `workstream status THREAD --view queued`. Run `workstream-thread pull THREAD --host HOST --item ITEM --expect PREDECESSOR --key KEY --json` in your registered native session. Start editing once read-back returns `accepted`. Return the item with `release`, the accepted claim source as `--expect`, and a fresh key. See the [queue markers and retry rules](src/plannotator_workstreams/references/collaboration.md#explicit-queue).
- **Inspect Status, Usage, and Audit evidence.** Run `workstream status THREAD --json` for the complete topic board, lane counts and rows under `projection`, and fuller observations under `observation`. A null count marks incomplete evidence, such as missing native cards or unverified queue history. A null `projection.journal_cursor` means numbering used the current window because journal history was unavailable. Status lanes use a shared 25 ms native-read budget. The screen shows observed working or idle, presence, delivery pause, and Inbox quiet time. It omits the turn state when evidence is missing or the budget runs out. Use `workstream-thread usage THREAD --project DIR` for scoped token and child counts and `workstream-thread audit THREAD --project DIR` for the repeatable closing dossier and routing-compliance check. Both commands accept message or topic bounds. Use `--journal` with archived runs. Matching sibling question journals can verify the count awaiting the person at the same append cutoff. An Ask with no direct reply is a cue to inspect the source.
- **Check whether active work has stalled:** Status JSON cites a native person message or unresolved tracked work. Before the first tracked topic or accepted handoff, a thread with only agent posts has unknown activity. A prose-only finding from a delivered audit needs a tracked follow-up to reactivate work. An all-idle finding requires a known launch roster and a later native idle boundary for every expected session, with delivery caught up and no recorded pending child, open person question or named wait. The JSON `observation.sessions` lists each host’s idle evidence and latest post. Claude’s root turn boundary can report pending agents and workflows. Every reported pending count must be zero. Background shell commands and Monitor tasks can outlive that boundary without a counter. Codex checks the registered rollout and each spawned descendant for a terminal turn, and checks their native prompt queues. An open spawn edge can point to a child whose turn has finished. agy checks the registered conversation and its linked descendants for a fully idle, non-killed native summary. Each host’s own boundary must follow its latest relevant Inbox input. Missing or conflicting evidence leaves idleness unknown. That includes a tree of more than 64 sessions, a killed agy descendant, or a concurrent commit detected during a native database read. Codex background terminals can outlive the turn without appearing in this check. The SQLite connection is read-only and may initialize WAL side files.
- **Optional iTerm2 polish:** In iTerm2 Settings, enable *Show per-pane title bar with split panes* (*Appearance → Panes*), enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*), disable *Dim inactive split panes* (*Appearance → Dimming*), and raise *Scrollback Lines* to 10,000+.

---

## Inspect provider quota

```sh
workstream quota
workstream quota --host codex --host agy --json
workstream quota --host claude --claude-cache "$CACHE" --json
```

Quota is an on-demand snapshot for the current provider logins. The default covers all three hosts. Repeat `--host` to choose which providers to read. Codex uses the app-server's rate-limit read and keeps the provider's limit names and window lengths. agy uses `agy usage --json` and reports provider buckets in percent remaining. An untouched agy bucket has an unknown percentage and reset time. Each live read has a three-second timeout plus a short subprocess cleanup. Status and monitor have independent data sources.

JSON includes the provider source, window details, and sample time and age when known. For live reads, the sample time is when Workstreams received the response. For Claude, it is the cache capture time. Unknown values appear as null with an explanation where available. Usage velocity requires measurements across multiple samples. This command reports a single snapshot.

### Optional Claude status line cache

Claude quota requires a file supplied explicitly with `--claude-cache`. The file is a JSON object with `captured_at` in Unix seconds and a `rate_limits` object containing either or both of the native `five_hour` and `seven_day` objects. Each window uses `used_percentage` and `resets_at` in Unix seconds. A sample older than five minutes or a window past its reset is shown as unknown. [Claude Code status line fields](https://code.claude.com/docs/en/statusline#rate-limit-usage)

To opt in with an existing status line script, keep its settings and output and add this optional `jq` step where the script already has the native input JSON in `input`. Set `CACHE` to a file in a private directory you own. The step saves only the quota fields, replaces the file atomically, and leaves the capture time alone on identical redraws.

```sh
(
  umask 077
  quota_tmp=$(mktemp "${CACHE}.XXXXXX") || exit
  if printf '%s' "$input" | jq -e '
    .rate_limits // {}
    | {five_hour, seven_day}
    | with_entries(
        select(.value | type == "object")
        | .value |= {used_percentage, resets_at}
        | select((.value.used_percentage | type) == "number" and (.value.resets_at | type) == "number")
      )
    | select(length > 0)
    | {captured_at: (now | floor), rate_limits: .}
  ' >"$quota_tmp"; then
    if ! jq -es '.[0].rate_limits == .[1].rate_limits' "$CACHE" "$quota_tmp" >/dev/null 2>&1; then
      mv -f "$quota_tmp" "$CACHE"
    fi
  fi
  rm -f "$quota_tmp"
)
```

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

**Key terms:** a **workstream** is one shared Inbox thread spanning one or more repos; a **host** is one top-level agent session (`codex`, `claude`, or `agy`); a **wake** (`To:`) notifies addressed peers while leaving other posts quiet FYIs. See [references/glossary.md](src/plannotator_workstreams/references/glossary.md) for the full glossary of sociocracy, cybernetics, and workstream terms.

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

See the [lifecycle model](src/plannotator_workstreams/references/collaboration.md#executable-lifecycle-model) for the full diagram and stage precedence table.

- **Specialized roles without bureaucracy:** Hosts coordinate disjoint writes, publication, questions and `steps` through the [standing roles](SKILL.md#authority).
- **Lightweight coordinators, right-sized subagents:** Codex and Claude Code use medium effort for intake and coordination. Antigravity starts on `gemini-4-neon-high`, and a native child requested with `inherit` can use that model. Choose child settings for the assignment using the [routing guide](src/plannotator_workstreams/references/model-routing.md).
- **Candidate review and closeout.** Reviewers inspect the pinned change before publication. At substantive closeout, a peer commissions a separate process audit against Inbox history and available native transcripts. See the [review and closeout rules](src/plannotator_workstreams/references/collaboration.md#4-independent-reviews-blind-fences-and-handoffs) for reduced-capacity cases.
- **Evidence-backed status:** `workstream status` shows compact host presence, observed turn state, and Inbox quiet time above chronological 1-line rows with separate **Decision** and **Impl** columns derived strictly from Inbox signals, refreshing live without disturbing scroll or selection. Operational prompts and one-off questions stay in Plannotator Inbox.

---

## Reference pointers

- **CLI flags & subcommands:** Run `workstream --help` (human launcher and live status board) or `workstream-thread --help` (agent subscription, catch-up, and peer-log plumbing).
- **Executable lifecycle model & exact marker grammar:** See [references/collaboration.md](src/plannotator_workstreams/references/collaboration.md#executable-lifecycle-model) for the drift-checked entity model, stage precedence table, marker reference, and full research bibliography.
- **Agent runbook & standing roles:** See [SKILL.md](SKILL.md) for the instructions each host loads at session start (including the skill feedback loop and single-publisher rules).

## Credits and licenses

Workstreams draws on two branches of cybernetic systems design:
- **Sociocracy (peer governance):** Adapted in original prose from Sociocracy For All's CC-licensed guides—*Many Voices One Song* (Rau & Koch-Gonzalez, 2018, [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)), *From Here to There* (Rau & Koch-Gonzalez, 2025, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)), and *Who Decides Who Decides?* (Rau, [Sociocracy For All](https://www.sociocracyforall.org/)), grounded in Endenburg's cybernetics-informed circular organization ([Romme & Endenburg, 2006](https://doi.org/10.1287/orsc.1050.0169)).
- **Agent Cybernetics (feedback, variety & self-regulation):** Informed by Wang et al., *The Agent Use of Agent Beings: Agent Cybernetics Is the Missing Science of Foundation Agents* ([arXiv:2605.10754](https://arxiv.org/html/2605.10754)).

See [references/collaboration.md](src/plannotator_workstreams/references/collaboration.md#6-references-and-research-basis) for the complete bibliography.
