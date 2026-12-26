"""Native session identities and Inbox registrations."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG

from . import team
from .native_session import session_id

HOST_ALIASES = {**team.LEGACY_NATIVE_HOSTS, **{host: host for host in team.HOSTS}}


@dataclass(frozen=True)
class Owner:
    host: str
    session: str


def native_owner(host: object, session: object) -> Owner | None:
    if not isinstance(host, str) or host not in HOST_ALIASES or not isinstance(session, str):
        return None
    try:
        host = HOST_ALIASES[host]
        return Owner(host, session_id(host, session))
    except ValueError:
        return None


def registered_by_session(owners: Iterable[Owner | None]) -> dict[str, Owner]:
    matches: dict[str, set[Owner]] = {}
    for owner in owners:
        if owner is not None:
            matches.setdefault(owner.session, set()).add(owner)
    return {session: next(iter(group)) for session, group in matches.items() if len(group) == 1}


def enabled_owners(roster: Path, *, hosts: Iterable[str] = team.HOSTS) -> set[Owner]:
    """List enabled delivery roots without treating unreadable markers as absent."""
    enabled = set()
    for host in hosts:
        try:
            members = list((roster / host).iterdir())
        except FileNotFoundError:
            continue
        for member in members:
            if not (owner := native_owner(host, member.name)):
                continue
            try:
                if S_ISREG((member / "enabled").stat().st_mode):
                    enabled.add(owner)
            except FileNotFoundError:
                continue
    return enabled


def registrations(
    thread: str, journal: Path, *, project: Path | None = None, known_sessions: set[str] | None = None
) -> dict[str, Owner]:
    """Match identities to the exact thread, journal, and optionally the canonical project."""
    owners: list[Owner] = []
    for file in team.roster_dir(thread).glob("*/*/registration.json"):
        try:
            registration = json.loads(file.read_text())
            owner = native_owner(file.parent.parent.name, file.parent.name)
            if (
                owner is None
                or registration["thread"] != thread
                or registration["host"] != owner.host
                or registration["session"] != owner.session
                or Path(registration["journal"]).resolve() != journal.resolve()
            ):
                continue
            # Exact delivery spans worktrees registered in this same Inbox journal.
            if known_sessions is not None:
                known_sessions.add(owner.session)
            if project is not None:
                peer_project = Path(registration["project"])
                if not peer_project.is_absolute() or peer_project.resolve(strict=True) != project:
                    continue
            owners.append(owner)
        except OSError, ValueError, KeyError, TypeError:
            continue
    return registered_by_session(owners)


def message_owner(message: team.InboxMessage, registered_sessions: Mapping[str, Owner] | None) -> Owner | None:
    author = message.get("author") or {}
    if author.get("kind") != "agent":
        return None
    host, session = author.get("host"), author.get("session")
    if host is None and isinstance(session, str) and registered_sessions is not None:
        return registered_sessions.get(session)
    return native_owner(host, session)


def journal_owner(message: team.InboxMessage, registered: Mapping[str, Owner]) -> Owner | None:
    owner = message_owner(message, registered)
    return owner if owner and registered.get(owner.session) == owner else None
