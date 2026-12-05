"""List Plannotator workstreams, review decisions, monitor health, or manage agent panes."""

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
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import suppress
from copy import copy
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from textwrap import shorten
from typing import TYPE_CHECKING, Annotated, Any, Literal, NoReturn, overload
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from cyclopts import App, Parameter
from rich.cells import cell_len
from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import feedback, onboarding, stall_supervisor, team
from . import workstream_model as model
from .claude_status import setup as setup_claude_status
from .handoffs import native_owner, registered_by_session
from .native_idle import stamp
from .native_session import launch_directory
from .session_live import is_session_live
from .startup_health import HELLO
from .team import send_launcher_message
from .workstream_audit import observe
from .workstream_health import age, health_question_records
from .workstream_monitor import monitor
from .workstream_projection import AppendBoundary, CardSnapshot, OwnerSnapshot, QueueSnapshot, with_coordination
from .workstream_projection import project as project_status
from .workstream_queue import registrations as queue_registrations
from .workstream_quota import cached_quota, show_quota

if TYPE_CHECKING:
    from textual.content import Content

    from .decision_browser import DecisionDetail, DecisionSnapshot, DiscussionSection, SnapshotLoader, WorkstreamListRow
    from .handoffs import Owner
    from .workstream_projection import Lane, LaneRow, Projection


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

