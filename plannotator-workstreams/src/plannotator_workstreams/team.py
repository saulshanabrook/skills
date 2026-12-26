"""Local macOS Plannotator thread subscriptions. Run with uv-managed Python 3.15."""

import argparse
import contextlib
import errno
import fcntl
import hashlib
import heapq
import importlib
import importlib.metadata
import io
import json
import os
import re
import select
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
from collections import deque
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from dataclasses import dataclass, field, fields, make_dataclass, replace
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from itertools import chain, islice
from pathlib import Path
from textwrap import indent
from typing import TYPE_CHECKING, Annotated, Any, Literal, NoReturn, NotRequired, TextIO, TypedDict, cast
from uuid import NAMESPACE_URL, UUID, uuid5

from cyclopts import App, Parameter
from rich.console import Console
from rich.text import Text

from . import workstream_model as model
from .legacy_compat import (
    COMMIT_URL,
    HISTORICAL_AGREEMENT_FIELDS,
    HISTORICAL_LINK_MARKERS,
    HISTORICAL_OUTCOME_MARKERS,
    HISTORICAL_OUTCOMES,
    LEGACY_DELIVERY,
    LEGACY_NATIVE_HOSTS,
    legacy_capture_fields,
)
from .native_idle import stamp
from .native_session import DSH_SESSION, require_dsh_root, session_id
from .routing_compliance import (
    CLAUDE_ALIASES,
    DSH_MODEL,
    EFFORTS,
    HOST_REDACTED_CHILD,
    LEAVES,
    TABLE_PIN,
    parse_delegation,
)
from .session_live import is_session_live

if TYPE_CHECKING:
    from .handoffs import Owner

Host = Literal["codex", "claude", "agy", "dsh"]
HOSTS = {
    "codex": "CODEX_THREAD_ID",
    "claude": "CLAUDE_CODE_SESSION_ID",
    "agy": "ANTIGRAVITY_CONVERSATION_ID",
    "dsh": "DSH_SESSION_ID",
}
INBOX_HOSTS = {"codex": "codex", "claude": "claude-code", "agy": "antigravity", "dsh": "dsh"}
THREAD_ID = re.compile(r"msg_[A-Za-z0-9]+")
STALL_KEY_PREFIX = "workstream-stall/"
STALL_ADVISORY_SEGMENT = "/advisory/"
FEEDBACK_RELAY_KEY_PREFIX = "workstream-feedback-relay/"
FEEDBACK_RELAY_HEADING = "### Workstreams feedback"
STALL_WATCH_HOSTS = ("codex", "agy")
AGY_LS_ADDRESS = re.compile(r"(localhost|127\.0\.0\.1|\[::1\]):([0-9]{1,5})")

type InboxMessage = dict[str, Any]
type InboxThread = dict[str, Any]
type JournalRows = dict[str, tuple[int, InboxMessage]]


class WakeBatch(TypedDict):
    text: str
    token: NotRequired[str | None]
    skill_sha256: NotRequired[str]


class CursorState(TypedDict):
    offset: int
    seen: list[str]
    inode: NotRequired[int]
    pending: NotRequired[WakeBatch | None]
    skill_sha256: NotRequired[str]


RELOAD_POLL_SECONDS = 60
RELOAD_RETRY_SECONDS = 600
RELOAD_MODULES = {"team", "stall_supervisor"}
type ReleaseStamp = tuple[Path, str]


def skill_root(*, installed: bool = False) -> Path:
    configured = (os.environ.get("PLANNOTATOR_WORKSTREAMS_INSTALLED_ROOT") if installed else None) or os.environ.get(
        "PLANNOTATOR_WORKSTREAMS_SKILL_DIR"
    )
    return Path(configured).expanduser().absolute() if configured else Path(__file__).resolve().parents[2]


def skill_digest(path: Path) -> str | None:
    with contextlib.suppress(OSError):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return None


def release_stamp(*, installed: bool = False) -> ReleaseStamp | None:
    try:
        root = skill_root(installed=installed).resolve(strict=True)
        with (root / "pyproject.toml").open("rb") as stream:
            version = tomllib.load(stream)["project"]["version"]
        if isinstance(version, str) and version:
            return root, version
    except OSError, ValueError, KeyError, TypeError:
        pass
    return None


def loaded_release_stamp() -> ReleaseStamp | None:
    if os.environ.get("PLANNOTATOR_WORKSTREAMS_INSTALLED_ROOT"):
        # Opt may already point elsewhere when this worker starts.
        return (
            skill_root(installed=True).resolve(),
            importlib.metadata.version("plannotator-workstreams"),
        )
    return release_stamp()


def reload_preflight(module: str) -> None:
    if module not in RELOAD_MODULES:
        raise ValueError("Unknown Workstreams reload module")
    stamp = release_stamp(installed=True)
    if stamp is None:
        raise ValueError("Could not identify the Workstreams installation")
    root, version = stamp
    imported = importlib.import_module(f"plannotator_workstreams.{module}")
    environment = os.getenv("UV_PROJECT_ENVIRONMENT")
    if os.getenv("PLANNOTATOR_WORKSTREAMS_BIN") and importlib.metadata.version("plannotator-workstreams") != version:
        raise ValueError("Installed Workstreams package does not match the release")
    print(
        json.dumps(
            {
                "root": str(root),
                "version": version,
                "python": str(Path(sys.prefix) / "bin" / "python"),
                "module": imported.__file__,
                "environment": environment,
            }
        )
    )


class ReleaseReload:
    """Replace a long-lived worker only after a stable release passes offline preflight."""

    def __init__(
        self,
        module: str,
        argv: list[str],
        active: Callable[[], str | bool | None],
        loaded: ReleaseStamp | None,
        lock_fd: int | None = None,
    ) -> None:
        self.module = module
        self.argv = argv
        self.active = active
        self.lock_fd = lock_fd
        self.loaded = loaded
        self.observed: ReleaseStamp | None = None
        self.next_poll = time.monotonic() + RELOAD_POLL_SECONDS
        self.failed: dict[ReleaseStamp, float] = {}

    def poll(self) -> None:
        now = time.monotonic()
        if now < self.next_poll:
            return
        self.next_poll = now + RELOAD_POLL_SECONDS
        stamp = release_stamp()
        previous = self.observed
        self.observed = stamp
        if self.loaded is None:
            self.loaded = stamp
        if stamp is None or stamp == self.loaded or stamp != previous or now < self.failed.get(stamp, 0):
            return
        try:
            self.replace(stamp)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            if stamp not in self.failed:
                with contextlib.suppress(OSError):
                    watcher_log(
                        f"Workstreams reload {stamp[1]} failed ({type(exc).__name__}); retrying in 10m.", sys.stderr
                    )
            self.failed[stamp] = time.monotonic() + RELOAD_RETRY_SECONDS

    def replace(self, stamp: ReleaseStamp) -> None:
        active = self.active()
        if not active:
            return
        root, version = stamp
        daemon_env = os.environ.copy()
        preflight_env = {
            name: value
            for name, value in daemon_env.items()
            if not any(
                part in name.upper() for part in ("TOKEN", "KEY", "PASSWORD", "SECRET", "CREDENTIAL", "COOKIE", "AUTH")
            )
        }
        preflight_env["UV_OFFLINE"] = "1"
        brew_bin = daemon_env.get("PLANNOTATOR_WORKSTREAMS_BIN")
        if brew_bin:
            command = [str(Path(brew_bin) / "workstream-thread")]
        else:
            command = [sys.executable, "-I", "-B", "-m", "plannotator_workstreams.team"]
        command.extend(("_preflight", self.module))
        with subprocess.Popen(
            command,
            env=preflight_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        ) as preflight:
            try:
                stdout, _ = preflight.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                # The Homebrew wrapper runs uv, which may still own a Python child.
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(preflight.pid, signal.SIGKILL)
                raise
            if preflight.returncode:
                raise subprocess.CalledProcessError(preflight.returncode, command)
        info = json.loads(stdout)
        if not isinstance(info, dict) or info.get("root") != str(root) or info.get("version") != version:
            raise ValueError("Reload preflight returned another release")
        python = Path(info["python"])
        module_path = Path(info["module"]).resolve(strict=True)
        if module_path.parts[-2:] != ("plannotator_workstreams", f"{self.module}.py"):
            raise ValueError("Reload preflight returned another module")
        if not python.is_absolute() or python.name != "python" or python.parent.name != "bin" or not python.is_file():
            raise ValueError("Reload preflight returned an invalid interpreter")
        if brew_bin:
            environment = Path(info["environment"])
            if not environment.is_absolute():
                raise ValueError("Reload preflight returned another Homebrew environment")
            prefix = environment.resolve(strict=True)
            if prefix != python.parent.parent.resolve(strict=True) or not module_path.is_relative_to(prefix):
                raise ValueError("Reload preflight returned another Homebrew environment")
            daemon_env["UV_PROJECT_ENVIRONMENT"] = str(environment)
            daemon_env["PLANNOTATOR_WORKSTREAMS_INSTALLED_ROOT"] = str(root)
        elif python.parent.parent.resolve(strict=True) != Path(sys.prefix).resolve(
            strict=True
        ) or not module_path.is_relative_to(root / "src" / "plannotator_workstreams"):
            raise ValueError("Reload preflight returned another editable environment")
        if release_stamp() != stamp:
            self.observed = None
            return
        if self.active() != active:
            return
        fd = self.lock_fd
        inheritable = os.get_inheritable(fd) if fd is not None else False
        try:
            if fd is not None:
                os.set_inheritable(fd, True)
            os.execve(
                python,
                [str(python), "-I", "-B", "-m", f"plannotator_workstreams.{self.module}", *self.argv],
                daemon_env,
            )
        finally:
            if fd is not None:
                os.set_inheritable(fd, inheritable)


def save(path: Path, data: object) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            temporary = f.name
            json.dump(data, f)
        os.replace(temporary, path)
    except BaseException:
        if temporary is not None:
            with contextlib.suppress(OSError):
                Path(temporary).unlink(missing_ok=True)
        raise


