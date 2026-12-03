"""Project startup observations from local launch attempts and Inbox messages."""

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import team
from .handoffs import native_owner

HELLO = "Hello: registered and subscribed"
HELLO_LABEL = re.compile(team.HOST_LABEL.pattern, re.IGNORECASE)


def _timestamp(value: object) -> datetime | None:
    # Accept Z as a UTC suffix while rejecting it as a date-time separator.
    if isinstance(value, str) and "Z" not in value[:-1]:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is not None:
                return parsed
        except ValueError:
            pass
    return None


def _latest_attempts(roster: Path, now: datetime) -> dict[str, tuple[datetime, Path, dict[str, Any], dict[str, Any]]]:
    latest = {}
    for path in sorted((roster / "startup").glob("*.json")):
        try:
            attempt = json.loads(path.read_text(encoding="utf-8"))
            started = _timestamp(attempt["started_at"])
            if started is None or started > now or attempt["attempt_id"] != path.stem:
                continue
            if not isinstance(attempt["project"], str) or not isinstance(attempt["hosts"], dict):
                continue
        except OSError, TypeError, KeyError, ValueError:
            continue
        for host, expected in attempt["hosts"].items():
            if (
                host in team.HOSTS
                and isinstance(expected, dict)
                and type(expected.get("expects_hello")) is bool
                and isinstance(expected.get("cwd"), str)
                and isinstance(expected.get("prior_sessions"), list)
                and (host not in latest or started >= latest[host][0])
            ):
                latest[host] = started, path, attempt, expected
    return latest


def startup_findings(thread: dict[str, Any], now: datetime) -> list[dict[str, Any]]:
    """Describe missing observations for each host's latest startup attempt."""
    thread_id = thread["thread_id"]
    roster = team.roster_dir(thread_id)
    findings = []
    for host, (started, receipt, attempt, expected) in sorted(_latest_attempts(roster, now).items()):
        failure = attempt.get("dispatch_failure")
        expects_hello = expected["expects_hello"]
        # Ordinary resumes already have a registration and need no new hello.
        if not expects_hello and not failure:
            continue
        resumed = expected.get("resumed_session")
        registrations = {}
        paths = sorted((roster / host).glob("*/registration.json")) if expects_hello else ()
        for path in paths:
            session = path.parent.name
            if (resumed and session != resumed) or (not resumed and session in expected["prior_sessions"]):
                continue
            if native_owner(host, session) is None:
                continue
            try:
                with path.open(encoding="utf-8") as stream:
                    registration = json.load(stream)
                    # A join atomically replaces this file. Use the inode we read.
                    registered_at = datetime.fromtimestamp(os.fstat(stream.fileno()).st_mtime, UTC)
                if (
                    started <= registered_at <= now
                    and registration["thread"] == thread_id
                    and registration["host"] == host
                    and registration["session"] == session
                    and registration["project"] == attempt["project"]
                ):
                    registrations[session] = path
            except OSError, TypeError, KeyError, ValueError:
                continue
        for message in thread["messages"] if registrations else ():
            author = message.get("author") or {}
            author_host = author.get("host")
            owner = native_owner(host if author_host is None else author_host, author.get("session"))
            if (
                author.get("kind") != "agent"
                or owner is None
                or owner.host != host
                or owner.session not in registrations
            ):
                continue
            if author_host is None and any(
                (roster / other / owner.session / "registration.json").is_file()
                for other in team.HOSTS
                if other != host
            ):
                continue
            posted = _timestamp(message.get("created_at"))
            body = message.get("body")
            if (
                posted is not None
                and started <= posted <= now
                and isinstance(body, str)
                and team.message_content(body, host_label=HELLO_LABEL).strip() == HELLO
            ):
                break
        else:
            kind = "silent_joiner" if registrations else "not_started"
            evidence = {
                "receipt": str(receipt),
                "registrations": [{"session": session, "path": str(path)} for session, path in registrations.items()],
            }
            if failure:
                kind = "launch_failed"
                evidence["dispatch_failure"] = failure
            findings.append(
                {
                    "type": kind,
                    "host": host,
                    "attempt_id": receipt.stem,
                    "started_at": started.isoformat(),
                    "cwd": expected["cwd"],
                    "resumed_session": resumed,
                    "elapsed_seconds": int((now - started).total_seconds()),
                    "evidence": evidence,
                }
            )
    return findings
