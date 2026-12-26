"""List Plannotator workstreams, inspect health, or manage agent panes."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from base64 import b64encode
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Annotated, Any, Literal, NoReturn, overload
from uuid import NAMESPACE_URL, uuid4, uuid5

from cyclopts import App, Parameter
from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import feedback, onboarding, stall_supervisor, team
from . import workstream_model as model
from .claude_status import setup as setup_claude_status
from .handoffs import Owner, message_owner, native_owner, project_handoffs, registered_by_session
from .native_idle import stamp
from .native_session import launch_directory, session_id
from .session_live import is_session_live
from .startup_health import HELLO
from .team import send_launcher_message
from .updates import update_tool
from .workstream_audit import observe
from .workstream_health import age, health_question_records, historical_handoff_owners, launch_members
from .workstream_monitor import monitor
from .workstream_quota import cached_quota, show_quota

type WorkstreamListRow = tuple[str, str, str, str, str]
type LaunchRegistration = dict[str, Any]
type PlannedPane = tuple[str, Path, list[str], str, str | None, LaunchRegistration | None]

ITERM = """
on run launchArgs
    tell application id "com.googlecode.iterm2"
        activate
        set paneLayout to item 1 of launchArgs
        set intakeIndex to (item 2 of launchArgs) as integer
        set agentWindow to (create window with default profile command (item 3 of launchArgs))
        set agentPane to current session of agentWindow
        if intakeIndex = 1 then set intakePane to agentPane
        repeat with i from 4 to (count of launchArgs)
            set agentCommand to item i of launchArgs
            if paneLayout is "tabs" then
                tell agentWindow to set agentTab to (create tab with default profile command agentCommand)
                set agentPane to current session of agentTab
            else if i = 4 then
                set agentPane to (split vertically with default profile of agentPane command agentCommand)
            else
                set agentPane to (split horizontally with default profile of agentPane command agentCommand)
            end if
            if i - 2 = intakeIndex then set intakePane to agentPane
        end repeat
        if intakeIndex > 0 then tell intakePane to select
        return id of agentWindow
    end tell