@contextlib.contextmanager
def lock(path: Path, blocking: bool = True) -> Generator[TextIO]:
    with path.open("a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield f


def workstreams_state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return base / "plannotator-workstreams"


def roster_dir(thread: str) -> Path:
    if not THREAD_ID.fullmatch(thread):
        raise ValueError("Supply the Inbox thread ID returned by send_message or read_thread")
    return workstreams_state_dir() / thread


class ProjectJournalMissing(ValueError):
    """The Inbox has no journal for this project root."""


def project_journals(data_dir: str | Path | None = None) -> Iterator[tuple[Path, Path]]:
    if data_dir is None:
        data_dir = subprocess.check_output(["plannotator", "data-dir"], text=True).strip()
    projects = Path(data_dir) / "inbox/projects"
    for p in projects.glob("*/project.json"):
        # Plannotator appends snapshots on rename. A torn tail can split a UTF-8 character.
        # Preserve whole-document reads for older, multiline project files.
        data = p.read_bytes()
        for line in chain((data,), reversed(data.splitlines())):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError, UnicodeDecodeError:
                continue
            if not isinstance(entry, dict) or entry.get("kind", "project") != "project":
                continue
            record = entry.get("record", entry)
            if not isinstance(record, dict) or not isinstance(root := record.get("root"), str) or not root:
                continue
            yield Path(root).resolve(), p.parent / "messages.jsonl"
            break


def journal_for(project: Path, *, data_dir: str | Path | None = None) -> Path:
    project_root = project.resolve()
    for root, journal in project_journals(data_dir):
        if root == project_root:
            return journal
    raise ProjectJournalMissing(f"No Inbox project journal for {project}. Create the thread or use --project DIR.")


def validate_message(message: object, index: int) -> None:
    if isinstance(message, Mapping):
        mid, author, body = message.get("id"), message.get("author"), message.get("body")
        if (
            isinstance(mid, str)
            and THREAD_ID.fullmatch(mid)
            and isinstance(author, Mapping)
            and isinstance(author.get("kind"), str)
            and author["kind"]
            and (body is None or isinstance(body, str))
            and stamp(message.get("created_at")) is not None
        ):
            return
    raise ValueError(f"Invalid Inbox message metadata at append {index}")


def launcher_task_key(thread: str, task: str, host: str) -> str:
    # Keep existing agy retry keys. Other recipients cannot reuse an agy post.
    target = [thread, task] if host == "agy" else [thread, task, host]
    return f"workstream-task/{uuid5(NAMESPACE_URL, json.dumps(target))}"


def launcher_task(message: InboxMessage, thread: str) -> str | None:
    """Identify a launcher task from its unmodified journal record."""
    mid = message.get("id")
    author = message.get("author")
    body = message.get("body")
    if (
        not isinstance(mid, str)
        or mid == thread
        or not THREAD_ID.fullmatch(mid)
        or message.get("reply_to") != thread
        or not isinstance(author, Mapping)
        or author.get("kind") != "agent"
        or any(author.get(field) is not None for field in ("host", "session", "name"))
        or not isinstance(body, str)
        or not body.startswith("To: ")
    ):
        return None
    address, _, task = body.partition("\n\n")
    host = address.removeprefix("To: ")
    if host in HOSTS and task.strip() and message.get("idempotency_key") == launcher_task_key(thread, task, host):
        return task
    return None


def journal_messages(
    journal: Path,
    thread: str | None = None,
    *,
    through: int | None = None,
    strict: bool = False,
    allow_incomplete_tail: bool = False,
) -> Generator[tuple[int, InboxMessage]]:
    """Read complete message appends, optionally bounded by the project cursor."""
    prior = 0
    with journal.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                if strict and not allow_incomplete_tail:
                    raise ValueError("Incomplete Inbox journal append")
                break
            event = json.loads(line)
            if through is not None and event["seq"] > through:
                break
            if strict:
                seq = event["seq"]
                if type(seq) is not int or seq <= prior:
                    raise ValueError("Inbox journal cursors are out of append order")
                prior = seq
            if event["kind"] == "message":
                record = event["record"]
                if strict and (
                    not THREAD_ID.fullmatch(record["id"]) or ("id" in event and event["id"] != record["id"])
                ):
                    raise ValueError("Invalid native message identity")
                if thread is None or record["thread_id"] == thread:
                    yield event["seq"], record
            if through is not None and event["seq"] == through:
                break


def project_history(journal: Path, thread: str | None = None, *, until: str | None = None) -> JournalRows:
    """Use first append order, applying revisions only through the requested cutoff."""
    rows, _ = replay_history(journal_messages(journal, thread), until=until)
    return rows


def replay_history(
    appends: Iterable[tuple[int, InboxMessage]], *, until: str | None = None
) -> tuple[JournalRows, tuple[int, str] | None]:
    """Replay complete appends and retain the last append even if it was an edit."""
    rows: JournalRows = {}
    boundary = None
    for seq, record in appends:
        mid = record["id"]
        first = rows[mid][0] if mid in rows else seq
        rows[mid] = first, record
        boundary = seq, mid
        if mid == until:
            break
    return rows, boundary


class GhostHistoryError(ValueError):
    """A parent and companion cannot be safely combined for export."""


def split_ghost(
    appends: Iterable[tuple[int, InboxMessage]], thread: str, *, until: str | None = None, optional: bool = False
) -> tuple[list[tuple[int, InboxMessage]], JournalRows | None]:
    """Keep all parent appends for evidence. Only a unique companion supplies display rows."""
    main = []
    parent_seen = False
    roots = set()
    # Remember conflicts even when a later root revision restores the original parent.
    invalid = set()
    owners: dict[str, str] = {}
    side = []
    for seq, post in appends:
        mid, tid = post.get("id"), post["thread_id"]
        if not isinstance(tid, str):
            continue
        if isinstance(mid, str):
            owner = owners.setdefault(mid, tid)
            if owner != tid:
                invalid.update((owner, tid))
        if tid == thread:
            main.append((seq, post))
            if mid == thread:
                parent_seen = True
                if post.get("ghost_of"):
                    invalid.add(thread)
        else:
            if mid == tid and post.get("ghost_of") == thread:
                roots.add(tid)
            elif mid == tid or tid not in roots or not isinstance(mid, str) or not THREAD_ID.fullmatch(mid):
                invalid.add(tid)
            if tid in roots and tid not in invalid:
                side.append((seq, post))
        if until is not None and mid == until:
            break
    if not parent_seen or thread in invalid or len(roots) > 1 or roots & invalid:
        if optional:
            if roots and parent_seen:
                print("Warning: ambiguous or conflicting Ghost companion. Showing only main.", file=sys.stderr)
            return main, None
        raise GhostHistoryError("A range export requires a parent thread and at most one unambiguous Ghost companion.")
    if not roots:
        return main, None
    ghost, _ = replay_history(side)
    root = roots.pop()
    if not ghost[root][1].get("body"):
        del ghost[root]
    return main, ghost


def ghost_history(
    appends: Iterable[tuple[int, InboxMessage]], thread: str, *, until: str | None = None, optional: bool = False
) -> tuple[JournalRows, tuple[int, str] | None]:
    """Merge display rows by project sequence without letting side edits replace parent messages."""
    main, ghost = split_ghost(appends, thread, until=until, optional=optional)
    return replay_history(heapq.merge(main, (ghost or {}).values(), key=lambda row: row[0]))


def ghost_summary(report: Mapping[str, Any]) -> str | None:
    count = report.get("ghost_messages")
    if count is None:
        return None
    noun = "message" if count == 1 else "messages"
    return f"ghost: {count} {noun}, informational"


def history_command(args: argparse.Namespace) -> None:
    if args.action == "catch-up" and not args.host:
        usage_error("catch-up requires --host for your bookmark. Use workstream-thread history without a host.")
    project = args.project.expanduser()
    if args.action == "threads" and not project.is_dir():
        raise ValueError(f"Project directory does not exist: {project}")
    journal = journal_for(project.resolve(strict=True))
    combined = False
    if args.action == "history" and args.thread:
        rows, _ = ghost_history(journal_messages(journal), args.thread, until=args.until, optional=True)
        combined = any(post["thread_id"] != args.thread for _, post in rows.values())
    else:
        rows = project_history(journal, args.thread, until=args.until)
    if not args.thread:
        ghosts = {mid for mid, (_, m) in rows.items() if mid == m["thread_id"] and m.get("ghost_of")}
        if ghosts:
            rows = {mid: row for mid, row in rows.items() if row[1]["thread_id"] not in ghosts}
    if args.action == "threads":
        summaries = {}
        for seq, m in rows.values():
            tid = m["thread_id"]
            summary = summaries.setdefault(tid, {"thread": tid, "title": "", "posts": 0})
            if m["id"] == tid:
                summary["title"] = m.get("thread_name") or m.get("subject") or ""
            summary.update(posts=summary["posts"] + 1, last_message=m["id"], cursor=seq)
        for row in sorted(summaries.values(), key=lambda item: item["cursor"], reverse=True):
            print(json.dumps(row, ensure_ascii=False))
        return
    if not args.thread and not args.all:
        raise ValueError("Supply a thread ID, or --all for every thread in this project")
    if args.thread and args.thread not in rows:
        raise ValueError("Thread not found in this project")
    if args.until is not None and (not THREAD_ID.fullmatch(args.until) or args.until not in rows):
        raise ValueError("Unknown --until message ID in the requested history")
    after = None
    if args.after is not None:
        if args.after.isdecimal():
            after = int(args.after)
        elif args.after in rows:
            after = rows[args.after][0]
        elif args.action == "catch-up":
            usage_error("Unknown --after. Use history --after for other ranges.")
        else:
            raise ValueError("Unknown --after message ID in the requested history")
    if args.action == "catch-up":
        from .catchup import catch_up

        sid = session_id(args.host, args.session or os.environ.get(HOSTS[args.host]) or "")
        if args.host == "agy" and args.thread:
            recover_agy_watcher(args.thread, sid, journal)
        catch_up(rows, project.resolve(), args.thread, args.host, sid, after, args.mark_read)
        return
    after = after or 0
    if args.until is not None and after > rows[args.until][0]:
        raise ValueError("--after must not come after --until")
    matching: Iterable[tuple[int, InboxMessage]] = ((seq, m) for seq, m in rows.values() if seq > after)
    if args.tail is not None:
        matching = deque(matching, maxlen=min(args.tail, len(rows)))
    if args.markdown:
        from .chat_markdown import ChatMarkdown

        messages = (message for _, message in islice(matching, args.limit))
        for section in ChatMarkdown().render(rows[args.thread][1], messages):
            print(section)
        return
    for seq, m in islice(matching, args.limit):
        is_ghost = combined and m["thread_id"] != args.thread
        prefix = "source: ghost  " if is_ghost else ""
        if args.json:
            row = {"cursor": seq, "message": m}
            if combined:
                row["source"] = "ghost" if is_ghost else "main"
            print(json.dumps(row, ensure_ascii=False))
        elif args.compact:
            print(prefix + compact_history_row(seq, m))
        else:
            print(prefix + full_history_row(seq, m) + "\n")


def person_audience(message: InboxMessage) -> str:
    """Name a person's recorded addressees. This does not prove delivery or reading."""
    if message["author"].get("kind") != "person":
        return ""
    names = {native: host for host, native in INBOX_HOSTS.items()}
    routes = [message.get("delivery"), *(message.get("tags") or [])]
    hosts = dict.fromkeys(names.get(route["host"], route["host"]) for route in routes if route and route.get("host"))
    return f"To: {', '.join(hosts) or 'unrecorded'}"


def full_history_row(cursor: int, message: InboxMessage) -> str:
    author = message["author"]
    name = author.get("name") or author.get("kind")
    header = f"[{cursor}] {message['thread_id']} / {message['id']}  {message.get('created_at', '')}  {name}"
    if audience := person_audience(message):
        header += f"  {audience}"
    return f"{header}\n{message.get('body') or ''}"


def compact_history_row(cursor: int | str, message: InboxMessage) -> str:
    """Show the first 120 characters of prose after routing and record headers."""
    author = message["author"]
    name = author.get("name") or author.get("kind") or ""
    fields = [message["id"], message.get("created_at") or "", name[:40]]
    raw = message.get("body") or ""
    # A person's own "To:" line is prose. Keep it in the preview and take the addressees from Inbox routing.
    audience = person_audience(message)
    if audience:
        fields.append(audience)
    elif address := ADDRESS_LINE.match(raw):
        fields.append(f"To: {address[1].strip()}")
    reply = message.get("reply_to")
    if isinstance(reply, str) and reply != message.get("thread_id") and THREAD_ID.fullmatch(reply):
        fields.append(f"reply to {reply}")
    content = message_content(raw)
    _, _, _, _, details = record_headers(content)
    preview = " ".join((raw if audience else details or content).split())
    if preview:
        fields.append(preview[:120] + ("…" if len(preview) > 120 else ""))
    # Keep each message on one printable line, including for terminal control characters.
    safe = "  ".join("".join(char if char.isprintable() else " " for char in field[:128]) for field in fields)
    return f"[{cursor}] {safe}"


def transcript(host: str, session: str, override: str | Path | None) -> Path:
    if host == "dsh":
        session = session_id(host, session)
        root = Path(os.environ.get("DSH_HOME") or "~/.dsh").expanduser() / "sessions"
        suffix = (session, "session.v4.jsonl.zstd")
        matches = [Path(override).expanduser()] if override else list(root.glob("*/" + "/".join(suffix)))
        if len(matches) != 1 or not matches[0].is_file() or matches[0].resolve().parts[-2:] != suffix:
            raise ValueError("Pass --log with the current DSH session.v4.jsonl.zstd")
        return matches[0].resolve(strict=True)
    if override:
        path = Path(override).expanduser().resolve(strict=True)
    elif host == "codex":
        home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        matches = []
        db = home / "state_5.sqlite"
        if db.is_file():
            with contextlib.closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                row = conn.execute("SELECT rollout_path FROM threads WHERE id=?", (session,)).fetchone()
                if row and row[0] and Path(row[0]).is_file():
                    matches.append(Path(row[0]))
        if not matches:
            matches = list((home / "sessions").glob(f"*/*/*/*-{session}.jsonl"))
        if len(matches) != 1:
            raise ValueError("Pass --log with the current Codex rollout file")
        path = matches[0]
    elif host == "claude":
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
        matches = list((root / "projects").glob(f"*/{session}.jsonl"))
        if len(matches) != 1:
            raise ValueError("Pass --log with the current Claude transcript")
        path = matches[0]
    else:
        root = Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR", Path.home() / ".gemini/antigravity-cli"))
        path = root / "brain" / session / ".system_generated/logs/transcript.jsonl"
    if not path.is_file() or session not in str(path) or path.suffix != ".jsonl":
        raise ValueError("Need a readable native JSONL transcript with this session ID in its path")
    return path.resolve(strict=True)


def scan(
    journal: Path, state: CursorState, thread: str, initial: bool = False, limit: int | None = 16
) -> list[InboxMessage]:
    """Advance through complete records. A repeated ID updates metadata, not the thread."""
    seen = set(state["seen"])
    posts: list[InboxMessage] = []
    with journal.open("rb") as f:
        st = os.fstat(f.fileno())
        if st.st_ino == state.get("inode") and st.st_size >= state["offset"]:
            f.seek(state["offset"])
        offset = f.tell()
        for line in f:
            if not line.endswith(b"\n"):
                break
            e = json.loads(line)
            offset = f.tell()
            if e.get("kind") != "message":
                continue
            m = e["record"]
            if m["thread_id"] != thread or m["id"] in seen:
                continue
            if m["id"] == thread and m.get("ghost_of"):
                raise ValueError("Subscribe to the main thread. Ghost discussion is read-only.")
            seen.add(m["id"])
            if not initial:
                posts.append(m)
                if len(posts) == limit:
                    break
    state.update(offset=offset, inode=st.st_ino, seen=sorted(seen))
    return posts


ADDRESS_LINE = re.compile(r"To:([^\r\n]*)", re.IGNORECASE)
ADDRESS_ALIASES = {
    "codex": {"codex"},
    "claude": {"claude", "claude code"},
    "agy": {"agy", "antigravity"},
    "dsh": {"dsh"},
}
POST_LINT_RECIPIENTS = {"all", "person"}.union(*ADDRESS_ALIASES.values())
ASK = re.compile(r"(claude|codex|agy|antigravity|dsh)\s*\(([^()]+)\)", re.IGNORECASE)
ADDRESS_CANDIDATE = re.compile(r" {0,3}(?:\*\*)?To(?:\*\*)?[ \t]*:", re.IGNORECASE)
DECISION_LINE = re.compile(
    rf"^(?:{model.DECISION}:|`{model.DECISION}:`|`{model.DECISION}`:)[ \t]+(.+)$",
    re.IGNORECASE,
)
LOCAL_TOPIC = re.compile(r"T[1-9][0-9]*", re.IGNORECASE)
MESSAGE_OR_TOPIC = re.compile(rf"{THREAD_ID.pattern}(?:/{LOCAL_TOPIC.pattern})?")
ANSWER_REFERENCE = re.compile(r"msg_[A-Za-z0-9]+(?:/q-[A-Za-z0-9_-]+)?")
CAPTURE_END = rf"[ \t]+(?:→|⇒|->|=>)[ \t]+({'|'.join(model.CAPTURE_CLASSES)})[ \t]*"
CAPTURE_LINE = re.compile(
    rf"({LOCAL_TOPIC.pattern}):[ \t]+(.+?)[ \t]+[—–-][ \t]+(.+?)" + CAPTURE_END,
    re.IGNORECASE,
)
# Up to three leading spaces are ordinary Markdown. Four begin an indented code example.
CAPTURE_CANDIDATE = re.compile(rf" {{0,3}}{LOCAL_TOPIC.pattern}:[ \t]+\S.*?" + CAPTURE_END, re.IGNORECASE)
CAPTURE_SLOT = re.compile(rf"{LOCAL_TOPIC.pattern}:", re.IGNORECASE)
CAPTURE_ARROW = re.compile(r"(?<=[ \t])(?:→|⇒|->|=>)(?=[ \t])")
CAPTURE_LINT_SLOT = re.compile(r"T[0-9]+[: \t]", re.IGNORECASE)
CAPTURE_CLASS_TAIL = re.compile(
    rf"[ \t](?:→|⇒|->|=>)[ \t]+(?:{'|'.join(model.CAPTURE_CLASSES)})$",
    re.IGNORECASE,
)
CAPTURE_LINT_FORM = re.compile(r"[ \t][—–-][ \t].*?(?:→|⇒|->|=>)")
CAPTURE_SEPARATOR = re.compile(r"(?<=[ \t])[—–-](?=[ \t])")
CAPTURE_ARROW_SYMBOL = re.compile(r"→|⇒|->|=>")
# Lint runs before send. Cap the scan and keep backtracking regexes on short lines.
POST_LINT_BODY_LIMIT = 8192
POST_LINT_LINE_LIMIT = 512
NATIVE_CARD_START = re.compile(rf" {{0,3}}:::[ \t]*(?:question|{'|'.join(sorted(model.OPERATIONAL_CARDS))})\b")
DELEGATION_DIAGNOSTICS = {
    "format": "Use Delegation: leaf=<leaf> model=<model> or tier=<tier>, followed by ; reason=<reason>.",
    "structured fields": "Use one set of valid key=value fields in each Delegation record.",
    "child path": "Put the native child ID without slashes in the Delegation child= field.",
    "leaf": (
        f"Name the routing leaf with leaf= using one of {', '.join(leaf.title() for leaf in LEAVES)}. "
        "Put the child's role in reason=."
    ),
    "settings": "Give a usable model= or Antigravity tier= in the Delegation record.",
    "effort": f"Set the Delegation effort= to one of {', '.join(EFFORTS)}.",
    "reason": "End the Delegation record with ; reason= followed by the routing reason.",
}
LINK_HEADER_START = re.compile(rf"({'|'.join(model.LINK_MARKERS)}):", re.IGNORECASE)
RECORD_HEADER = re.compile(LINK_HEADER_START.pattern + r"[ \t]+(.+)", re.IGNORECASE)
HISTORICAL_HEADER = re.compile(rf"({'|'.join(HISTORICAL_LINK_MARKERS)}):[ \t]+(.+)", re.IGNORECASE)
ROUND_OWNER = rf"(?:(?:codex|claude|agy)/[0-9a-f]{{8}}(?:-[0-9a-f]{{4}}){{3}}-[0-9a-f]{{12}}|dsh/{DSH_SESSION.pattern})"
ROUND_HEADER = re.compile(rf"(Piece round|Synthesis):[ \t]+({ROUND_OWNER}(?:,[ \t]*{ROUND_OWNER})*)", re.IGNORECASE)
SHIPPED_SUMMARY = re.compile(rf"{model.SHIPPED}:[ \t]+\S", re.IGNORECASE)
REVIEW_CLAIM = re.compile(r"\b(?:independent(?:ly)?|same-family|fresh child) review(?:ed)?\b", re.IGNORECASE)
PROCESS_REVIEW = re.compile(r"(?:process|both)\b", re.IGNORECASE)
AUDIT_CHILD = re.compile(
    r"\bchild=\w+|(?<!not )\b(?:by|via|used|commissioned|dispatched) (?:a |the )?(?:(?:fresh|read-only|audit) )*child\b"
    r"|(?:^|[—–:] )(?:a |the )?"
    r"(?:fresh (?:read-only )?(?:audit )?child|(?:(?:process[- ])?audit )?child (?:auditor|audited|found|reported))\b",
    re.IGNORECASE,
)
POST_CHECKPOINT = re.compile(
    r"(?:- )?(?P<bold>\*\*)?(Pieces|Not included|Review|Review skipped|Delegation skipped|Sources|Relay skipped):"
    r"(?(bold)\*\*)[ \t]*(.*)",
    re.IGNORECASE,
)
PARTIAL_SUMMARY = re.compile(rf"{model.PARTIAL}:[ \t]+\S", re.IGNORECASE)
DROPPED_LINT = re.compile(r"dropped:[ \t]+(.+)", re.IGNORECASE)
INLINE_DELIVERY_LINT = re.compile(r" \((ref|reach):\s*([^()]+)\)\s*$", re.IGNORECASE)
ASK_LINT = re.compile(r"(?:^|(?<=[),]))[ \t]*([^(),\s][^(),]*)\(([^()]+)\)")
HISTORICAL_OUTCOME_PREFIX = tuple(f"{marker.lower()}:" for marker in HISTORICAL_OUTCOME_MARKERS)
RETIRED_RECORD = re.compile(
    rf"({'|'.join((*HISTORICAL_LINK_MARKERS, *HISTORICAL_OUTCOME_MARKERS, 'reopened', 'Withdrawn'))}):[ \t]+\S",
    re.IGNORECASE,
)
CHECK_LINE = re.compile(
    rf"(?:{'|'.join(HISTORICAL_OUTCOME_MARKERS)}):[ \t]+({'|'.join(HISTORICAL_OUTCOMES)})"
    r"(?:[ \t]+[—–-][ \t]+(\S.*))?",
    re.IGNORECASE,
)
WITHDRAW_LINE = re.compile(r"Withdrawn:[ \t]+(\S.*)", re.IGNORECASE)
METADATA_LINE = re.compile(
    rf"^(?:- )?(?:\*\*)?({'|'.join((*model.AGREEMENT_FIELDS, *HISTORICAL_AGREEMENT_FIELDS, 'Ref', 'Reach'))}):"
    r"(?:\*\*)?(?:[ \t]+(.*))?$",
    re.IGNORECASE,
)
CLOSE_LINE = re.compile(r"closed:[ \t]+(.+)", re.IGNORECASE)
REOPEN_LINE = re.compile(r"reopened:[ \t]+(\S.*)", re.IGNORECASE)
AIM_LINE = re.compile(r"Aim:[ \t]+(\S.*)", re.IGNORECASE)
CRITERION_BULLET = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\S")
HOST_LABEL = re.compile(rf"^\*\*({'|'.join(HOSTS)}):\*\*(?:[ \t]+|\r?\n|$)")


@dataclass
class Topic:
    key: str
    title: str
    need: str
    process: str
    activity: str
    visible: bool
    exploring: bool = False
    revision: str = ""
    closure: str = ""
    reopening: str = ""
    sources: dict[str, InboxMessage] = field(default_factory=dict)
    questions: list[DecisionEntry] = field(default_factory=list)
    revisions: list[str] = field(default_factory=list)
    pending_questions: list[DecisionEntry] = field(default_factory=list)
    closure_source: str = ""


@dataclass(frozen=True)
class Agreement:
    revision: str
    status: str
    no_delivery: bool = False
    withdrawal: str = ""


@dataclass(frozen=True)
class Delivery:
    source: InboxMessage
    body: str
    attested: bool
    reference: str = ""
    reach: str = ""
    reference_from_prose: bool = False
    partial: bool = False
    late: bool = False


@dataclass(frozen=True)
class OutcomeCheck:
    """Historical measurement evidence kept addressable by its source."""

    source: InboxMessage
    outcome: str
    evidence: str
    late: bool = False


@dataclass(frozen=True)
class Aim:
    message_id: str
    text: str
    review_date: str = ""
    predecessor: str = ""


@dataclass(frozen=True)
class DecisionEntry:
    message_id: str
    date: str
    author: str
    title: str
    stage: str
    details: str = ""
    outcome: str = ""
    question_key: str = ""
    replaced_by: str = ""
    question: model.InboxQuestion | None = None
    deliveries: tuple[Delivery, ...] = ()
    topic: Topic | None = None
    stage_detail: str = ""
    activity: str = ""
    agreement: Agreement | None = None
    checks: tuple[OutcomeCheck, ...] = ()
    withdrawal_source: str = ""
    ordinal: int = 0
    related: tuple[str, ...] = ()

    @property
    def status(self) -> str:
        return f"{self.stage} ({self.stage_detail})" if self.stage_detail else self.stage


class DecisionEntries(list[DecisionEntry]):
    def __init__(
        self,
        entries: Iterable[DecisionEntry],
        unparsed_captures: Iterable[str],
        unlinked_questions: Iterable[DecisionEntry] = (),
        record_warnings: Iterable[tuple[str, str]] = (),
        aim: Aim | None = None,
    ) -> None:
        super().__init__(entries)
        self.unparsed_captures = tuple(unparsed_captures)
        self.unlinked_questions = tuple(unlinked_questions)
        self.record_warnings = tuple(record_warnings)
        self.aim = aim
        self.revisions: dict[str, DecisionEntry] = {}
        self.after_close: dict[str, set[str]] = {}
        self.late_measurements: dict[str, str] = {}


def address_recipients(raw: str) -> frozenset[str]:
    """Parse the contents of a To header, rejecting the entire list on invalid input."""
    recipients = frozenset(token.strip().removeprefix("@").casefold() for token in raw.split(","))
    return recipients if recipients <= POST_LINT_RECIPIENTS else frozenset()


def message_content(body: str, *, host_label: re.Pattern[str] = HOST_LABEL) -> str:
    if ADDRESS_LINE.match(body):
        body = body.partition("\n")[2]
    # Old ordinary posts and exact piece receipts carry an explicit sender label.
    return host_label.sub("", body.lstrip("\r\n"), count=1).lstrip("\r\n")


def record_headers(
    body: str,
    *,
    historical: bool = True,
    contiguous: bool = False,
    link_diagnostics: list[str] | None = None,
) -> tuple[dict[str, str | list[str]], str, str, str, str]:
    """Read leading headers, including retired markers when replaying saved records."""
    headers: dict[str, str | list[str]] = {}
    outcome = closure = reopening = ""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        line = HOST_LABEL.sub("", line, count=1)
        if not line.strip():
            if contiguous:
                break
            continue
        if ADDRESS_LINE.fullmatch(line):
            # Retain records below historical addresses, even when today's routing would reject them.
            continue
        if match := RECORD_HEADER.fullmatch(line) or (historical and HISTORICAL_HEADER.fullmatch(line)):
            name, value = match.groups()
            refs = [part.strip().strip("`") for part in value.split(",")]
            # RECORD_HEADER matches link markers, each of which stores a list of references.
            refs_for_header = cast("list[str]", headers.setdefault(name.lower(), []))
            grammar = ANSWER_REFERENCE if name.lower() == "applies" else MESSAGE_OR_TOPIC
            if all(grammar.fullmatch(ref) or (name.lower() == "topic" and LOCAL_TOPIC.fullmatch(ref)) for ref in refs):
                refs_for_header.extend(refs)
            elif link_diagnostics is not None and name.lower() != "supersedes":
                name = name.capitalize()
                link_diagnostics.append(f"Use canonical references in {name}: {model.LINK_MARKERS[name]}")
        elif match := ROUND_HEADER.fullmatch(line.rstrip()):
            cast("list[str]", headers.setdefault(match[1].lower(), [])).append(match[2])
        elif match := DECISION_LINE.fullmatch(line.rstrip()):
            outcome = match[1]
        elif match := CLOSE_LINE.fullmatch(line):
            closure = match[1]
        elif historical and (match := REOPEN_LINE.fullmatch(line)):
            reopening = match[1].strip()
        elif "aim" not in headers and (match := AIM_LINE.fullmatch(line.rstrip())):
            headers["aim"] = match[1].strip()
        else:
            if (
                link_diagnostics is not None
                and (match := LINK_HEADER_START.match(line))
                and match[1].lower() != "supersedes"
            ):
                name = match[1].capitalize()
                link_diagnostics.append(f"Use canonical references in {name}: {model.LINK_MARKERS[name]}")
                continue
            lines[i] = line
            break
    else:
        return headers, outcome, closure, reopening, ""
    return headers, outcome, closure, reopening, "\n".join(lines[i:]).rstrip()


def unfenced_lines(body: str, *, skip_cards: bool = False) -> Iterator[str | None]:
    """Yield unfenced text and use None for fences and skipped card content."""
    fence = None
    card = False
    for line in body.splitlines():
        if marker := re.match(r"^ {0,3}([`]{3,}|~{3,})(.*)$", line):
            delimiter, rest = marker.groups()
            if fence is None:
                fence = delimiter
            elif delimiter.startswith(fence) and not rest.strip():
                fence = None
            yield None
        elif fence is not None:
            yield None
        elif skip_cards and (card or NATIVE_CARD_START.match(line)):
            card = line.strip() != ":::"
            yield None
        else:
            yield line


def question_missing_choices(body: str) -> bool:
    """Find choice-like content in a picker card with no selectable entries."""
    in_card = picker = has_choice = expects_choices = False
    for line in unfenced_lines(body):
        if line is None:
            continue
        if not in_card:
            if NATIVE_CARD_START.match(line):
                in_card = True
                picker = bool(re.fullmatch(r" {0,3}:::[ \t]*question(?:-multi)?[ \t]*", line))
                has_choice = expects_choices = False
        elif line.strip() == ":::":
            if picker and expects_choices and not has_choice:
                return True
            in_card = False
        elif picker:
            has_choice |= bool(re.match(r" {0,3}- \[[ xX]\][ \t]+\S", line))
            expects_choices |= bool(re.match(r" {0,3}(?:Recommended:|-[ \t]+\S)", line))
    return False


def stamp_delegation_pins(body: str, *, table_pin: str | None = None) -> str:
    """Persist the policy revision in canonical post records that omit it."""
    if HOST_LABEL.match(body.lstrip("\r\n")):
        return body
    pin = TABLE_PIN if table_pin is None else table_pin
    lines = []
    for original, visible in zip(body.splitlines(keepends=True), unfenced_lines(body, skip_cards=True), strict=True):
        record = parse_delegation(visible) if visible else None
        if record and record.canonical and "route-table" not in record.fields:
            prefix, separator, rationale = original.partition(";")
            fields = prefix.rstrip()
            original = f"{fields} route-table={pin}{prefix[len(fields) :]}{separator}{rationale}"
        lines.append(original)
    return "".join(lines)


def record_metadata(body: str) -> dict[str, str]:
    """Read top-level metadata, leaving quoted and fenced examples as prose."""
    fields = {}
    blank_criterion = False
    for line in unfenced_lines(body):
        if line is None:
            blank_criterion = False
        elif match := METADATA_LINE.fullmatch(line.rstrip()):
            name = match[1].lower()
            value = (match[2] or "").strip()
            blank_criterion = name == "working if" and name not in fields and not value
            fields.setdefault(name, value)
        elif blank_criterion and CRITERION_BULLET.match(line):
            # A historical empty-field warning does not apply to a bulleted criterion.
            fields["working if"] = line.strip()
            blank_criterion = False
        elif blank_criterion and not line.strip():
            continue
        elif match := LEGACY_DELIVERY.match(line):
            blank_criterion = False
            fields.setdefault("legacy ref", f"commit {match[1]}")
            if "local commit" in match[0].lower():
                fields.setdefault("legacy reach", "local")
            elif re.search(r"\b(?:on|remote) [\x60]*main\b", match[2], re.IGNORECASE):
                fields.setdefault("legacy reach", "main")
        else:
            blank_criterion = False
    return fields


def lint_capture_shape(line: str, candidate: str, capture_block: bool) -> tuple[bool, bool]:
    """Recognize long captures without backtracking over the title and need."""
    slot = CAPTURE_LINT_SLOT.match(candidate)
    tail = CAPTURE_CLASS_TAIL.search(candidate) if slot else None
    canonical_slot = CAPTURE_SLOT.match(candidate)
    capture_like = tail or (capture_block and canonical_slot)
    if len(line) <= POST_LINT_LINE_LIMIT:
        capture = tail and CAPTURE_LINE.fullmatch(line)
        return bool(capture), bool(capture_like or (slot and CAPTURE_LINT_FORM.search(candidate)))
    separator = CAPTURE_SEPARATOR.search(candidate) if slot else None
    capture = False
    if tail and canonical_slot and candidate == line and candidate[canonical_slot.end()] in " \t":
        # Between the slot, separator, and arrow there must be two whitespace
        # delimiters and a nonempty field, as in CAPTURE_LINE.
        capture = CAPTURE_SEPARATOR.search(candidate, canonical_slot.end() + 3, tail.start() - 1) is not None
    return capture, bool(capture_like or (separator and CAPTURE_ARROW_SYMBOL.search(candidate, separator.end() + 1)))


def delegation_diagnostics(line: str, host: str | None = None) -> Iterator[str]:
    if len(line) <= POST_LINT_LINE_LIMIT and (record := parse_delegation(line)) and not record.skipped:
        yield from (DELEGATION_DIAGNOSTICS[missing] for missing in record.missing)
        model_name = record.fields.get("model", "")
        if (host == "dsh" or model_name == DSH_MODEL) and (
            host not in (None, "dsh")
            or model_name != DSH_MODEL
            or "effort" in record.fields
            or record.fields.get("leaf", "").casefold() not in ("mechanical", "bounded")
        ):
            yield "DSH delegation requires Mechanical or Bounded with model=luminal/deepseek-slow and no effort."
        child = record.fields.get("child")
        if child == HOST_REDACTED_CHILD:
            if host not in (None, "claude"):
                yield "Only a Claude Code dispatch may use Delegation child=host-redacted."
            return
        if not record.canonical or not child:
            return
        claude = host == "claude" or (
            host is None and (model_name in CLAUDE_ALIASES or model_name.startswith("claude-"))
        )
        if claude:
            from .native_usage import CLAUDE_AGENT

            if CLAUDE_AGENT.fullmatch(child):
                return
        try:
            native_id = UUID(child)
            if claude or str(native_id) == child:
                return
        except ValueError:
            pass
        if claude:
            yield "Use the native Claude agent ID in Delegation child= instead of a task nickname."
        else:
            yield "Use the exact native child UUID in Delegation child= instead of a task nickname."


def post_lint(
    body: str,
    *,
    delegation_only: bool = False,
    host: str | None = None,
    context: tuple[Path, str] | None = None,
    advisories: list[str] | None = None,
) -> list[str]:
    """Advise on explicit record syntax in a post after its host label is applied."""
    from .handoffs import ACTIONS as HANDOFF_ACTIONS
    from .handoffs import MARKER as HANDOFF_MARKER
    from .handoffs import MARKER_START as HANDOFF_MARKER_START
    from .handoffs import handoff_result

    if len(body) > POST_LINT_BODY_LIMIT:
        return []
    diagnostics = []
    first = body.partition("\n")[0].removesuffix("\r")
    address = ADDRESS_LINE.fullmatch(first)
    addressed = address_recipients(address[1]) if address else frozenset()
    if not delegation_only and ADDRESS_CANDIDATE.match(first) and not addressed:
        diagnostics.append("To must name comma-separated Workstreams hosts, person, or all on the first line.")

    attributed = body.partition("\n")[2] if ADDRESS_LINE.match(body) else body
    if host is None and (label := HOST_LABEL.match(attributed.lstrip("\r\n"))):
        host = label[1]
    content = message_content(body)
    if HOST_LABEL.match(content):
        # Keep the text attributed to a second host opaque to lint.
        return diagnostics
    headers, outcome, closure, _, details = record_headers(
        content, historical=False, link_diagnostics=None if delegation_only else diagnostics
    )
    if delegation_only:
        return list(
            dict.fromkeys(
                diagnostic
                for line in unfenced_lines(details, skip_cards=True)
                if line is not None
                for diagnostic in delegation_diagnostics(line.rstrip(), host)
            )
        )

    from .workstream_health import CLOSEOUT

    if question_missing_choices(content):
        diagnostics.append("Use - [ ] before each choice in a question card so the Inbox renders selectable options.")

    content_lines = unfenced_lines(content, skip_cards=True)
    if content == body:
        next(content_lines, None)  # The first line was checked above.
    if any(line and ADDRESS_CANDIDATE.match(line) for line in content_lines):
        diagnostics.append("Put To on the first line, before the host label.")

    leading, decision, _, _, leading_details = record_headers(content, historical=False, contiguous=True)
    for line in leading_details.splitlines():
        candidate = line.lstrip(" ")
        if len(line) - len(candidate) > 3:
            break
        if retired := RETIRED_RECORD.match(candidate):
            diagnostics.append(f"{retired[1]} is a historical marker. Record the context in prose.")
        elif DROPPED_LINT.fullmatch(candidate):
            diagnostics.append("Use closed instead of the legacy dropped marker.")
        elif metadata := METADATA_LINE.fullmatch(candidate):
            field = metadata[1].casefold()
            if field == "review-after" and "aim" in leading:
                diagnostics.append("Use Review date for an aim revision.")
            elif field == "delivery" and decision:
                diagnostics.append("Use Implementation instead of the legacy Delivery field.")
            elif field == "implementation" or (field == "review date" and "aim" in leading):
                continue
            elif decision and field not in ("ref", "reach"):
                diagnostics.append(f"{metadata[1]} is a historical decision field. Record the context in prose.")
            else:
                break
        else:
            break

    if closure and not headers.get("resolves"):
        diagnostics.append("Add a valid leading Resolves header to a closed record.")
    opening = capture_block = delivery_block = True
    saw_ask = misplaced_ask = all_finished = False
    saw_capture = audit_child = False
    delivered_handoff = ""
    piece_round = "piece round" in headers
    shipped = partial = ""
    checkpoints: dict[str, list[str]] = {}
    for index, line in enumerate(unfenced_lines(details, skip_cards=True)):
        if line is None:
            opening = capture_block = delivery_block = False
            continue
        if not line.strip():
            continue
        line = line.rstrip()
        candidate = line.lstrip(" ")
        if len(line) - len(candidate) > 3:
            opening = capture_block = delivery_block = False
            continue

        bounded = len(line) <= POST_LINT_LINE_LIMIT
        if bounded:
            if checkpoint := POST_CHECKPOINT.fullmatch(line):
                _, name, value = checkpoint.groups()
                checkpoints.setdefault(name.casefold(), []).append(value)
            elif (
                delivered_handoff
                and not candidate.startswith(">")
                and ("process" in re.split("[-_]", delivered_handoff) or "process audit" in line.casefold())
                and AUDIT_CHILD.search(line)
            ):
                audit_child = True
            if not all_finished and (closeout := CLOSEOUT.fullmatch(line)):
                all_finished = closeout[1] in ("", ".", "!")
        capture, capture_like = lint_capture_shape(line, candidate, capture_block)
        saw_capture |= capture
        if capture_like and not capture:
            diagnostics.append("Use an unindented Tn capture in the form Tn: Title — Need → CLASS.")
        elif capture and not capture_block:
            diagnostics.append("Put Tn captures in the leading block before prose.")
        if not capture:
            capture_block = False
        handoff = HANDOFF_MARKER.fullmatch(candidate)
        if handoff:
            if index or candidate != line:
                diagnostics.append("Put Handoff after link headers such as Topic and before Ref, Reach or prose.")
            else:
                identifier, action, detail = handoff.groups()
                if handoff_result(action, detail, details.partition("\n")[2]) is None:
                    diagnostics.append(
                        "Name the promised result on the Handoff accept line."
                        if action == "accept"
                        else "Put the result on the next line after Handoff deliver."
                    )
                elif action == "deliver":
                    delivered_handoff = identifier.casefold()
        elif HANDOFF_MARKER_START.match(candidate):
            diagnostics.append(f"Use one of these Handoff verbs: {', '.join(HANDOFF_ACTIONS)}.")
        if header := RECORD_HEADER.fullmatch(line):
            name = header[1].lower()
            if name in ("topic", "resolves", "implements"):
                diagnostics.append(f"Put {name.title()} in the leading header block before the body.")
        if header := ROUND_HEADER.fullmatch(candidate):
            piece_round |= header[1].casefold() == "piece round"
            diagnostics.append(f"Put {header[1]} in the leading header block before the body.")
        diagnostics.extend(delegation_diagnostics(line, host))
        shipped_marker = SHIPPED_SUMMARY.match(line)
        partial_marker = PARTIAL_SUMMARY.match(line)
        metadata = METADATA_LINE.fullmatch(line)
        if metadata:
            field = metadata[1].casefold()
            current_field = field in ("ref", "reach", "implementation") or (field == "review date" and "aim" in headers)
            if not current_field:
                metadata = None
        if bounded and delivery_block and (shipped_marker or partial_marker) and INLINE_DELIVERY_LINT.search(line):
            diagnostics.append("Use separate Ref and Reach fields instead of inline delivery metadata.")
        if headers.get("implements") and LEGACY_DELIVERY.match(line):
            diagnostics.append("Use Shipped with explicit Ref and Reach for delivery evidence.")
        if shipped_marker and not shipped:
            shipped = line
        if delivery_block and partial_marker and not partial:
            partial = line
        if not (shipped_marker or partial_marker or (metadata and metadata[1].lower() in ("ref", "reach"))):
            delivery_block = False
        if candidate.startswith("Asks: "):
            placed = opening and candidate == line
            misplaced_ask |= not placed
            saw_ask = True
            value = candidate.removeprefix("Asks: ")
            if not ASK_LINT.sub("", value).strip(" ,\t"):
                for recipient in dict.fromkeys(match[1].strip().casefold() for match in ASK_LINT.finditer(value)):
                    for canonical, aliases in ADDRESS_ALIASES.items():
                        if recipient in aliases:
                            if canonical != recipient:
                                diagnostics.append(f"Use {canonical} instead of {recipient} in Asks.")
                            if placed and canonical != host and "all" not in addressed and not aliases & addressed:
                                diagnostics.append(
                                    f"Add {canonical} to the first-line To header to notify the host named in Asks."
                                )
                            break
        elif (
            capture
            or handoff
            or shipped_marker
            or partial_marker
            or metadata
            or ((opening or saw_ask) and not record_headers(line, historical=False)[-1])
        ):
            misplaced_ask |= saw_ask
        else:
            opening = False

    if misplaced_ask:
        diagnostics.append("Put Asks after leading structured fields and before prose.")
    if outcome and "pieces" in checkpoints and "not included" not in checkpoints:
        diagnostics.append("Add a Not included: cut list to a decision with Pieces.")
    hints = diagnostics if advisories is None else advisories
    if saw_capture and piece_round:
        captured_slots = {slot for slot, _, _, _ in leading_captures(details)[0]}
        topic_refs = headers.get("topic", ())
        valid_same_message = (
            isinstance(topic_refs, list)
            and len(topic_refs) == 1
            and LOCAL_TOPIC.fullmatch(topic_refs[0]) is not None
            and topic_refs[0].upper() in captured_slots
        )
        if not valid_same_message:
            hints.append(
                "Link a same-message Piece round Driver with a single leading Topic: Tn matching the captured slot."
            )
    reviews = checkpoints.get("review", [])
    process_reviews = [review for review in reviews if PROCESS_REVIEW.match(review)]
    if (
        all_finished
        and process_reviews
        and not any(checkpoints.get("relay skipped", []))
        and not any(
            THREAD_ID.fullmatch(ref.strip().strip("`"))
            for sources in checkpoints.get("sources", [])
            for ref in sources.split(",")
        )
    ):
        diagnostics.append("Cite the process relay under Sources: or record Relay skipped: before all finished.")
    summary = shipped or partial
    if summary or delivered_handoff:
        audit_child |= any(AUDIT_CHILD.search(review) for review in process_reviews)
    # Malformed dispatch lines already receive specific diagnostics. Honor explicit skips.
    if audit_child and not any(parse_delegation(line) for line in unfenced_lines(details, skip_cards=True) if line):
        hints.append("Add a canonical Delegation: line for the process audit child if not already recorded.")
    fields = record_metadata(details)
    if len(summary) <= POST_LINT_LINE_LIMIT and (inline := INLINE_DELIVERY_LINT.search(summary)):
        for part in (inline[1] + ":" + inline[2]).split(","):
            name, _, value = part.partition(":")
            name = name.strip().lower()
            if name in ("ref", "reach"):
                fields.setdefault(name, value.strip())
    if "reach" in fields and fields["reach"].lower() not in model.DELIVERY_REACHES:
        diagnostics.append("Reach must be local, branch, main, or released.")
    if partial and not headers.get("implements"):
        diagnostics.append("Add a valid leading Implements header to a Partial report.")
    if partial and not shipped and fields.get("ref") and "reach" not in fields:
        hints.append("Add a Reach to a Partial report with a Ref.")
    if shipped:
        candidate_reviews = [review for review in reviews if re.match(r"(?:code|candidate)\b", review, re.IGNORECASE)]
        claims_independence = len(shipped) <= POST_LINT_LINE_LIMIT and REVIEW_CLAIM.search(shipped)
        if (
            (claims_independence or candidate_reviews)
            and not any(THREAD_ID.search(review) for review in candidate_reviews)
            and (claims_independence or not any(checkpoints.get("delegation skipped", [])))
        ):
            diagnostics.append("Cite the final candidate review in Review: code or qualify the review skip.")
        if not headers.get("implements"):
            diagnostics.append("Add a valid leading Implements header to a Shipped report.")
        if not fields.get("ref"):
            diagnostics.append("Add a Ref to a Shipped report.")
        if "reach" not in fields:
            diagnostics.append("Add a Reach to a Shipped report.")
        if partial:
            diagnostics.append("Use only one of Shipped and Partial in a report.")
    if context:
        implements = headers.get("implements", ()) if summary else ()
        links = set(headers.get("topic", ())) if details or outcome or closure else set()
        if outcome or closure:
            links.update(headers.get("resolves", ()))
        links.update(implements)
        contextual_post_lint(*context, implements, links, headers.get("applies", ()), diagnostics, hints)
    return list(dict.fromkeys(diagnostics))


def lint_journal(thread: str, project: Path | None) -> Path:
    """Prefer verified registrations, then look for a unique local main thread."""
    from .handoffs import registrations

    if project is not None:
        selected = project.expanduser().resolve(strict=True)
        candidates = [{journal for root, journal in project_journals() if root == selected}]
    else:
        journals = {journal.resolve(): root for root, journal in project_journals()}
        # Verify only hinted journals instead of rereading the roster for every Inbox project.
        hints = set()
        for file in roster_dir(thread).glob("*/*/registration.json"):
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                hints.add(Path(json.loads(file.read_text())["journal"]).resolve())
        registered = {path for path in hints & journals.keys() if registrations(thread, path, project=journals[path])}
        candidates = [registered, journals.keys() - registered]

    for paths in candidates:
        match = None
        for path in paths:
            try:
                roots = [msg for _, msg in journal_messages(path, thread) if msg["id"] == thread]
            except FileNotFoundError:
                continue
            except PermissionError as exc:
                if project is not None:
                    raise
                raise ValueError(f"{exc}. Limit the search to your project with --project DIR.") from None
            except KeyError, TypeError, ValueError:
                raise ValueError("Invalid Inbox journal. Select a project with --project DIR.") from None
            if not roots or any(msg.get("ghost_of") for msg in roots):
                continue
            if match is not None:
                if project is not None:
                    raise ValueError("Multiple Inbox journals contain this thread for the selected --project.")
                raise ValueError("Multiple Inbox projects contain this thread. Select one with --project DIR.")
            match = path
        if match is not None:
            return match
    raise ValueError("Main thread not found. Check the thread ID and project.")


def contextual_post_lint(
    journal: Path,
    thread: str,
    implements: Iterable[str],
    links: set[str],
    applies: Iterable[str],
    diagnostics: list[str],
    hints: list[str],
) -> None:
    """Check draft references against the same topic projection as status."""
    from .question_archive import archived_questions

    slots = {ref for ref in implements if "/" in ref}
    cards = {ref for ref in applies if "/q-" in ref} if links else set()
    if not slots and not cards:
        return
    try:
        rows = project_history(journal, thread)
        if thread not in rows:
            return
        posts = [post for _, post in rows.values()]
        if (
            cards
            and (questions := archived_questions(journal, thread, None, expected_posts=posts, references=cards))
            is not None
        ):
            posts = [post | {"questions": questions.get(post["id"], [])} for post in posts]
        entries = decision_entries({"messages": posts})
    except OSError, ValueError, AttributeError, KeyError, TypeError:
        return  # Unavailable contextual evidence never blocks a post.

    topics = {entry.topic.key: entry.topic for entry in entries if entry.topic is not None}
    for slot in sorted(slots):
        if (
            (topic := topics.get(slot)) is not None
            and (revision := entries.revisions.get(topic.revision)) is not None
            and revision.stage not in ("Superseded", "Withdrawn")
        ):
            diagnostics.append(f"Implements cites {slot}. Use the recorded decision ID {topic.revision}.")
    scopes = {topic.key for topic in topics.values() if topic.key in links or topic.revision in links}
    if scopes and cards:
        for topic in topics.values():
            if topic.key in scopes:
                continue
            for question in topic.questions:
                card_id = f"{question.message_id}/{question.question_key}"
                if card_id in cards:
                    hints.append(
                        f"Applies cites {card_id}, which belongs to {topic.key}. Include {topic.key} in Topic."
                    )


def warn_piece_lint(body: str) -> None:
    # Keep blind piece delivery available even if lint or stderr fails.
    with contextlib.suppress(Exception):
        stderr = sys.stderr
        if stderr is not None and not stderr.closed:
            for diagnostic in post_lint(body, delegation_only=True):
                print(f"workstream-thread piece: {diagnostic}", file=stderr)


def question_entry(message: InboxMessage, name: str, question: model.InboxQuestion) -> DecisionEntry:
    state = question["state"]
    stage, stage_detail, _ = model.QUESTION_STATES.get(state, model.UNKNOWN_QUESTION_STATE)
    if stage == model.UNKNOWN_QUESTION_STATE[0]:
        stage_detail = state
    details = []
    outcome = ""
    if state == "sent" and (answer := question.get("answer")):
        choices = ", ".join(answer.get("selected") or [])
        outcome = answer.get("other") or choices or answer.get("text") or ""
        if outcome:
            details.append(outcome)
        if answer.get("note"):
            details.append(f"**Note**  {answer['note']}")
    elif state == "answered_in_reply":
        outcome = (question.get("answered_in_reply") or {}).get("quote") or ""
        if outcome:
            details.append(outcome)
    return DecisionEntry(
        message["id"],
        message["created_at"],
        name,
        " ".join(question["prompt"].split()),
        stage,
        "\n\n".join(details),
        outcome=outcome,
        question_key=question["key"],
        question=question,
        stage_detail=stage_detail,
    )


def leading_captures(details: str) -> tuple[list[tuple[str, str, str, str]], set[str], bool]:
    """Return valid leading captures with the rejected slots and misplaced-record evidence."""
    records = []
    unparsed = set()
    lines = unfenced_lines(details)
    for line in lines:
        if line is not None and not line.strip():
            continue
        if match := CAPTURE_LINE.fullmatch(line or ""):
            slot, title, need, process = match.groups()
            # Capture patterns require a nonempty line.
            title, need = legacy_capture_fields(title, line[match.end(2) : match.start(3)], need)  # ty: ignore[not-subscriptable]
            records.append((slot.upper(), title, need, process.upper()))
        elif slot_match := CAPTURE_SLOT.match(line or ""):
            if CAPTURE_ARROW.search(line):  # ty: ignore[no-matching-overload]
                unparsed.add(slot_match[0][:-1].upper())
        else:
            misplaced = any(CAPTURE_CANDIDATE.fullmatch(candidate or "") for candidate in chain((line,), lines))
            return records, unparsed, misplaced
    return records, unparsed, False


def reserve_ordinals(ordinals: dict[str, int], mid: str, slots: Iterable[str], outcome: str) -> None:
    # The persisted Tn slot orders captures in one append, independent of line order.
    for slot in sorted(set(slots), key=lambda slot: (len(slot), slot)):
        ordinals.setdefault(f"{mid}/{slot}", len(ordinals) + 1)
    if outcome:
        ordinals.setdefault(mid, len(ordinals) + 1)


def capture_ordinals(messages: Iterable[InboxMessage]) -> dict[str, int]:
    """Keep ordinals reserved even when an edit changes a previous message's slots."""
    ordinals = {}
    for message in messages:
        if message["author"]["kind"] != model.AGENT_KIND:
            continue
        headers, outcome, _, _, details = record_headers(message.get("body") or "")
        captures_new_topics = "topic" not in headers or any(LOCAL_TOPIC.fullmatch(key) for key in headers["topic"])
        records = leading_captures(details)[0] if captures_new_topics else ()
        reserve_ordinals(ordinals, message["id"], (slot for slot, _, _, _ in records), outcome)
    return ordinals


def decision_entries(thread: InboxThread, *, ordinals: dict[str, int] | None = None) -> DecisionEntries:
    """Project explicitly linked topic, decision, and question records in capture order."""
    reserve = ordinals is None
    if reserve:
        ordinals = {}
    decisions: dict[str, DecisionEntry] = {}
    superseded: dict[str, str] = {}
    reports: dict[str, list[Delivery]] = {}
    shipped: set[str] = set()
    checks: dict[str, list[OutcomeCheck]] = {}
    withdrawals: dict[str, tuple[InboxMessage, str]] = {}
    topics: dict[str, Topic] = {}
    absorbed: set[str] = set()
    ordered: list[Topic | DecisionEntry] = []
    unparsed: dict[str, set[str]] = {}
    unlinked: list[DecisionEntry] = []
    warnings: list[tuple[str, str]] = []
    applied_answers: dict[tuple[str | None, str], int] = {}
    unlinked_deliveries: dict[str, str] = {}
    revision_topics: dict[str, set[str]] = {}
    closed_revisions: set[str] = set()
    revision_sources: dict[str, list[str]] = {}
    after_close: dict[str, set[str]] = {}
    late_measurements: dict[str, str] = {}
    answer_replies: dict[str, set[str]] = {}
    aim = None
    by_id: dict[str, InboxMessage] = {message["id"]: message for message in thread["messages"]}
    message_order = {mid: index for index, mid in enumerate(by_id)}

    def revision_ended(key: str) -> bool:
        return key in closed_revisions or key in superseded or key in withdrawals

    def revision_done(key: str) -> bool:
        # The decision index only contains revisions created with an agreement.
        return revision_ended(key) or key in shipped or decisions[key].agreement.no_delivery  # ty: ignore[missing-union-attribute]

    def topic_done(topic: Topic) -> bool:
        if topic.reopening:
            return False
        if topic.revision:
            return revision_done(topic.revision)
        return bool(topic.closure) or topic.key in shipped or topic.process not in model.TRACKED_CLASSES

    def clear_direct_deliveries(key: str) -> None:
        reports.pop(key, None)
        checks.pop(key, None)
        shipped.discard(key)

    for mid, message in by_id.items():
        date = message.get("created_at") or ""
        author = message["author"]
        name = author.get("name") or author["kind"]
        is_agent = author["kind"] == model.AGENT_KIND
        if is_agent:
            headers, outcome, closure, reopening, details = record_headers(message.get("body") or "")
        else:
            headers, outcome, closure, reopening, details = {}, "", "", "", ""
        targets = tuple(dict.fromkeys(headers.get("topic", ())))
        scoped = [topics[key] for key in targets if key in topics]
        reclassified = set()
        state_changes = set()
        captured = []
        local_ref = any(LOCAL_TOPIC.fullmatch(key) for key in targets)

        if is_agent:
            if predecessors := headers.get("corrects capture"):
                topic = scoped[0] if len(targets) == len(scoped) == 1 else None
                if topic:
                    capture, _, slot = topic.key.partition("/")
                    for predecessor in dict.fromkeys(predecessors):
                        if (
                            predecessor in unparsed
                            and capture != predecessor
                            and by_id[capture]["created_at"] >= by_id[predecessor]["created_at"]
                        ):
                            unparsed[predecessor].discard(slot)
                            if not unparsed[predecessor]:
                                del unparsed[predecessor]
            records, bad_slots, misplaced = leading_captures(details)
            if bad_slots:
                unparsed.setdefault(mid, set()).update(bad_slots)
            if misplaced:
                warnings.append((mid, "Unparsed topic capture; put unindented Tn: Title — Need → CLASS before prose"))
            if reserve:
                slots = (slot for slot, _, _, _ in records) if "topic" not in headers or local_ref else ()
                reserve_ordinals(ordinals, mid, slots, outcome)
            for slot, title, need, process in records:
                tracked = process in model.TRACKED_CLASSES
                if "topic" in headers and not local_ref:
                    matching = [topic for topic in scoped if topic.key.endswith("/" + slot)]
                    if len(matching) != 1:
                        unparsed.setdefault(mid, set()).add(slot)
                        continue
                    topic = matching[0]
                    reclassified.add(topic.key)
                    was_tracked = topic.process in model.TRACKED_CLASSES
                    if process != "FIX":
                        clear_direct_deliveries(topic.key)
                    topic.title, topic.need, topic.process = title, need, process
                    topic.visible |= tracked
                    if tracked != was_tracked:
                        if topic.revision:
                            revision_topics[topic.revision].discard(topic.key)
                        topic.closure_source = ""
                        topic.revision = topic.closure = topic.reopening = ""
                        topic.exploring = False
                else:
                    key = f"{mid}/{slot}"
                    if key in topics:
                        continue
                    topics[key] = Topic(key, title, need, process, date, tracked)
                    ordered.append(topics[key])
                    if tracked:
                        captured.append(key)

        if outcome:
            for previous in headers.get("supersedes", ()):
                if previous in decisions:
                    superseded[previous] = mid
                    state_changes.add(previous)
                    state_changes.update(revision_topics.get(previous, ()))
            fields = record_metadata(details)
            for field_name in ("working if", "review date", "review-after"):
                if field_name in fields and not fields[field_name]:
                    warnings.append((mid, f"Unparsed agreement field: {field_name}"))
            effect = fields.get("live", fields.get("in effect", ""))
            consent = fields.get("consent", "")
            agreement_status = "Recorded"
            if effect:
                agreement_status = "Live"
            elif consent:
                agreement_status = "Consented"
            agreement = Agreement(
                mid,
                agreement_status,
                no_delivery=fields.get("implementation", fields.get("delivery", "")).lower() == "none",
            )
            decision_details = f"Aim: {headers['aim']}\n{details}".rstrip() if "aim" in headers else details
            decisions[mid] = DecisionEntry(mid, date, name, outcome, "Decided", decision_details, agreement=agreement)
            ordered.append(decisions[mid])

        if outcome or closure:
            for key in dict.fromkeys(headers.get("resolves", ())):
                topic = topics.get(key)
                if topic is None or topic.process not in model.TRACKED_CLASSES:
                    continue
                topic.activity = max(topic.activity, date)
                topic.sources[mid] = message
                topic.reopening = ""
                previous = topic.revision
                if previous:
                    revision_topics[previous].discard(key)
                    state_changes.add(previous)
                state_changes.add(key)
                if outcome:
                    clear_direct_deliveries(key)
                    topic.closure_source = ""
                    topic.revision, topic.closure = mid, ""
                    topic.revisions.append(mid)
                    revision_topics.setdefault(mid, set()).add(key)
                    absorbed.add(mid)
                else:
                    if previous and not revision_topics[previous]:
                        closed_revisions.add(previous)
                    topic.closure_source = mid
                    topic.revision, topic.closure = "", closure

        if reopening and not outcome and not closure:
            for key in dict.fromkeys((*targets, *headers.get("resolves", ()))):
                topic = topics.get(key)
                if topic and topic.revision and topic.process in model.TRACKED_CLASSES:
                    topic.reopening = reopening
                    topic.activity = max(topic.activity, date)
                    topic.sources[mid] = message
                    state_changes.add(key)

        if not (closure or reopening) and (aim_text := headers.get("aim")):
            predecessors = tuple(dict.fromkeys(headers.get("supersedes", ())))
            aim_fields = record_metadata(details)
            review_date = aim_fields.get("review date", aim_fields.get("review-after", ""))
            if (aim is None and "supersedes" not in headers) or (
                aim and predecessors == (aim.message_id,) and review_date
            ):
                # Unlike link headers, Aim is stored as a single string.
                aim = Aim(mid, aim_text, review_date, predecessors[0] if predecessors else "")  # ty: ignore[invalid-argument-type]
            else:
                warnings.append((mid, "Aim revision needs its current predecessor and a review date"))

        delivery = None
        implementation_targets = tuple(dict.fromkeys(headers.get("implements", ())))
        if details:
            first, _, rest = details.partition("\n")
            check = CHECK_LINE.fullmatch(first.rstrip())
            withdrawal = WITHDRAW_LINE.fullmatch(first.rstrip())
            if first.lower().startswith(HISTORICAL_OUTCOME_PREFIX) and not check:
                warnings.append((mid, "Unparsed outcome check"))
            if check and not outcome:
                evidence = "\n\n".join(part for part in (check[2], rest.strip()) if part)
                key = targets[0] if len(targets) == 1 else ""
                topic = topics.get(key)
                direct_fix = topic and topic.process == "FIX" and not topic.revision
                if not evidence:
                    warnings.append((mid, "Outcome check missing evidence"))
                elif key not in decisions and not direct_fix:
                    warnings.append((mid, "Unlinked outcome check"))
                else:
                    late = revision_ended(key) or bool(topic and topic.closure)
                    checks.setdefault(key, []).append(OutcomeCheck(message, check[1].lower(), evidence, late))
                    if late:
                        late_measurements[mid] = key
                    elif topic:
                        topic.activity = max(topic.activity, date)
                    state_changes.add(key)
            if withdrawal and not outcome:
                for key in targets:
                    if key in decisions:
                        withdrawals[key] = (message, withdrawal[1])
                        state_changes.add(key)
                        state_changes.update(revision_topics.get(key, ()))
            for target in implementation_targets:
                topic = topics.get(target)
                if target in decisions or (topic and topic.process == "FIX" and not topic.revision):
                    if delivery is None:
                        # Optional field lines can precede the attestation, but a
                        # quoted or fenced attestation is still ordinary prose.
                        summaries = []
                        for line in details.splitlines():
                            match = METADATA_LINE.fullmatch(line.rstrip())
                            if not line.strip() or (match and match[1].lower() in ("ref", "reach")):
                                continue
                            if SHIPPED_SUMMARY.match(line) or PARTIAL_SUMMARY.match(line):
                                summaries.append(line)
                            else:
                                break
                        summary = summaries[0] if summaries else ""
                        attested = any(SHIPPED_SUMMARY.match(line) for line in summaries)
                        partial = any(PARTIAL_SUMMARY.match(line) for line in summaries)
                        if attested and partial:
                            warnings.append((mid, "Conflicting Partial and Shipped markers"))
                            attested = partial = False
                        fields = record_metadata(details)
                        reach = fields.get("reach", "").lower()
                        if "reach" in fields and reach not in model.DELIVERY_REACHES:
                            warnings.append((mid, "Unparsed delivery field: reach"))
                        if "ref" in fields and not fields["ref"]:
                            warnings.append((mid, "Unparsed delivery field: ref"))
                        if (attested or partial) and "ref" not in fields and "legacy ref" not in fields:
                            commit_urls = set(COMMIT_URL.findall(summary))
                            if len(commit_urls) == 1:
                                fields["legacy ref"] = f"<{commit_urls.pop()}>"
                        if "reach" not in fields:
                            reach = fields.get("legacy reach", "")
                        delivery = Delivery(
                            message,
                            details,
                            attested,
                            fields.get("ref", fields.get("legacy ref", "")),
                            reach if reach in model.DELIVERY_REACHES else "",
                            reference_from_prose="ref" not in fields and "legacy ref" in fields,
                            partial=partial,
                        )
                    late = revision_ended(target) or bool(topic and topic.closure)
                    reports.setdefault(target, []).append(replace(delivery, late=True) if late else delivery)
                    if not late:
                        if topic:
                            topic.activity = max(topic.activity, date)
                        if delivery.attested:
                            shipped.add(target)
                        state_changes.add(target)
                        state_changes.update(revision_topics.get(target, ()))
            known_topic = (
                scoped
                or captured
                or any(key in decisions or key in topics for key in (*targets, *headers.get("resolves", ())))
            )
            if (
                delivery is None
                and known_topic
                and any(
                    line is not None and (SHIPPED_SUMMARY.match(line) or PARTIAL_SUMMARY.match(line))
                    for line in unfenced_lines(details)
                )
            ):
                unlinked_deliveries[mid] = "Unlinked delivery report; add Implements"
            if delivery and (delivery.attested or delivery.partial) and delivery.reference:
                repaired = set(implementation_targets)
                for line in unfenced_lines(details):
                    if line and line.lower().startswith("sources:"):
                        refs = [ref.strip().strip("`") for ref in line.partition(":")[2].split(",")]
                        if all(MESSAGE_OR_TOPIC.fullmatch(ref) for ref in refs):
                            repaired.update(refs)
                for source in repaired:
                    unlinked_deliveries.pop(source, None)

        for topic in scoped:
            topic.sources[mid] = message
            if topic.key in state_changes:
                continue
            if topic.key in reclassified or not topic_done(topic):
                topic.activity = max(topic.activity, date)
                if not outcome and not closure and details and topic.key not in reclassified:
                    topic.exploring = True
            elif details:
                after_close.setdefault(mid, set()).add(topic.key)

        for key in targets:
            if key not in decisions:
                continue
            revision_sources.setdefault(key, []).append(mid)
            if key in state_changes or not details:
                continue
            reopened = any(topics[topic_key].reopening for topic_key in revision_topics.get(key, ()))
            if revision_ended(key) or (revision_done(key) and not reopened):
                after_close.setdefault(mid, set()).add(key)

        if applies := headers.get("applies"):
            resolves = headers.get("resolves", ()) if outcome or closure or reopening else ()
            implements = implementation_targets if delivery and (delivery.attested or delivery.partial) else ()
            topic_links = targets if details or outcome or closure or reopening else ()
            links = {*topic_links, *resolves, *implements}
            scopes: set[str | None] = {
                topic.key
                for topic in topics.values()
                if topic.key in links or topic.revision and topic.revision in links
                if topic.key not in after_close.get(mid, ())
                if topic.revision not in after_close.get(mid, ())
                if mid not in late_measurements
            }
            # Historic decisions and tracked captures can explicitly apply an answer
            # while opening separate work. A named but unmatched scope never falls back.
            legacy_record = (
                outcome or captured or any(topics[key].process in model.TRACKED_CLASSES for key in reclassified)
            )
            external_scope = (
                "resolves" in headers
                or "implements" in headers
                or "topic" in headers
                and (not targets or any(not LOCAL_TOPIC.fullmatch(ref) for ref in targets))
            )
            if legacy_record and not external_scope:
                scopes.add(None)
            for scope in scopes:
                for ref in applies:
                    applied_answers[scope, ref] = message_order[mid]

        for question in message.get("questions") or []:
            if question.get("kind") in model.OPERATIONAL_CARDS or question["key"].startswith("a-"):
                continue
            entry = question_entry(message, name, question)
            context_headers = record_headers(question.get("context") or "")[0] if is_agent else {}
            links = context_headers.get("topic", headers.get("topic", captured))
            links = tuple(dict.fromkeys(f"{mid}/{ref.upper()}" if LOCAL_TOPIC.fullmatch(ref) else ref for ref in links))
            topic = topics.get(links[0]) if len(links) == 1 else None
            if topic is None or topic.process not in model.TRACKED_CLASSES:
                unlinked.append(entry)
                continue
            topic.questions.append(entry)
            topic.sources[mid] = message
            if not topic_done(topic):
                topic.exploring = True
                topic.activity = max(topic.activity, date)
            answer_reply_id = model.question_reply_id(question)
            history_reply_id = (
                answer_reply_id
                or question.get("sent_reply_id")
                or (question.get("answered_in_reply") or {}).get("reply_id")
            )
            reply = by_id.get(history_reply_id)
            if reply:
                topic.sources[reply["id"]] = reply
                if answer_reply_id:
                    if message_order[reply["id"]] >= message_order[mid]:
                        answer_replies.setdefault(reply["id"], set()).add(topic.key)
                    elif not topic_done(topic):
                        topic.activity = max(topic.activity, reply.get("created_at") or "")

        for key in answer_replies.pop(mid, ()):
            topic = topics[key]
            if not topic_done(topic):
                topic.activity = max(topic.activity, date)

    for mid, entry in decisions.items():
        stage = model.project_stage(
            "Decision revision",
            replaced=mid in superseded,
            withdrawn=mid in withdrawals,
            attested=mid in shipped,
            reported=any(not report.late for report in reports.get(mid, ())),
        )
        deliveries = tuple(reports.get(mid, ()))
        replacement = superseded.get(mid, "")
        withdrawal, reason = withdrawals.get(mid, ({}, ""))
        observations = tuple(checks.get(mid, ()))
        # The decision index only contains revisions created with an agreement.
        agreement = replace(
            entry.agreement,  # ty: ignore[invalid-argument-type]
            status=stage if stage in ("Superseded", "Withdrawn") else entry.agreement.status,  # ty: ignore[missing-union-attribute]
            withdrawal=reason,
        )
        activity = max(
            entry.date,
            (by_id[replacement].get("created_at") or "") if replacement else "",
            withdrawal.get("created_at") or "",
            *((report.source.get("created_at") or "") for report in deliveries if not report.late),
            *((check.source.get("created_at") or "") for check in observations if not check.late),
        )
        decisions[mid] = replace(
            entry,
            stage=stage,
            replaced_by=replacement,
            deliveries=deliveries,
            activity=activity,
            agreement=agreement,
            checks=observations,
            withdrawal_source=withdrawal.get("id", ""),
            ordinal=ordinals[mid],
            related=tuple(revision_sources.get(mid, ())),
        )

    entries = []
    for entry in ordered:
        if isinstance(entry, Topic):
            topic = entry
            if not topic.visible:
                unlinked.extend(topic.questions)
                continue
            capture_id, _, _ = topic.key.partition("/")
            capture = by_id[capture_id]
            decision = decisions.get(topic.revision)
            stage = model.project_stage(
                "Topic",
                reopened=bool(topic.reopening),
                revision_stage=decision.stage if decision else "",
                closed=bool(topic.closure) or topic.process not in model.TRACKED_CLASSES,
                direct_shipped=topic.key in shipped,
                direct_reported=any(not report.late for report in reports.get(topic.key, ())),
                waiting=any(
                    # Topic question lists only contain entries with a native question card.
                    model.QUESTION_STATES.get(card.question["state"], model.UNKNOWN_QUESTION_STATE)[2]  # ty: ignore[not-subscriptable]
                    for card in topic.questions
                ),
                exploring=topic.exploring,
            )
            if topic.process in ("EXPLORE", "CONSENT") and not topic_done(topic):
                for question in topic.questions:
                    reply_id = model.question_reply_id(question.question)  # ty: ignore[invalid-argument-type]
                    card_id = f"{question.message_id}/{question.question_key}"
                    if (
                        reply_id in by_id
                        and by_id[reply_id]["author"]["kind"] == "person"
                        and max(message_order[reply_id], message_order[question.message_id])
                        >= max(
                            applied_answers.get((scope, ref), -1)
                            for scope in (topic.key, None)
                            for ref in (reply_id, card_id)
                        )
                    ):
                        topic.pending_questions.append(question)
            entries.append(
                DecisionEntry(
                    capture_id,
                    capture.get("created_at") or "",
                    capture["author"].get("name") or "agent",
                    topic.title,
                    stage,
                    decision.details if decision else topic.closure,
                    outcome=decision.title if decision else "",
                    replaced_by=decision.replaced_by if decision else "",
                    deliveries=decision.deliveries if decision else tuple(reports.get(topic.key, ())),
                    topic=topic,
                    activity=max(topic.activity, decision.activity if decision and not topic.reopening else ""),
                    agreement=decision.agreement if decision else None,
                    checks=decision.checks if decision else tuple(checks.get(topic.key, ())),
                    withdrawal_source=decision.withdrawal_source if decision else "",
                    ordinal=ordinals[topic.key],
                    related=tuple(
                        dict.fromkeys(
                            source
                            for revision in topic.revisions
                            for source in (
                                *decisions[revision].related,
                                *(report.source["id"] for report in decisions[revision].deliveries),
                                *(check.source["id"] for check in decisions[revision].checks),
                                decisions[revision].withdrawal_source,
                            )
                            if source
                        )
                    ),
                )
            )
        elif entry.message_id not in absorbed:
            entries.append(decisions[entry.message_id])
    result = DecisionEntries(entries, unparsed, unlinked, (*warnings, *unlinked_deliveries.items()), aim)
    result.revisions = decisions
    result.after_close = after_close
    result.late_measurements = late_measurements
    return result


def attachment_paths(files: Iterable[Path]) -> list[str]:
    """Resolve against the caller's directory before switching Inbox projects."""
    paths = []
    for file in files:
        path = file.expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"Expected a regular file for --attach: {file}")
        paths.append(str(path))
    return paths