ITERM_STATUS = """
on run launchArgs
    tell application id "com.googlecode.iterm2"
        set statusThread to item 1 of launchArgs
        repeat with statusWindow in windows
            repeat with statusTab in tabs of statusWindow
                repeat with statusPane in sessions of statusTab
                    tell statusPane
                        if (variable named "user.workstreamStatus") is statusThread then return
                    end tell
                end repeat
            end repeat
        end repeat
        set statusWindow to (create window with default profile command (item 2 of launchArgs))
        tell current session of statusWindow to set variable named "user.workstreamStatus" to statusThread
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
    sessions = {host: str(UUID(value)) for host, value in host_options(args.session).items()}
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
                raise ValueError("Install at least one of codex, claude, or agy and add it to PATH")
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
                raise ValueError(f"Choose a registered {host} --session {host}=UUID from {list(candidates)}")
        members[host] = (sid, candidates.get(sid))
    return thread, title, members, project_path


ORCHESTRATION_PROMPT = (
    "The person has granted standing authorization for this Workstreams installation to use "
    "host-native multi-agent coordination where warranted for high-impact or parallel pieces, "
    "choosing the smallest group worth its time and cost and logging each child's model, effort and available cost. "
    "Before relying on this standing authorization, check that workstream config get orchestration "
    "still returns allow. Follow any approval requirements enforced by your host."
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


def launcher_task_key(thread: str, task: str, host: str) -> str:
    # Keep existing agy retry keys. Other recipients cannot reuse an agy post.
    target = [thread, task] if host == "agy" else [thread, task, host]
    return f"workstream-task/{uuid5(NAMESPACE_URL, json.dumps(target))}"


def prior_launcher_task(thread: str, task: str, project: Path) -> tuple[str, str] | None:
    keys = {launcher_task_key(thread, task, host): host for host in team.HOSTS}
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
        raise ValueError(f"Inbox project is not a directory: {project_path}")
    for host, (sid, registration) in members.items():
        native_session = registration
        if sid and native_session is None:
            try:
                log = team.transcript(host, sid, None)
            except ValueError as exc:
                raise ValueError(
                    f"Cannot find a unique native {host} session {sid}. "
                    "Check the UUID or open the session and join from its pane."
                ) from exc
            native_session = {"host": host, "session": sid, "log": str(log)}
        if native_session and not args.dry_run and is_session_live(native_session):
            print(f"{host} {sid} is already active. Close it before resuming.", file=sys.stderr)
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
            command.extend(
                [
                    "--config",
                    'model_reasoning_effort="medium"',
                    "--config",
                    "tui.notifications=false",
                    "--config",
                    "notify=[]",
                ]
            )
            if args.no_codex_memory:
                command.extend(["--disable", "memories"])
        elif host == "claude":
            command.extend(
                ["--dangerously-skip-permissions", "--effort", "medium", "--name", title, "--model", "sonnet"]
            )
            command.extend(["--settings", '{"preferredNotifChannel":"notifications_disabled"}'])
        else:
            command.extend(["--dangerously-skip-permissions", "--settings", '{"notifications":false}'])
            if args.agy_model != "default":
                if not args.agy_model.strip():
                    raise ValueError("--agy-model requires a model name or 'default'")
                command.extend(["--model", args.agy_model])
        if sid:
            if host != "codex":
                command.append("--resume" if host == "claude" else "--conversation")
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
                    "idempotency_key": launcher_task_key(thread, task, task_host),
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
                f"The Inbox thread name is {title}. Use that name for this session if supported."
            )
        # A selected registration comes from the roster for this thread and session.
        elif not (
            team.roster_dir(thread) / host / sid / "enabled"  # ty: ignore[invalid-argument-type, unsupported-operator]
        ).exists():
            project_arg = shlex.quote(str(project_path))
            prompt = (
                f"Use plannotator-workstreams to rejoin Inbox thread {thread} in {project_arg}. "
                "Restore this session's subscription and catch up from its saved cursor."
            )
        if host == task_host and task_message:
            task_prompt = f"Read and triage the person's Inbox task {task_message} addressed to {host}."
            prompt = f"{prompt} {task_prompt}" if prompt else task_prompt
        if orchestration == "allow":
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
            show_start_surfaces(thread, title, project_path)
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


def show_start_surfaces(thread: str, title: str, project: Path) -> None:
    status = ["status", thread, "--project", str(project)]
    inbox = ["plannotator", "inbox", "--open", thread]
    print(shlex.join(["workstream", *status]))
    if (
        sys.platform != "darwin"
        or os.environ.get("CI")
        or os.environ.get("SSH_CONNECTION")
        or not (sys.stdin.isatty() and sys.stdout.isatty())
    ):
        print(shlex.join(inbox))
        return

    command = shlex.join([sys.executable, "-I", "-B", "-m", "plannotator_workstreams.workspace", *status])
    name = f"{title if title.isprintable() else thread} (status)"
    try:
        with team.lock(team.roster_dir(thread) / "status-open.lock"):
            subprocess.run(
                ["/usr/bin/osascript", "-e", ITERM_STATUS, thread, iterm_command(name, command)],
                check=True,
                capture_output=True,
                text=True,
                timeout=8,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Could not open Workstream status in iTerm2: {getattr(exc, 'stderr', None) or exc}", file=sys.stderr)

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
) -> list[tuple[str, str, str, str, datetime | None]]:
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
        hosts[host] = hosts.get(host, False) or (path.parent / "enabled").is_file()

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
        joined = ", ".join(host if enabled else f"{host} (paused)" for host, enabled in sorted(hosts.items()))
        rows.append((title, root, joined, thread, updates[journal].get(thread)))
    return rows


def workstream_list_rows(project: Path | None = None, *, include_resolved: bool = False) -> list[WorkstreamListRow]:
    rows = sorted(registered_workstreams(project, include_resolved=include_resolved), key=lambda row: row[:4])
    oldest = datetime.min.replace(tzinfo=UTC)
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
                Text(host, style="yellow" if host.endswith(" (paused)") else "") for host in hosts.split(", ")
            )
            table.add_row(updated, label, Text(project_path), joined)
        Console(highlight=False).print(table)
        return
    table = [("UPDATED (LOCAL)", "WORKSTREAM", "INBOX PROJECT", "JOINED HOSTS", "THREAD ID"), *display_rows]
    widths = [max(map(len, column)) for column in zip(*table, strict=False)]
    for row in table:
        print("  ".join(value.ljust(width) for value, width in zip(row, widths, strict=False)).rstrip())


STATUS_COLUMNS = (("Decision", 10), ("Impl", 17))


def decision_index_status(entry: team.DecisionEntry) -> str:
    if entry.stage == "Decided" and entry.agreement:
        return entry.agreement.status
    if entry.stage == "Shipped" and entry.deliveries:
        report = next(
            (
                report
                for report in reversed(entry.deliveries)
                if report.attested and report.reference and not report.late
            ),
            None,
        )
        if report:
            if report.reach in ("local", "branch"):
                return f"Implemented ({report.reach})"
            return "Implemented"
        return "Reported (no ref)"
    return entry.stage


def status_cells(entry: team.DecisionEntry) -> tuple[tuple[str, str], tuple[str, str]]:
    decision = entry.agreement.status if entry.agreement else "—"
    if entry.stage in ("Captured", "Exploring", "Waiting", "Reopened", "Closed", "Superseded", "Withdrawn"):
        decision = entry.stage
    implementation = ("None", "dim") if entry.agreement and entry.agreement.no_delivery else ("—", "dim")
    deliveries = [report for report in entry.deliveries if not report.late]
    if deliveries:
        report = next((report for report in reversed(deliveries) if report.attested and report.reference), None)
        if report:
            implementation = (f"Done: {report.reach or 'ref only'}", "green")
        elif any(report.attested for report in deliveries):
            implementation = ("Reported (no ref)", "cyan")
        elif report := next((report for report in reversed(deliveries) if report.partial), None):
            implementation = (f"Partial: {report.reach}" if report.reach else "Partial", "cyan")
        else:
            implementation = ("Reported", "cyan")
    return (decision, model.STAGE_STYLES.get(decision, "dim")), implementation


def index_summary(markdown: str) -> str:
    text = re.sub(r"\[([^]\n]+)\]\([^()\n]+\)", r"\1", markdown)
    text = text.replace("`", "").replace("**", "").replace("__", "")
    return " ".join("".join(ch for ch in text if ch.isprintable() or ch.isspace()).split())


def decision_rows(entries: team.DecisionEntries) -> team.DecisionEntries:
    # Stable tie-breaker: later captures first when two updates share a timestamp.
    rows = copy(entries)
    rows.reverse()
    rows.sort(key=lambda entry: datetime.fromisoformat(entry.activity or entry.date), reverse=True)
    return rows


def status_aim(aim: team.Aim | None) -> str:
    if aim is None:
        return ""
    text = f"Aim · {index_summary(aim.text)}"
    if aim.review_date:
        text += f" · Review {index_summary(aim.review_date)}"
    return text


LANE_LABELS = {
    "you": "Needs you",
    "doing": "Doing",
    "queued": "Queued",
    "done": "Done",
    "owed": "Owed by agents",
    "warnings": "Warnings",
}
LANE_STYLES = {
    "you": "ansi_bright_yellow",
    "doing": "ansi_bright_cyan",
    "queued": "ansi_bright_cyan",
    "done": "dim",
    "owed": "ansi_bright_red",
    "warnings": "ansi_bright_yellow",
}


def lane_heading(name: str, lane: Lane) -> str:
    return f"{LANE_LABELS[name]} {'?' if lane.count is None else lane.count}"


def status_diagnostics(observation: Mapping[str, Any]) -> list[str]:
    lines = []
    if degraded := observation.get("stall_supervisor"):
        lines.append(f"Inbox sampling degraded since {degraded['first_at']} · {degraded['reason']}")
    for session in observation.get("sessions", ()):
        host = session["host"]
        watcher = session.get("watcher")
        if host in {"codex", "agy"} and session["delivery_enabled"] and watcher in {"stopped", "stale"}:
            lines.append(
                f"{'Codex' if host == 'codex' else 'Antigravity'} push watcher {watcher}. · {session['session']}"
            )
        auth = session.get("auth_failure") or {}
        if host == "codex" and auth.get("kind") == "unauthorized" and isinstance(at := auth.get("at"), str):
            lines.append(f"Codex authentication failed. Sign in again in Codex. · {at}")
    return lines


if TYPE_CHECKING:

    @overload
    def status_header(
        projection: Projection, observation: dict[str, Any], *, styled: Literal[False] = False
    ) -> tuple[str, ...]: ...

    @overload
    def status_header(
        projection: Projection, observation: dict[str, Any], *, styled: Literal[True]
    ) -> tuple[Content, ...]: ...

    @overload
    def status_header(
        projection: Projection, observation: dict[str, Any], *, styled: bool
    ) -> tuple[str | Content, ...]: ...


def status_header(
    projection: Projection, observation: dict[str, Any], *, styled: bool = False
) -> tuple[str | Content, ...]:
    def line(*fields: str | tuple[str, str]) -> str | Content:
        if styled:
            from textual.content import Content

            return Content(" · ").join(Content.assemble(field) for field in fields)
        return " · ".join(field[0] if isinstance(field, tuple) else field for field in fields)

    lanes = projection.lanes
    labels = {name: lane_heading(name, lane) for name, lane in lanes.items()}
    buckets = ", ".join(f"{'?' if count is None else count} {name}" for name, count in projection.queue_counts.items())
    labels["queued"] += f" ({buckets})"
    primary = [
        (labels[name], LANE_STYLES[name] if name != "you" or lanes[name].count else "")
        for name in ("you", "doing", "queued", "done")
        if not styled or name == "done" or lanes[name].count != 0
    ]
    lines = [line(*primary)]
    secondary = [(labels[name], LANE_STYLES[name]) for name in ("owed", "warnings") if lanes[name].count != 0]
    if observation["idle"] == "all_idle":
        secondary.append(("Active · all expected hosts idle", "ansi_bright_red"))
    if secondary:
        lines.append(line(*secondary))
    lines.extend(line((diagnostic, "ansi_bright_yellow")) for diagnostic in status_diagnostics(observation))
    now = stamp(observation["as_of"])
    for pending in observation.get("pending_pieces", ()):
        missing = ", ".join(pending["missing"])
        timing = age(pending["age_seconds"])
        if now is not None and (progress := stamp(pending["progress_at"])) is not None:
            timing += f" open, last progress {age((now - progress).total_seconds())} ago"
        lines.append(line((f"Blind pieces pending · {missing} · {timing} · {pending['topic']}", "yellow")))
    groups = {}
    for session in observation["sessions"]:
        groups.setdefault(session["host"], []).append(session)

    compact_hosts = []
    for index, (host, sessions) in enumerate(groups.items()):
        compact = len(groups) > 2 and index > 0
        count = len(sessions)
        presences = {row["presence"] for row in sessions}
        presence = next(iter(presences)) if len(presences) == 1 else "mixed presence"
        turns = {row["idle"] for row in sessions if row["presence"] == "live"}
        state = [] if not turns or turns == {"unknown"} else [next(iter(turns)) if len(turns) == 1 else "mixed turns"]
        paused = sum(not row["delivery_enabled"] for row in sessions)
        if paused:
            state.append(f"{paused} paused" if count > 1 else "paused" if compact else "delivery paused")
        if count == 1 and presence == "unknown" and not compact:
            presence += f" ({sessions[0]['state_reason']})"
        # observe stores only valid UTC timestamps for matched posts.
        latest = max(
            (stamp(post["at"]) for row in sessions if (post := row["last_post"])),  # ty: ignore[invalid-argument-type]
            default=None,
        )
        quiet = "no post" if compact else "no matched Inbox post"
        if latest:
            elapsed = age(max(0, int((now - latest).total_seconds())))
            quiet = f"quiet {elapsed}" if compact else f"Inbox quiet {elapsed}"
        presence_style = "ansi_bright_green" if presence == "live" else ""
        if compact:
            host_label = f"{host} ({count})" if count > 1 else host
            text = Text(f"{host_label} ")
            text.append(presence, "bright_green" if presence_style else None)
            text.append("".join(f"/{part}" for part in state) + f", {quiet}")
            compact_hosts.append(text)
        else:
            head = [host, f"{count} registrations"] if count > 1 else [host]
            lines.append(line(*head, (presence, presence_style), *state, quiet))
    if compact_hosts:
        first, second = compact_hosts
        budget = 73  # Two host summaries and the separator fit the 80-column TUI's padding.
        first_width = min(cell_len(first.plain), max(budget // 2, budget - cell_len(second.plain)))
        first.truncate(first_width, overflow="ellipsis")
        second.truncate(budget - first_width, overflow="ellipsis")
        compact_line = Text(" · ").join((first, second))
        if styled:
            from textual.content import Content

            lines.append(Content.from_rich_text(compact_line))
        else:
            lines.append(compact_line.plain)
    if quota := observation.get("quota"):
        badges = [
            (f"{host} {badge['text']}", f"ansi_bright_{badge['color']}" if badge["color"] != "unknown" else "")
            for host, detail in quota.items()
            if (badge := detail["badge"])
        ]
        lines.append(line("Quota", *badges))
    return tuple(lines)


def status_appends(
    record: dict[str, Any], data_dir: str | Path | None
) -> (
    tuple[list[team.InboxMessage], int, list[team.InboxMessage], dict[str, Owner]]
    | tuple[list[team.InboxMessage], None, None, None]
):
    """Use the cursor-bounded journal for capture history when it matches the window."""
    messages = record["messages"]
    cursor = record.get("_inbox_cursor")
    if cursor is not None:
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            root = Path(record["project"]["root"]).resolve()
            journal = team.journal_for(root, data_dir=data_dir)
            visible = {post["id"]: post for post in messages}
            raw = [post for _, post in team.journal_messages(journal, record["thread_id"], through=cursor, strict=True)]
            appends = [post for post in raw if post["id"] in visible]
            current = {post["id"]: post for post in appends}
            if tuple(current) == tuple(visible) and all(
                current[mid].get("body") == post.get("body")
                and current[mid]["created_at"] == post["created_at"]
                and current[mid]["author"]["kind"] == post["author"]["kind"]
                for mid, post in visible.items()
            ):
                last_append = {post["id"]: index for index, post in enumerate(appends)}
                return (
                    [
                        visible[post["id"]] if index == last_append[post["id"]] else post
                        for index, post in enumerate(appends)
                    ],
                    cursor,
                    raw,
                    queue_registrations(record["thread_id"], journal),
                )
    return messages, None, None, None


def status_projection(
    record: dict[str, Any], data_dir: str | Path | None, registered: Mapping[str, Owner]
) -> tuple[Projection, int | None]:
    messages, cursor, raw, queue_owners = status_appends(record, data_dir)
    through = AppendBoundary(len(messages), messages[-1]["id"] if messages else None)
    cards = CardSnapshot(through, {post["id"]: post["questions"] for post in record["messages"] if "questions" in post})
    # status_appends returns a verified cursor and its queue evidence together.
    return project_status(
        messages,
        cards,
        through.count,
        owners=OwnerSnapshot(through, registered),
        queue_snapshot=(
            QueueSnapshot(through, raw, queue_owners)  # ty: ignore[invalid-argument-type]
            if cursor is not None
            else None
        ),
        queue_verified=cursor is not None,
    ), cursor


def status_json(
    thread: dict[str, Any],
    projection: Projection,
    entries: team.DecisionEntries,
    observation: dict[str, Any],
    selected: Collection[team.DecisionEntry] | None = None,
    *,
    journal_cursor: int | None = None,
    view: str | None = None,
) -> dict[str, Any]:
    lanes = projection.lanes
    payload: dict[str, Any] = {
        "version": 2,
        "thread_id": thread["thread_id"],
        "as_of": observation["as_of"],
        "projection": {
            "through": asdict(projection.through),
            "journal_cursor": journal_cursor,
            "counts": {name: lane.count for name, lane in lanes.items()},
            "queue_counts": projection.queue_counts,
        },
    }
    if view:
        return {**payload, "view": view, "rows": [asdict(row) for row in lanes[view].rows]}
    rows = []
    for entry in entries:
        if selected is not None and entry not in selected:
            continue
        (decision, _), (implementation, _) = status_cells(entry)
        topic = entry.topic
        rows.append(
            {
                "row": entry.ordinal,
                "id": topic.key if topic else entry.message_id,
                "title": index_summary(entry.title),
                "updated_at": entry.activity or entry.date,
                "stage": entry.stage,
                "decision": decision,
                "implementation": implementation,
                "revision": (topic.revision or None) if topic else None,
            }
        )
    payload["projection"]["rows"] = {name: [asdict(row) for row in lane.rows] for name, lane in lanes.items()}
    return {
        **payload,
        "aim": entries.aim.text if entries.aim else None,
        "observation": observation,
        "rows": rows,
        "warnings": [{"source": source, "warning": warning} for source, warning in entries.record_warnings],
        "unparsed_captures": list(entries.unparsed_captures),
    }


def render_status_view(lane: Lane) -> None:
    for row in lane.rows:
        fields = [row.state, index_summary(row.title)]
        if row.because != row.title:
            fields.append(row.because)
        if row.owner or row.host:
            fields.append(f"Owner {row.owner.host if row.owner else row.host}")
        if row.cards:
            cards = ", ".join(
                f"{card.id} ({card.owner.host})" if card.owner and card.owner != row.owner else card.id
                for card in row.cards
            )
            fields.append(f"Cards {cards}")
        if row.dependency:
            fields.append(f"Waiting on {index_summary(row.dependency)}")
        if row.next_action:
            fields.append(row.next_action)
        if row.source_ids:
            fields.append("Sources " + ", ".join(row.source_ids))
        if row.item:
            fields.append(f"Item {row.item}")
        if row.predecessor:
            fields.append(f"Predecessor {row.predecessor}")
        if row.attempt:
            fields.append(f"Attempt {row.attempt}")
        print(row.id + "\t" + " · ".join(fields))


def render_decision_overview(
    thread: dict[str, Any],
    projection: Projection,
    entries: team.DecisionEntries,
    columns: int,
    observation: dict[str, Any],
) -> str:
    title = thread.get("thread_name") or thread.get("subject") or thread["thread_id"]
    title = " ".join("".join(ch for ch in title if ch.isprintable()).split())
    aim = status_aim(entries.aim)
    header = status_header(projection, observation)
    console = Console(width=columns, highlight=False)
    table = Table(box=None, pad_edge=False, padding=(0, 1), expand=True)
    table.add_column(
        "#", justify="right", width=len(str(max((entry.ordinal for entry in entries), default=0))), no_wrap=True
    )
    table.add_column("UPDATED (LOCAL)", width=16, no_wrap=True, style="dim")
    for label, width in STATUS_COLUMNS:
        table.add_column(label, width=width, no_wrap=True)
    table.add_column("Topic / Decision", ratio=1, no_wrap=True, overflow="ellipsis")
    for entry in entries:
        timestamp = datetime.fromisoformat(entry.activity or entry.date).astimezone()
        cells = [Text(label, style=style) for label, style in status_cells(entry)]
        table.add_row(str(entry.ordinal), f"{timestamp:%Y-%m-%d %H:%M}", *cells, Text(index_summary(entry.title)))
    with console.capture() as output:
        for index, line in enumerate((f"Status for {title}", aim, *header)):
            if line:
                row = Text(line, style="dim" if index else "bold")
                row.truncate(columns, overflow="ellipsis")
                console.print(row, soft_wrap=True)
        if entries:
            console.print(table)
            console.print()
            console.print("Run workstream status THREAD ROW to read the details.")
        else:
            console.print("No tracked topics or recorded decisions.")
    return output.get().rstrip()


def decision_discussion(thread: dict[str, Any], entry: team.DecisionEntry) -> list[team.InboxMessage]:
    if entry.topic:
        linked = {entry.message_id, *entry.topic.sources, *entry.related}
        linked.update(MESSAGE_REFERENCE.findall(entry.details))
        return [
            message
            for message in thread["messages"]
            if message["id"] in linked and message["id"] != entry.topic.revision and message.get("body")
        ]
    messages = {}
    for message in thread["messages"]:
        if message["id"] == entry.message_id:
            break
        messages[message["id"]] = message
    else:
        return []

    linked = set(re.findall(r"\bmsg_[A-Za-z0-9]+\b", entry.details))
    ancestors = set()
    parent = message.get("reply_to")
    while parent in messages and parent != thread["thread_id"] and parent not in ancestors:
        ancestors.add(parent)
        source = messages[parent]
        if source["author"]["kind"] == "person":
            # Include sibling contributions to the request, stopping at the decision.
            branch = {parent}
            for mid, candidate in messages.items():
                if candidate.get("reply_to") in branch:
                    branch.add(mid)
            linked.update(branch)
            break
        parent = source.get("reply_to")
    linked.update(ancestors)
    linked.update(entry.related)
    return [source for source in thread["messages"] if source["id"] in linked and source.get("body")]


MESSAGE_REFERENCE = re.compile(r"\bmsg_[A-Za-z0-9]+\b")
CITATION_GROUP = re.compile(r"[ \t]+\((`?msg_[A-Za-z0-9]+`?(?:,\s+`?msg_[A-Za-z0-9]+`?)*)\)")
SOURCES_LINE = re.compile(
    r"(?:- )?(?:\*\*Sources:\*\*|Sources:)[ \t]+(`?msg_[A-Za-z0-9]+`?(?:,\s+`?msg_[A-Za-z0-9]+`?)*)\s*"
)
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)")
FEEDBACK_ENVELOPE = re.compile(
    r"\A# Feedback on your messages\n\nThe following feedback is on the text of your messages in this thread,"
    r"[^\n]*\n\n(?=## Feedback on your message from )"
)
FEEDBACK_PREAMBLE = re.compile(
    r"^## Feedback on your message from [^\n]*\n+I've reviewed this message and have [^\n]*:\n+",
    re.MULTILINE,
)
FEEDBACK_QUOTE = re.compile(r"(?m)^### \d+\. Feedback on:[ \t]*(.*)$")
CHANGES_HEADING = re.compile(r"\A(?:- )?(?:\*\*What changes:\*\*|What changes:)[ \t]*", re.IGNORECASE)
CARD_START = re.compile(r"(?m)^:::[ \t]*(?:question|action|run|secret)\b")
RATIONALE_START = re.compile(
    r"(?m)^(?=(?:- )?(?:\*\*)?(?:Need|Dimensions|Pieces|Why|Objections(?: kept)?|"
    r"Concerns|Review-after|Review date|Working if):)"
)


def reading_markdown(
    body: str,
    *,
    linked_ids: set[str] | frozenset[str] | tuple[()] = (),
    quoted: bool = False,
    decision_fields: bool = False,
) -> str:
    """Clean prose only where a source remains addressable, preserving code."""
    lines = []
    fence = None
    for line in body.splitlines(keepends=True):
        # Recognize nested fences as well as fences at the document margin.
        content = line.lstrip(" >\t")
        delimiter = re.match(r"(`{3,}|~{3,})([^\r\n]*)", content)
        if fence:
            if delimiter and delimiter[1].startswith(fence) and not delimiter[2].strip():
                fence = None
        elif delimiter:
            fence = delimiter[1]
        else:
            if decision_fields and not line.startswith("- "):
                field = team.METADATA_LINE.fullmatch(line.rstrip())
                if field and field[2] and field[1].lower() not in ("ref", "reach"):
                    line = f"**{field[1]}:** {field[2]}  \n"
            if linked_ids and not line.startswith(("    ", "\t", ">")):
                footer = SOURCES_LINE.fullmatch(line)
                if footer and set(MESSAGE_REFERENCE.findall(footer[1])) <= linked_ids:
                    continue
                code = [span.span() for span in INLINE_CODE.finditer(line)]
                line = CITATION_GROUP.sub(
                    lambda match, code=code: (
                        ""
                        if all(mid in linked_ids for mid in MESSAGE_REFERENCE.findall(match[1]))
                        and not any(start <= match.start() < end for start, end in code)
                        else match[0]
                    ),
                    line,
                )
            if quoted:
                line = re.sub(r"^( {0,3})#{1,6}(?=[ \t])", r"\1####", line)
        lines.append(line)
    return "".join(lines)


def discussion_markdown(source: team.InboxMessage, *, human: bool) -> str:
    body = source["body"]
    if human:
        if source["author"]["kind"] == "agent":
            headers, outcome, closure, reopening, prose = team.record_headers(body)
            if headers.get("topic") or headers.get("resolves"):
                body = "\n\n".join(
                    part
                    for part in (
                        f"Decision: {outcome}" if outcome else closure or reopening,
                        prose,
                    )
                    if part
                )
            else:
                body = team.message_content(body)
        elif FEEDBACK_ENVELOPE.match(body):
            body = FEEDBACK_ENVELOPE.sub("", body)
            body = FEEDBACK_PREAMBLE.sub("", body)
            body = FEEDBACK_QUOTE.sub(lambda match: "**Selected text**\n\n" + match[1].strip(), body)
    return reading_markdown(body, quoted=True)


def question_sections(entry: team.DecisionEntry, *, agent_authored: bool) -> list[str]:
    """Render a native question card's context, choices, and recommendation."""
    sections = []
    question = entry.question
    if TYPE_CHECKING:
        # The callers pass entries from the lists populated by question_entry.
        assert question is not None
    context = question.get("context") or ""
    if context:
        if agent_authored:
            headers, _, _, _, prose = team.record_headers(context)
            if headers.get("topic"):
                context = prose
        if context:
            sections.extend(("**Context**", context))
    answer = (question.get("answer") or {}) if question["state"] == "sent" else {}
    picked = answer.get("selected") or []
    choices = []
    for choice in question.get("choices") or []:
        label = choice["label"]
        marker = ""
        if label in picked:
            marker = "**Selected:** "
        elif label == question.get("recommendation"):
            marker = "**Recommended:** "
        description = f" — {choice['description']}" if choice.get("description") else ""
        choices.append(f"- {marker}{label}{description}")
    if choices:
        sections.extend(("**Options**", "\n".join(choices)))
    if question.get("why"):
        sections.extend(("**Why it was recommended**", question["why"]))
    return sections


