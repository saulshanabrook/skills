"""Project explicit Inbox handoffs including historical named waits and transfers."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from uuid import UUID

from . import team
from .legacy_compat import HISTORICAL_HANDOFF_ACTIONS, LEGACY_NATIVE_HOSTS

HANDOFF_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
ACTIONS = ("accept", "deliver")
MARKER_START = re.compile(rf"Handoff:[ \t]+({HANDOFF_ID.pattern})[ \t]+")
MARKER = re.compile(rf"{MARKER_START.pattern}({'|'.join(ACTIONS)})(?:[ \t]+(\S.*))?")
REPLAY_MARKER = re.compile(
    rf"{MARKER_START.pattern}({'|'.join((*ACTIONS, *HISTORICAL_HANDOFF_ACTIONS))})(?:[ \t]+(\S.*))?"
)
HOST_ALIASES = {**LEGACY_NATIVE_HOSTS, **{host: host for host in team.HOSTS}}


@dataclass(frozen=True)
class Owner:
    host: str
    session: str


@dataclass(frozen=True)
class Handoff:
    owner: Owner
    summary: str
    state: str = "open"
    dependency: str = ""
    waited_since: str = ""
    transfer_to: Owner | None = None
    # Inbox event that most recently assigned or reopened this obligation.
    obligation_source: str | None = None
    acceptance_source: str | None = None
    source_ids: tuple[str, ...] = ()


def native_owner(host: object, session: object) -> Owner | None:
    if not isinstance(host, str) or host not in HOST_ALIASES or not isinstance(session, str):
        return None
    try:
        return Owner(HOST_ALIASES[host], str(UUID(session)))
    except ValueError:
        return None


def registered_by_session(owners: Iterable[Owner | None]) -> dict[str, Owner]:
    matches: dict[str, set[Owner]] = {}
    for owner in owners:
        if owner is not None:
            matches.setdefault(owner.session, set()).add(owner)
    return {session: next(iter(group)) for session, group in matches.items() if len(group) == 1}


def message_owner(message: team.InboxMessage, registered_sessions: Mapping[str, Owner] | None) -> Owner | None:
    author = message.get("author") or {}
    if author.get("kind") != "agent":
        return None
    host, session = author.get("host"), author.get("session")
    if host is None and isinstance(session, str) and registered_sessions is not None:
        return registered_sessions.get(session)
    return native_owner(host, session)


def project_handoffs(
    messages: Iterable[team.InboxMessage],
    *,
    registered_sessions: Mapping[str, Owner] | None = None,
    rejected_acceptances: list[tuple[str, str, Owner | None]] | None = None,
) -> dict[str, Handoff]:
    """Replay one thread’s deduplicated messages in first-append order."""
    entries: dict[str, Handoff] = {}
    for message in messages:
        owner = message_owner(message, registered_sessions)
        if owner is None and (rejected_acceptances is None or (message.get("author") or {}).get("kind") != "agent"):
            continue
        _, _, _, _, body = team.record_headers(message.get("body") or "")
        first, _, content = body.partition("\n")
        match = REPLAY_MARKER.fullmatch(first.rstrip())
        if match is None:
            continue
        handoff_id, action, detail = match.groups()
        source = message.get("id")
        if action == "accept" and not detail and rejected_acceptances is not None and source:
            rejected_acceptances.append((source, handoff_id, owner))
        if owner is None:
            continue
        evidence = (source,) if source else ()
        current = entries.get(handoff_id)
        if action == "accept" and current is None and detail:
            entries[handoff_id] = Handoff(
                owner, detail, obligation_source=source, acceptance_source=source, source_ids=evidence
            )
            continue
        if current is None or current.state == "delivered":
            continue
        evidence = (*current.source_ids, *evidence)
        if action == "take" and not detail and current.transfer_to == owner:
            entries[handoff_id] = replace(
                current, owner=owner, transfer_to=None, obligation_source=source, source_ids=evidence
            )
            continue
        if current.owner != owner:
            continue
        if action == "deliver" and not detail and content.strip():
            entries[handoff_id] = replace(current, state="delivered", transfer_to=None, source_ids=evidence)
        elif action == "wait" and detail and current.state == "open":
            entries[handoff_id] = replace(
                current,
                state="waiting",
                dependency=detail,
                waited_since=message.get("created_at") or "",
                source_ids=evidence,
            )
        elif action == "reopen" and not detail and current.state == "waiting":
            entries[handoff_id] = replace(
                current, state="open", dependency="", waited_since="", obligation_source=source, source_ids=evidence
            )
        elif action == "transfer" and detail:
            host, _, session = detail.partition("/")
            next_owner = native_owner(host, session)
            if next_owner and next_owner != owner:
                entries[handoff_id] = replace(current, transfer_to=next_owner, source_ids=evidence)
    return entries
