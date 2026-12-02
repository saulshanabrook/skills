"""Project explicit Inbox handoffs from accepted messages and child receipts."""

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import UUID

from . import team
from .legacy_compat import LEGACY_NATIVE_HOSTS

HANDOFF_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
ACTIONS = ("accept", "deliver", "wait", "reopen", "transfer", "take")
MARKER_START = re.compile(rf"Handoff:[ \t]+({HANDOFF_ID.pattern})[ \t]+")
MARKER = re.compile(rf"{MARKER_START.pattern}({'|'.join(ACTIONS)})(?:[ \t]+(\S.*))?")
HOST_ALIASES = {**LEGACY_NATIVE_HOSTS, **{host: host for host in team.HOSTS}}


@dataclass(frozen=True)
class Owner:
    host: str
    session: str


@dataclass(frozen=True)
class ChildReceipt:
    handoff_id: str
    child_id: str
    owner: Owner
    summary: str
    completed: bool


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


def native_owner(host, session):
    if not isinstance(host, str) or host not in HOST_ALIASES or not isinstance(session, str):
        return None
    try:
        return Owner(HOST_ALIASES[host], str(UUID(session)))
    except ValueError:
        return None


def delegated_receipt(member, action, handoff_id, child_id, summary=None):
    """Persist explicit dispatch and a replayable completion receipt."""
    if not handoff_id or not HANDOFF_ID.fullmatch(handoff_id):
        raise ValueError("Supply a valid handoff ID")
    if child_id and child_id.startswith("/root/"):
        raise ValueError(
            "Use the native child UUID from the spawn event for --child. The /root/ path is its task name."
        )
    if not child_id or not HANDOFF_ID.fullmatch(child_id):
        raise ValueError("Supply a valid native child ID")
    if not (member / "registration.json").is_file():
        raise ValueError("Register this session before tracking a delegated handoff")
    summary = (summary or "").strip() if action == "dispatch" else ""
    if action == "dispatch" and not summary:
        raise ValueError("Supply the result you owe to the thread")
    directory = member / "handoffs"
    directory.mkdir(exist_ok=True)
    dispatch = directory / f"{handoff_id}.json"
    with team.lock(directory / "receipts.lock"):
        if action == "dispatch":
            record = {"child_id": child_id, "summary": summary}
            if dispatch.exists() and json.loads(dispatch.read_text()) != record:
                raise ValueError(f"Handoff {handoff_id!r} is already bound to a different dispatch")
            team.save(dispatch, record)
        else:
            (directory / f"{handoff_id}.{child_id}.done").touch(exist_ok=True)


def session_handoffs(thread, owner):
    roster = team.roster_dir(thread)
    member = roster / owner.host / owner.session
    registration = json.loads((member / "registration.json").read_text())
    receipts = []
    for dispatch in roster.glob("*/*/handoffs/*.json"):
        parent = native_owner(dispatch.parent.parent.parent.name, dispatch.parent.parent.name)
        if parent is None or not HANDOFF_ID.fullmatch(dispatch.stem):
            continue
        record = json.loads(dispatch.read_text())
        child_id = record["child_id"]
        summary = record["summary"]
        if not isinstance(child_id, str) or not HANDOFF_ID.fullmatch(child_id) or not isinstance(summary, str):
            raise ValueError(f"Invalid delegated handoff receipt {dispatch}")
        complete = dispatch.with_name(f"{dispatch.stem}.{child_id}.done").is_file()
        receipts.append(ChildReceipt(dispatch.stem, child_id, parent, summary, complete))
    messages = team.project_history(Path(registration["journal"]), thread)
    if thread not in messages:
        raise ValueError("Thread not found in the registered Inbox journal")
    owners = (native_owner(path.parent.parent.name, path.parent.name) for path in roster.glob("*/*/registration.json"))
    return project_handoffs((message for _, message in messages.values()), receipts, registered_by_session(owners))


def registered_by_session(owners):
    matches = {}
    for owner in owners:
        if owner is not None:
            matches.setdefault(owner.session, set()).add(owner)
    return {session: next(iter(group)) for session, group in matches.items() if len(group) == 1}


def message_owner(message, registered_sessions):
    author = message.get("author") or {}
    if author.get("kind") != "agent":
        return None
    host, session = author.get("host"), author.get("session")
    if host is None and isinstance(session, str) and registered_sessions is not None:
        return registered_sessions.get(session)
    return native_owner(host, session)


def project_handoffs(
    messages,
    receipts=(),
    registered_sessions=None,
    *,
    rejected_acceptances: list[tuple[str, str, Owner | None]] | None = None,
):
    """Replay one thread's deduplicated messages in first-append order.

    The supplied receipts belong to the same thread. Retain completed receipts
    after posting so that a later replay can verify the delivery.
    """
    entries = {}
    for receipt in receipts:
        if receipt.completed:
            entries.setdefault(receipt.handoff_id, Handoff(receipt.owner, receipt.summary))

    for message in messages:
        owner = message_owner(message, registered_sessions)
        if owner is None and (rejected_acceptances is None or (message.get("author") or {}).get("kind") != "agent"):
            continue
        _, _, _, _, body = team.record_headers(message.get("body") or "")
        first, _, content = body.partition("\n")
        match = MARKER.fullmatch(first.rstrip())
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