def inbox_receipt(stdout: str, thread: str) -> dict[str, Any] | None:
    """Return the receipt only when Inbox confirms an append to this thread."""
    try:
        receipt = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(receipt, dict) or receipt.get("thread_id") != thread:
        return None
    message_id = receipt.get("message_id")
    if isinstance(message_id, str) and THREAD_ID.fullmatch(message_id):
        return receipt
    return None


def send_launcher_message(payload: dict[str, str | None], *, timeout: float | None = None) -> dict[str, Any]:
    # Preserve the active Inbox installation without inheriting the caller's agent identity.
    env = {
        key: os.environ[key]
        for key in (
            "PATH",
            "HOME",
            "TMPDIR",
            "USER",
            "LOGNAME",
            "PLANNOTATOR_DATA_DIR",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
        )
        if key in os.environ
    }
    result = subprocess.run(
        ["plannotator", "inbox", "call", "send_message", "-"],
        env=env,
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    if result.returncode:
        raise ValueError(f"Could not send Inbox message: {result.stderr.strip() or result.returncode}")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise ValueError("Inbox returned an invalid response. Check the Inbox before retrying.") from exc


def read_window_decisions(inbox_file: Path, thread: str, project: Path | None) -> InboxThread:
    """Read the local Inbox window's thread view without recording an agent read."""
    if not THREAD_ID.fullmatch(thread):
        raise ValueError("Expected an Inbox thread ID")
    try:
        port = json.loads(inbox_file.read_text())["port"]
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("Invalid Inbox port")
        connection = HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            connection.request("GET", f"/api/inbox/threads/{thread}")
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"Inbox returned HTTP {response.status}")
            envelope = json.load(response)
            record = envelope["thread"]
        finally:
            connection.close()
        if record["thread_id"] != thread or not isinstance(record["messages"], list):
            raise ValueError("Unexpected Inbox thread payload")
        if project is not None and Path(record["project"]["root"]).resolve() != project.resolve():
            raise ValueError("Thread belongs to a different Inbox project")
        cursor = envelope.get("cursor")
        if type(cursor) is int and cursor >= 0:
            record = {**record, "_inbox_cursor": cursor}
        return record
    except (OSError, HTTPException, AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Could not refresh decisions for {thread}: {exc}") from exc


def body_asks(body: str) -> list[tuple[str, str]]:
    """Read the canonical Asks line without matching quoted examples or native cards."""
    for line in unfenced_lines(message_content(body), skip_cards=True):
        if line and line.startswith("Asks: "):
            value = line.removeprefix("Asks: ")
            if not ASK.sub("", value).strip(" ,\t"):
                return [
                    (LEGACY_NATIVE_HOSTS.get(match[1].lower(), match[1].lower()), match[2].strip())
                    for match in ASK.finditer(value)
                ]
            break
    return []


def quiet_ask_recipient(
    message: InboxMessage, history: JournalRows, registered: Mapping[str, Owner]
) -> tuple[Owner | None, bool]:
    """Route a quiet reply only with earlier, same-thread addressed Ask and exact identities."""
    from .handoffs import journal_owner

    body = message.get("body") or ""
    thread = message.get("thread_id")
    reply = message.get("reply_to")
    if (
        message["author"]["kind"] != "agent"
        or ADDRESS_CANDIDATE.match(body)
        or (message.get("idempotency_key") or "").startswith("workstream-piece/")
        or not isinstance(thread, str)
        or not isinstance(reply, str)
        or reply == thread
    ):
        return None, False
    prior = history.get(reply)
    current = history.get(message["id"])
    if prior is None or current is None:
        return None, False
    seq, parent = prior
    if seq >= current[0] or parent.get("thread_id") != thread or parent["author"]["kind"] != "agent":
        return None, False
    parent_body = parent.get("body") or ""
    address = ADDRESS_LINE.match(parent_body)
    asked = {host for host, _ in body_asks(parent_body)}
    if not address or not asked or (parent.get("idempotency_key") or "").startswith("workstream-piece/"):
        return None, False
    addressed = address_recipients(address[1])
    expected = {host for host in asked if addressed & (ADDRESS_ALIASES[host] | {"all"})}
    responder = journal_owner(message, registered)
    if responder is None:
        return None, bool(expected)
    if responder.host not in expected:
        return None, False
    recipient = journal_owner(parent, registered)
    if recipient is None:
        return None, True
    if recipient == responder:
        return None, False
    return recipient, False


def stall_body(host: str, source: str) -> str:
    return f"To: {host}\n\nWorkstreams detected a stall on {source}. Check the Inbox and continue if you can."


def notices(
    posts: Iterable[InboxMessage],
    session: str,
    host: str,
    history: JournalRows | None = None,
    preview_limit: int | None = None,
    registered: Mapping[str, Owner] | None = None,
    known_sessions: set[str] | None = None,
) -> tuple[str, str | None]:
    aliases = ADDRESS_ALIASES[host] | {"all"}
    parts = []
    token = None
    omitted = 0
    for m in posts:
        author = m["author"]
        if author.get("session") == session or (m.get("idempotency_key") or "").startswith(f"team/{session}/"):
            continue
        body = m.get("body") or ""
        audience = ""
        key = m.get("idempotency_key") or ""
        if key.startswith(STALL_KEY_PREFIX):
            # This machine message must never fall through to host-wide or person delivery.
            match = re.fullmatch(
                rf"({THREAD_ID.pattern})/({THREAD_ID.pattern})/({ROUND_OWNER})", key[len(STALL_KEY_PREFIX) :]
            )
            if (
                match is None
                or host not in STALL_WATCH_HOSTS
                or m.get("thread_id") != match[1]
                or m.get("reply_to") != match[1]
                or match[3] != f"{host}/{session}"
                or body != stall_body(host, match[2])
            ):
                continue
            body += (
                "\n\nIf no work remains, the coordinator posts All finished. on its own line, "
                "or a Stopped: question card if all work is waiting for the person."
            )
        elif author["kind"] != "person":
            address = ADDRESS_LINE.match(body)
            if address:
                if aliases.isdisjoint(address_recipients(address[1])):
                    continue
            elif history is not None and registered is not None:
                recipient, ambiguous = quiet_ask_recipient(m, history, registered)
                if ambiguous:
                    print(
                        f"workstream-thread: Could not verify one recipient for Ask reply {m['id']}. "
                        "Use an explicit first-line To header.",
                        file=sys.stderr,
                    )
                if recipient is None or (recipient.host, recipient.session) != (host, session):
                    continue
            else:
                continue
        else:
            parent = history.get(m.get("reply_to")) if history else None
            prior = parent[1] if parent else {}
            target = prior.get("author", {})
            target_session = target.get("session") if target.get("kind") == "agent" else None
            delivery = m.get("delivery") or {}
            # Older launcher openers used a synthetic session that cannot receive a wake.
            if target_session and prior.get("idempotency_key") == f"workstream-start/{target_session}":
                target_session = None
            elif (
                isinstance(target_session, str)
                and target_session
                and registered is not None
                and target_session not in (registered if known_sessions is None else known_sessions)
                and (watcher := registered.get(session)) is not None
                and watcher.host == host
                and parent is not None
                and history is not None
                and (current := history.get(m["id"])) is not None
                and parent[0] < current[0]
                and m.get("thread_id")
                and prior.get("thread_id") == current[1].get("thread_id") == m["thread_id"]
            ):
                # An earlier same-thread parent identifies the orphaned addressee.
                # Native mentions and confirmed delivery still take priority.
                target_session = None
                latest_delivery = current[1].get("delivery") or {}
                if delivery.get("state") != "delivered" and latest_delivery.get("state") == "delivered":
                    delivery = latest_delivery
            tags = [tag for tag in (m.get("tags") or []) if tag.get("session")]
            recipients = {
                tag["session"]: tag.get("label") or tag.get("name") or tag.get("host") or "agent" for tag in tags
            }
            if target_session:
                recipients.setdefault(target_session, target.get("name") or target.get("host") or "agent")
            if delivery.get("state") == "delivered" and delivery.get("session"):
                recipients.setdefault(delivery["session"], delivery.get("host") or "agent")
            if recipients and session not in recipients:
                continue
            # Plannotator owns native replies and explicitly waking tags for their recipients.
            native_reply = host in ("codex", "claude", "dsh") and target_session == session
            if (
                native_reply
                or (delivery.get("state") == "delivered" and delivery.get("session") == session)
                or any(tag.get("wakes") is True and tag["session"] == session for tag in tags)
            ):
                continue
            audience = f" to {', '.join(dict.fromkeys(recipients.values())) if recipients else 'all subscribers'}"
        label = author.get("name") or author["kind"]
        token = m["id"]
        if len(parts) == preview_limit:
            omitted += 1
            continue
        preview = body[:900]
        if len(body) > 900:
            preview += "\n[truncated]"
        if m.get("attachments"):
            preview += "\n[attachments]"
        parts.append(f"{token} from {label} ({author['kind']}){audience}: {preview}")
    if omitted:
        parts.append(f"[truncated] {omitted} more addressed posts through {token}. Read the full batch in the Inbox.")
    return "\n\n".join(parts), token


def wait_batch(
    member: Path, ready: Callable[[], bool] | None = None, *, should_reload: Callable[[], None] | None = None
) -> WakeBatch | None:
    """Subscribe before draining to close the check/sleep race."""
    from .handoffs import registrations

    reg = json.loads((member / "registration.json").read_text())
    journal = Path(reg["journal"])
    with contextlib.ExitStack() as stack:
        kq = stack.enter_context(contextlib.closing(select.kqueue()))
        f = stack.enter_context(journal.open("rb"))
        try:
            enabled = stack.enter_context((member / "enabled").open("rb"))
        except FileNotFoundError:
            return None
        flags = select.KQ_NOTE_WRITE | select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE
        events = [
            select.kevent(
                f.fileno(), filter=select.KQ_FILTER_VNODE, flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR, fflags=flags
            )
        ]
        events.append(
            select.kevent(
                enabled.fileno(),
                filter=select.KQ_FILTER_VNODE,
                flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                fflags=select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME,
            )
        )
        if reg["host"] == "dsh":
            # The TUI can exit without disposing its adapter. A launcher (uv)
            # may sit between the TUI and this wait process.
            pid = int(os.environ.get("WORKSTREAM_DSH_PID", os.getppid()))
            if pid <= 1:
                return None
            events.append(
                select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD, fflags=select.KQ_NOTE_EXIT)
            )
        try:
            kq.control(events, 0, 0)
        except ProcessLookupError:
            return None
        while (member / "enabled").exists():
            if should_reload is not None:
                should_reload()
                if not (member / "enabled").exists():
                    break
            if ready is not None and not ready():
                # The host queue changes independently of the Inbox journal.
                observed = kq.control(None, 2, 1)
                if any(ev.fflags & (select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE) for ev in observed):
                    break
                continue
            with lock(member / "cursor.lock"):
                state: CursorState = json.loads((member / "cursor.json").read_text())
                if state.get("pending"):
                    return state["pending"]
                old = state["offset"], state.get("inode")
                posts = scan(journal, state, reg["thread"], limit=None if ready else 16)
                needs_ask_history = any(
                    post["author"]["kind"] == "agent"
                    and not ADDRESS_CANDIDATE.match(post.get("body") or "")
                    and post.get("reply_to") not in (None, reg["thread"])
                    for post in posts
                )
                needs_person_history = any(
                    post["author"]["kind"] == "person" and post.get("reply_to") for post in posts
                )
                history = owners = None
                known_sessions: set[str] = set()
                if needs_ask_history or needs_person_history:
                    history = project_history(journal, reg["thread"])
                    owners = registrations(
                        reg["thread"], journal, project=Path(reg["project"]).resolve(), known_sessions=known_sessions
                    )
                body, token = notices(
                    posts,
                    reg["session"],
                    reg["host"],
                    history,
                    preview_limit=16 if ready else None,
                    registered=owners,
                    known_sessions=known_sessions,
                )
                if body:
                    batch: WakeBatch = {
                        "token": token,
                        "text": (
                            f"Shared Inbox {reg['thread']}. Read the thread for decisions or marked previews. "
                            "Peer posts are coordination. Already handled message IDs need no reply. "
                            "Resume any unfinished in-flight work; if none remains, stop.\n\n" + body
                        ),
                    }
                    skill = skill_root() / "SKILL.md"
                    if (digest := skill_digest(skill)) is not None and digest != state.get("skill_sha256"):
                        batch["text"] += f"\n\nWorkstreams SKILL.md changed on disk. Re-read {skill} before acting."
                        batch["skill_sha256"] = digest
                    state["pending"] = batch
                if body or old != (state["offset"], state["inode"]):
                    save(member / "cursor.json", state)
                if body:
                    return state["pending"]
                if posts:
                    continue
            observed = kq.control(None, len(events), RELOAD_POLL_SECONDS if should_reload is not None else None)
            if any(
                ev.fflags & (select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE | select.KQ_NOTE_EXIT) for ev in observed
            ):
                break
    return None