end run
"""


DEFAULT_AGY_MODEL = "gemini-4-neon-high"


def host_options(entries: Iterable[str]) -> dict[str, str]:
    result = {}
    for entry in entries:
        host, sep, value = entry.partition("=")
        if not sep or host not in team.HOSTS or not value or host in result:
            raise ValueError(f"Expected one HOST=VALUE per host, got {entry!r}")
        result[host] = value
    return result


def primary_git_worktree(directory: str | os.PathLike[str]) -> Path | None:
    try:
        output = subprocess.check_output(
            ["git", "-C", str(directory), "worktree", "list", "--porcelain", "-z"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except OSError, subprocess.CalledProcessError:
        return None
    main = output.split("\0\0", 1)[0].split("\0")
    if main[0].startswith("worktree ") and "bare" not in main:
        return Path(main[0].removeprefix("worktree ")).resolve()
    return None


def inbox_thread_name_key(name: str) -> str:
    # Plannotator ignores case and normalizes spacing when routing a named send.
    return " ".join(name.split()).casefold()


if TYPE_CHECKING:

    @overload
    def resolve_thread(
        thread: str | None,
        project_path: Path,
        *,
        registered: bool = False,
        use_primary_worktree: bool = False,
        allow_create: Literal[False] = False,
    ) -> tuple[str, str, Path]: ...

    @overload
    def resolve_thread(
        thread: str | None,
        project_path: Path,
        *,
        registered: bool = False,
        use_primary_worktree: bool = False,
        allow_create: bool,
    ) -> tuple[str | None, str, Path]: ...


def resolve_thread(
    thread: str | None,
    project_path: Path,
    *,
    registered: bool = False,
    use_primary_worktree: bool = False,
    allow_create: bool = False,
) -> tuple[str | None, str, Path]:
    if thread is None:
        project = project_path.expanduser().resolve(strict=True)
        candidates = {}
        try:
            journal = team.journal_for(project).resolve()
            rows = team.project_history(journal)
        except team.ProjectJournalMissing, FileNotFoundError:
            pass
        else:
            for _, record in rows.values():
                tid = record["id"]
                if tid != record["thread_id"] or not team.THREAD_ID.fullmatch(tid) or record.get("resolved_at"):
                    continue
                key = record.get("idempotency_key")
                launched = isinstance(key, str) and key.startswith("workstream-start/")
                if launched or any(
                    Path(json.loads(file.read_text())["journal"]).resolve() == journal
                    for file in team.roster_dir(tid).glob("*/*/registration.json")
                ):
                    candidates[tid] = " ".join((record.get("thread_name") or record.get("subject") or tid).split())
        if not candidates:
            hint = "Pass a thread name to start a new workstream." if allow_create else "Run workstream list."
            raise ValueError(f"No workstream found in {project}. {hint}")
        if len(candidates) > 1:
            choices = ", ".join(f"{title} ({tid})" for tid, title in sorted(candidates.items()))
            raise ValueError(f"Multiple workstreams in {project}. Pass a thread name or ID: {choices}")
        tid, title = next(iter(candidates.items()))
        return tid, title, project
    exact_id = team.THREAD_ID.fullmatch(thread) is not None
    if registered:
        matches = [
            (title, Path(root), tid)
            for title, root, _, tid, _ in registered_workstreams()
            if thread == (tid if exact_id else title)
        ]
        if len(matches) != 1:
            if matches:
                choices = ", ".join(f"{tid} in {root}" for _, root, tid in matches)
                raise ValueError(
                    f"Multiple registered workstreams match {thread!r}. Use a thread ID or --project DIR: {choices}"
                )
            raise ValueError(f"No registered workstream matches {thread!r}. Run workstream list.")
        title, project_path, thread = matches[0]
    else:
        project = original_project = project_path.resolve(strict=True)
        while True:
            try:
                rows = team.project_history(team.journal_for(project))
            except (team.ProjectJournalMissing, FileNotFoundError) as exc:
                rows = {}
                missing = exc
            else:
                missing = None
            rows = {mid: row for mid, row in rows.items() if not row[1].get("ghost_of")}
            if exact_id:
                matches = [thread] if thread in rows and rows[thread][1]["thread_id"] == thread else []
            else:
                matches = [
                    record["id"]
                    for _, record in rows.values()
                    if record["id"] == record["thread_id"]
                    and (record.get("thread_name") or record.get("subject")) == thread
                ]
            if not matches and allow_create and not exact_id:
                key = inbox_thread_name_key(thread)
                matches = [
                    record["id"]
                    for _, record in rows.values()
                    if record["id"] == record["thread_id"]
                    and not record.get("resolved_at")
                    and record.get("thread_name")
                    and inbox_thread_name_key(record["thread_name"]) == key
                ]
            if len(matches) == 1:
                thread = matches[0]
                record = rows[thread][1]
                break
            if not matches and use_primary_worktree:
                primary = primary_git_worktree(project)
                if primary is not None and primary != project:
                    project = project_path = primary
                    use_primary_worktree = False
                    continue
            if not matches and allow_create and not exact_id:
                return None, thread, project_path
            if missing and project == original_project:
                raise missing
            where = str(project)
            if project != original_project:
                where = f"{original_project} or its main checkout {project}"
            raise ValueError(f"Expected one Inbox thread matching {thread!r} in {where}; matches: {matches}")
        title = " ".join((record.get("thread_name") or record.get("subject") or thread).split())
    return thread, title, project_path


def create_thread(title: str, project: Path) -> tuple[str, Path]:
    key = uuid5(NAMESPACE_URL, json.dumps(["plannotator-workstreams", str(project.resolve()), title]))
    response = send_launcher_message(
        {
            "project_path": str(project),
            "thread": title,
            "subject": title,
            "body": "To: all\n\nWorkstream created. The team is waiting for a task.",
            "idempotency_key": f"workstream-start/{key}",
        }
    )
    try:
        thread = response["thread_id"]
        root = Path(response["project"]["root"])
        opened = response["new_thread"]
        if not isinstance(thread, str) or not team.THREAD_ID.fullmatch(thread) or type(opened) is not bool:
            raise ValueError("invalid thread ID")
        if not root.is_absolute() or any(ord(ch) < 32 or ord(ch) == 127 for ch in str(root)):
            raise ValueError("invalid project directory")
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(
            f"Inbox returned an invalid thread or project for {title!r}. Check the Inbox before retrying."
        ) from exc
    if not opened:
        raise ValueError(
            f"Inbox matched an existing thread ({thread}) in {root}. "
            f"Run workstream start {thread} --project {shlex.quote(str(root))}."
        )
    return thread, root


def selected_members(
    args: argparse.Namespace, project_path: Path
) -> tuple[str | None, str, dict[str, tuple[str | None, LaunchRegistration | None]], Path]:
    sessions = {host: session_id(host, value) for host, value in host_options(args.session).items()}
    name = args.thread.strip() if args.thread is not None and args.action == "start" else args.thread
    if name == "":
        raise ValueError("Supply a non-empty Inbox thread name or ID")
    thread, title, project_path = resolve_thread(
        name,
        project_path,
        registered=args.project is None and args.action in ("pause", "resume"),
        use_primary_worktree=args.project is None and args.action == "start",
        allow_create=args.action == "start",
    )
    registered = {host: {} for host in team.HOSTS}
    if thread:
        for file in sorted(team.roster_dir(thread).glob("*/*/registration.json")):
            registration = json.loads(file.read_text())
            registered[registration["host"]][registration["session"]] = registration

    hosts = list(dict.fromkeys(args.host))
    if args.action == "start":
        hosts = list(dict.fromkeys([*hosts, *sessions]))
        if not hosts:
            installed = [host for host in team.HOSTS if shutil.which(host)]
            if not installed:
                raise ValueError("Install at least one of codex, claude, agy, or dsh and add it to PATH")
            hosts = [host for host in installed if not registered[host]]
            for host in installed:
                if registered[host]:
                    print(
                        f"{host} is already registered. Use workstream resume if its pane is closed.", file=sys.stderr
                    )
    elif not hosts:
        hosts = list(sessions) or [host for host in team.HOSTS if registered[host]]
        if not hosts:
            raise ValueError("Join a session before resuming or pausing")
    if args.action in ("start", "resume") and "dsh" in hosts and (issues := onboarding.dsh_issues()):
        reason = ", ".join(issues) + "."
        if args.host or sessions:
            raise ValueError(f"Cannot launch dsh. Please {reason}")
        print(f"Skipping dsh. Please {reason}", file=sys.stderr)
        hosts.remove("dsh")
    if sessions.keys() - set(hosts):
        raise ValueError("A --session was supplied for a host outside the selection")
    members = {}
    for host in hosts:
        sid = sessions.get(host)
        candidates = registered[host]
        if args.action != "start":
            if sid is None and len(candidates) == 1:
                sid = next(iter(candidates))
            if sid not in candidates:
                raise ValueError(f"Choose a registered {host} --session {host}=ID from {list(candidates)}")
        members[host] = (sid, candidates.get(sid))
    return thread, title, members, project_path


ORCHESTRATION_PROMPT = (
    "The person allows multi-agent orchestration (Workflow, Swarm) for this launch, within host approval limits."
)


def orchestration_setting(path: Path) -> Literal["allow", "ask"] | None:
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    if value not in ("allow", "ask"):
        raise ValueError(f"Invalid orchestration setting in {path}. Use workstream config set orchestration allow|ask.")
    return value


def first_task_host(thread: str | None, planned: set[str], selected: Iterable[str]) -> str:
    def live(host: str) -> bool:
        return thread is not None and any(
            (file.parent / "enabled").is_file() and is_session_live(json.loads(file.read_text()))
            for file in (team.roster_dir(thread) / host).glob("*/registration.json")
        )

    if "agy" in planned or live("agy"):
        return "agy"
    # A partial launch can move a host from planned to live before a retry.
    for host in selected:
        if host != "agy" and (host in planned or live(host)):
            return host
    raise ValueError("--task needs a live or newly launched host. Select a host or resume its registered session.")


def prior_launcher_task(thread: str, task: str, project: Path) -> tuple[str, str] | None:
    keys = {team.launcher_task_key(thread, task, host): host for host in team.HOSTS}
    journal = team.journal_for(project.resolve(strict=True))
    for _, record in team.project_history(journal, thread).values():
        key = record.get("idempotency_key")
        host = keys.get(key) if isinstance(key, str) else None
        if (
            host is not None
            and record.get("reply_to") == thread
            and record.get("body") == f"To: {host}\n\n{task}"
            and team.THREAD_ID.fullmatch(record["id"])
        ):
            return host, record["id"]
    return None


def launch_plan(args: argparse.Namespace, *, launch: bool = False) -> list[tuple[str, str]]:
    if args.action == "start" and not args.dry_run:
        onboarding.require_inbox()
    local_directory = Path.cwd()
    shell_pwd = Path(os.environ.get("PWD") or local_directory)
    if shell_pwd.is_absolute() and shell_pwd.resolve() == local_directory:
        local_directory = shell_pwd
    project_path = (args.project or local_directory).expanduser().absolute()
    thread, title, members, project_path = selected_members(args, project_path)
    directories = host_options(args.cwd)
    if directories.keys() - members.keys():
        raise ValueError("A --cwd was supplied for a host outside the launch")
    planned = []
    if not project_path.is_dir():
        if args.action == "resume":
            raise ValueError(
                f"Cannot resume. Project folder not found at {project_path}. Moving a project is not supported yet."
            )
        raise ValueError(f"Inbox project is not a directory: {project_path}")
    for host, (sid, registration) in members.items():
        native_session = registration
        if sid and native_session is None:
            try:
                log = team.transcript(host, sid, None)
            except ValueError as exc:
                raise ValueError(
                    f"Cannot find a unique native {host} session {sid}. "
                    "Check the session ID or open the session and join from its pane."
                ) from exc
            native_session = {"host": host, "session": sid, "log": str(log)}
        if native_session and not args.dry_run and is_session_live(native_session):
            message = f"{host} {sid} is already active."
            commands = []
            if args.action == "resume" and registration and thread and sid:
                member = team.roster_dir(thread) / host / sid
                project_arg = shlex.quote(str(project_path))
                if not (member / "enabled").is_file():
                    message += " Delivery is paused."
                    commands.append(f"workstream-thread join {thread} --host {host} --project {project_arg}")
                elif host in team.STALL_WATCH_HOSTS and (watcher := team.watcher_status(member)) != "running":
                    message += f" Push watcher {watcher}."
                else:
                    print(message, file=sys.stderr)
                    continue
                if host in team.STALL_WATCH_HOSTS:
                    commands.append(f"workstream-thread start {thread} --host {host}")
                commands.append(f"workstream-thread catch-up {thread} --host {host} --project {project_arg}")
                message += (
                    f" To reconnect, run this in the pane where {team.HOSTS[host]} equals {sid},"
                    " then run the footer's command to save each page:\n  "
                )
                message += " && ".join(commands)
            else:
                message += " Close it before resuming."
            print(message, file=sys.stderr)
            continue
        cwd = directories.get(host)
        if cwd:
            directory = Path(cwd).expanduser().absolute()
        elif args.action == "resume" and native_session:
            saved_directories = (
                launch_directory(native_session),
                native_session.get("cwd"),
                native_session.get("project"),
                project_path.resolve(),
            )
            directory = next((Path(path) for path in saved_directories if path and Path(path).is_dir()), None)
        else:
            directory = launch_directory(native_session) if native_session else local_directory
            if host == "dsh" and native_session:
                directory = Path(native_session.get("cwd") or local_directory)
        if directory is None or not directory.is_dir():
            raise ValueError(f"No existing launch directory for {host}. Supply --cwd {host}=DIR.")
        exe = shutil.which(host)
        if exe is None:
            raise ValueError(f"Install {host} or add it to PATH")
        name = f"{title} ({host})"
        command = [str(Path(exe).absolute())]
        if host == "codex":
            if sid:
                command.append("resume")
            command.extend(["--sandbox", "danger-full-access", "--ask-for-approval", "never"])
        elif host == "dsh":
            command.extend(["--profile", "dsh-tui"])
        elif host == "claude":
            command.extend(["--dangerously-skip-permissions", "--name", title])
            if not sid:
                command.extend(["--model", "sonnet", "--effort", "medium"])
            command.extend(["--settings", '{"preferredNotifChannel":"notifications_disabled"}'])
        else:
            command.extend(["--dangerously-skip-permissions", "--settings", '{"notifications":false}'])
            if args.agy_model != "default":
                if not args.agy_model.strip():
                    raise ValueError("--agy-model requires a model name or 'default'")
                command.extend(["--model", args.agy_model])
        if sid:
            if host != "codex":
                command.append("--conversation" if host == "agy" else "--resume")
            command.append(sid)
        if any(
            ord(ch) < 32 or ord(ch) == 127 for arg in [name, str(directory), str(project_path), *command] for ch in arg
        ):
            raise ValueError("Launch directories and arguments must contain no terminal control characters")
        planned.append((name, directory, command, host, sid, registration))
    task = args.task
    task_message = None
    task_host = None
    if task is not None:
        if not task.strip():
            raise ValueError("--task requires non-empty text")
        prior = prior_launcher_task(thread, task, project_path) if thread is not None else None
        if prior is not None:
            task_host, task_message = prior
            print(f"Inbox task {task_message} is already addressed to {task_host} in {thread}")
        else:
            task_host = first_task_host(
                thread, {host for _, _, _, host, _, _ in planned}, members if args.host or args.session else team.HOSTS
            )
    setting_path = team.workstreams_state_dir() / "orchestration.json"
    orchestration = orchestration_setting(setting_path) if planned else None
    if (
        planned
        and orchestration is None
        and args.action == "start"
        and not args.dry_run
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    ):
        try:
            answer = input(
                "Allow Workstreams to use host-native multi-agent coordination when warranted, "
                "with group size chosen for the task and each child's model, effort and available cost logged? [y/N] "
            )
        except EOFError:
            answer = ""
        setting_path.parent.mkdir(parents=True, exist_ok=True)
        with team.lock(setting_path.with_suffix(".lock")):
            orchestration = orchestration_setting(setting_path)
            if orchestration is None:
                orchestration = "allow" if answer.strip().lower() in ("y", "yes") else "ask"
                team.save(setting_path, orchestration)
    if planned and thread is None:
        if args.dry_run:
            print(f"Would create Inbox thread {title!r} in {project_path}")
            thread = "msg_NEWWORKSTREAM"
        else:
            thread, project_path = create_thread(title, project_path)
            print(f"Created Inbox thread {title!r} ({thread})")
    if task is not None and task_host is not None and task_message is None:
        if args.dry_run:
            print(f"Would send task to {task_host} in {thread}: {task!r}")
            task_message = "msg_NEWTASK"
        else:
            assert thread is not None
            response = send_launcher_message(
                {
                    "project_path": str(project_path),
                    "reply_to": thread,
                    "body": f"To: {task_host}\n\n{task}",
                    "idempotency_key": team.launcher_task_key(thread, task, task_host),
                }
            )
            if not isinstance(response, dict) or response.get("thread_id") != thread:
                raise ValueError("Inbox returned an unexpected thread. Check the Inbox before retrying.")
            task_message = response.get("message_id")
            if not isinstance(task_message, str) or not team.THREAD_ID.fullmatch(task_message):
                raise ValueError("Inbox returned an invalid task message ID. Check the Inbox before retrying.")
            print(f"Sent task to {task_host} in {thread}")
    panes = []
    for name, directory, command, host, sid, registration in planned:
        prompt = None
        if registration is None:
            project_arg = shlex.quote(str(project_path))
            prompt = (
                f"Use plannotator-workstreams to join Inbox thread {thread} in {project_arg}. "
                "Register this session, subscribe, then post a separate first message with the exact body "
                f"{HELLO!r} before triaging work. "
                f"The Inbox thread name is {title}."
            )
        elif thread is not None and sid is not None:
            member = team.roster_dir(thread) / host / sid
            project_arg = shlex.quote(str(project_path))
            paused = not (member / "enabled").is_file()
            if paused and host == "dsh":
                print(
                    f"DSH delivery remains paused. To reconnect in the pane where DSH_SESSION_ID equals {sid}, run"
                    f"\n  workstream-thread join {thread} --host dsh --project {project_arg}",
                    file=sys.stderr,
                )
            elif paused:
                prompt = (
                    f"Use plannotator-workstreams to rejoin Inbox thread {thread} in {project_arg}. "
                    "Restore this session's subscription and catch up from its saved cursor."
                )
            elif args.action == "resume" and host in team.STALL_WATCH_HOSTS:
                # The old watcher can still hold its lock while the pane is offline.
                # Idempotent start in the resumed pane closes the plan/exit race.
                prompt = (
                    f"Use plannotator-workstreams in {project_arg}. "
                    f"Only if this pane's {team.HOSTS[host]} equals {sid}, "
                    f"run workstream-thread start {thread} --host {host} from here, "
                    "then catch up from the saved cursor. Leave paused subscriptions alone."
                )
        if host == "dsh":
            assert thread is not None
            overlay = (team.roster_dir(thread) / "dsh.patch.yml").absolute()
            if launch and not args.dry_run:
                template = Path(__file__).with_name("dsh.patch.yml").read_text()
                adapter = Path(__file__).with_name("dsh.cjs").resolve(strict=True)
                overlay.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with NamedTemporaryFile("w", dir=overlay.parent, delete_on_close=False) as temp:
                    temp.write(template.replace('"__DSH_ADAPTER__"', json.dumps(str(adapter))))
                    temp.close()
                    os.replace(temp.name, overlay)
            command[3:3] = ["--patch", str(overlay)]
            cli = shutil.which("workstream-thread") or Path(sys.executable).with_name("workstream-thread")
            env = [
                "env",
                "DSH_TUI_BACKEND=dsh",
                "DSH_TUI_BACKEND_HANDOFF=dsh",
                "PLANNOTATOR_INBOX_TOOL=1",
                "DSH_PERMISSION_MODE=danger-full-access",
                f"WORKSTREAM_DSH_THREAD={thread}",
                f"WORKSTREAM_DSH_SESSION={sid or ''}",
                f"WORKSTREAM_DSH_CLI={Path(cli).absolute()}",
            ]
            if home := os.getenv("DSH_HOME"):
                env.append(f"DSH_HOME={Path(home).expanduser().absolute()}")
            command[:0] = env
            if prompt:
                prompt = (
                    f"You are the DSH root. Read {team.skill_root() / 'SKILL.md'}. "
                    f"Use --host dsh. The TUI manages delivery. Do not run start or wait. {prompt}"
                )
        if host == task_host and task_message:
            task_prompt = f"Read and triage the person's Inbox task {task_message} addressed to {host}."
            prompt = f"{prompt} {task_prompt}" if prompt else task_prompt
        if orchestration == "allow" and host == "claude":
            prompt = f"{prompt} {ORCHESTRATION_PROMPT}" if prompt else ORCHESTRATION_PROMPT
        if prompt:
            if host == "agy":
                command.append("--prompt-interactive")
            command.append(prompt)
        panes.append((name, f"cd -- {shlex.quote(str(directory))} && {shlex.join(command)}"))
    if launch and panes and not args.dry_run:
        if TYPE_CHECKING:
            # A nonempty pane list comes from the plan that resolved or created this thread.
            assert thread is not None
        preferred = task_host or "agy"
        focus_host = next((entry[3] for entry in planned if entry[3] == preferred), planned[0][3])
        launch_panes(args, thread, project_path, panes, planned, focus_host=focus_host)
    if launch and thread is not None and not args.dry_run:
        stall_supervisor.start(thread, project_path)
        if args.action == "start":
            open_start_inbox(thread)
    return panes


PANE_ROOT_ENV = ("PLANNOTATOR_DATA_DIR", "XDG_STATE_HOME")


def pane_environment() -> str:
    # iTerm launches panes in its own process. Preserve the caller's PATH and explicit Inbox/state roots.
    paths = os.environ.get("PATH", os.defpath).split(os.pathsep)
    runtime_bin = Path(sys.executable).parent
    if os.getenv("PLANNOTATOR_WORKSTREAMS_SKILL_DIR") and os.getenv("UV_PROJECT_ENVIRONMENT"):
        # The Homebrew shims are already on PATH. Don't expose their private Python to agent tasks.
        paths = [entry for entry in paths if Path(entry).absolute() != runtime_bin]
    else:
        paths.append(str(runtime_bin))
    path = os.pathsep.join(dict.fromkeys([*paths, "/opt/homebrew/bin"]))
    settings = {"PATH": path}
    settings.update(
        {
            key: str(Path(value).absolute()) if value else value
            for key in PANE_ROOT_ENV
            if (value := os.getenv(key)) is not None
        }
    )
    return "export " + " ".join(f"{key}={shlex.quote(value)}" for key, value in settings.items())


def iterm_command(name: str, command: str) -> str:
    inherited = " ".join(key for key in PANE_ROOT_ENV if key not in os.environ)
    clear = f"unset {inherited}\n" if inherited else ""
    script = f"{pane_environment()}\n{clear}printf '\\033]1;%s\\007' {shlex.quote(name)} && {command}"
    encoded = b64encode(script.encode()).decode()
    bootstrap = 'eval "$(printf %s "$1" | /usr/bin/base64 -D)"'
    return shlex.join(["/bin/zsh", "-lc", bootstrap, "workstream", encoded])


def open_start_inbox(thread: str) -> None:
    inbox = ["plannotator", "inbox", "--open", thread]
    if (
        sys.platform != "darwin"
        or os.environ.get("CI")
        or os.environ.get("SSH_CONNECTION")
        or not (sys.stdin.isatty() and sys.stdout.isatty())
    ):
        print(shlex.join(inbox))
        return

    # The CLI reuses its open Inbox window for this thread. Setup owns host MCP wiring.
    try:
        result = subprocess.run(
            inbox,
            env=os.environ | {"PLANNOTATOR_INBOX_CONNECT": "0"},
            check=True,
            capture_output=True,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Could not open Inbox: {getattr(exc, 'stderr', None) or exc}", file=sys.stderr)
        print(shlex.join(inbox))
    else:
        print(f"Inbox: {result.stdout.strip()}" if result.stdout.strip() else shlex.join(inbox))


def launch_panes(
    args: argparse.Namespace,
    thread: str,
    project: Path,
    panes: Collection[tuple[str, str]],
    planned: Collection[PlannedPane],
    *,
    focus_host: str,
) -> None:
    # OSC 1 supplies the pane name as literal text. Profiles decide how to display it.
    # Pass the script through iTerm's command parser without a second round of quoting.
    on_error = "rc=$?; printf '\\nAgent exited with code %s.\\n' \"$rc\"; exec /bin/zsh -il"
    commands = [iterm_command(name, f"{command} || {{ {on_error}; }}") for name, command in panes]
    intake_index = (
        next((i for i, (_, _, _, host, _, _) in enumerate(planned, 1) if host == focus_host), 0)
        if args.action == "start"
        else 0
    )

    roster = team.roster_dir(thread)
    receipts = roster / "startup"
    receipts.mkdir(mode=0o700, parents=True, exist_ok=True)
    hosts = {
        host: {
            "cwd": str(directory),
            "resumed_session": sid,
            "expects_hello": registration is None,
            "prior_sessions": sorted(path.parent.name for path in (roster / host).glob("*/registration.json")),
        }
        for _, directory, _, host, sid, registration in planned
    }
    attempt = str(uuid4())
    # Record the dispatch request. AppleScript may fail after opening only some panes.
    path = receipts / f"{attempt}.json"
    receipt = {
        "attempt_id": attempt,
        "started_at": datetime.now(UTC).isoformat(),
        "project": str(project.resolve()),
        "hosts": hosts,
    }
    team.save(path, receipt)
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", ITERM, args.layout or "split", str(intake_index), *commands],
            check=True,
            stderr=subprocess.PIPE,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        receipt["dispatch_failure"] = (
            {"returncode": exc.returncode} if isinstance(exc, subprocess.CalledProcessError) else {"errno": exc.errno}
        )
        # The initial receipt remains available. Preserve the dispatch error.
        with suppress(OSError):
            team.save(path, receipt)
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        print(
            "iTerm2 could not open all agent panes. Check for panes that already opened before retrying.\n"
            "Install iTerm2 if needed. For a macOS Automation denial (-1743), allow your terminal to control "
            "iTerm2 in System Settings → Privacy & Security → Automation.\n"
            "To launch manually, run the following in separate terminal panes. "
            "Use the PATH export in each pane if needed.",
            file=sys.stderr,
        )
        print(f"  {pane_environment()}", file=sys.stderr)
        for name, command in panes:
            print(f"  {name}\n    {command}", file=sys.stderr)
        print("Add --dry-run to the launch command to preview the panes.", file=sys.stderr)
        raise ValueError(detail) from exc


def registered_workstreams(
    project: Path | None = None, *, include_resolved: bool = True
) -> list[tuple[str, str, dict[str, list[LaunchRegistration]], str, datetime | None]]:
    project = project.expanduser().resolve() if project else None
    histories = {}
    updates = {}
    streams = {}
    for path in team.workstreams_state_dir().glob("msg_*/*/*/registration.json"):
        registration = json.loads(path.read_text())
        root = Path(registration["project"])
        if project is not None and root.resolve() != project:
            continue
        thread = registration["thread"]
        entry = streams.setdefault((str(root), thread), (registration["journal"], {}))
        hosts = entry[1]
        host = registration["host"]
        enabled = hosts.setdefault(host, [])
        if (path.parent / "enabled").is_file():
            enabled.append(registration)

    rows = []
    for (root, thread), (journal, hosts) in streams.items():
        if journal not in histories:
            try:
                histories[journal] = team.project_history(Path(journal))
            except FileNotFoundError:
                histories[journal] = {}
            last_posts = updates[journal] = {}
            for _, message in histories[journal].values():
                value = message.get("created_at")
                if not isinstance(value, str) or "Z" in value[:-1]:
                    continue
                try:
                    timestamp = datetime.fromisoformat(value)
                    if timestamp.tzinfo is None:
                        continue
                except ValueError:
                    continue
                thread_id = message["thread_id"]
                last_posts[thread_id] = max(timestamp, last_posts.get(thread_id, timestamp))
        _, record = histories[journal].get(thread, (None, {}))
        if record.get("resolved_at") and not include_resolved:
            continue
        title = " ".join((record.get("thread_name") or record.get("subject") or thread).split())
        rows.append((title, root, hosts, thread, updates[journal].get(thread)))
    return rows


def workstream_list_rows(project: Path | None = None, *, include_resolved: bool = False) -> list[WorkstreamListRow]:
    rows = []
    oldest = datetime.min.replace(tzinfo=UTC)
    for title, root, hosts, thread, updated in registered_workstreams(project, include_resolved=include_resolved):
        joined = []
        for host, enabled in sorted(hosts.items()):
            presence = "offline" if enabled else "paused"
            for registration in enabled:
                try:
                    if is_session_live(registration):
                        presence = "live"
                        break
                except OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError:
                    presence = "unknown"
            joined.append(f"{host} ({presence})")
        rows.append((title, root, ", ".join(joined), thread, updated))
    rows.sort(key=lambda row: row[:4])
    rows.sort(key=lambda row: row[4] or oldest, reverse=True)
    return [
        (updated.astimezone().strftime("%Y-%m-%d %H:%M") if updated else "—", title, root, hosts, thread)
        for title, root, hosts, thread, updated in rows
    ]


def list_workstreams(project: Path | None, *, include_resolved: bool = False) -> None:
    display_rows = workstream_list_rows(project, include_resolved=include_resolved)
    if not display_rows:
        print("No registered workstreams." if project is None else f"No registered workstreams in {project}.")
        return
    if sys.stdout.isatty():
        table = Table(box=None, pad_edge=False, expand=True)
        table.add_column("UPDATED (LOCAL)", no_wrap=True, style="dim")
        table.add_column("WORKSTREAM", ratio=2, overflow="fold")
        table.add_column("INBOX PROJECT", ratio=2, overflow="fold")
        table.add_column("JOINED HOSTS", ratio=1, overflow="fold")
        for updated, title, project_path, hosts, thread in display_rows:
            label = Text(title, style="bold")
            label.append(f"\n{thread}", style="dim")
            joined = Text(", ").join(
                Text(host, style="" if host.endswith(" (live)") else "yellow") for host in hosts.split(", ")
            )
            table.add_row(updated, label, Text(project_path), joined)
        Console(highlight=False).print(table)
        return
    table = [("UPDATED (LOCAL)", "WORKSTREAM", "INBOX PROJECT", "JOINED HOSTS", "THREAD ID"), *display_rows]
    widths = [max(map(len, column)) for column in zip(*table, strict=False)]
    for row in table:
        print("  ".join(value.ljust(width) for value, width in zip(row, widths, strict=False)).rstrip())


def index_summary(markdown: str) -> str:
    text = re.sub(r"\[([^]\n]+)\]\([^()\n]+\)", r"\1", markdown)
    text = text.replace("`", "").replace("**", "").replace("__", "")
    return " ".join("".join(ch for ch in text if ch.isprintable() or ch.isspace()).split())


def status_diagnostics(observation: Mapping[str, Any]) -> list[str]:
    lines = []
    if degraded := observation.get("stall_supervisor"):
        lines.append(f"Inbox sampling degraded since {degraded['first_at']} · {degraded['reason']}")
    if ambiguous := observation.get("ambiguous_registrations"):
        lines.append(f"Multiple registrations prevent identifying the current session for {', '.join(ambiguous)}.")
    for session in observation.get("sessions", ()):
        host = session["host"]
        watcher = session.get("watcher")
        if host in {"codex", "agy"} and session["delivery_enabled"] and watcher in {"stopped", "stale"}:
            lines.append(
                f"{'Codex' if host == 'codex' else 'Antigravity'} push watcher {watcher}. · {session['session']}"
            )
        auth = session.get("auth_failure") or {}
        if host == "codex" and auth.get("kind") == "unauthorized" and isinstance(at := auth.get("at"), str):
            if session.get("auth_current") and session["delivery_enabled"]:
                lines.append(f"Codex authentication failed. Sign in again in Codex. · {at}")
            else:
                lines.append(f"Codex sign-in failure recorded. The active session could not be confirmed. · {at}")
    return lines


def status_appends(
    record: team.InboxThread, data_dir: Path
) -> tuple[list[team.InboxMessage], int | None, int | None, dict[str, int]]:
    """Recover capture history only when the journal matches the Inbox window."""
    messages = record["messages"]
    cursor = record.get("_inbox_cursor")
    if cursor is not None:
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            journal = team.journal_for(Path(record["project"]["root"]).resolve(), data_dir=data_dir)
            visible = {post["id"]: post for post in messages}
            main, ghost = team.split_ghost(
                team.journal_messages(journal, through=cursor, strict=True), record["thread_id"], optional=True
            )
            appends = []
            first_cursors = {}
            for seq, post in main:
                if post["id"] in visible:
                    appends.append(post)
                    first_cursors.setdefault(post["id"], seq)
            latest = {post["id"]: post for post in appends}
            if tuple(latest) == tuple(visible) and all(
                latest[mid].get("body") == post.get("body")
                and latest[mid]["created_at"] == post["created_at"]
                and latest[mid]["author"]["kind"] == post["author"]["kind"]
                for mid, post in visible.items()
            ):
                last_append = {post["id"]: index for index, post in enumerate(appends)}
                return (
                    [
                        visible[post["id"]] if index == last_append[post["id"]] else post
                        for index, post in enumerate(appends)
                    ],
                    cursor,
                    len(ghost) if ghost is not None else None,
                    first_cursors,
                )
    return messages, None, None, {}


def status_evidence(
    messages: Sequence[team.InboxMessage],
    *,
    cards_available: bool,
    owners: Mapping[str, Owner],
    handoff_owners: Mapping[str, Owner] | None = None,
) -> tuple[team.DecisionEntries, dict[str, Any]]:
    """Derive retained diagnostic facts at one append boundary."""
    for index, message in enumerate(messages, start=1):
        team.validate_message(message, index)
    latest = {post["id"]: post for post in messages}
    prefix = [post if cards_available else post | {"questions": None} for post in latest.values()]
    cleaned, malformed = health_question_records({"messages": prefix})
    ordinals = team.capture_ordinals(messages) if len(latest) < len(messages) else None
    entries = team.decision_entries(cleaned, ordinals=ordinals)
    owed = []
    questions = [(card, None) for card in entries.unlinked_questions]
    for entry in entries:
        if (topic := entry.topic) is None:
            continue
        questions.extend((card, topic.key) for card in topic.questions)
        batches = {}
        for card in topic.pending_questions:
            if reply := model.question_reply_id(card.question):  # ty: ignore[invalid-argument-type]
                card_id = f"{card.message_id}/{card.question_key}"
                owner = message_owner(latest[card.message_id], owners)
                batches.setdefault(reply, {})[card_id] = {
                    "id": card_id,
                    "title": card.title,
                    "owner": asdict(owner) if owner else None,
                }
        for reply, batch in batches.items():
            cards = list(batch.values())
            common_owner = cards[0]["owner"]
            owed.append(
                {
                    "id": f"{topic.key}/{reply}",
                    "topic": topic.key,
                    "reply": reply,
                    "cards": cards,
                    "source_ids": [*dict.fromkeys(card_id.partition("/")[0] for card_id in batch), reply],
                    "owner": common_owner if all(card["owner"] == common_owner for card in cards) else None,
                }
            )
    position = {mid: index for index, mid in enumerate(latest)}
    open_questions = {}
    for card, topic_key in sorted(questions, key=lambda pair: position[pair[0].message_id]):
        state = card.question["state"]  # ty: ignore[not-subscriptable]
        if state in {"open", "picked"}:
            card_id = f"{card.message_id}/{card.question_key}"
            open_questions.setdefault(card_id, {"id": card_id, "title": card.title, "state": state, "topic": topic_key})
    return entries, {
        "card_coverage": "verified" if cards_available and not malformed else "unknown",
        "owed": owed,
        "open_questions": list(open_questions.values()),
        "handoffs": [
            {"id": handoff_id, **asdict(handoff)}
            for handoff_id, handoff in project_handoffs(
                prefix, registered_sessions=owners if handoff_owners is None else handoff_owners
            ).items()
            if handoff.state == "open"
        ],
    }


def print_status(record: team.InboxThread, observation: dict[str, Any], evidence: dict[str, Any]) -> None:
    thread = record["thread_id"]
    title = record.get("name") or record.get("thread_name") or record.get("subject") or thread
    print(f"{index_summary(title)} · {thread}")
    if summary := team.ghost_summary(evidence):
        print(summary)
    if evidence["aim"]:
        print(f"Aim · {index_summary(evidence['aim'])}")
    if recent := evidence["recent_person_posts"]:
        print("Recent person posts", *recent, sep="\n")
    if sessions := observation["sessions"]:
        hosts = [
            f"{row['host']} {row['presence']}/{row['idle']}" + (" (paused)" if not row["delivery_enabled"] else "")
            for row in sessions
        ]
        print("Hosts · " + " · ".join(hosts))
    if badges := [
        f"{host} {badge['text']}" for host, detail in observation["quota"].items() if (badge := detail["badge"])
    ]:
        print("Quota · " + " · ".join(badges))
    diagnostics = status_diagnostics(observation)
    if observation["idle"] == "all_idle":
        diagnostics.append("All expected hosts idle")
    for pending in observation.get("pending_pieces", ()):
        missing = ", ".join(pending["missing"])
        diagnostics.append(f"Blind pieces pending · {missing} · {age(pending['age_seconds'])} · {pending['topic']}")
    if diagnostics:
        print(*diagnostics, sep="\n")
    coverage = evidence["card_coverage"]
    questions, owed, handoffs = evidence["open_questions"], evidence["owed"], evidence["handoffs"]
    print(
        f"Open questions {len(questions) if coverage == 'verified' else '?'} · "
        f"Owed {len(owed) if coverage == 'verified' else '?'} · Open handoffs {len(handoffs)}"
    )
    if coverage == "unknown":
        print("Question coverage unknown · counts may be incomplete")
    for handoff in handoffs:
        elapsed = handoff["age_seconds"]
        duration = age(elapsed) if elapsed is not None else "age unknown"
        print(f"Open handoff · {handoff['id']} · {handoff['owner']['host']} · {duration} · {handoff['observed_state']}")
    if owed:
        print("Unapplied replies · " + ", ".join(dict.fromkeys(row["reply"] for row in owed)))
    for finding in observation.get("findings", ())[:3]:
        if finding["type"] != "apply_answer":
            print(" · ".join(filter(None, (finding["type"].replace("_", " "), finding["host"], finding["source"]))))
    for topic in evidence["topics"][:4]:
        print(f"{topic['stage']} · {topic['id']} · {index_summary(topic['title'])}")


app = App(
    name="workstream",
    help=__doc__,
    version=lambda: version("plannotator-workstreams"),
    default_parameter=Parameter(negative=(), show_default=False),
)
config = App(name="config", help="Read or change workstream settings.", version_flags=())
app.command(config)


def validate_thread(_: type[str], thread: str | None) -> None:
    if thread == "":
        raise ValueError("Supply a non-empty Inbox thread name or ID")


type ThreadArgument = Annotated[
    str | None,
    Parameter(help="Inbox thread ID or name. Omit if the project has one workstream.", validator=validate_thread),
]
type ProjectOption = Annotated[Path | None, Parameter(help="Inbox project directory")]
type HostOptions = Annotated[tuple[team.Host, ...], Parameter(help="Repeat to select hosts")]
type JsonOption = Annotated[bool, Parameter(name="--json", help="Print structured JSON")]


@dataclass(frozen=True)
class PaneOptions:
    project: ProjectOption = None
    host: HostOptions = ()
    session: Annotated[tuple[str, ...], Parameter(metavar="HOST=ID", help="Select a native session")] = ()
    dry_run: Annotated[bool, Parameter(help="Preview the commands without running them")] = False


@dataclass(frozen=True)
class LaunchOptions(PaneOptions):
    cwd: Annotated[tuple[str, ...], Parameter(metavar="HOST=DIR", help="Override a host launch directory")] = ()
    layout: Annotated[Literal["split", "tabs"] | None, Parameter(help="iTerm2 layout (defaults to split)")] = None
    agy_model: Annotated[
        str, Parameter(metavar="MODEL", help="Antigravity model. Use 'default' for the account's configured model")
    ] = DEFAULT_AGY_MODEL


type LaunchFlags = Annotated[LaunchOptions, Parameter(name="*")]


WRITE_USAGE = "Use config claude-status-line --write --expect REVISION to apply the preview"


def usage_error(message: str) -> NoReturn:
    print(f"workstream: error: {message}", file=sys.stderr)
    raise SystemExit(2)


@app.default
def default_command() -> None:
    list_workstreams(None)


@app.command(name="setup")
def setup_command(
    *,
    host: HostOptions = (),
    skill_dir: Annotated[Path | None, Parameter(help="Override the installed skill directory")] = None,
) -> None:
    """Install Workstreams skill links and show Inbox setup commands."""
    onboarding.setup(host, skill_dir)


@app.command(name="doctor")
def doctor_command(*, host: HostOptions = ()) -> None:
    """Check the local Workstreams installation and host wiring."""
    if not onboarding.doctor(host):
        raise SystemExit(1)


@app.command(name="update")
def update_command(
    *,
    dry_run: Annotated[bool, Parameter(help="Show installed versions and commands without updating")] = False,
) -> None:
    """Update Codex, Claude Code, Antigravity and Plannotator in the foreground."""
    print("Native updaters may run installers or global package managers. Inbox stays open.")
    print("Warning: codex update may restart Codex's shared server and interrupt active or queued work.", flush=True)
    failed = False
    for tool in ("codex", "claude", "agy", "plannotator"):
        try:
            if not update_tool(tool, dry_run=dry_run):
                failed = True
        except BrokenPipeError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(f"{tool}: {exc}", file=sys.stderr)
            failed = True
    print(
        "Restart panes manually after updating. Run workstream pause before closing Codex panes. "
        "After closing, workstream resume may need a few minutes. Inbox keeps running until you restart it."
    )
    if failed:
        raise SystemExit(1)


@app.command(name="list")
def list_command(
    *,
    project: ProjectOption = None,
    include_resolved: Annotated[bool, Parameter(name="--all", help="Include archived Inbox threads")] = False,
) -> None:
    """List workstreams."""
    list_workstreams(project, include_resolved=include_resolved)


@app.command(name="quota")
def quota_command(
    *,
    host: Annotated[tuple[Literal["codex", "claude", "agy"], ...], Parameter(help="Repeat to select hosts")] = (),
    claude_cache: Annotated[
        Path | None, Parameter(metavar="FILE", help="Override the default Claude quota cache")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Inspect provider quota for the selected hosts, or all hosts by default."""
    if claude_cache is not None and host and "claude" not in host:
        usage_error("--claude-cache requires selecting the claude host")
    show_quota(list(host), claude_cache, as_json=as_json)