def decision_detail_sections(
    thread: dict[str, Any], entries: team.DecisionEntries, selected: Iterable[team.DecisionEntry], *, human: bool
) -> Iterator[tuple[team.DecisionEntry, str, list[DiscussionSection], list[tuple[str, str]]]]:
    by_id = {message["id"]: message for message in thread["messages"]}
    for entry in selected:
        sections = []
        sources = []
        discussion = decision_discussion(thread, entry)
        linked_ids = {source["id"] for source in discussion}
        topic = entry.topic
        if topic:
            if topic.need or topic.reopening:
                sections.append("## Driver")
            if topic.need:
                sections.append(topic.need)
            if topic.reopening:
                sections.extend(("**Why reopened**", topic.reopening))
            deliveries = {report.source["id"] for report in entry.deliveries}
            # topic.questions contains entries created from Inbox question payloads.
            question_replies = {
                model.question_reply_id(question.question)  # ty: ignore[invalid-argument-type]
                for question in topic.questions
            }
            check_ids = {check.source["id"] for check in entry.checks}
            excluded = {*topic.revisions, *deliveries, *check_ids, *question_replies, entry.message_id}
            thinking = []
            for source in discussion:
                mid = source["id"]
                if mid not in topic.sources or mid in excluded:
                    continue
                if source["author"]["kind"] == model.AGENT_KIND:
                    markers, outcome, closure, reopening, _ = team.record_headers(source["body"])
                    if outcome or closure or reopening or "implements" in markers:
                        continue
                prose = discussion_markdown(source, human=True)
                prose = CARD_START.split(prose, maxsplit=1)[0].strip()
                prose = reading_markdown(prose, linked_ids=linked_ids if human else ()).strip()
                if prose:
                    author = source["author"].get("name") or source["author"]["kind"].capitalize()
                    thinking.append(f"- **{author}** · {shorten(index_summary(prose), 180, placeholder='…')}")
            if thinking:
                earlier_count = len(thinking) - 4
                if earlier_count > 0:
                    noun = "contribution" if earlier_count == 1 else "contributions"
                    thinking = [f"- {earlier_count} earlier {noun} in Sources.", *thinking[-4:]]
                sections.extend(("## Thinking", "\n".join(thinking)))
            if topic.questions:
                sections.append("## Your input")
            for question in topic.questions:
                if TYPE_CHECKING:
                    assert question.question is not None
                state = question.question["state"]
                answer = (question.question.get("answer") or {}) if state == "sent" else {}
                selected_labels = set(answer.get("selected") or ())
                choice_labels = {choice["label"] for choice in question.question.get("choices") or ()}
                explicit_answer = question.outcome and (
                    answer.get("other") or not selected_labels or selected_labels - choice_labels
                )
                sections.append(f"### {question.title}")
                if state == "answered_in_reply" or not explicit_answer:
                    sections.append(question.status)
                if question in topic.pending_questions:
                    sections.append("Pending follow-through")
                sections.extend(
                    question_sections(
                        question,
                        agent_authored=by_id[question.message_id]["author"]["kind"] == model.AGENT_KIND,
                    )
                )
                if explicit_answer:
                    sections.extend(("**Answer**", question.outcome))
                if answer.get("note"):
                    sections.extend(("**Note**", answer["note"]))
                sources.append(("Question", f"{question.message_id}/{question.question_key}"))
                if reply := model.question_reply_id(question.question):
                    sources.append(("Reply", reply))
        else:
            sections.extend(("## Driver", "Recorded directly (no captured topic)."))

        sections.append("## Previous decision" if topic and topic.reopening else "## Decision")
        if entry.agreement:
            sections.append(f"**{entry.agreement.status}**")
            if entry.agreement.withdrawal:
                sections.append(entry.agreement.withdrawal)
        details = (
            reading_markdown(entry.details, linked_ids=linked_ids, decision_fields=True) if human else entry.details
        )
        if topic:
            if topic.revision:
                sections.append(entry.outcome)
                sources.append(("Decision", topic.revision))
            elif topic.closure:
                sections.append(topic.closure)
                details = ""
            else:
                sections.append(
                    "No decision needed for a direct fix." if topic.process == "FIX" else "No decision recorded yet."
                )
            earlier = [mid for mid in topic.revisions if mid != topic.revision]
            if earlier:
                revisions = [team.record_headers(by_id[mid]["body"])[1] for mid in earlier]
                sections.extend(("**Earlier revisions**", "\n".join(f"- {title}" for title in revisions)))
                sources.extend(("Earlier decision", mid) for mid in earlier)
        if heading := CHANGES_HEADING.match(details):
            changes, *rest = RATIONALE_START.split(details[heading.end() :].lstrip(), maxsplit=1)
            if changes.strip():
                changes = re.sub(r"(?m)^ {2}(?=\d+\. |- )", "", changes)
                sections.extend(("### What changes", changes.strip()))
            details = rest[0] if rest else ""
        if details:
            sections.append(details)
        if entry.replaced_by:
            sources.append(("Superseded by", entry.replaced_by))
        if entry.deliveries or entry.agreement or (not topic or topic.revision):
            sections.append("## Previous implementation" if topic and topic.reopening else "## Implementation")
            if not entry.deliveries:
                sections.append(
                    "No implementation expected."
                    if entry.agreement and entry.agreement.no_delivery
                    else "No implementation recorded."
                )
            for report in entry.deliveries:
                source = report.source
                author = source["author"].get("name") or "Agent"
                if report.attested:
                    delivery_status = "Implemented" if report.reference else "Reported (no ref)"
                elif report.partial:
                    delivery_status = "Partial delivery"
                else:
                    delivery_status = "Implementation reported"
                description = f"**{delivery_status}** · {author}"
                if report.late:
                    description += " · late"
                if report.reach:
                    description += f" · reported reach: {report.reach}"
                elif report.attested and report.reference:
                    description += " · reach unrecorded"
                if report.reference:
                    label = "Reference named in report" if report.reference_from_prose else "Reference"
                    description += f"\n\n**{label}**  {report.reference}"
                sections.extend((description, reading_markdown(report.body, quoted=True)))
                sources.append(("Implementation report", source["id"]))
        if entry.checks:
            sections.append("## Historical measurements")
            for check in entry.checks:
                author = check.source["author"].get("name") or "Agent"
                label = f"**{check.outcome.capitalize()}** · {author}" + (" · late" if check.late else "")
                sections.extend((label, reading_markdown(check.evidence, quoted=True)))
                sources.append(("Measurement", check.source["id"]))
        discussion_sections = []
        for source in reversed(discussion) if human else discussion:
            author = source["author"].get("name") or source["author"]["kind"].capitalize()
            body = discussion_markdown(source, human=human)
            if human:
                time = datetime.fromisoformat(source["created_at"]).astimezone()
                preview = next(
                    (
                        line.strip(" #*->`\t")
                        for line in body.splitlines()
                        if line.strip(" #*->`\t") not in ("", "Selected text")
                    ),
                    "",
                )
                label = f"{author} · {time:%H:%M}"
                if source["id"] in entries.late_measurements:
                    label += " · late measurement"
                if preview:
                    label += f" · {shorten(preview, 48, placeholder='…')}"
            else:
                label = f"### {author} · `{source['id']}`"
            discussion_sections.append((label, body, source["id"]))
        yield entry, "\n\n".join(sections), discussion_sections, sources


