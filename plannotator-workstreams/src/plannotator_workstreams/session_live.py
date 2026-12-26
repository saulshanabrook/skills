"""Check whether a registered native session is already active on this Mac."""

import fcntl
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from .native_session import session_id


def session_root(host: str, session: str, log: Path) -> Path:
    """Use the recorded transcript's native layout when it identifies the home."""
    if host == "codex":
        if log.name.endswith(f"-{session}.jsonl"):
            if len(log.parts) >= 6 and log.parts[-5] == "sessions":
                return log.parents[4]
            if log.parent.name == "archived_sessions":
                return log.parents[1]
        return Path(os.environ.get("CODEX_HOME") or "~/.codex").expanduser()
    if host == "claude":
        if len(log.parts) >= 4 and log.parts[-3] == "projects" and log.name == f"{session}.jsonl":
            return log.parents[2]
        return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()
    if (
        len(log.parts) >= 6
        and log.parts[-5:-1] == ("brain", session, ".system_generated", "logs")
        and log.name in ("transcript.jsonl", "transcript_full.jsonl")
    ):
        return log.parents[4]
    return Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or "~/.gemini/antigravity-cli").expanduser()


def claude_session_live(directory: Path, session: str) -> bool:
    for marker in directory.glob("*.json"):
        if not marker.stem.isdecimal():
            continue
        pid = int(marker.stem)
        if pid <= 0:
            continue
        try:
            record = json.loads(marker.read_text(encoding="utf-8"))
        except FileNotFoundError, ValueError:
            continue
        if (
            not isinstance(record, dict)
            or record.get("sessionId") != session
            or record.get("pid") != pid
            or record.get("kind") != "interactive"
            or record.get("pidDomain") != "darwin"
        ):
            continue
        proc_start = record.get("procStart")
        if not isinstance(proc_start, str) or not proc_start:
            continue
        # macOS ps truncates the command field unless it is the last column.
        proc = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(pid), "-o", "lstart=", "-o", "comm="],
            env=os.environ | {"LC_ALL": "C", "TZ": "UTC"},
            capture_output=True,
            text=True,
            check=False,
        )
        fields = proc.stdout.split(None, 5)
        if (
            proc.returncode == 0
            and len(fields) == 6
            and Path(fields[5].strip()).name == "claude"
            and fields[:5] == proc_start.split()
        ):
            return True
    return False


def dsh_mount_pid(session: str) -> int | None:
    # Match the TUI's own mount ledger, including parked sessions.
    try:
        mounts = json.loads((Path.home() / ".dsh-tui/session-mounts.json").read_text())
    except FileNotFoundError:
        return None
    if not isinstance(mounts, dict) or mounts.get("version") != 1 or not isinstance(mounts.get("owners"), list):
        raise ValueError("Invalid DSH session mount ledger")
    for owner in mounts["owners"]:
        if not isinstance(owner, dict) or not isinstance(owner.get("sessionIds"), list):
            raise ValueError("Invalid DSH session mount")
        pid = owner.get("pid")
        if type(pid) is not int or not 0 < pid <= 2**31 - 1 or type(owner.get("startedAt")) not in (int, float):
            raise ValueError("Invalid DSH session owner")
        if session not in owner["sessionIds"]:
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass  # The process exists but belongs to a different user.
        return pid
    return None


def is_session_live(registration: dict[str, Any]) -> bool:
    host = registration["host"]
    session = session_id(host, registration["session"])
    if host == "dsh":
        return dsh_mount_pid(session) is not None
    log = Path(registration.get("log", "")).expanduser()
    root = session_root(host, session, log)
    if host == "claude":
        return claude_session_live(root / "sessions", session)

    lock_directory = "thread-writer-locks" if host == "codex" else "presence"
    path = root / lock_directory / f"{session}.lock"
    try:
        with path.open("rb") as stream:
            # The empty marker persists when a host exits. A held lock identifies an active owner.
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False
