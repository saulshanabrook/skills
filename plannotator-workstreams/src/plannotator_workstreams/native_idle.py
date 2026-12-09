"""Read-only native evidence for a registered session and its descendants."""

import json
import sqlite3
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any, Literal
from uuid import UUID

from .session_live import session_root

BOUNDED_TREE_NODES = 64


@dataclass(frozen=True)
class CodexTerminal:
    kind: str
    at: datetime
    late_children: dict[str, datetime]


@dataclass(frozen=True)
class CodexRollout:
    terminal: CodexTerminal | None
    progress_at: datetime | None
    unauthorized_at: datetime | None
    successful_turn_at: datetime | None


def stamp(value: object) -> datetime | None:
    # Accept Z as a UTC suffix while rejecting it as a date-time separator.
    if isinstance(value, str) and "Z" not in value[:-1]:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return parsed.astimezone(UTC)
        except ValueError, OverflowError:
            pass
    return None


def file_version(path: Path) -> tuple[int, int, int, int, int]:
    # An observation spans several reads. Access time can change from our own reads.
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def log_records(path: Path, host: str, limit: int) -> tuple[list[dict[str, Any]], bool, bool]:
    """Read a bounded tail and, for Codex, the header that identifies its owner."""
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        offset = max(0, size - limit)
        header = []
        if offset and host == "codex":
            stream.seek(0)
            header.append(stream.readline(limit))
        stream.seek(max(0, offset - 1))
        if offset and stream.read(1) != b"\n":
            stream.readline(limit)
        tail = stream.read(max(0, size - stream.tell()))
    rows = []
    readable = True
    for line in header + tail.splitlines(keepends=True):
        try:
            if not line.endswith(b"\n"):
                raise ValueError("partial record")
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("invalid record")
            rows.append(row)
        except ValueError, RecursionError:
            readable = False
    return rows, bool(offset), readable


@contextmanager
def native_database(path: Path, *, deadline: float | None = None) -> Generator[sqlite3.Connection]:
    # A read-only connection cannot change database contents. SQLite may initialize WAL side files.
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0 if deadline is not None else 0.1)
    ) as db:
        if deadline is not None:
            if monotonic() >= deadline:
                raise ValueError("native observation budget exhausted")
            db.set_progress_handler(lambda: monotonic() >= deadline, 500)
        version = db.execute("PRAGMA data_version").fetchone()
        yield db
        if db.execute("PRAGMA data_version").fetchone() != version:
            raise ValueError("native state changed during observation")


def session_tree(
    root: str, children: Callable[[str], Iterable[object]], *, deadline: float | None = None
) -> Iterator[tuple[str, str | None]]:
    """Reject cycles or ambiguous ancestry, with optional observation bounds."""
    pending = [(root, None)]
    seen = {root}
    while pending:
        if deadline is not None and monotonic() >= deadline:
            raise ValueError("native observation budget exhausted")
        session, parent = pending.pop()
        yield session, parent
        for child in children(session):
            if (
                not isinstance(child, str)
                or not child
                or child in seen
                or (deadline is not None and len(seen) >= BOUNDED_TREE_NODES)
            ):
                raise ValueError("incomplete native session tree")
            seen.add(child)
            pending.append((child, session))


def agy_transcript(log: Path, session: str) -> bool:
    return log.parent.parts[-4:] == ("brain", session, ".system_generated", "logs") and log.name in (
        "transcript.jsonl",
        "transcript_full.jsonl",
    )