def print_decision_detail(
    thread: dict[str, Any], entries: team.DecisionEntries, selected: Iterable[team.DecisionEntry]
) -> None:
    for index, (entry, body, discussion, sources) in enumerate(
        decision_detail_sections(thread, entries, selected, human=False)
    ):
        title = index_summary(entry.title)
        timestamp = datetime.fromisoformat(entry.date).astimezone()
        metadata = f"{entry.author} · {timestamp:%Y-%m-%d %H:%M}"
        if index:
            print()
        footer = "\n\n".join(f"{label} `{mid}`" for label, mid in sources)
        if discussion:
            transcript = "\n\n".join(f"{label}\n\n{content}" for label, content, _ in discussion)
            body = f"{body}\n\n## Sources\n\n{transcript}"
        address = entry.topic.key if entry.topic else entry.message_id
        status = entry.status if entry.stage_detail else decision_index_status(entry)
        print(f"# {title}\n\n{status} · {metadata} · `{address}`\n\n{body}\n\n{footer}".rstrip())


def match_decision_item(entries: Iterable[team.DecisionEntry], item: str) -> list[team.DecisionEntry]:
    if item.isdecimal():
        ordinal = int(item)
        return [entry for entry in entries if ordinal and entry.ordinal == ordinal]
    return [
        entry
        for entry in entries
        if (
            item == entry.message_id
            or entry.topic
            and (
                item == entry.topic.key
                or item in entry.topic.revisions
                or any(
                    item in (card.message_id, f"{card.message_id}/{card.question_key}")
                    for card in entry.topic.questions
                )
            )
        )
    ]