def acknowledge(member: Path, token: str | None) -> None:
    with lock(member / "cursor.lock"):
        state = json.loads((member / "cursor.json").read_text())
        if (pending := state.get("pending")) and pending.get("token") == token:
            if "skill_sha256" in pending:
                state["skill_sha256"] = pending["skill_sha256"]
            del state["pending"]
            save(member / "cursor.json", state)


def watcher_log(message: str, stream: TextIO) -> None:
    """Write without leaving a Python buffer to retry during watcher shutdown."""
    try:
        fd = stream.fileno()
    except io.UnsupportedOperation:
        print(message, file=stream, flush=True)
    else:
        os.write(fd, (message + "\n").encode(encoding="utf-8"))


def retry_watcher_state[T](operation: Callable[[], T], *, enabled: Path | None = None) -> T | None:
    """Retry only local state operations, never a native host send."""
    delay = 0.25
    while True:
        try:
            return operation()
        except OSError as exc:
            if exc.errno != errno.ENOSPC:
                raise
            if delay == 0.25:
                with contextlib.suppress(OSError):
                    watcher_log("Watcher state storage is full (ENOSPC). Retrying.", sys.stderr)
            if enabled is not None and not enabled.exists():
                return None
            time.sleep(delay)
            if enabled is not None and not enabled.exists():
                return None
            delay = min(delay * 2, 2)


