# User & CLI Reference

Complete operational reference for `workstream` (human launcher, compact status diagnostics, and quota) and `workstream-thread` (agent registration, subscriptions, posting, usage, and audit). For installation and the quickstart workflow, see [README.md](../README.md).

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
- `workstream list` sorts active streams by latest Inbox post. Add `--all` for archived streams. A host is `live` if any enabled session is present, `offline` if all enabled sessions are closed, `unknown` if presence is uncertain, or `paused` if none is enabled.
- `workstream status`, `pause`, and `resume` resolve names or IDs across projects.
- `workstream pause` stops Workstreams wakes and disables stall supervision (even when pausing one host) while preserving read cursors. A participating host records the [pause handoff](../src/plannotator_workstreams/references/review.md#pauses-and-missing-hosts) and closes its pane separately. Direct Plannotator replies can still wake an open pane.
- Run `workstream pause` before closing a Codex pane to stop Workstreams wakes. The shared server can keep the session active for a few minutes after the pane closes. While delivery remains active, a thread post can trigger a new turn with no pane open. If `workstream resume` reports the session as active just after closing it, wait a few minutes and retry.
- `workstream resume` reopens closed sessions in their native launch directory, falling back to the saved join directory or project. Pass `--cwd HOST=DIR` to override. Codex and Antigravity get a prompt to start delivery and catch up from their saved cursor. Claude uses its plugin. Already active sessions stay open, with reconnect commands printed for paused or broken delivery.

Run `workstream start --help`, `workstream pause --help`, or `workstream resume --help` for the complete option lists (`--host`, `--session`, `--cwd`, `--layout`, `--agy-model`, `--task`, `--dry-run`, and `--project`).

The launcher labels panes `Thread (host)` and focuses `agy` or the first launched host. It passes `--model sonnet --effort medium` only for new Claude Code sessions. Both `workstream resume` and `workstream start --session claude=UUID` leave model and effort to Claude Code. See the [model and effort guide](../src/plannotator_workstreams/references/model-routing.md).

### Update agent CLIs and Plannotator

`workstream update [--dry-run]` selects the first executable on `PATH` for each of `codex`, `claude`, `agy` and `plannotator`, in that order. The preview reads installed versions and checks ownership where needed. It runs no updater. Neither `start` nor `resume` runs these updates.

**Open panes do not block updates.** `codex update` may restart the shared server and interrupt active or queued work, including standalone sessions. Choose a time when that is safe.

Each command runs in the foreground. Most use the selected executable's `update` command, which can run installers or global package managers.

- For Claude in Homebrew's Caskroom, Workstreams runs `brew upgrade --cask TOKEN` only for `claude-code` or `claude-code@latest` when the active Homebrew Caskroom and installation receipt match the selected binary. Otherwise it skips that cask.
- For a Homebrew-managed `agy` wrapper, update manually with `brew upgrade --cask antigravity-cli`. A standalone `agy` earlier on `PATH` takes precedence.

Workstreams checks the installed version again even if an updater fails. An unchanged version does not prove the latest release is installed. Missing tools, unsupported installations and failures give a nonzero exit after the other tools run.

Restart panes manually when ready. [Pause before closing Codex](#launch-pause-and-resume) and allow a few minutes before resuming. Inbox keeps running its current version until you restart it.

### Global Workstreams settings

`workstream config get` and `workstream config set` read and write shared settings (`orchestration.json`, `feedback.json`) across projects in `${XDG_STATE_HOME:-$HOME/.local/state}/plannotator-workstreams/` (no `--project`; see `workstream config get --help`).

### Listing streams (`workstream`)

Running bare `workstream` prints the active stream list (`workstream list`), sorted by latest Inbox post (`--all` includes archived streams).

### First-run prompts and permission settings

`workstream start` and `resume` bypass interactive permission prompts without editing your global CLI config. Only Claude Code and Antigravity panes mute turn notifications.

- **Codex** runs with `--sandbox danger-full-access --ask-for-approval never`. Workstreams requests the shared background server and leaves model, effort, memory and notifications (including `notify` hooks) to Codex.
- **Claude Code** runs with `--dangerously-skip-permissions --settings '{"preferredNotifChannel":"notifications_disabled"}'`. Confirm Claude's first-run warning once, or opt in globally with `"skipDangerousModePermissionPrompt": true` in `~/.claude/settings.json`.
- **Antigravity** runs with `--dangerously-skip-permissions --settings '{"notifications":false}'`.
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
| Diverse parallel takes | **All active hosts** | Say *"independent takes first"* for unbiased views |

---

### DeepSeek Harness

On a Mac with `dsh` on PATH, prepare the `dsh-tui` profile with `@plannotator/dsh`, enable Plannotator's `inboxTool.dsh`, configure the Luminal credential `LUMINAL_API_KEY` in DSH and select `luminal/deepseek-slow`. Default launches skip an incomplete setup. Explicit `--host dsh` requires it. Workstreams launches DSH with full access and pins the native DSH backend even after a kernel switch. Project context can go to [Luminal](https://www.luminal.com/pricing) at API rates. Test an explicit subset with `workstream start 'Example' --host codex --host dsh --dry-run`. Existing rosters keep their members on resume.

Workstreams supplies a launch-only Cordis patch. It binds the root shell to the thread, checks the model before dispatch and handles peer notifications through `wait` and `ack`. The installed profile stays unchanged. A different saved route can prevent a turn. Check the selected model and the session being resumed before retrying. An existing non-Slow session may need a fresh start. In-pane `/new` or `/rewind` leaves the bound session. Resume the registered session for peer delivery. Plannotator handles direct replies independently. The model guard covers DSH model streams. Tools such as `web_search` may make separate provider requests if other credentials are configured.

Tested with DSH 0.3.0-rc.5 and dsh-tui 0.21.4. This TUI version omits peer relays from scrollback and resume previews. The adapter records activity from root and subagent status events for stall detection. Missing, stale or offline evidence leaves activity unknown. DSH maintains its own installation. Workstreams does not update DSH or infer quota, token usage or idle time from its compressed transcripts.

## Compact status and JSON output

### Terminal summary (`workstream status`)

Run `workstream status` (optionally with `THREAD`) for a compact summary of the last three person posts, registered hosts, watcher and turn state, cached quota badges, pending blind pieces, unapplied person replies (`owed`), open handoffs, and tracked topics:

- Pass `workstream status --aim` to print only the current thread aim.
- Pass `workstream status THREAD --json` for machine-readable output.

### Status JSON and native observation budget

Run `workstream status THREAD --json` for the bumped-schema diagnostic payload (`owed` unapplied person answers, `topics`, and fuller observations under `observation`):

- `recent_person_posts` contains the same compact lines as the terminal summary, oldest first. Edits retain the original cursor. `[?]` means the local journal could not be verified against the Inbox window.
- `owed` lists the exact unapplied native person answer message IDs, while unknown question-card coverage is surfaced explicitly rather than reported as clear.
- Active blind-piece rounds show pending hosts, round age, and time since the last verified progress under `observation.pending_pieces`.
- Open handoffs show the ID, owner, age since acceptance, and observed owner state. JSON adds `age_seconds` and `observed_state` to each `handoffs` entry.
- A `null` count marks incomplete evidence (such as missing native question records).
- Status shows observed working/idle state, presence, delivery pause, and Inbox quiet time, omitting turn state when evidence is missing or the native-read budget expires.
- Terminal output shows any degraded Inbox sampling period and verified Codex authentication failure with its timestamp. JSON exposes these as `observation.stall_supervisor` (`first_at` and `reason`) and `observation.sessions[].auth_failure` (`kind` and `at`). If the Inbox window read fails while local degradation is recorded, status shows that diagnostic alongside the refresh error; JSON exits with status 1 and provides `error` plus the local observation.

---

## Stall detection and automatic supervision

### Background stall supervisor

`workstream start` and `resume` launch or reuse one background supervisor per Inbox thread:

- Samples every 30 seconds and can send one nudge per source after two samples, at least 30 seconds apart, both following 60 seconds without progress (normally ~90–120 seconds total).
- Every expected session must be verifiably idle with delivery caught up and no pending child.
- An exact handoff routes to its owner when that host has a supported watcher. Without an assigned handoff, unassigned work and eligible pending blind-piece rounds route to the uniquely registered, live, and enabled Antigravity session. Only Codex and Antigravity have supported nudge watchers.
- A whole-thread `all finished` or an open `Stopped:` card holds supervision while it is the last real message from the registered `agy` coordinator (or any registered host if no `agy` is registered). A later person or agent message lifts it; the supervisor's own nudge leaves it in effect. The supervisor also stays quiet when the only open work is waiting on a linked, blocking Inbox question. Independent work, unapplied answers, unlinked questions, and optional `Holds up:` cards can coexist with a nudge. A scoped shipment can still receive one nudge if the thread ends without a whole-thread closeout or explicit stop.
- Attempts stay at least 15 minutes apart. A source keeps its first attempted recipient, and an unconfirmed send retries with the same key while it still qualifies.
- `workstream pause` disables supervision even when pausing one host; resolving the Inbox thread ends its supervisor. Check the thread's `stall.log` in Workstreams state for sampling or delivery errors.

The supervisor can send one Inbox alert per outage for a Codex sign-in failure or a live Antigravity session whose enabled push watcher stays stopped or stale across two samples at least 30 seconds apart. It verifies the current session and Inbox window before sending. Paused or resolved work and open or uncertain native person questions suppress the alert. A successful Codex turn or a running Antigravity watcher allows a later outage to alert again.

Ordinary silence, open handoffs, incomplete coverage, and ambiguous or superseded session attribution remain available in `workstream status`. A stopped or stale push watcher on an enabled Codex or Antigravity session makes its idle evidence unknown. Bounded status checks whether the watcher holds its lock. Full Health sampling (`workstream status --json`) can also detect a stale Antigravity connection. Claude delivery is session-managed.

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

- **Recent context on a fresh join or after compaction.** Run `workstream status "$THREAD_ID"`, then `workstream-thread catch-up "$THREAD_ID" --host "$HOST" --project "$PROJECT"`. For a long backlog, find your host’s last post in `history --compact` and add `--after X` to catch-up with the cursor immediately before that post or earlier. Follow the footer to [save pages and fill the gap](#catch-up-bookmarks).
- **Creating a missing thread:** Call `send_message` with `thread`, `project_path`, and a stable `idempotency_key` (use the workspace symlink if the canonical project path is rejected; CLI fallback: `plannotator inbox call ACTION -`).
- **Auto-detection fallback:** Add `--session UUID --log PATH` to `workstream-thread join` only if auto-detection fails.
- **Closed panes.** Detached watchers exit after confirming the native session is offline. Registration, delivery settings and pending batches survive. Run `workstream resume` to reopen the sessions.
- **Antigravity recovery.** A successful main-thread `post` or thread-specific `catch-up` in the registered live Antigravity session tries to restart its enabled watcher with the current server environment. Paused subscriptions stay paused.
- **Stale Antigravity watcher:** A `stale` Antigravity watcher still holds its lock against a changed or unreachable server—from the current Antigravity session, run `workstream-thread start "$THREAD_ID" --host agy` to replace it while retaining its cursor and any pending batch. After a delivery or CSRF failure, check whether the batch reached the destination before retrying. For an older watcher without server metadata, run `workstream-thread stop "$THREAD_ID" --host agy`, wait for exit, then rejoin and start from the current session.
- **Disk full:** Push watchers back off and retry local state writes. Stopping disables new sends immediately. If the host already accepted a batch, the watcher keeps its lock until it can save acknowledgement. If the watcher was killed before it could save, check whether the pending batch reached the host before restarting.

---

## `workstream-thread` commands

- **Post and lint:**
  - `workstream-thread lint --body-file message.md` checks record syntax before sending. Supply a thread ID to check delivery and card links against saved records too. Lint checks registered projects first, then searches other local Inbox projects. Use `--project DIR` to restrict the search to one project.
  - `workstream-thread post THREAD --host HOST --key LOGICAL_KEY` reads from stdin or `--body-file message.md`, supports `--reply-to MSG_ID` and repeatable `--attach FILE`, and warns about card-topic conflicts. Relative file paths resolve from your working directory. A confirmed post prints one line of JSON unless you pass `--quiet`. Diagnostics go to stderr. Check history before retrying with the same key. The command rejects syntax errors and `Shipped` or `Partial` reports whose `Implements` cites a topic slot with a known current decision. Use the decision ID instead. Pass `--force` to send the exact body intentionally.
- **Post a blind piece:** `workstream-thread piece THREAD --host HOST --topic MSG_ID/Tn --round DRIVER_MSG_ID --frozen RETURN_FILE --body-file SUMMARY_FILE` posts the summary and freezes the raw return. It also accepts a complete summary on stdin. See [the blind round workflow](../src/plannotator_workstreams/references/intake.md#one-time-boxed-round).
- **Read-only history:** `workstream-thread history THREAD --project "$PROJECT"` supports `--compact`, `--json`, `--after "$LAST_ID"` (exclusive), `--until MSG_ID` (inclusive), `--limit N` (oldest `N`), and `--tail N` (newest `N`). The cutoff must appear in the selected history. Replay stops at its first append, excluding later edits. In a merged history you can use a visible Ghost reply as the cutoff.
- **Ghost discussion.** With a parent ID, `workstream-thread history THREAD` interleaves its unique `ghost_of` companion in project sequence, skipping the empty companion root. Each Ghost turn carries `source: ghost`. Combined JSON keeps the original message and adds `source` (`main` or `ghost`) beside the cursor. Project-wide history and catch-up stay main-only. With a verified companion, `workstream status` and `workstream-thread audit` show a separate informational count (`ghost_messages` in JSON) through the status cursor or within the audited range. Topic audits omit this count. Ghost turns supply no consent, decisions, work, or audit evidence.
- **Sharing Ghost discussion.** Both `--transcript` and `--gist` include labelled Ghost turns in a range bounded by `--after MSG_ID --until MSG_ID`. Both bounds must be parent messages. If the companion is ambiguous or conflicting, history, status and audit warn on stderr and show only the main thread. Range exports refuse. Topic and metadata exports stay main-only. Review the exact draft and audience before sharing and pass the approved digest with `--gist --sha256 HEX`.
- **Private transcript:** `workstream-thread history THREAD --markdown > transcript.md` saves a readable chat with speaker names, UTC timestamps, and rendered Markdown. It uses the latest complete edits in first-append order and supports the usual history bounds. Turns display as literal source if they contain raw HTML, share ambiguous reference links, or would change a link destination or inline code during formatting. Review the private chat before sharing.
- **Usage and audit:**
  - `workstream-thread usage THREAD --project DIR` prints scoped token and child counts; add `--child CHILD_ID` (Codex/`agy` UUID or Claude agent ID) to inspect one child.
  - `workstream-thread audit THREAD --project DIR` generates the repeatable closing dossier and routing-compliance check. Both accept `--topic`, `--after`, `--until`, and `--journal` (for archived runs). Matching sibling question journals verify the count awaiting the person at the same append cutoff.
- **Export review evidence:** `workstream-thread export THREAD --metadata` outputs a portable Markdown packet (or `--json`). Supports `--journal saved-messages.jsonl`, `--topic REF`, `--after MSG_ID`, and `--until MSG_ID`, containing source IDs, typed lifecycle facts, and verified question state when available. For private full bodies, use `history THREAD --markdown`.
- **Review a PR transcript draft:** `workstream-thread export THREAD --transcript --topic REF --until MSG_ID` prepares one standalone Markdown file for a Gist and a one-line PR attribution. Every export requires an explicit mode. A topic slice normally omits unscoped launch tasks and bare peer replies. Lead exportable peer reviews with `Topic: msg_capture/T1`. To include unscoped messages, preview the whole range with `--after <thread root> --until <end>`. Topic slices also hold back mixed-topic posts. For an explicitly selected range, pass both `--after MSG_ID` and `--until MSG_ID` in place of `--topic`. The cutoff is inclusive. Use `--out-dir DIR` for `transcript.md`, `pr-attribution.md`, and local `omissions.json` in a new private directory, or `--json` for structured output. Default output sends the transcript to stdout and the attribution and omissions to stderr. For public repositories and public audiences only. Anyone with the URL can read a secret Gist, and a public Gist is searchable. The best-effort credential check can miss sensitive content. Ordinary paths remain in prose. Review the exact draft and audience before publishing, then pass `--gist --sha256 HEX` with the digest from the approved preview. Upload uses the active GitHub.com login and requires a GitHub CLI that supports `gh auth token --no-refresh`. The upload receives only the screened Markdown. The command reports the verified Gist URL and fills it into the PR attribution.

---

## Catch-up bookmarks

Run `workstream-thread catch-up THREAD --host HOST` in its own tool call. It previews the oldest unread posts in pages of at most 8,000 UTF-8 bytes, including the footer. Each new native session starts at zero. Resuming the same session keeps its bookmark. Project-wide `--all` has a separate bookmark.

- **Read the page.** Person posts, posts addressed to you or `all`, `Asks:` for you, decisions, closures, `Aim:` and `Supersedes:` records open in full. Your session’s ordinary posts can appear as one line each. Other agents’ posts appear as lines only with a known session and a valid first-line `To:` naming only other hosts. Everything else opens in full.
- **Open a line before relying on it.** Like `history --compact`, a line shows cursor, ID, time, author, any `To:` (on a person’s post, the recorded addressees or `unrecorded`, not proof of delivery or reading) and non-root reply target, then up to 120 characters after the headers. For cursor 42, use `workstream-thread history THREAD --after 41 --limit 1`.
- **Save each complete page.** The footer shows the page range and how many unread posts follow it, including the count from the person. Run its exact command with `--mark-read END` to save through that cursor and preview the next page. `END` acknowledges the cursor, so catch-up may skip edits to a post you already previewed. Reopen it with `history` before relying on it. Never acknowledge a cut page. Without acknowledgement the page repeats. An already saved END changes nothing. An invalid END exits 2 without saving. A long post appears alone in parts. A command like `--mark-read 42.1` opens part 2. Only the final part saves the post. After interruption, restart at part 1.
- **Catch up on recent posts first.** Preview with `--after X` using a cursor or message ID ahead of the bookmark. Acknowledging that page saves both the new bookmark and the gap through X. A later jump widens the same gap. Every footer, even on an empty page, shows the gap’s post and person counts and a command with `--after` at the gap’s start. Follow it to read up to X. Each acknowledgement advances only the gap’s start until the gap closes. Other `--after` values exit 2. Use `history --after` for arbitrary ranges.

Bookmarks live in `bookmarks/<sha256>.json` under the [Workstreams state directory](#global-workstreams-settings), keyed by project, thread, host and native session. If a sandbox blocks writes, request access or preview without saving. For read-only access without a host or [watcher recovery](#manual-join-and-watcher-recovery), use `workstream-thread history THREAD`. Use `history` for `--limit` and `--json`.

---

## Contributor validation

From a local checkout of `plannotator-workstreams`:

```sh
uv run pytest
uv run pytest -n 0
uv run ty check
uv run ruff check
uv run ruff format --check
```

For branch coverage:

```sh
uv run coverage run -m pytest
uv run coverage combine
uv run coverage report
```

### Publish a Workstreams release

The sole publisher releases once per finished wave when the CLI, skill text, or plugin behavior changed since the last `workstreams-v*` tag. A documentation-only or test-only wave needs no release.

1. Bump the package and Claude plugin to the same SemVer in `pyproject.toml` and `.claude-plugin/plugin.json`. Run `uv lock`. Confirm every behavior change since the last tag had a fresh review ([who reviews](../src/plannotator_workstreams/references/model-routing.md#candidate-review-routing)), read the version diff yourself, and push it to `origin/main`.
2. Annotate that commit with `workstreams-vX.Y.Z` and push the tag to `origin`. Use the tag message for the user-visible changes since the prior tag. Read it with `git show workstreams-vX.Y.Z`.
3. Download the pushed tag archive at `https://github.com/saulshanabrook/skills/archive/refs/tags/workstreams-vX.Y.Z.tar.gz` and compute its SHA-256. Set the Formula URL, version, and checksum to match and remove the Homebrew revision. Commit and push the Formula, then check the macOS CI Homebrew install before closing.
4. Once macOS CI finishes on both commits, run `python3 scripts/check_release.py SOURCE_SHA FORMULA_SHA` from the root of the skills checkout with both full 40-character SHAs: the tagged version commit, then the Formula commit. It needs Python 3.11 or later and `gh`, changes nothing published, and must print `ok` on every line.

On retry, keep any published tag fixed. Reuse it only if it points to the reviewed version commit and its archive matches the Formula checksum, if already recorded. If the Formula update is pending, download the verified tag archive and continue from step 3.