def decision_snapshot(thread: dict[str, Any], projection: Projection) -> DecisionSnapshot:
    from textual.content import Content

    from .decision_browser import DecisionSnapshot, IndexSection

    entries = decision_rows(projection.entries)
    records = {entry.topic.key if entry.topic else entry.message_id: entry for entry in entries}
    messages = {message["id"]: message for message in thread["messages"]}
    questions = {
        f"{card.message_id}/{card.question_key}": card
        for entry in entries
        if entry.topic
        for card in entry.topic.questions
    }
    questions.update({f"{card.message_id}/{card.question_key}": card for card in entries.unlinked_questions})
    lane_rows: dict[str, LaneRow] = {}
    updated: dict[str, datetime | None] = {}

    def read_detail(key: str) -> DecisionDetail:
        if key in lane_rows:
            row = lane_rows[key]
            fields = [row.because]
            if row.owner or row.host:
                fields.append(f"Owner · {row.owner.host if row.owner else row.host}")
            if row.dependency:
                fields.append(f"Waiting on · {row.dependency}")
            if row.kind == "question" and (card := questions.get(row.id)):
                author = messages.get(card.message_id, {}).get("author", {})
                fields.extend(question_sections(card, agent_authored=author.get("kind") == model.AGENT_KIND))
            if row.cards:
                fields.extend(f"- {card.title} · `{card.id}`" for card in row.cards)
            if row.next_action:
                fields.append(row.next_action)
            if row.attempt:
                fields.append(f"Attempt · `{row.attempt}`")
            if row.item:
                fields.append(f"Item · `{row.item}`")
            if row.predecessor:
                fields.append(f"Predecessor · `{row.predecessor}`")
            discussion = []
            for source_id in row.source_ids:
                if (source := messages.get(source_id)) and source.get("body"):
                    author = source["author"].get("name") or source["author"]["kind"].capitalize()
                    discussion.append((author, discussion_markdown(source, human=True), source_id))
            sources = [f"Record {key}", *(f"Source {source}" for source in row.source_ids)]
            return (
                index_summary(row.title),
                row.state,
                LANE_LABELS[lane_names[key]],
                "",
                "\n\n".join(fields),
                discussion,
                "\n".join(sources),
            )
        entry = records[key]
        ((entry, body, discussion, sources),) = decision_detail_sections(thread, entries, [entry], human=True)
        timestamp = datetime.fromisoformat(entry.date).astimezone()
        metadata = f"{entry.author} · {timestamp:%Y-%m-%d %H:%M}"
        if entry.deliveries:
            count = len(entry.deliveries)
            metadata += f" · {count} {'report' if count == 1 else 'reports'}"
        ids = [("Source", entry.topic.key if entry.topic else entry.message_id), *sources]
        summary = " · ".join(
            f"{column} {label}"
            for (column, _), (label, _) in zip(
                STATUS_COLUMNS,
                status_cells(entry),
                strict=False,
            )
        )
        return (
            index_summary(entry.title),
            summary,
            metadata,
            "",
            body,
            discussion,
            "\n".join(f"{label} {mid}" for label, mid in ids),
        )

    rows = {}
    row_width = len(str(max((entry.ordinal for entry in entries), default=0)))
    for entry in entries:
        timestamp = datetime.fromisoformat(entry.activity or entry.date).astimezone()
        key = entry.topic.key if entry.topic else entry.message_id
        updated[key] = stamp(entry.activity or entry.date)
        cells = [
            (f"{label:<{width}}  ", "dim" if style == "dim" else f"ansi_bright_{style}")
            for (label, style), (_, width) in zip(status_cells(entry), STATUS_COLUMNS, strict=False)
        ]
        rows[key] = Content.assemble(
            (f"{entry.ordinal:>{row_width}}  {timestamp:%m-%d %H:%M}  ", "dim"),
            *cells,
            (index_summary(entry.title), "bold"),
        )

    header = f"{'#':>{row_width}}  Updated      " + "".join(f"{label:<{width}}  " for label, width in STATUS_COLUMNS)
    header += "Record"

    sections = []
    lane_names = {}
    for name in ("you", "doing", "queued", "owed", "warnings", "done"):
        lane = projection.lanes[name]
        if not lane.rows and name != "done":
            continue
        keys = []
        for row in lane.rows:
            if row.kind in ("topic", "decision") and row.id in records:
                key = row.id
            else:
                key = f"{row.kind}:{row.id}"
                lane_rows[key] = row
                lane_names[key] = name
                updated[key] = max(
                    (when for source in row.source_ids if (when := stamp(messages.get(source, {}).get("created_at")))),
                    default=None,
                )
                timestamp = updated[key]
                when = f"{timestamp.astimezone():%m-%d %H:%M}" if timestamp else "           "
                state_width = STATUS_COLUMNS[0][1]
                state = shorten(row.state.replace("_", " ").capitalize(), state_width, placeholder="…")
                empty_columns = sum(width + 2 for _, width in STATUS_COLUMNS[1:])
                rows[key] = Content.assemble(
                    (f"{'':>{row_width}}  {when}  ", "dim"),
                    (f"{state:<{state_width}}  ", "ansi_bright_yellow"),
                    " " * empty_columns,
                    (index_summary(f"{row.item} · {row.title}" if row.item else row.title), "bold"),
                )
            keys.append(key)
        sections.append(
            IndexSection(
                lane_heading(name, lane),
                tuple(dict.fromkeys(keys)),
                style=LANE_STYLES[name],
                toggle=name if name in ("done", "warnings") else None,
            )
        )
    history = sections.pop()
    grouped = {key for section in (*sections, history) for key in section.keys}
    open_keys = tuple(key for key in records if key not in grouped)
    if open_keys:
        sections.append(IndexSection("Active topics and decisions", open_keys))
    sections.append(history)
    # Keep capture order as the tie-breaker for existing rows and projection order
    # for lane-only rows whose newest known source has the same timestamp.
    ordered_rows = dict(
        sorted(rows.items(), key=lambda pair: updated[pair[0]] or datetime.min.replace(tzinfo=UTC), reverse=True)
    )

    def select_item(item: str) -> str | None:
        if item in rows:
            return item
        matches = match_decision_item(entries, item)
        if matches:
            entry = matches[0]
            return entry.topic.key if entry.topic else entry.message_id
        return None

    title = thread.get("thread_name") or thread.get("subject") or thread["thread_id"]
    return DecisionSnapshot(
        title, ordered_rows, read_detail, select_item, header, status_aim(entries.aim), sections=tuple(sections)
    )