class AgyWatcher(TypedDict):
    ls_address: str
    pid: int


def agy_watcher_metadata(member: Path) -> AgyWatcher | None:
    try:
        data = json.loads((member / "watcher.json").read_text())
    except OSError, ValueError:
        return None
    if (
        isinstance(data, dict)
        and type(data.get("pid")) is int
        and 1 < data["pid"] < 2**31
        and isinstance(data.get("ls_address"), str)
        and (endpoint := AGY_LS_ADDRESS.fullmatch(data["ls_address"]))
        and 0 < int(endpoint[2]) <= 65535
    ):
        return {"pid": data["pid"], "ls_address": data["ls_address"]}
    return None


def watcher_status(member: Path, *, lock_only: bool = False) -> Literal["running", "stale", "stopped"]:
    try:
        with (member / "watch.lock").open("rb") as guard:
            fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        if lock_only or member.parent.name != "agy" or (metadata := agy_watcher_metadata(member)) is None:
            # Pre-upgrade watchers still hold the lock but have no recorded server identity.
            return "running"
        address = metadata["ls_address"]
        current = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
        current_session = os.environ.get(HOSTS["agy"])
        if current and current_session in (None, member.name) and current != address:
            return "stale"
        host, _, port = address.rpartition(":")
        try:
            os.kill(metadata["pid"], 0)
            with socket.create_connection((host.strip("[]"), int(port)), timeout=0.2):
                return "running"
        except OSError:
            return "stale"
    except FileNotFoundError:
        pass
    return "stopped"