@config.default
def config_usage() -> None:
    usage_error("Use config get, config set, or config claude-status-line. See workstream config --help.")


@config.command(name="get")
def config_get(key: Literal["orchestration", "feedback"], /) -> None:
    """Read a global Workstreams setting. This command has no --project option."""
    if key == "feedback":
        print(feedback.setting())
    else:
        print(orchestration_setting(team.workstreams_state_dir() / f"{key}.json") or "ask")


@config.command(name="set")
def config_set(key: Literal["orchestration", "feedback"], value: str, /) -> None:
    """Set global orchestration (allow or ask) or feedback (github, thread:ID, or off).

    This command has no --project option.
    """
    if key == "feedback":
        feedback.validate_setting(value)
    elif value not in {"allow", "ask"}:
        usage_error("Orchestration must be allow or ask.")
    setting_path = team.workstreams_state_dir() / f"{key}.json"
    setting_path.parent.mkdir(parents=True, exist_ok=True)
    with team.lock(setting_path.with_suffix(".lock")):
        team.save(setting_path, value)
    print(value)


@config.command(name="claude-status-line")
def config_claude_status_line(
    *,
    write: Annotated[bool, Parameter(help="Apply the reviewed settings change and save a backup")] = False,
    expect: Annotated[str | None, Parameter(metavar="REVISION", help="Revision from the setup preview")] = None,
) -> None:
    """Preview or apply Claude quota capture setup."""
    if write != (expect is not None):
        usage_error(WRITE_USAGE)
    setup_claude_status(write=write, expect=expect)