def browse_workstreams(thread: str | None = None, project: Path | None = None, item: str | None = None) -> None:
    try:
        from .decision_browser import DecisionBrowser, DecisionRefreshError
    except ModuleNotFoundError as exc:
        if exc.name != "textual":
            raise
        raise ValueError("Update the Workstreams tool installation with uv tool install -e to load Textual.") from exc

    data_dir = subprocess.check_output(["plannotator", "data-dir"], text=True).strip()
    inbox_file = Path(data_dir) / "inbox" / "inbox.json"

    def snapshot_loader(thread_id: str, root: str | Path | None) -> SnapshotLoader:
        previous = registered = projection = previous_board = snapshot = None
        root = Path(root) if root is not None else None

        def refresh() -> DecisionSnapshot:
            nonlocal previous, registered, projection, previous_board, snapshot
            try:
                record = team.read_window_decisions(inbox_file, thread_id, root)
            except (OSError, ValueError) as exc:
                if degraded := stall_supervisor.degraded_status(thread_id, root):
                    diagnostics = status_diagnostics({"stall_supervisor": degraded})
                    raise DecisionRefreshError("\n".join([*diagnostics, str(exc)])) from exc
                raise
            observation = observe(
                record,
                bounded_native=True,
                entries=projection.entries if projection and record == previous else None,
                data_dir=data_dir,
            )
            if degraded := stall_supervisor.degraded_status(thread_id, root):
                observation["stall_supervisor"] = degraded
            if (now := stamp(observation["as_of"])) is not None:
                observation["quota"] = cached_quota(now)
            current_owners = registered_by_session(
                native_owner(session["host"], session["session"]) for session in observation["sessions"]
            )
            if projection is None or record != previous or current_owners != registered:
                projection, _ = status_projection(record, Path(data_dir), current_owners)
                previous_board = None
                previous, registered = record, current_owners
            board = with_coordination(projection, observation["findings"])
            summary = status_header(board, observation, styled=True)
            if snapshot is None or board != previous_board:
                clean_record, _ = health_question_records(record)
                snapshot = replace(decision_snapshot(clean_record, board), summary=summary)
                previous_board = board
            elif snapshot.summary != summary:
                snapshot = replace(snapshot, summary=summary)
            return snapshot

        return refresh

    if thread is None:
        DecisionBrowser("Workstreams", None, load_workstreams=workstream_list_rows, thread_loader=snapshot_loader).run()
    else:
        DecisionBrowser(thread, snapshot_loader(thread, project), item).run()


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
type HostOptions = Annotated[tuple[Literal["codex", "claude", "agy"], ...], Parameter(help="Repeat to select hosts")]
type JsonOption = Annotated[bool, Parameter(name="--json", help="Print structured JSON")]