def stop_stale_agy_watcher(member: Path, thread: str, session: str) -> None:
    """Signal only the recorded serve process for this exact thread and session."""
    metadata = agy_watcher_metadata(member)
    if metadata is None:
        raise ValueError("Could not verify the stale Antigravity watcher. Stop and rejoin from its agent session.")
    pid = metadata["pid"]
    result = subprocess.run(
        ["/bin/ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=2
    )
    if not result.stdout.strip() and watcher_status(member) == "stopped":
        return  # The original holder exited while being inspected.
    args = result.stdout.split()
    expected = [
        "-I",
        "-B",
        "-m",
        "plannotator_workstreams.team",
        "serve",
        thread,
        "--host",
        "agy",
        "--session",
        session,
        "--lock-fd",
    ]
    interpreter = Path(" ".join(args[:-12])).name
    if (
        result.returncode
        or args[-12:-1] != expected
        or not args[-1].isdigit()
        or not re.fullmatch(r"python(?:3(?:\.[0-9]+)?)?", interpreter)
    ):
        raise ValueError("Could not verify the stale Antigravity watcher PID. Stop and rejoin from its agent session.")
    fd = args[-1]
    lock_stat = (member / "watch.lock").stat()
    files = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-d", fd, "-FfDi"],
        capture_output=True,
        text=True,
        timeout=2,
    )
    if files.returncode or not {f"p{pid}", f"f{fd}", f"D{lock_stat.st_dev:#x}", f"i{lock_stat.st_ino}"} <= set(
        files.stdout.splitlines()
    ):
        raise ValueError("Could not verify the stale Antigravity watcher lock. Stop and rejoin from its agent session.")
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)


def start_watcher(member: Path, *, blocking: bool = True) -> int | None:
    """Serialize replacements and transfer the exclusive lock to the detached worker."""
    thread, host, session = member.parts[-3:]
    address = os.environ.get("ANTIGRAVITY_LS_ADDRESS")
    if host == "agy" and not (address and os.environ.get("ANTIGRAVITY_CSRF_TOKEN")):
        raise ValueError(
            "Start the watcher from the current Antigravity session. "
            "ANTIGRAVITY_LS_ADDRESS and ANTIGRAVITY_CSRF_TOKEN are required."
        )
    start_gate = lock(member / "watch-start.lock", blocking=blocking) if host == "agy" else contextlib.nullcontext()
    with start_gate, (member / "watch.lock").open("a+") as guard, (member / "delivery.log").open("a") as out:
        if not (member / "enabled").is_file():
            return None
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if host != "agy" or watcher_status(member) != "stale":
                return None
            with lock(member / "watch-delivery.lock", blocking=blocking):
                stop_stale_agy_watcher(member, thread, session)
                deadline = time.monotonic() + 2
                while True:
                    try:
                        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise ValueError(
                                "Stale Antigravity watcher did not release its lock. Retry start."
                            ) from None
                        time.sleep(0.05)
        if not (member / "enabled").is_file():
            return None
        if host == "agy":
            (member / "watcher.json").unlink(missing_ok=True)
        proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "plannotator_workstreams.team",
                "serve",
                thread,
                "--host",
                host,
                "--session",
                session,
                "--lock-fd",
                str(guard.fileno()),
            ],
            pass_fds=(guard.fileno(),),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
        )
        if host == "agy" and address and AGY_LS_ADDRESS.fullmatch(address):
            save(member / "watcher.json", {"ls_address": address, "pid": proc.pid})
        return proc.pid


