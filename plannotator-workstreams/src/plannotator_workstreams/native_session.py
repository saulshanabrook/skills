"""Read the launch directory for an exact registered native session."""

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID

DSH_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def session_id(host: str, value: str) -> str:
    """Canonicalize UUID hosts and keep opaque DSH identifiers safe in paths and globs."""
    if host != "dsh":
        return str(UUID(value))
    if not DSH_SESSION.fullmatch(value):
        raise ValueError("Expected a native DSH session ID")
    return value


def require_dsh_root(session: str, thread: str | None = None) -> None:
    if thread is not None and thread != os.getenv("WORKSTREAM_DSH_THREAD"):
        raise ValueError("Use the thread bound to this DSH root")
    if not session or session != os.getenv("DSH_SESSION_ID") or session != os.getenv("DSH_WORKSTREAM_ROOT"):
        raise ValueError("Use the matching root DSH session launched by Workstreams")


def _transcript_directory(log: Path, host: str, session: str) -> object:
    # A rollout header can contain long instructions. Keep reads to the prefix.
    budget = 1024 * 1024
    with log.open("rb") as stream:
        for _ in range(64):
            line = stream.readline(budget)
            if not line.endswith(b"\n"):
                break
            budget -= len(line)
            row = json.loads(line)
            if not isinstance(row, dict):
                continue
            if host == "codex" and row.get("type") == "session_meta":
                payload = row.get("payload")
                if isinstance(payload, dict) and payload.get("id") == session:
                    return payload.get("cwd")
            elif (
                host == "claude"
                and row.get("sessionId") == session
                and row.get("isSidechain") is False
                and "cwd" in row
            ):
                return row["cwd"]
    return None


def _antigravity_directory(log: Path, session: str) -> str | None:
    if log.parent.parts[-4:] != ("brain", session, ".system_generated", "logs") or log.name not in (
        "transcript.jsonl",
        "transcript_full.jsonl",
    ):
        return None
    database = log.parents[4] / "conversation_summaries.db"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
        row = conn.execute(
            "SELECT workspace_uris FROM conversation_summaries WHERE conversation_id=?",
            (session,),
        ).fetchone()
    roots = json.loads(row[0]) if row else None
    if not isinstance(roots, list) or len(roots) != 1 or not isinstance(roots[0], str):
        return None
    uri = urlsplit(roots[0])
    if uri.scheme != "file" or uri.netloc.lower() not in ("", "localhost") or uri.query or uri.fragment:
        return None
    return unquote(uri.path, errors="strict")


def launch_directory(registration: dict[str, Any]) -> Path | None:
    """Return an absolute native directory without resolving its symlinks."""
    host, session, log_path = (registration.get(key) for key in ("host", "session", "log"))
    if not session or not isinstance(log_path, str):
        return None
    log = Path(log_path)
    if not log.is_absolute():
        return None
    try:
        if host == "agy":
            cwd = _antigravity_directory(log, session)
        elif host in ("codex", "claude"):
            cwd = _transcript_directory(log, host, session)
        else:
            return None
    except OSError, ValueError, sqlite3.Error:
        return None
    if isinstance(cwd, str) and Path(cwd).is_absolute():
        return Path(cwd)
    return None
