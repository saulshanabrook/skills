# `plannotator-team-thread` — Human Guide

Run **Codex**, **Claude Code**, and **Antigravity (`agy`)** together on one local [Plannotator](https://plannotator.ai) Inbox thread—each in its own iTerm2 pane or tab, with clear roles, low chatter, and easy pause/resume as usage limits shift.

*(For agent-facing rules and CLI reference, see [SKILL.md](SKILL.md) and [references/collaboration.md](references/collaboration.md).)*

---

## 1. One-time setup (new Mac)

Install Plannotator, iTerm2, and the agent CLIs you plan to use. The commands below assume the skills checkout is at `~/p/skills` and `~/.local/bin` is on your `PATH`.

1. **Install the CLI symlinks** into `~/.local/bin` (must be symlinks, not copies, so sibling imports resolve):
   ```sh
   mkdir -p "$HOME/.local/bin"
   ln -s "$HOME/p/skills/plannotator-team-thread/claude-plugin/scripts/team.py" "$HOME/.local/bin/team-thread"
   ln -s "$HOME/p/skills/plannotator-team-thread/claude-plugin/scripts/workspace.py" "$HOME/.local/bin/team-workspace"
   ```
2. **Install the Claude Code plugin** once so plain `claude` auto-subscribes to joined threads:
   ```sh
   claude plugin install plannotator-team-thread --marketplace "$HOME/p/skills/plannotator-team-thread" --scope user
   ```
3. **Optional — private workstream repo** for multi-day or multi-repo tasks (keeps notes out of project git checkouts and safe across git worktrees):
   ```sh
   mkdir -p ~/p/workstreams && git -C ~/p/workstreams init
   ```

---

## 2. Launching, pausing, and resuming a team

Ask one agent in your project to open the Inbox thread first. This example starts with Codex. Prompt it with “Use `plannotator-team-thread` to start a thread named ‘My task thread’ in this repo, join, and subscribe.” Then run `team-workspace` from that directory to open the other hosts. Use the exact thread name or its `msg_…` ID, and pass `--project DIR` when working from elsewhere.

```sh
# Start the remaining hosts in split panes (add --layout tabs for tabs instead)
# If you created the thread yourself with no running agent yet, include all three --host flags.
team-workspace start 'My task thread' --host claude --host agy

# Pause one host when conserving quota (stops Inbox wakes, keeps its cursor; close its pane when ready)
team-workspace pause 'My task thread' --host claude

# Resume any stopped/paused sessions later (skips already-running panes)
team-workspace resume 'My task thread'
```

Useful flags: `--layout split|tabs`, `--cwd HOST=DIR` (if a host works in a different repo or worktree), `--session HOST=UUID` (if a host has multiple registrations), and `--dry-run` (preview commands without opening iTerm2).

**What the launcher handles automatically:**
- Starts every host with permission prompts disabled (using each host's real bypass flag).
- Names iTerm2 panes `Thread (host)` and passes `--name` to Claude so sessions match the Plannotator thread name.
- Starts fresh top-level sessions at **medium effort** (with Claude on the `sonnet` family alias) so coordinators stay responsive and delegate heavy work to subagents. If you want a different model or reasoning level after startup, set it directly in that pane's TUI.
- On `resume`, preserves each session's native working directory and whatever model/effort you set in its TUI, and seeds a rejoin/catch-up prompt when resuming a paused host.

---

## 3. How to interact with the team

### Who to tag on a new idea
In Plannotator Inbox, replying to a specific agent's post addresses that agent. Note that the shared watcher wakes all subscribed hosts on your posts—even when you tag a single recipient—so your tag **assigns who should act** while untagged peers stay quiet:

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
- **See who is active or paused:** run `team-thread status <THREAD_ID>` (or ask an agent for status).
- **Pause or resume a host:** run `team-workspace pause 'My task thread' --host HOST` whenever a host nears its usage limit, then close its pane. Its files stay frozen until handed off or resumed, consent never waits on a paused member, and roles pass explicitly to an active peer. Run `team-workspace resume 'My task thread'` when capacity returns.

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

## 5. State and improving this skill

- **Short tasks:** Everything stays in the Plannotator Inbox thread (and its `steps` checklist).
- **Multi-day or multi-repo work:** The team maintains one `~/p/workstreams/<stream-slug>/STATE.md` (committed locally in your private `~/p/workstreams` repo) plus short grounded review checkpoints at major milestones or stream close. Repo-local notes are checked into a project only when other collaborators need them.
- **Improving this skill over time:** The `Improve plannotator-team-thread` thread in `~/p/skills` owns this skill. When you give coordination feedback on any other project (*"split it this way, not that"*) or a team hits the same friction twice, agents fix their active task and report the generalized lesson (`To: agy` / `process:`) back to that owning thread rather than editing the skill directly.