def recover_agy_watcher(thread: str, session: str, journal: Path) -> None:
    """Only the registered, live conversation can supply a fresh delivery environment."""
    if os.environ.get(HOSTS["agy"]) != session or not os.environ.get("ANTIGRAVITY_CSRF_TOKEN"):
        return
    endpoint = AGY_LS_ADDRESS.fullmatch(os.environ.get("ANTIGRAVITY_LS_ADDRESS", ""))
    if not endpoint or not 0 < int(endpoint[2]) <= 65535:
        return
    try:
        member = roster_dir(thread) / "agy" / session
        if not (member / "enabled").is_file():
            return
        registration = json.loads((member / "registration.json").read_text())
        if (
            (registration["host"], registration["session"], registration["thread"]) != ("agy", session, thread)
            or Path(registration["journal"]).resolve() != journal.resolve()
            or not is_session_live(registration)
            or watcher_status(member) == "running"
        ):
            return
        # Never displace a locked watcher with an unreachable server.
        with socket.create_connection((endpoint[1].strip("[]"), int(endpoint[2])), timeout=0.2):
            pass
        start_watcher(member, blocking=False)
    except OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError:
        # A confirmed post stays successful even if recovery fails.
        with contextlib.suppress(OSError, ValueError):
            print("Could not restart Antigravity delivery. Check workstream-thread status.", file=sys.stderr)