def agy_idle(
    log: Path,
    session: str,
    latest: datetime | None,
    now: datetime,
    *,
    deadline: float | None = None,
    observe_working: bool = False,
    latest_input: datetime | None = None,
    root_only: bool = False,
) -> dict[str, str] | None:
    if not agy_transcript(log, session) or latest is None or latest > now:
        return None
    with native_database(log.parents[4] / "conversation_summaries.db", deadline=deadline) as db:

        def children(sid: str) -> Iterator[object]:
            return (
                row[0]
                for row in db.execute(
                    """
                SELECT conversation_id FROM conversation_summaries WHERE parent_conversation_id=?
                UNION SELECT conversation_id FROM conversation_parents WHERE parent_id=?""",
                    (sid, sid),
                )
            )

        progress = latest
        tree = ((session, None),) if root_only else session_tree(session, children, deadline=deadline)
        for sid, parent in tree:
            rows = db.execute(
                """
                SELECT status, not_fully_idle, killed, last_modified_time, last_user_input_time,
                       parent_conversation_id, p.parent_id
                FROM conversation_summaries AS s LEFT JOIN conversation_parents AS p USING (conversation_id)
                WHERE s.conversation_id=?""",
                (sid,),
            ).fetchmany(2)
            if len(rows) != 1:
                return None
            (row,) = rows
            modified, user_input = map(stamp, row[3:5])
            if (
                modified is None
                or user_input is None
                or not user_input <= modified <= now
                or row[5] not in ("", parent or "")
                or row[6] not in (None, parent)
            ):
                return None
            if sid == session:
                if (
                    observe_working
                    and row[0] in ("CASCADE_RUN_STATUS_RUNNING", "CASCADE_RUN_STATUS_IDLE")
                    and row[1:3] == (1, 0)
                    and (latest_input <= user_input if latest_input is not None else latest <= modified)
                ):
                    # The active root can precede planner/tool records from the same turn.
                    return {"kind": "working", "at": modified.isoformat()}
                if modified < latest:
                    return None
                root_modified = modified
                root_end = {"kind": "CASCADE_RUN_STATUS_IDLE", "at": modified.isoformat()}
            if row[:3] != ("CASCADE_RUN_STATUS_IDLE", 0, 0):
                return None
            progress = max(progress, modified)
    if progress > root_modified:
        root_end["progress_at"] = progress.isoformat()
    return root_end


def codex_top_level(row: object, session: str) -> bool:
    """Rollout events inherit their session identity from the native header."""
    if not isinstance(row, dict) or row.get("type") != "session_meta" or row.get("isSidechain"):
        return False
    meta = row.get("payload")
    return (
        isinstance(meta, dict)
        and meta.get("id") == session
        and meta.get("source") in ("cli", "vscode", "exec")
        and meta.get("thread_source", "user") == "user"
        and meta.get("parent_thread_id") is None
    )


def codex_turn_event(
    kind: object, payload: object, session: str
) -> Literal["work", "task_started", "task_complete"] | None:
    """Recognize work and completion on the registered session's root turn."""
    if not isinstance(payload, dict) or payload.get("thread_id", session) != session:
        return None
    root = payload.get("root_turn_id")
    if root is not None and root != payload.get("turn_id"):
        return None
    if kind in ("response_item", "turn_context"):
        return "work"
    if kind == "event_msg":
        event = payload.get("type")
        if event in ("task_complete", "task_started"):
            return event
        if event in (
            "turn_aborted",
            "user_message",
            "agent_message",
            "agent_reasoning",
            "item_started",
            "item_completed",
            "exec_command_begin",
            "exec_command_end",
        ):
            return "work"
    return None


def codex_child_completion_id(payload: dict[str, Any], session: str) -> str | None:
    match payload:
        case {
            "thread_id": owner,
            "started_at_ms": started,
            "completed_at_ms": completed,
            "item": {
                "type": "SubAgentActivity",
                "kind": "completed",
                "id": str(item_id),
                "agent_thread_id": str(child),
            },
        } if (
            owner == session
            and child != session
            and item_id
            and type(started) is int
            and type(completed) is int
            and 0 < started <= completed
        ):
            try:
                if str(UUID(child)) == child:
                    return child
            except ValueError:
                pass
    return None