def resolve_status_target(thread: str | None, project: Path | None) -> tuple[str, Path | None]:
    if thread is None or not team.THREAD_ID.fullmatch(thread):
        thread, _, project = resolve_thread(
            thread, project.expanduser() if project else Path.cwd(), registered=project is None
        )
    return thread, project


@app.command(name="feedback")
def feedback_command(
    thread: ThreadArgument = None,
    /,
    *,
    project: ProjectOption = None,
    note: Annotated[
        str | None, Parameter(help="Sanitized Workstreams feedback that applies across repos. Omit project internals.")
    ] = None,
    note_file: Annotated[Path | None, Parameter(metavar="FILE", help="Read a UTF-8 note instead of --note")] = None,
    attach: Annotated[
        tuple[Path, ...], Parameter(metavar="FILE", help="Attach a report to Inbox only (repeatable)")
    ] = (),
    send: Annotated[bool, Parameter(help="Send a GitHub draft after verified native approval")] = False,
    approval: Annotated[str | None, Parameter(help="Native Inbox question ID (message ID/card key)")] = None,
) -> None:
    """Offer or send closeout feedback according to its configured destination."""
    if send != (approval is not None):
        usage_error("Use --send and --approval together.")
    if note is not None and note_file is not None:
        usage_error("Choose --note or --note-file.")
    target = feedback.setting()
    if target == "off":
        return
    thread, _, project_root = resolve_thread(
        thread, project.expanduser() if project else Path.cwd(), registered=project is None
    )
    if note_file is not None:
        note = note_file.expanduser().read_text(encoding="utf-8")
    feedback.feedback(thread, project_root, note or "", approval=approval, target=target, attach=attach)