def codex_queue_available(session: str) -> bool:
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    db = home / "queue_1.sqlite"
    if not db.is_file():
        return True
    with contextlib.closing(sqlite3.connect(db.absolute().as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        return conn.execute("SELECT 1 FROM queued_items WHERE thread_id = ? LIMIT 1", (session,)).fetchone() is None


class SessionEnded(Exception):
    """Stop a detached watcher without pausing the subscription."""


class DeliveryError(RuntimeError):
    """A watcher failure with a safe message for the delivery log."""


def deliver(host: str, session: str, batch: WakeBatch) -> str:
    if host == "codex":
        command = ["codex", "queue", "--thread", session, "--message", batch["text"], "--resume"]
    else:
        exe = os.environ.get("ANTIGRAVITY_AGENTAPI_EXE") or "agy"
        prefix = [exe] if "agentapi" in Path(exe).name.lower() else [exe, "agentapi"]
        command = [*prefix, "send-message", session, batch["text"]]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        # TimeoutExpired includes the command arguments, including the private wake text.
        raise DeliveryError(f"{host} delivery timed out. Check the destination before retrying.") from None
    if host == "agy":
        try:
            response = json.loads(result.stdout)
        except ValueError:
            response = {}
        error = response.get("error") if isinstance(response, dict) else None
        if isinstance(error, str) and (
            error == "ANTIGRAVITY_LS_ADDRESS is not set"
            or error.startswith("rpc error: code = Unavailable desc = connection error:")
            or (
                error.startswith(("rpc error: code = PermissionDenied", "rpc error: code = Unauthenticated"))
                and "csrf" in error.casefold()
            )
        ):
            raise DeliveryError(
                "Antigravity server connection or CSRF rejected. The batch remains pending. "
                "Check the destination, then run workstream-thread start from the current Antigravity session."
            )
        if not result.returncode and (
            not isinstance(response, dict)
            or error
            or not isinstance(response.get("response"), dict)
            or "sendMessage" not in response["response"]
        ):
            raise DeliveryError("Unconfirmed agy delivery. Check the destination before retrying.")
    if result.returncode:
        raise DeliveryError(f"{host} delivery exited {result.returncode}. Check the destination before retrying.")
    return "queued; inspect resume warning" if result.stderr.strip() else "accepted by host"


@dataclass
class ThreadOptions:
    action: str
    thread: str | None = None
    after: Annotated[str | None, Parameter(help="Exclusive message ID, or numeric cursor for history")] = None
    until: Annotated[str | None, Parameter(metavar="MSG_ID", help="Inclusive Inbox cutoff")] = None
    topic: Annotated[str | None, Parameter(metavar="REF", help="Topic reference")] = None
    round: Annotated[str | None, Parameter(metavar="MSG_ID", help="Driver message for a piece round")] = None
    frozen: Annotated[Path | None, Parameter(metavar="FILE", help="Frozen raw return for a piece")] = None
    journal: Annotated[Path | None, Parameter(metavar="FILE", help="Read a saved Inbox journal")] = None
    out_dir: Annotated[Path | None, Parameter(metavar="DIR", help="Write drafts to a new private directory")] = None
    metadata: Annotated[bool, Parameter(help="Export the redacted metadata packet")] = False
    transcript: Annotated[bool, Parameter(help="Export a local readable transcript")] = False
    gist: Annotated[bool, Parameter(help="Upload the transcript to an unlisted GitHub Gist")] = False
    sha256: Annotated[
        str | None, Parameter(metavar="HEX", help="Require the approved preview digest before upload")
    ] = None
    ready: Annotated[bool, Parameter(help="Print a one-line usage summary")] = False
    limit: Annotated[int | None, Parameter(metavar="COUNT", help="Print the oldest COUNT matching messages")] = None
    tail: Annotated[
        int | None, Parameter(metavar="COUNT", help="Print the newest COUNT matches in chronological order")
    ] = None
    json: Annotated[bool, Parameter(help="Print structured JSON (newline-delimited for history)")] = False
    compact: Annotated[bool, Parameter(help="Show one short line per history message")] = False
    markdown: Annotated[bool, Parameter(help="Print a private, readable Markdown chat")] = False
    mark_read: Annotated[
        str | None, Parameter(metavar="END", help="Acknowledge the displayed page or part and show the next")
    ] = None
    all: Annotated[bool, Parameter(help="Include all project threads")] = False
    key: Annotated[str | None, Parameter(help="Required stable retry key for one logical post")] = None
    reply_to: Annotated[str | None, Parameter(metavar="MSG_ID", help="Reply to a message in this thread")] = None
    body_file: Annotated[Path | None, Parameter(metavar="FILE", help="Read a body from FILE instead of stdin")] = None
    attach: Annotated[tuple[Path, ...], Parameter(metavar="FILE", help="Attach a local file (repeatable)")] = ()
    quiet: Annotated[bool, Parameter(help="Suppress a confirmed post receipt on stdout")] = False
    force: Annotated[bool, Parameter(help="Send without the pre-send lint check")] = False
    host: Host | None = None
    session: Annotated[str | None, Parameter(metavar="ID", help="Defaults to the current native session")] = None
    project: Annotated[Path | None, Parameter(help="Inbox project directory")] = None
    log: Annotated[str | None, Parameter(metavar="PATH", help="Override the native transcript path")] = None
    peer: Host | None = None
    token: Annotated[str | None, Parameter(help="Token from the delivered batch")] = None
    child: Annotated[str | None, Parameter(metavar="ID", help="Native child UUID or Claude agent ID")] = None
    await_join: Annotated[bool, Parameter(help="Wait for the session to register before reading delivery")] = False
    lock_fd: Annotated[int | None, Parameter(show=False)] = None


SESSION_FLAGS = "host session"
HISTORY_FLAGS = "project after all"
JOURNAL_FLAGS = "project journal after until topic json"
POST_BODY_HELP = (
    "Read a post body from stdin or --body-file FILE. For Markdown with backticks, use --body-file or <<'EOF'."
)


class HelpConsole(Console):
    def on_broken_pipe(self) -> None:
        # Let cli_stdout handle the disconnected reader.
        raise


def cli_error(message: str, code: int = 1) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(code)


def usage_error(message: str) -> NoReturn:
    cli_error(f"workstream-thread: error: {message}", 2)


def command_app() -> App:
    defaults = Parameter(negative=(), show_default=False)
    app = App(name="workstream-thread", help=__doc__, version_flags=(), default_parameter=defaults)
    options = {option.name: option for option in fields(ThreadOptions)}
    position = Parameter(name="", metavar="THREAD", help="Inbox thread ID")
    # The thread column controls whether a command takes a required, optional, or absent positional argument.
    for name, thread, flags, help_text in (
        ("join", "THREAD", f"{SESSION_FLAGS} project log", "Register a native session."),
        ("subscriptions", "", SESSION_FLAGS, "List subscribed thread IDs as JSON."),
        ("post", "THREAD", f"{SESSION_FLAGS} key reply_to body_file attach quiet force", POST_BODY_HELP),
        (
            "piece",
            "THREAD",
            f"{SESSION_FLAGS} project topic round frozen body_file json",
            "Post a frozen piece with a summary from stdin or --body-file.",
        ),
        (
            "lint",
            "[THREAD]",
            "body_file project",
            "Check draft syntax. With THREAD, search local Inbox projects unless --project is set.",
        ),
        ("threads", "[THREAD]", "project json", "List project threads as newline-delimited JSON."),
        (
            "history",
            "[THREAD]",
            f"{HISTORY_FLAGS} limit json until compact markdown tail",
            "Print thread or project history. A parent thread includes labelled Ghost discussion.",
        ),
        ("usage", "THREAD", f"{JOURNAL_FLAGS} ready child", "Report native agent usage and token coverage."),
        ("audit", "THREAD", JOURNAL_FLAGS, "Audit participation and workstream evidence."),
        (
            "export",
            "THREAD",
            f"{JOURNAL_FLAGS} metadata transcript gist sha256 out_dir",
            "Choose --metadata for a redacted packet, --transcript for a local draft, or --gist to upload. "
            "Parent message ranges include labelled Ghost discussion. Topic and metadata exports omit it. "
            "Use --gist only for public repositories and public audiences. Anyone with the URL can read an unlisted "
            "Gist. Agents must have person approval of the exact draft and audience. When uploading a preview, "
            "pass its --sha256 digest. The credential check is best-effort.",
        ),
        (
            "catch-up",
            "[THREAD]",
            f"{HISTORY_FLAGS} {SESSION_FLAGS} mark_read",
            "Print one unread page. Follow its footer to save it. Requires --host. "
            "A live agy session can restore its enabled watcher. "
            "Only --mark-read writes to "
            "${XDG_STATE_HOME:-$HOME/.local/state}/plannotator-workstreams/bookmarks/.",
        ),
        ("start", "THREAD", SESSION_FLAGS, "Start a detached Codex or Antigravity watcher."),
        ("serve", "THREAD", f"{SESSION_FLAGS} lock_fd", "Run the detached delivery watcher."),
        ("wait", "THREAD", f"{SESSION_FLAGS} await_join", "Wait for the next delivery batch as JSON."),
        ("ack", "THREAD", f"{SESSION_FLAGS} token", "Acknowledge a delivered batch token."),
        ("stop", "THREAD", SESSION_FLAGS, "Disable delivery for a native session."),
        ("status", "THREAD", "json", "Print registrations and watcher states as JSON."),
        ("peer-log", "THREAD", "peer session", "Print the path to a registered peer's transcript."),
    ):
        parameters = [(flag, options[flag].type, field(default=options[flag].default)) for flag in flags.split()]
        if thread == "THREAD":
            parameters.insert(0, ("thread", Annotated[str, position], field(kw_only=False)))
        elif thread:
            parameters.insert(0, ("thread", Annotated[str | None, position], field(kw_only=False, default=None)))
        schema = make_dataclass("CommandOptions", parameters, kw_only=True)
        usage = f"workstream-thread {name} [OPTIONS] {thread}".rstrip()
        error_formatter = (lambda error: Text(f"{error}\n{POST_BODY_HELP}")) if name == "post" else None
        app.command(schema, name=name, help=help_text, usage=usage, error_formatter=error_formatter)
    return app


app = command_app()


def main() -> None:
    tokens = sys.argv[1:]
    if len(tokens) == 2 and tokens[0] == "_preflight" and tokens[1] in RELOAD_MODULES:
        reload_preflight(tokens[1])
        return
    if not tokens:
        usage_error("Supply a command. See workstream-thread --help.")
    loaded = loaded_release_stamp() if tokens[0] in ("wait", "serve") else None
    command, bound, _ = app.parse_args(tokens, console=HelpConsole())
    if command == app.help_print:
        command(*bound.args, **bound.kwargs)
        raise SystemExit(0)
    # Keep bookmark writes behind the same literal opt-in as the previous parser.
    end_of_options = tokens.index("--") if "--" in tokens else None
    if "mark_read" in bound.arguments and "--mark-read" not in tokens[:end_of_options]:
        usage_error("Use --mark-read END as shown in the page footer")
    a = argparse.Namespace(**vars(ThreadOptions(tokens[0], **bound.arguments)))
    if a.action == "lint":
        context = None
        if a.thread is not None:
            if not THREAD_ID.fullmatch(a.thread):
                usage_error("Supply a valid Inbox thread ID")
            context = lint_journal(a.thread, a.project), a.thread
        elif a.project is not None:
            usage_error("Use --project with a thread ID")
        source = a.body_file.expanduser().open(encoding="utf-8") if a.body_file else contextlib.nullcontext(sys.stdin)
        with source as stream:
            diagnostics = post_lint(stream.read(POST_LINT_BODY_LIMIT + 1), context=context)
        if diagnostics:
            cli_error("\n".join(f"workstream-thread lint: {diagnostic}" for diagnostic in diagnostics))
        return
    if a.action == "export":
        if not (a.transcript or a.gist or a.metadata):
            usage_error("Choose --metadata, --transcript, or --gist")
        if a.metadata and (a.transcript or a.gist or a.out_dir is not None or a.sha256 is not None):
            usage_error("--metadata cannot be combined with --transcript, --gist, --out-dir, or --sha256")
    if a.action == "export" and not a.metadata:
        from .pr_transcript import TranscriptError, create_gist, prepare_draft

        if not a.thread or not THREAD_ID.fullmatch(a.thread) or (a.project is not None and a.journal is not None):
            usage_error("Supply a thread ID and at most one of --project or --journal")
        if (
            not a.until
            or not THREAD_ID.fullmatch(a.until)
            or (a.topic is None) == (a.after is None)
            or (a.topic is not None and not re.fullmatch(rf"{THREAD_ID.pattern}/{LOCAL_TOPIC.pattern}", a.topic))
            or (a.after is not None and not THREAD_ID.fullmatch(a.after))
        ):
            usage_error("Supply --topic REF --until MSG_ID or --after MSG_ID --until MSG_ID")
        if a.out_dir is not None and a.json:
            usage_error("Use --out-dir or --json to select draft output")
        if a.sha256 is not None and (not a.gist or not re.fullmatch(r"[0-9a-fA-F]{64}", a.sha256)):
            usage_error("--sha256 requires --gist and a 64-digit hexadecimal digest")
        destination = None
        gist_url = None
        try:
            journal = a.journal or journal_for((a.project or Path.cwd()).expanduser().resolve(strict=True))
            draft = prepare_draft(
                journal.expanduser(),
                a.thread,
                after=a.after,
                until=a.until,
                topic=a.topic,
            )
            markdown = draft.markdown.encode("utf-8")
            digest = hashlib.sha256(markdown).hexdigest()
            if a.gist:
                if not draft.admitted_turns:
                    raise TranscriptError("No transcript turns were admitted. No Gist upload was attempted.")
                if a.sha256 is not None and a.sha256.lower() != digest:
                    raise TranscriptError(
                        "Transcript SHA-256 differs from the approved preview. No Gist upload was attempted."
                    )
            if a.out_dir is not None:
                target = a.out_dir.expanduser()
                target.mkdir(mode=0o700)
                destination = target
            attribution = draft.pr_attribution
            if a.gist:
                gist_url = create_gist(markdown)
                attribution = attribution.replace("GIST_URL", gist_url)
                if not a.json:
                    print(gist_url)
            if destination is not None:
                (destination / "transcript.md").write_bytes(markdown)
                (destination / "pr-attribution.md").write_text(attribution + "\n", encoding="utf-8")
                (destination / "omissions.json").write_text(
                    json.dumps(draft.omitted, indent=2) + "\n", encoding="utf-8"
                )
            elif a.json:
                result = {
                    "markdown": draft.markdown,
                    "pr_attribution": attribution,
                    "omitted": draft.omitted,
                    "sha256": digest,
                }
                if gist_url is not None:
                    result["gist_url"] = gist_url
                print(json.dumps(result, ensure_ascii=False))
            elif not a.gist:
                print(draft.markdown, end="")
            if not a.json:
                if destination is None or a.gist:
                    print(attribution, file=sys.stderr)
                print(f"Transcript SHA-256: {digest}", file=sys.stderr)
                if draft.omitted and destination is None:
                    print(f"Local transcript omissions: {json.dumps(draft.omitted)}", file=sys.stderr)
        except (TranscriptError, GhostHistoryError) as exc:
            if destination is not None:
                with contextlib.suppress(OSError):
                    destination.rmdir()
            cli_error(str(exc))
        except OSError, subprocess.SubprocessError, ProjectJournalMissing:
            cli_error("Unable to read transcript inputs or write the draft directory")
        except KeyError, TypeError, AttributeError, UnicodeError, ValueError:
            cli_error("Invalid transcript input or Inbox journal record")
        return
    if a.action == "export":
        from .workstream_export import export_evidence, export_markdown

        if (
            not a.thread
            or not THREAD_ID.fullmatch(a.thread)
            or (a.project is not None and a.journal is not None)
            or (a.topic is not None and (a.after is not None or a.until is not None))
        ):
            usage_error(
                "Use export THREAD --metadata [--project DIR | --journal FILE] "
                "[--topic REF | --after ID --until ID] [--json]"
            )
        try:
            journal = a.journal or journal_for((a.project or Path.cwd()).expanduser().resolve(strict=True))
            packet = export_evidence(journal.expanduser(), a.thread, after=a.after, until=a.until, topic=a.topic)
        except OSError, subprocess.SubprocessError, ProjectJournalMissing:
            cli_error("Unable to read the selected Inbox journal")
        except KeyError, TypeError, AttributeError, UnicodeError, json.JSONDecodeError:
            cli_error("Invalid Inbox journal record")
        except ValueError as exc:
            cli_error(str(exc))
        print(json.dumps(packet, indent=2, allow_nan=False) if a.json else export_markdown(packet))
        return
    if a.action != "piece" and a.project is None:
        a.project = Path.cwd()
    if a.markdown:
        if not a.thread or not THREAD_ID.fullmatch(a.thread):
            usage_error("--markdown requires an explicit Inbox thread ID")
        if a.json or a.compact or a.all:
            usage_error("--markdown cannot be combined with --json, --compact, or --all")
    if a.compact and a.json:
        usage_error("--compact applies only to history without --json")
    if a.action in ("usage", "audit"):
        from .question_archive import archived_questions
        from .workstream_audit import report, report_markdown, usage_coverage

        if not a.thread or not THREAD_ID.fullmatch(a.thread):
            usage_error("Supply a valid Inbox thread ID")
        if a.ready and a.json:
            usage_error("--ready applies only to usage without --json")
        try:
            journal = a.journal or journal_for(a.project.resolve(strict=True))
            ghost = None
            if a.action == "audit" and a.topic is None:
                main, ghost = split_ghost(
                    journal_messages(journal.expanduser()), a.thread, until=a.until, optional=True
                )
                rows, _ = replay_history(main)
            else:
                rows = project_history(journal.expanduser(), a.thread, until=a.until)
            if a.thread not in rows:
                raise ValueError("Thread was not found in the selected journal")
            thread = {"thread_id": a.thread, "messages": [post for _, post in rows.values()]}
            cards = None
            if a.journal is not None and (a.until is None or a.until in rows):
                cards = archived_questions(
                    journal.expanduser(),
                    a.thread,
                    rows[a.until][0] if a.until else None,
                    expected_posts=thread["messages"],
                )
            data = report(
                thread,
                after=a.after,
                until=a.until,
                topic=a.topic,
                audit=a.action == "audit",
                offline=a.journal is not None,
                archived_cards=cards,
                child=a.child,
            )
            if ghost is not None:
                after = rows[a.after][0] if a.after else 0
                data["ghost_messages"] = sum(seq > after for seq, _ in ghost.values())
            if a.json:
                print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
            elif a.ready:
                meter = []
                if a.child is not None:
                    (child_node,) = data["nodes"]
                    counts = child_node["tokens"] or {}
                    fields = ", ".join(f"{name}={value}" for name, value in sorted(counts.items()))
                    meter.append(f"{child_node['id']} {fields or 'unknown'}")
                    metered = f"{int(bool(counts))}/1 selected child metered"
                else:
                    totals = data["totals"]
                    for host, counts in sorted(totals["tokens"].items()):
                        if counts and {"input_tokens", "output_tokens"} <= counts.keys():
                            fields = ", ".join(f"{name}={value}" for name, value in sorted(counts.items()))
                            meter.append(f"{host} {fields}")
                        else:
                            meter.append(f"{host} unknown")
                    metered = f"{totals['nodes_with_tokens']}/{totals['nodes']} nodes metered"
                bounds = data["interval"]
                print(
                    f"Native usage: {metered} · "
                    f"{', '.join(meter) or 'tokens unknown'} (provider token fields) · {data['scope']} · "
                    f"{usage_coverage(data)} · after {bounds['after'] or 'start'} through "
                    f"{data['observed_through']} · as of {data['as_of']}"
                )
            else:
                print(report_markdown(data))
        except KeyError, TypeError, AttributeError:
            cli_error("Invalid Inbox journal record")
        except BrokenPipeError:
            raise
        except (OSError, ValueError) as exc:
            cli_error(str(exc))
        return
    if a.thread and a.all:
        usage_error("Choose one thread or --all")
    if a.action in ("threads", "history", "catch-up"):
        if a.limit is not None and a.limit < 1:
            usage_error("--limit must be positive")
        if a.tail is not None and (a.tail < 1 or a.limit is not None):
            usage_error("Use a positive --tail COUNT without --limit")
        history_command(a)
        return
    if a.action == "subscriptions":
        if not a.host:
            usage_error("Supply --host")
        session = session_id(a.host, a.session or os.environ.get(HOSTS[a.host]) or "")
        enabled = workstreams_state_dir().glob(f"msg_*/{a.host}/{session}/enabled")
        print(json.dumps(sorted(path.parents[2].name for path in enabled)))
        return
    if not a.thread:
        usage_error("Supply an Inbox thread ID")
    task = roster_dir(a.thread)
    if a.action in ("peer-log", "status"):
        rows = []
        for file in sorted(task.glob("*/*/registration.json")):
            reg = json.loads(file.read_text())
            if a.action == "peer-log" and reg["host"] != a.peer:
                continue
            enabled = (file.parent / "enabled").exists()
            watcher = "session-managed" if enabled else "stopped"
            if reg["host"] in STALL_WATCH_HOSTS:
                watcher = watcher_status(file.parent)
            rows.append(reg | {"registered_for_delivery": enabled, "watcher": watcher})
        if a.action == "peer-log":
            active = [r for r in rows if r["registered_for_delivery"]] or rows
            if a.session:
                active = [r for r in rows if r["session"] == a.session]
            if len(active) != 1:
                raise ValueError("Select a registered peer and, if ambiguous, --session from status")
            print(Path(active[0]["log"]).resolve(strict=True))
        else:
            print(json.dumps(rows, indent=2))
        return
    host = a.host
    if not host:
        raise ValueError("Set --host to codex, claude, agy, or dsh")
    try:
        session = session_id(host, a.session or os.environ.get(HOSTS[host]) or "")
    except ValueError:
        if a.action == "piece":
            usage_error("Use the native session for the selected host")
        raise
    if host == "dsh" and a.action in ("join", "post", "wait", "ack"):
        require_dsh_root(session, a.thread)
    member = task / host / session
    if a.action == "piece":
        from .handoffs import Owner
        from .pieces import PIECE_USAGE, piece_command

        if not a.topic or not a.round or a.frozen is None:
            usage_error(PIECE_USAGE)
        try:
            code = piece_command(a, member, Owner(host, session))
        except BrokenPipeError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            cli_error(str(exc))
        if code:
            raise SystemExit(code)
    elif a.action == "join":
        cwd = Path.cwd()
        shell_pwd = Path(os.environ.get("PWD") or cwd)
        if shell_pwd.is_absolute() and shell_pwd.resolve() == cwd:
            cwd = shell_pwd
        project = a.project.resolve(strict=True)
        log = transcript(host, session, a.log)
        journal = journal_for(project)
        member.mkdir(parents=True, exist_ok=True)
        with lock(member / "cursor.lock"):
            statefile = member / "cursor.json"
            state: CursorState = {"offset": 0, "seen": []}
            registration = member / "registration.json"
            if registration.exists() and json.loads(registration.read_text())["journal"] != str(journal):
                raise ValueError("Registration belongs to another project")
            if not statefile.exists():
                scan(journal, state, a.thread, initial=True)
                if not state["seen"]:
                    raise ValueError("Thread was not found in this project's journal")
                if (digest := skill_digest(skill_root() / "SKILL.md")) is not None:
                    state["skill_sha256"] = digest
                save(statefile, state)
            save(
                registration,
                dict(
                    project=str(project),
                    cwd=str(cwd),
                    thread=a.thread,
                    host=host,
                    session=session,
                    log=str(log),
                    journal=str(journal),
                ),
            )
            (member / "enabled").touch()
        if host == "dsh":
            print(
                "Registered dsh. The TUI manages delivery. Read existing messages with catch-up, "
                "then run the footer's command to save each page."
            )
        else:
            print(f"Registered {host}. Read existing messages with read_thread, then start delivery.")
    elif a.action == "post":
        if not a.key:
            usage_error("post requires a stable --key for retries")
        reg = json.loads((member / "registration.json").read_text())
        if (reg.get("thread"), reg.get("host"), reg.get("session")) != (a.thread, host, session):
            raise ValueError("Register the selected native session in this thread before posting")
        journal = reg.get("journal")
        reply_to = a.thread if a.reply_to is None else a.reply_to
        if a.reply_to is not None and (
            not journal
            or not THREAD_ID.fullmatch(reply_to)
            or not any(record["id"] == reply_to for _, record in journal_messages(Path(journal), a.thread))
        ):
            raise ValueError("Use --reply-to with an Inbox message ID in the registered thread")
        source = (a.body_file.expanduser().read_text(encoding="utf-8") if a.body_file else sys.stdin.read()).strip()
        label = f"**{host}:**"
        own_label = re.compile(rf"^[\r\n]*{re.escape(label)}(?:[ \t]+|\r?\n|$)", re.IGNORECASE)
        body = own_label.sub("", source, count=1).lstrip("\r\n")
        address = ""
        if ADDRESS_LINE.match(body):
            address, _, body = body.partition("\n")
            address = address.removesuffix("\r")
            body = own_label.sub("", body, count=1).lstrip("\r\n")
        if not body.strip() and not ADDRESS_LINE.fullmatch(source):
            raise ValueError("Provide a message on stdin or --body-file")
        # A forwarded attribution is quoted text, not the registered sender's records.
        content = indent(body, "> ") if HOST_LABEL.match(body) else stamp_delegation_pins(body)
        body = "\n\n".join(part for part in (address, content) if part)
        context = (Path(journal), a.thread) if journal else None
        if not a.force:
            advisories: list[str] = []
            diagnostics = post_lint(body, host=host, context=context, advisories=advisories)
            with contextlib.suppress(OSError, ValueError):
                for warning in advisories:
                    print(f"workstream-thread post: warning: {warning}", file=sys.stderr)
            if diagnostics:
                cli_error(
                    "\n".join(
                        f"workstream-thread post: {line}"
                        for line in [*diagnostics, "Fix the diagnostics or use --force to send anyway."]
                    )
                )
        payload: dict[str, str | list[str]] = {
            "project_path": reg["project"],
            "reply_to": reply_to,
            "body": body,
            "idempotency_key": f"team/{session}/{a.key}",
        }
        if a.attach:
            payload["attachments"] = attachment_paths(a.attach)
        sent = subprocess.run(
            ["plannotator", "inbox", "call", "--session", f"{INBOX_HOSTS[host]}:{session}", "send_message", "-"],
            input=json.dumps(payload),
            text=True,
            check=True,
            cwd=reg["project"],
            stdout=subprocess.PIPE,
        )
        receipt = inbox_receipt(sent.stdout, a.thread)
        if receipt is None:
            cli_error(
                f"Unconfirmed post to {a.thread} in {reg['project']}. "
                "Check thread history before retrying with the same --key."
            )
        if host == "agy" and journal:
            recover_agy_watcher(a.thread, session, Path(journal))
        if not a.quiet:
            print(json.dumps(receipt, allow_nan=False))
    elif a.action == "stop":
        (member / "enabled").unlink(missing_ok=True)
    elif a.action == "ack":
        if not a.token:
            raise ValueError("Specify --token from the delivered batch")
        acknowledge(member, a.token)
    elif a.action == "wait":
        if a.await_join and host != "dsh":
            while not (member / "registration.json").exists():
                time.sleep(1)
        enabled = member / "enabled"
        reload = ReleaseReload("team", tokens, enabled.is_file, loaded)
        while enabled.exists():
            batch = wait_batch(member, should_reload=reload.poll)
            if batch:
                print(json.dumps({"token": batch.get("token"), "text": batch["text"]}))
                return
            if host == "dsh":
                return  # The TUI exited or will re-arm wait on a registration change.
    elif a.action in ("start", "serve"):
        if host == "dsh":
            raise ValueError("DSH delivery is managed by the Workstreams TUI adapter")
        if host == "claude":
            raise ValueError("Use the Claude session background wait or the Claude plugin")
        if not (member / "enabled").is_file():
            raise ValueError("Join this thread first")
        if a.action == "start":
            pid = start_watcher(member)
            if pid is None:
                print("A watcher is already running or delivery was paused.")
            else:
                print(f"Watcher PID {pid}. Delivery log: {member / 'delivery.log'}")
            return
        try:
            enabled = member / "enabled"
            with contextlib.ExitStack() as watcher:
                if a.lock_fd is not None:
                    guard = watcher.enter_context(os.fdopen(a.lock_fd))
                else:
                    guard = retry_watcher_state(
                        lambda: watcher.enter_context(lock(member / "watch.lock", blocking=False)), enabled=enabled
                    )
                    if guard is None:
                        return
                fd = guard.fileno()
                reload = ReleaseReload(
                    "team",
                    ["serve", a.thread, "--host", host, "--session", session, "--lock-fd", str(fd)],
                    enabled.is_file,
                    loaded,
                    fd,
                )
                registration = json.loads((member / "registration.json").read_text())

                def presence() -> bool | None:
                    try:
                        return is_session_live(registration)
                    except OSError:
                        return None  # An unreadable marker proves neither presence nor absence.

                def poll_watcher() -> None:
                    # A brief lock gap during native startup or handover is inconclusive.
                    missing = False
                    while enabled.is_file() and not (live := presence()):
                        if missing and live is False:
                            raise SessionEnded
                        missing = live is False
                        time.sleep(3)
                    reload.poll()

                ready = (lambda: codex_queue_available(session)) if host == "codex" else None
                gate = task.parent / f"codex-{session}.lock" if ready else member / "watch-delivery.lock"
                log_full = False
                while enabled.exists():
                    batch = retry_watcher_state(
                        lambda: wait_batch(member, ready, should_reload=poll_watcher), enabled=enabled
                    )
                    if batch:
                        with contextlib.ExitStack() as delivery:
                            if retry_watcher_state(lambda: delivery.enter_context(lock(gate)), enabled=enabled) is None:
                                break
                            if not enabled.exists():
                                break
                            if not presence() or (ready is not None and not ready()):
                                continue
                            receipt = deliver(host, session, batch)
                            # A pause disables new sends but must not release the locks
                            # before an already accepted wake is recorded on disk.
                            retry_watcher_state(lambda token=batch["token"]: acknowledge(member, token))
                            try:
                                watcher_log(f"{time.time()} {batch['token']} {receipt}", sys.stdout)
                            except OSError as exc:
                                if exc.errno != errno.ENOSPC:
                                    raise
                                if not log_full:
                                    log_full = True
                                    with contextlib.suppress(OSError):
                                        watcher_log("Watcher delivery log storage is full (ENOSPC).", sys.stderr)
                            else:
                                log_full = False
        except SessionEnded:
            return
        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            KeyError,
            subprocess.SubprocessError,
            sqlite3.Error,
        ) as exc:
            detail = str(exc) if isinstance(exc, DeliveryError) else type(exc).__name__
            if isinstance(exc, OSError) and exc.errno is not None:
                detail += f" (errno {exc.errno})"
            raise DeliveryError(f"{datetime.now(UTC).isoformat()} {host} watcher: {detail}") from None


@contextlib.contextmanager
def cli_stdout() -> Generator[None]:
    """Flush stdout at the CLI boundary and silence a disconnected output pipe."""
    stdout = sys.stdout
    closed = False
    try:
        yield
    except BrokenPipeError:
        if stdout is None:
            raise
        # A transport can also raise EPIPE. Suppress it only when stdout lost its reader.
        poller = select.poll()
        poller.register(stdout.fileno(), select.POLLOUT)
        closed = any(event & (select.POLLERR | select.POLLHUP) for _, event in poller.poll(0))
        if not closed:
            raise
    finally:
        if stdout is not None:
            try:
                stdout.flush()
            except BrokenPipeError:
                closed = True
            if closed:
                # Python can retry a failed buffered write while shutting down.
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), stdout.fileno())


def cli() -> None:
    os.umask(0o077)
    try:
        with cli_stdout():
            main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, sqlite3.Error) as exc:
        sys.exit(str(exc) or type(exc).__name__)


if __name__ == "__main__":
    cli()