def codex_rollout(rows: list[dict[str, Any]], session: str, parent: str | None, now: datetime) -> CodexRollout | None:
    if not rows or rows[0].get("type") != "session_meta":
        return None
    meta = rows[0].get("payload")
    if not isinstance(meta, dict) or meta.get("id") != session:
        return None
    source = meta.get("source")
    if parent is None:
        if not codex_top_level(rows[0], session):
            return None
    else:
        sub = source.get("subagent") if isinstance(source, dict) else None
        spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
        if (
            not isinstance(spawn, dict)
            or spawn.get("parent_thread_id") != parent
            or meta.get("parent_thread_id", parent) != parent
            or meta.get("thread_source", "subagent") != "subagent"
        ):
            return None

    terminal = turn = root_turn = latest = progress = unauthorized = successful_turn = None
    completed_turns: set[str] = set()
    late_children: dict[str, datetime] = {}
    for row in rows[1:]:
        kind, payload = row.get("type"), row.get("payload")
        if kind == "session_meta" or row.get("isSidechain") or not isinstance(payload, dict):
            return None
        if payload.get("thread_id", session) != session:
            return None
        event = payload.get("type") if kind == "event_msg" else None
        if kind == "token_usage_record" or event == "token_count":
            continue
        when = stamp(row.get("timestamp"))
        if when is None or when > now:
            return None
        turn_id = payload.get("turn_id")
        # The parent can log a child's completion against an earlier completed turn.
        if (
            parent is None
            and terminal is not None
            and event == "item_completed"
            and latest is not None
            and when >= latest
            and isinstance(turn_id, str)
            and turn_id in completed_turns
            and payload.get("root_turn_id", turn_id) == turn_id
            and (child := codex_child_completion_id(payload, session)) is not None
        ):
            late_children[child] = max(when, late_children.get(child, when))
            continue
        latest = max(latest, when) if latest else when
        if parent is None and codex_turn_event(kind, payload, session):
            progress = max(progress, when) if progress else when
        if event in ("task_complete", "turn_aborted"):
            expected_root = turn_id if parent is None else root_turn
            if (
                not isinstance(turn_id, str)
                or not turn_id
                or turn not in (None, turn_id)
                or when < latest
                or expected_root is not None
                and payload.get("root_turn_id", expected_root) != expected_root
            ):
                return None
            terminal = (event, when)
            turn = root_turn = None
            if parent is None and event == "task_complete" and turn_id not in completed_turns:
                error = payload.get("error")
                if isinstance(error, dict) and error.get("codex_error_info") == "unauthorized":
                    unauthorized = when
                elif error is None:
                    successful_turn = when
                    unauthorized = None
                completed_turns.add(turn_id)
        else:
            terminal = None
            if event == "task_started" or kind == "turn_context":
                if not isinstance(turn_id, str) or not turn_id:
                    return None
                turn = turn_id
                root_turn = payload.get("root_turn_id")
                if parent is None and root_turn not in (None, turn_id):
                    return None
            elif turn_id is not None:
                if turn is not None and turn_id != turn:
                    return None
                turn = turn_id
    return CodexRollout(
        CodexTerminal(*terminal, late_children) if terminal is not None else None,
        progress,
        unauthorized,
        successful_turn,
    )


def codex_idle(
    log: Path,
    session: str,
    root_end: CodexTerminal,
    now: datetime,
    limit: int,
    *,
    deadline: float | None = None,
    root_only: bool = False,
) -> dict[str, str] | None:
    home = session_root("codex", session, log)
    unverified_children = root_end.late_children.copy()
    progress = root_end.at
    with (
        native_database(home / "state_5.sqlite", deadline=deadline) as state,
        native_database(home / "queue_1.sqlite", deadline=deadline) as queue,
    ):

        def children(sid: str) -> Iterator[object]:
            for child, status in state.execute(
                "SELECT child_thread_id, status FROM thread_spawn_edges WHERE parent_thread_id=?", (sid,)
            ):
                if status not in ("open", "closed"):
                    raise ValueError("unknown native edge status")
                yield child

        if state.execute("SELECT 1 FROM thread_spawn_edges WHERE child_thread_id=? LIMIT 1", (session,)).fetchone():
            return None
        logs = {}
        tree = ((session, None),) if root_only else session_tree(session, children, deadline=deadline)
        for sid, parent in tree:
            row = state.execute("SELECT rollout_path FROM threads WHERE id=?", (sid,)).fetchone()
            if not row or not isinstance(row[0], str):
                return None
            path = Path(row[0])
            if not path.is_absolute() or parent is None and path != log:
                return None
            if queue.execute("SELECT 1 FROM queued_items WHERE thread_id=? LIMIT 1", (sid,)).fetchone():
                return None
            if parent is not None:
                logs[path] = file_version(path)
                child_rows, _, readable = log_records(path, "codex", limit)
                child = codex_rollout(child_rows, sid, parent, now) if readable else None
                if child is None or child.terminal is None:
                    return None
                progress = max(progress, child.terminal.at)
                if parent == session:
                    progress = max(progress, unverified_children.pop(sid, progress))
        if not root_only and (
            unverified_children or any(file_version(path) != initial for path, initial in logs.items())
        ):
            return None
    evidence = {"kind": root_end.kind, "at": root_end.at.isoformat()}
    if progress > root_end.at:
        evidence["progress_at"] = progress.isoformat()
    return evidence