@app.command(name="monitor")
def monitor_command(
    thread: ThreadArgument = None,
    /,
    *,
    project: ProjectOption = None,
    interval: Annotated[int, Parameter(metavar="SECONDS", help="Sampling delay, 5–3600 (default: 60)")] = 60,
    samples: Annotated[int | None, Parameter(metavar="COUNT", help="Stop after COUNT samples")] = None,
) -> None:
    """Monitor workstream health."""
    if not 5 <= interval <= 3600:
        usage_error("--interval must be between 5 and 3600 seconds")
    if samples is not None and samples < 1:
        usage_error("--samples must be positive")
    thread, project = resolve_status_target(thread, project)
    data_dir = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
    with suppress(KeyboardInterrupt):
        monitor(
            data_dir / "inbox" / "inbox.json",
            thread,
            project.expanduser() if project is not None else None,
            interval=interval,
            samples=samples,
        )


@app.command(name="status", usage="workstream status [OPTIONS] [THREAD]")
def status_command(
    thread: ThreadArgument = None,
    /,
    *,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    show_aim: Annotated[bool, Parameter(name="--aim", help="Print only the current workstream aim")] = False,
) -> None:
    """Show an Inbox workstream's health and outstanding work."""
    if show_aim and as_json:
        usage_error("--aim cannot be used with --json")
    thread, project = resolve_status_target(thread, project)
    data_dir = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
    try:
        record = team.read_window_decisions(data_dir / "inbox" / "inbox.json", thread, project)
    except (OSError, ValueError) as exc:
        if degraded := stall_supervisor.degraded_status(thread, project):
            observation = {"stall_supervisor": degraded}
            if as_json:
                print(
                    json.dumps(
                        {
                            "version": 3,
                            "thread_id": thread,
                            "card_coverage": "unknown",
                            "owed": [],
                            "observation": observation,
                            "error": str(exc),
                        },
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                print(*status_diagnostics(observation), sep="\n", file=sys.stderr)
        raise

    messages, cursor, ghost_count, first_cursors = status_appends(record, data_dir)
    if show_aim:
        entries, _ = status_evidence(messages, cards_available=True, owners={})
        if entries.aim is None:
            raise ValueError(f"No current aim recorded for {thread}.")
        print(entries.aim.text)
        return

    observation = observe(record, inspect_native=as_json, bounded_native=not as_json, data_dir=data_dir)
    owners = registered_by_session(native_owner(row["host"], row["session"]) for row in observation["sessions"])
    now = stamp(observation["as_of"])
    roster = team.roster_dir(thread)
    witnessed = launch_members(roster, now).historical if now is not None else ()
    handoff_owners = historical_handoff_owners(roster, owners.values(), witnessed)
    entries, evidence = status_evidence(messages, cards_available=True, owners=owners, handoff_owners=handoff_owners)
    if degraded := stall_supervisor.degraded_status(thread, project):
        observation["stall_supervisor"] = degraded
    observation["quota"] = cached_quota(now) if now is not None else {}
    posts = {post["id"]: post for post in messages}
    sessions = {(row["host"], row["session"]): row for row in observation["sessions"]}
    for handoff in evidence["handoffs"]:
        accepted = stamp(posts[handoff["acceptance_source"]].get("created_at"))
        session = sessions.get((handoff["owner"]["host"], handoff["owner"]["session"]))
        handoff["age_seconds"] = (now - accepted).total_seconds() if now and accepted and accepted <= now else None
        if session is None:
            handoff["observed_state"] = "unknown"
        elif not session["delivery_enabled"]:
            handoff["observed_state"] = "paused"
        elif session["presence"] == "offline":
            handoff["observed_state"] = "offline"
        else:
            handoff["observed_state"] = session["idle"]
    topics = []
    for entry in sorted(
        reversed(entries), key=lambda entry: datetime.fromisoformat(entry.activity or entry.date), reverse=True
    ):
        topic = entry.topic
        topics.append(
            {
                "id": topic.key if topic else entry.message_id,
                "title": index_summary(entry.title),
                "stage": entry.stage,
                "revision": (topic.revision or None) if topic else None,
                "updated_at": entry.activity or entry.date,
            }
        )
    person_posts = [
        post
        for post in posts.values()
        if post["author"]["kind"] == "person"
        and not (post.get("idempotency_key") or "").startswith(team.STALL_KEY_PREFIX)
    ]
    payload = {
        "version": 3,
        "thread_id": thread,
        "as_of": observation["as_of"],
        "journal_cursor": cursor,
        "through": {"count": len(messages), "source": messages[-1]["id"] if messages else None},
        "aim": entries.aim.text if entries.aim else None,
        "recent_person_posts": [
            team.compact_history_row(first_cursors.get(post["id"], "?"), post) for post in person_posts[-3:]
        ],
        "observation": observation,
        "topics": topics,
        "warnings": [{"source": source, "warning": warning} for source, warning in entries.record_warnings],
        "unparsed_captures": list(entries.unparsed_captures),
        **evidence,
    }
    if ghost_count is not None:
        payload["ghost_messages"] = ghost_count
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_status(record, observation, payload)


@app.command(name="pause", usage="workstream pause [OPTIONS] [THREAD]")
def pause_command(
    thread: ThreadArgument = None, /, *, options: Annotated[PaneOptions, Parameter(name="*")] = PaneOptions()
) -> None:
    """Pause workstream notifications for registered sessions."""
    resolved_thread, _, members, project = selected_members(
        argparse.Namespace(action="pause", thread=thread, **vars(options)),
        (options.project or Path.cwd()).expanduser(),
    )
    if TYPE_CHECKING:
        # Pause resolves an existing thread and requires a registered session for each selected host.
        assert resolved_thread is not None
    if not options.dry_run:
        stall_supervisor.pause(resolved_thread, project)
    for host, (sid, _) in members.items():
        if TYPE_CHECKING:
            assert sid is not None
        command = [sys.executable, "-I", "-B", "-m", "plannotator_workstreams.team"]
        command.extend(["stop", resolved_thread, "--host", host, "--session", sid])
        if options.dry_run:
            print(shlex.join(command))
        else:
            subprocess.run(command, check=True)
            label = f"Paused {host}"
            detail = "Workstreams wakes. Direct Plannotator replies can still wake an open pane."
            if sys.stdout.isatty():
                Console(highlight=False).print(Text(label, style="yellow"), detail, soft_wrap=True)
            else:
                print(label, detail)


def launch_from_cli(
    action: Literal["start", "resume"],
    thread: str | None,
    options: LaunchOptions,
    *,
    task: str | None = None,
) -> None:
    args = argparse.Namespace(action=action, thread=thread, task=task, **vars(options))
    panes = launch_plan(args, launch=True)
    if options.dry_run:
        if panes:
            print(f"{pane_environment()}")
        for name, command in panes:
            print(f"{name}\n  {command}")


@app.command(name="start")
def start_command(
    thread: ThreadArgument = None,
    /,
    *,
    options: LaunchFlags = LaunchOptions(),
    task: Annotated[str | None, Parameter(help="Send an Inbox task to agy or the primary participating host")] = None,
) -> None:
    """Launch hosts for a workstream. With no host or session, select installed, unregistered hosts."""
    launch_from_cli("start", thread, options, task=task)


@app.command(name="resume")
def resume_command(thread: ThreadArgument = None, /, *, options: LaunchFlags = LaunchOptions()) -> None:
    """Reopen registered sessions."""
    launch_from_cli("resume", thread, options)


def main() -> None:
    try:
        tokens = sys.argv[1:]
        command, bound, _ = app.parse_args(tokens, console=team.HelpConsole())
        # Cyclopts accepts --flag=value. Settings edits require literal --write.
        if command is config_claude_status_line and "write" in bound.arguments and "--write" not in tokens:
            usage_error(WRITE_USAGE)
        command(*bound.args, **bound.kwargs)
        if command == app.help_print:
            raise SystemExit(0)
    except BrokenPipeError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from None


def cli() -> None:
    try:
        with team.cli_stdout():
            main()
    except BrokenPipeError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    cli()
