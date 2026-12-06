# User & CLI Reference

Complete operational reference for `workstream` (human launcher, Hub, and live status board) and `workstream-thread` (agent registration, subscriptions, posting, usage, and audit). For installation and the quickstart workflow, see [README.md](../README.md).

Run `workstream --help` or `workstream-thread --help` (and `<subcommand> --help`) for live option lists.

---

## Workspace commands and flags

`workstream` controls the human workspace. `workstream-thread` handles agent registration, subscriptions, posts, and hooks.

### Implicit current-directory thread resolution

Omit `THREAD` from `workstream status`, `start`, `resume`, `pause`, `monitor`, or `feedback` when the current directory (or `--project DIR`) has exactly one open workstream. If several match, pass the thread name or ID explicitly. To create a new workstream, pass a name to `workstream start`.

### Launch, pause, and resume

```sh
workstream list --all --project "$PROJECT"
workstream start 'My task thread' --host claude --host agy --project "$PROJECT"
workstream start 'My task thread' --session claude=UUID --host agy --project "$PROJECT"
workstream pause 'My task thread' --host claude --project "$PROJECT"
workstream resume 'My task thread' --project "$PROJECT"
```

- Running `workstream start` without `--host` or `--session` flags launches installed hosts missing from the thread. It creates a missing named thread in the resolved project (the main checkout by default when launched from a linked worktree). An agent launching teammates selects only the other hosts.
- `workstream list` sorts active streams by latest Inbox post; `--all` includes archived streams.
- `workstream status`, `pause`, and `resume` resolve names or IDs across projects.
- `workstream pause` stops wakes and disables stall supervision (even when pausing one host) while preserving read cursors. A participating host records the [pause handoff](../src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) and closes its pane separately.
- `workstream resume` reopens paused sessions using the native session's launch directory when available, then the saved join directory or project; pass `--cwd HOST=DIR` to override.

Run `workstream start --help`, `workstream pause --help`, or `workstream resume --help` for the complete option lists (`--host`, `--session`, `--cwd`, `--layout`, `--agy-model`, `--task`, `--dry-run`, `--no-codex-memory`, and `--project`).

The launcher labels panes `Thread (host)`, uses lightweight coordinator defaults (see the [model and effort guide](../src/plannotator_workstreams/references/model-routing.md)), silences per-pane CLI notifications, and focuses `agy` (or the first launched host) when started.

### Global Workstreams settings

`workstream config get` and `workstream config set` read and write shared settings (`orchestration.json`, `feedback.json`) across projects in `${XDG_STATE_HOME:-$HOME/.local/state}/plannotator-workstreams/` (no `--project`; see `workstream config get --help`).

### Workstreams Hub (`workstream`)

Running bare `workstream` opens the interactive Workstreams Hub when stdin and stdout are interactive (otherwise it prints the stream list).

- Highlight a registered stream and press `p` to pause or `u` to review and confirm a resume in iTerm2 (both use CLI defaults).
- Press `Esc` to cancel a resume or `r` to refresh the Hub.

### First-run prompts and permission settings

`workstream start` and `resume` pass session-scoped flags to bypass interactive permission prompts and silence per-pane turn notifications without editing your global CLI config:

- **Codex:** `--config tui.notifications=false --config notify=[]`
- **Claude Code:** `--settings '{"preferredNotifChannel":"notifications_disabled"}'` (plus `--dangerously-skip-permissions`; confirm Claude's one-time first-run warning once, or opt in globally with `"skipDangerousModePermissionPrompt": true` in `~/.claude/settings.json`)
- **Antigravity:** `--settings '{"notifications":false}'`
- **macOS iTerm2 Automation:** Approve once under *System Settings → Privacy & Security → Automation*.
- **Brand-new project folders:** Approve each host's one-time folder-trust prompt.

### Optional iTerm2 polish

In iTerm2 Settings:
- Enable *Show per-pane title bar with split panes* (*Appearance → Panes*)
- Enable *Terminal may set tab/window title* (*Profiles → Default → Terminal*)
- Disable *Dim inactive split panes* (*Appearance → Dimming*)
- Raise *Scrollback Lines* to 10,000+

### Optional direct host tagging in Plannotator Inbox

By default, direct messages to **Antigravity (`agy`)** in Plannotator Inbox and let it triage and wake peers with `To:`. If you prefer to tag hosts directly:

- Replying to an agent or tagging specific hosts wakes only those recipients.
- An unaddressed post from you wakes every registered host.
- Agents wake each other only with a first-line `To:`.

| Direct shortcut | Tag | When useful |
| --- | --- | --- |
| Default intake & steering | **Antigravity (`agy`)** | Captures, triages, and wakes only the needed peers |
| Specific bug fix or CLI edit | **Codex** | Routes straight to the builder |
| Architecture framing or critique | **Claude** | Directs high-leverage review or proposal shaping |
| Diverse parallel takes | **All three** | Say *"independent takes first"* for unbiased views |

---

## Status board, lanes, and JSON output

### Interactive TUI (`workstream status`)

Run `workstream` to choose a stream, or `workstream status` (optionally with `THREAD`) to open its live index:

- **Index shortcuts:** starts grouped by lane; `g` toggles recent-first order, `h` toggles Done in grouped view, `w` toggles Warnings, `↑`/`↓` or `k`/`j` moves selection, `Enter` opens the focused topic reader, `a` shows the full Aim.
- **Reader shortcuts:** `PgUp`/`PgDn` scrolls, `[` or `p` / `]` or `n` moves to previous/next topic, `d` opens discussion, `Enter` or click expands a source, drag-select + `Ctrl+C` copies (or `c` copies the selection or current Markdown).
- **Live refresh:** refreshes automatically while preserving selection and scroll; `r` reloads, `Esc` returns to the index, `q` quits.

The table's `#` follows capture order and stays fixed as rows move with activity. When the cursor-bounded project journal matches the window, numbering also survives edits to earlier captures.

### Plain text, scripts, and `--view` lanes

- Pipe `workstream status 'My task thread' | cat` for the plain-text table, or `workstream status 'My task thread' <ROW_OR_ID> | cat` for Markdown with full message IDs.
- Use `workstream status --plain` (or `--no-tui`) for text from an interactive terminal, and `workstream status --aim` for just the current aim.
- Run `workstream status THREAD --view <lane>` to list the exact counted rows for one lane (add `--json` for the same lane in the v2 `rows` array):
  - `you`: open native questions and picks awaiting submission.
  - `doing`: current claims and accepted, undelivered handoffs.
  - `queued`: explicit offers available to pull, with counts for decide and build work.
  - `done`: topics and decisions with explicit terminal evidence.
  - `owed`: unapplied native replies, claims needing release, and available coordination findings.
  - `warnings`: every observed rejected record, showing its source, any known owner, and the next action.

Each text row starts with its exact ID. In the interactive index, lane-only records use their kind and ID together, such as `question:msg_card/q-choice`.

### Status JSON and native observation budget

Run `workstream status THREAD --json` for the complete topic board, lane counts and rows under `projection`, and fuller observations under `observation`:

- Active blind-piece rounds show pending hosts, round age, and time since the last verified progress. JSON carries the timing and host names under `observation.pending_pieces`.
- A `null` count marks incomplete evidence (such as missing native cards or unverified queue history).
- A `null` `projection.journal_cursor` means numbering used the current window because journal history was unavailable.
- Status lanes use a shared 25 ms native-read budget. The screen shows observed working/idle state, presence, delivery pause, and Inbox quiet time, omitting turn state when evidence is missing or the budget expires.
- The plain overview and TUI show a degraded Inbox sampling period and any verified Codex authentication failure with its timestamp. Full JSON exposes these as `observation.stall_supervisor` (`first_at` and `reason`) and `observation.sessions[].auth_failure` (`kind` and `at`). If the Inbox window read fails and local degradation is recorded, status shows that diagnostic alongside the refresh error. JSON exits with status 1 and provides `error` and the local observation without a topic board.

---

## Stall detection and automatic supervision

### Background stall supervisor

`workstream start` and `resume` launch or reuse one background supervisor per Inbox thread:

- Samples every 30 seconds and can send one nudge per source after two samples, at least 30 seconds apart, both following 60 seconds without progress (normally ~90–120 seconds total).
- Every expected session must be verifiably idle with delivery caught up and no pending child.
- An exact handoff routes to its owner when that host has a supported watcher. Without an assigned handoff, unassigned work and eligible pending blind-piece rounds route to the uniquely registered, live, and enabled Antigravity session. Only Codex and Antigravity have supported nudge watchers.
- A whole-thread `all finished` or an open `Stopped:` card holds supervision while it is the last real message from the registered `agy` coordinator (or any registered host if no `agy` is registered). A later person or agent message lifts it; the supervisor's own nudge leaves it in effect. Ordinary questions, `Holds up:` cards, and unanswered steering can coexist with a nudge. A scoped shipment can still receive one nudge if the thread ends without a whole-thread closeout or explicit stop.
- Attempts stay at least 15 minutes apart. A source keeps its first attempted recipient, and an unconfirmed send retries with the same key while it still qualifies.
- `workstream pause` disables supervision even when pausing one host; resolving the Inbox thread ends its supervisor. Check the thread's `stall.log` in Workstreams state for sampling or delivery errors.

The supervisor can also send the person an Inbox advisory without waking any agent. Both advisory paths require an enabled supervisor and active work in a fresh, verified Inbox window. An open person question, uncertain native question state, or an explicit stop suppresses either advisory.

- A verified authentication failure on the registered Codex session can notify the person on the next valid sample, including when the full launch roster is unknown. Repeated failures on that session are deduplicated until verified recovery.
- An active thread with unknown host state or an unanswered confirmed nudge can notify the person after 90 minutes without real Inbox activity, known native progress, or a confirmed nudge. The advisory reports the silence and unknown state.
- A stopped or stale push watcher on an enabled Codex or Antigravity session makes its idle evidence unknown. A closed pane can therefore lead to one advisory when active work remains and the thread has no explicit stop. Bounded status views check whether the watcher holds its lock. Full Health sampling, including `workstream status --json` without `--view`, can also detect a stale Antigravity connection. Claude delivery is session-managed.
- Each source and outage can trigger at most one advisory. Inbox read failures leave a local degraded diagnostic for status and prevent advisory delivery until the supervisor can verify the window again.

### On-demand monitoring (`workstream monitor`)

Run `workstream monitor` (or `workstream monitor THREAD`) to sample Health every 60 seconds. Each JSON line on stdout reports unresolved work with affirmative idle evidence for every expected host, including the source message, relevant input IDs, and observed native completions. Repeated evidence stays quiet, missing evidence stays `unknown`, and read failures go to stderr.

- `--interval SECONDS` (5–3600) changes the delay; `--samples 1` takes one sample; `Ctrl+C` stops a foreground run.
- For background observation: `nohup workstream monitor THREAD >monitor.jsonl 2>monitor.err &` (keep the PID to stop it later). The monitor reads local Inbox and host evidence and emits advisories only to its own output.

### How idleness is verified

Status JSON cites a native person message or unresolved tracked work. Before the first tracked topic or accepted handoff, a thread with only agent posts has `unknown` activity. A prose-only finding from a delivered audit needs a tracked follow-up to reactivate work.

The displayed `all_idle` finding requires a known launch roster and a later native idle boundary for every expected session, with delivery caught up and no recorded pending child or open person question (`observation.sessions` lists each host's idle evidence and latest post):

- **Claude Code:** root turn boundary can report pending agents and workflows; every reported pending count must be zero. Background shell commands and Monitor tasks can outlive that boundary without a counter.
- **Codex:** checks the registered rollout and each spawned descendant for a terminal turn, plus native prompt queues. An open spawn edge can point to a child whose turn has finished; late child completion on a completed parent turn preserves the parent's terminal boundary when verified as a direct descendant. Background terminals can outlive the turn without appearing in this check.
- **Antigravity (`agy`):** checks the registered conversation and linked descendants for a fully idle, non-killed native summary. Missing or conflicting evidence (including a killed descendant or a concurrent SQLite commit) leaves idleness `unknown`. The SQLite connection is read-only and may initialize WAL side files.
- **Bounds:** Each host's own boundary must follow its latest relevant Inbox input. Bounded status observations cap the native tree at 64 sessions; full Codex and `agy` observations check every linked descendant. Verified descendant progress can defer a stall nudge while the root boundary still determines which Inbox input was observed.

---

## Provider quota and Claude status line

```sh
workstream quota
workstream quota --host codex --host agy --json
workstream quota --host claude --claude-cache "$CACHE" --json
```

`workstream quota` takes an on-demand snapshot for the current provider logins (repeat `--host` to filter):

- **Sources:** Codex reads rate limits from its app-server (keeping native limit names and window lengths); `agy` runs `agy usage --json`. Each live read has a 3-second timeout plus brief subprocess cleanup. Text shows host, window, rounded usage and elapsed percentages, local reset time, and sample age (untouched pools share one row); JSON retains native bucket fields and precision.
- **Pace assessment:** Compares percent used with percent elapsed when a fresh sample has a known duration and usable reset (recognized `agy` weekly/5-hour buckets use 7-day/5-hour durations). Usage >10 percentage points above elapsed is `ahead`, >10 points below is `behind`, and between is `on pace`. Pace describes a single measurement; estimating future usage requires measurements over time.
- **Local cache & badges:** Status reads cached snapshots in `${XDG_STATE_HOME:-$HOME/.local/state}/plannotator-workstreams/quota/` (owner-only permissions, atomic replacement). Active workspace supervisors share one Codex and `agy` refresh about every 5 minutes per state directory, preserving the previous cache on failure. Status shows the worst actionable reading per host: green (behind/on pace), yellow (ahead), red (fresh, valid window >90% used; a fresh `agy` window with a future reset can qualify for red even when pace is unknown). Five-hour and other windows expire after 15 minutes; weekly windows expire after 1 hour. Missing, expired, or future-dated samples produce no badge.
- **Status JSON:** `workstream status THREAD --json` exposes sample time, age, per-window assessments, provider source, and `badge.window` (zero-based index of the deciding window, or `null` if none) under `observation.quota`.

### Optional Claude status line cache

Preview the exact user settings change before opting in:

```sh
workstream config claude-status-line
workstream config claude-status-line --write --expect REVISION
```

1. The first command prints the settings path, revision, file mode, and JSON patch for `~/.claude/settings.json`.
2. Pass that revision to `--write --expect REVISION` to apply the patch and save a private backup if the file exists (an empty patch means it is already configured). Writes preserve permissions and bytes outside the edited JSON member, serialize setup writes, and re-verify bytes and mode before replacement.
3. On macOS, an extended ACL on `~/.claude/settings.json` or its directory blocks setup writes, and private quota refresh skips files that would inherit an extended ACL.
4. Setup uses the current Workstreams Python installation and wraps any existing user status-line command (or prints one short quota line when none exists). Rerun setup if the Workstreams Python installation moves. Project or managed Claude settings can override the user status line ([Claude Code status line docs](https://code.claude.com/docs/en/statusline)).
5. Capture stores native `rate_limits.five_hour` and `rate_limits.seven_day` windows, per-window `used_percentage` / `resets_at` / `captured_at` (Unix seconds), and up to 32 hashed session IDs with cumulative API duration. Unchanged windows refresh only when cumulative API duration increases; idle redraws and missing windows preserve age, and the higher usage observed for the same reset is retained. Use `--claude-cache FILE` with `workstream quota` to read a non-default file (legacy top-level `captured_at` caches remain supported; see [Claude Code rate-limit fields](https://code.claude.com/docs/en/statusline#rate-limit-usage)).

---

## Manual join and watcher recovery

Beginning with 1.3.7, active push watchers, stall supervisors, and Claude's Inbox wait pick up installed releases automatically. They check for a stable installation path and version at quiescent points and validate the replacement offline. An unavailable dependency or failed preflight leaves the old process serving and logs a retry. If the replacement starts and then fails, inspect the delivery or stall log before restarting. Published version bumps drive editable reloads; uncommitted edits alone do not. After upgrading from an older release, stop and restart existing workers once using the controls below to retain their saved cursor.

An active subscription sees a request to re-read `SKILL.md` on its next real wake when the file's contents change. New joins take the current file as their baseline. Older subscriptions receive one such notice when they first wake on the new release.

Only a top-level host joins; start a fresh session for a different audience because registration shares persisted transcripts. From another host, invite a peer with: *"Use plannotator-workstreams to join Inbox thread THREAD in PROJECT. Register your session, subscribe and post a hello."*

Follow [join or resume](../SKILL.md#join-or-resume) for the standard `threads` → `join` → `start` → `status` → `catch-up` → hello sequence (see [catch-up bookmarks](#catch-up-bookmarks) for bookmark state). Additional manual and recovery cases:

- **Creating a missing thread:** Call `send_message` with `thread`, `project_path`, and a stable `idempotency_key` (use the workspace symlink if the canonical project path is rejected; CLI fallback: `plannotator inbox call ACTION -`).
- **Auto-detection fallback:** Add `--session UUID --log PATH` to `workstream-thread join` only if auto-detection fails.
- **Stale Antigravity watcher:** A `stale` Antigravity watcher still holds its lock against a changed or unreachable server—from the current Antigravity session, run `workstream-thread start "$THREAD_ID" --host agy` to replace it while retaining its cursor and any pending batch. After a delivery or CSRF failure, check whether the batch reached the destination before retrying. For an older watcher without server metadata, run `workstream-thread stop "$THREAD_ID" --host agy`, wait for exit, then rejoin and start from the current session.
- **Disk full:** Push watchers back off and retry local state writes. Stopping disables new sends immediately. If the host already accepted a batch, the watcher keeps its lock until it can save acknowledgement. If the watcher was killed before it could save, check whether the pending batch reached the host before restarting.

---

## `workstream-thread` commands

- **Post and lint:**
  - `workstream-thread lint --body-file message.md` checks record syntax before sending.
  - `workstream-thread post THREAD --host HOST --key LOGICAL_KEY` reads from stdin or `--body-file message.md`, supports `--reply-to MSG_ID` and `--quiet`, and rejects lint errors before append (pass `--force` when the exact body is intentional; see `workstream-thread post --help`).
- **Post a blind piece:** `workstream-thread piece THREAD --host HOST --topic MSG_ID/Tn --round DRIVER_MSG_ID --frozen RETURN_FILE --body-file SUMMARY_FILE` posts the summary and freezes the raw return. It also accepts a complete summary on stdin. See [the blind round workflow](../src/plannotator_workstreams/references/intake.md#one-time-boxed-round).
- **Read-only history:** `workstream-thread history THREAD --project "$PROJECT"` supports `--compact`, `--json`, `--after "$LAST_ID"`, `--limit N` (oldest `N`), and `--tail N` (newest `N`).
- **Usage and audit:**
  - `workstream-thread usage THREAD --project DIR` prints scoped token and child counts; add `--child CHILD_ID` (Codex/`agy` UUID or Claude agent ID) to inspect one child.
  - `workstream-thread audit THREAD --project DIR` generates the repeatable closing dossier and routing-compliance check. Both accept `--topic`, `--after`, `--until`, and `--journal` (for archived runs). Matching sibling question journals verify the count awaiting the person at the same append cutoff.
- **Export review evidence:** `workstream-thread export THREAD` outputs a portable Markdown packet (or `--json`). Supports `--journal saved-messages.jsonl`, `--topic REF`, `--after MSG_ID`, and `--until MSG_ID`, containing source IDs, typed lifecycle facts, and verified question state when available.
- **Explicit work queue (`pull` / `release`):** Claim and return queued items via `workstream-thread pull` and `workstream-thread release` (see [explicit queue rules](../src/plannotator_workstreams/references/lifecycle.md#explicit-queue) and `--help`).

---

## Catch-up bookmarks

Plain `workstream-thread catch-up` is read-only. Passing `--mark-read` creates `bookmarks/` in the [Workstreams state directory](#global-workstreams-settings) and advances the saved cursor in a hashed `<sha256>.json` file for the project, thread, host, and native session (see `workstream-thread catch-up --help`). If a sandbox blocks that path, request access or omit `--mark-read` (or use `workstream-thread history` / `read_thread`).

---

## Contributor validation

From a local checkout of `plannotator-workstreams`:

```sh
uv run pytest
uv run pytest -n 0
uv run ty check
uv run ruff check
uv run ruff format --check
uv run python -B -m plannotator_workstreams.workstream_model --check
```

For branch coverage:

```sh
uv run coverage run -m pytest
uv run coverage combine
uv run coverage report
```

### Publish a Workstreams release

The sole publisher releases once per finished wave when the CLI, skill text, or plugin behavior changed since the last `workstreams-v*` tag. A documentation-only or test-only wave needs no release.

1. Bump the package and Claude plugin to the same SemVer in `pyproject.toml` and `.claude-plugin/plugin.json`. Run `uv lock`, review the version commit with a fresh reviewer, and push it to `origin/main`.
2. Annotate that commit with `workstreams-vX.Y.Z` and push the tag to `origin`. Use the tag message for the user-visible changes since the prior tag. Read it with `git show workstreams-vX.Y.Z`.
3. Download the pushed tag archive at `https://github.com/saulshanabrook/skills/archive/refs/tags/workstreams-vX.Y.Z.tar.gz` and compute its SHA-256. Set the Formula URL, version, and checksum to match and remove the Homebrew revision. Commit and push the Formula, then check the macOS CI Homebrew install before closing.

On retry, keep any published tag fixed. Reuse it only if it points to the reviewed version commit and its archive matches the Formula checksum, if already recorded. If the Formula update is pending, download the verified tag archive and continue from step 3.