@dataclass(frozen=True)
class PaneOptions:
    project: ProjectOption = None
    host: HostOptions = ()
    session: Annotated[tuple[str, ...], Parameter(metavar="HOST=UUID", help="Select a native session")] = ()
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
def browse_or_list() -> None:
    if sys.stdin.isatty() and sys.stdout.isatty():
        browse_workstreams()
    else:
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
    host: HostOptions = (),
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
        str, Parameter(help="Sanitized Workstreams feedback that applies across repos. Omit project internals.")
    ] = "",
    send: Annotated[bool, Parameter(help="Send a GitHub draft after verified native approval")] = False,
    approval: Annotated[str | None, Parameter(help="Native Inbox question ID (message ID/card key)")] = None,
) -> None:
    """Offer or send closeout feedback according to its configured destination."""
    if send != (approval is not None):
        usage_error("Use --send and --approval together.")
    target = feedback.setting()
    if target == "off":
        return
    thread, _, project_root = resolve_thread(
        thread, project.expanduser() if project else Path.cwd(), registered=project is None
    )
    feedback.feedback(thread, project_root, note, approval=approval, target=target)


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


@app.command(name="status", usage="workstream status [OPTIONS] [THREAD] [ITEM]")
def status_command(
    thread: ThreadArgument = None,
    item: Annotated[str | None, Parameter(help="Decision row or message ID")] = None,
    /,
    *,
    project: ProjectOption = None,
    as_json: JsonOption = False,
    view: Annotated[
        Literal["you", "doing", "queued", "done", "owed", "warnings"] | None,
        Parameter(help="List the rows counted in one status lane"),
    ] = None,
    plain: Annotated[
        bool, Parameter(name=("--plain", "--no-tui"), help="Print status without opening the TUI")
    ] = False,
    show_aim: Annotated[bool, Parameter(name="--aim", help="Print only the current workstream aim")] = False,
) -> None:
    """Show workstream status or read a decision."""
    if view and item:
        usage_error("--view applies to status without an item")
    if show_aim and (item or view or as_json):
        usage_error("--aim applies to status without an item, --view, or --json")
    thread, project = resolve_status_target(thread, project)
    if not (as_json or view or plain or show_aim) and sys.stdin.isatty() and sys.stdout.isatty():
        browse_workstreams(thread, project, item)
        return
    data_dir = Path(subprocess.check_output(["plannotator", "data-dir"], text=True).strip())
    try:
        record = team.read_window_decisions(data_dir / "inbox" / "inbox.json", thread, project)
    except (OSError, ValueError) as exc:
        if degraded := stall_supervisor.degraded_status(thread, project):
            observation = {"stall_supervisor": degraded}
            if as_json:
                print(
                    json.dumps(
                        {"version": 2, "thread_id": thread, "observation": observation, "error": str(exc)},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                print(*status_diagnostics(observation), sep="\n", file=sys.stderr)
        raise
    if show_aim:
        projection, _ = status_projection(record, data_dir, {})
        aim = projection.entries.aim
        if aim is None:
            raise ValueError(f"No current aim recorded for {thread}.")
        print(aim.text)
        return
    observation = observe(record, bounded_native=True, data_dir=data_dir) if as_json or not item else None
    registered = (
        registered_by_session(native_owner(session["host"], session["session"]) for session in observation["sessions"])
        if observation is not None
        else {}
    )
    projection, cursor = status_projection(record, data_dir, registered)
    if observation is not None:
        projection = with_coordination(projection, observation["findings"])
    entries = decision_rows(projection.entries)
    selected = match_decision_item(entries, item) if item else None
    if item and not selected:
        raise ValueError(f"No decision record matches {item!r}. Run workstream status THREAD to see the rows.")
    if as_json and not view:
        assert observation is not None
        observation = observe(
            record, now=stamp(observation["as_of"]), inspect_native=True, entries=projection.entries, data_dir=data_dir
        )
    if observation is not None and not view and (degraded := stall_supervisor.degraded_status(thread, project)):
        observation = observation | {"stall_supervisor": degraded}
    if observation is not None and (as_json or not view) and (now := stamp(observation["as_of"])) is not None:
        observation = observation | {"quota": cached_quota(now)}
    if as_json:
        assert observation is not None
        print(
            json.dumps(
                status_json(record, projection, entries, observation, selected, journal_cursor=cursor, view=view),
                ensure_ascii=False,
                indent=2,
            )
        )
    elif view:
        render_status_view(projection.lanes[view])
    elif selected is not None:
        clean_record, _ = health_question_records(record)
        print_decision_detail(clean_record, entries, selected)
    else:
        assert observation is not None
        columns = shutil.get_terminal_size(fallback=(100, 24)).columns
        print(render_decision_overview(record, projection, entries, columns, observation))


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
            detail = "Inbox notifications. Quit its terminal session when ready."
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
    no_codex_memory: bool = False,
) -> None:
    args = argparse.Namespace(action=action, thread=thread, task=task, no_codex_memory=no_codex_memory, **vars(options))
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
    no_codex_memory: Annotated[bool, Parameter(help="Disable memories for newly launched Codex processes")] = False,
) -> None:
    """Launch hosts for a workstream. With no host or session, select installed, unregistered hosts."""
    launch_from_cli("start", thread, options, task=task, no_codex_memory=no_codex_memory)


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
