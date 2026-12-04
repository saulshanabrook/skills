"""First-append replay and read-back for explicitly offered work."""

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

from . import team
from .handoffs import Owner, message_owner, native_owner, registered_by_session
from .workstream_model import COMPLETED_STAGES, QUEUE_WIP_CAP

type Lane = Literal["decide", "build"]

ITEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
SOURCE = team.THREAD_ID.pattern
OFFER = re.compile(rf"Offers: ({ITEM.pattern}) ({SOURCE}(?:/T[1-9][0-9]*)?) — (\S.*)")
REQUEST = re.compile(rf"(Claims|Releases): ({ITEM.pattern}) ({SOURCE}) ({KEY.pattern})")
CANCEL = re.compile(rf"Cancels: ({ITEM.pattern}) ({SOURCE}) — (\S.*)")
MARKERS = ("Offers:", "Claims:", "Releases:", "Cancels:")


@dataclass(frozen=True)
class Offer:
    item: str
    scope: str
    lane: Lane
    title: str
    authority: Owner
    source: str
    predecessor: str
    owner: Owner | None = None
    retired: bool = False


@dataclass(frozen=True)
class Outcome:
    item: str
    source: str | None
    status: Literal["accepted", "rejected", "unknown"]
    predecessor: str | None = None
    winner: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Queue:
    offers: dict[str, Offer]
    available: tuple[Offer, ...]
    awaiting_release: tuple[Offer, ...]
    rejected: tuple[tuple[Outcome, Owner | None], ...]
    requests: dict[tuple[Owner, str], tuple[str, str, str, Outcome]]


def queue_line(message: team.InboxMessage) -> str:
    return team.message_content(message.get("body") or "").split("\n", 1)[0].rstrip()


def journal_owner(message: team.InboxMessage, registered: Mapping[str, Owner]) -> Owner | None:
    owner = message_owner(message, registered)
    return owner if owner and registered.get(owner.session) == owner else None


def scope_lane(entries: team.DecisionEntries, scope: str) -> Lane | None:
    """Find an active direct topic or exact deliverable decision revision."""
    if "/" in scope:
        for entry in entries:
            topic = entry.topic
            if topic and topic.key == scope and not topic.revision and entry.stage not in COMPLETED_STAGES:
                if topic.process == "FIX":
                    return "build"
                if topic.process in ("EXPLORE", "CONSENT"):
                    return "decide"
        return None
    decision = entries.revisions.get(scope)
    if (
        decision is None
        or decision.agreement is None
        or decision.agreement.no_delivery
        or decision.stage in COMPLETED_STAGES
    ):
        return None
    if any(entry.message_id == scope and entry.topic is None for entry in entries) or any(
        entry.topic and entry.topic.revision == scope and not entry.topic.reopening for entry in entries
    ):
        return "build"
    return None


def replay_queue(messages: Sequence[team.InboxMessage], registered: Mapping[str, Owner]) -> Queue:
    """Only first versions participate, including authors and lifecycle witnesses."""
    seen: set[str] = set()
    first: dict[str, team.InboxMessage] = {}
    offers: dict[str, Offer] = {}
    rejected: list[tuple[Outcome, Owner | None]] = []
    requests: dict[tuple[Owner, str], tuple[str, str, str, Outcome]] = {}
    wip: Counter[str] = Counter()
    thread = messages[0].get("thread_id") if messages else None
    lifecycle: team.DecisionEntries | None = None

    def active_lane(scope: str) -> Lane | None:
        nonlocal lifecycle
        if lifecycle is None:
            lifecycle = team.decision_entries({"messages": first.values()})
        return scope_lane(lifecycle, scope)

    for message in messages:
        if message.get("thread_id") != thread:
            continue
        source = message["id"]
        if source in seen:
            continue
        seen.add(source)
        line = queue_line(message)
        if not line.startswith(MARKERS):
            first[source] = message | {"questions": None}
            lifecycle = None
            continue
        owner = journal_owner(message, registered)
        if offer := OFFER.fullmatch(line):
            item, scope, title = offer.groups()
            witness = first.get(scope.partition("/")[0])
            lane = active_lane(scope) if witness else None
            if item in offers:
                reason = "Offer already exists"
            elif owner is None or witness is None or journal_owner(witness, registered) != owner or lane is None:
                reason = "Offer lacks authority for an active scope"
            else:
                offers[item] = Offer(item, scope, lane, title, owner, source, source)
                continue
        elif request := REQUEST.fullmatch(line):
            action, item, expected, key = request.groups()
            current = offers.get(item)
            if owner is None or message.get("idempotency_key") != f"team/{owner.session}/{key}":
                rejected.append((Outcome(item, source, "rejected", reason="Unauthenticated transition"), owner))
                continue
            request_key = (owner, key)
            args = (action, item, expected)
            if previous := requests.get(request_key):
                if previous[:3] != args:
                    rejected.append((Outcome(item, source, "rejected", reason="Retry key already used"), owner))
                continue
            winner = current.predecessor if current and current.owner else None
            predecessor = current.predecessor if current else None
            if current is None or current.retired:
                reason = "No active offer"
            elif current.predecessor != expected:
                reason = "Predecessor changed"
            elif action == "Claims":
                if current.owner is not None:
                    reason = "Item already claimed"
                elif wip[owner.host] >= QUEUE_WIP_CAP:
                    reason = "Host WIP limit reached"
                elif active_lane(current.scope) != current.lane:
                    reason = "Offer scope is no longer active"
                else:
                    reason = None
                    winner = source
                    offers[item] = replace(current, owner=owner, predecessor=source)
                    wip[owner.host] += 1
            elif current.owner != owner:
                reason = "Release requires the exact claim owner"
            else:
                reason = None
                winner = None
                offers[item] = replace(current, owner=None, predecessor=source)
                wip[owner.host] -= 1
            outcome = Outcome(item, source, "rejected" if reason else "accepted", predecessor, winner, reason)
            requests[request_key] = (*args, outcome)
            if reason:
                rejected.append((outcome, owner))
            continue
        elif cancel := CANCEL.fullmatch(line):
            item, expected, _ = cancel.groups()
            current = offers.get(item)
            if current is None or current.retired or current.predecessor != expected or current.authority != owner:
                reason = "Cancellation requires the current predecessor and exact offer authority"
            else:
                if current.owner:
                    wip[current.owner.host] -= 1
                offers[item] = replace(current, owner=None, predecessor=source, retired=True)
                continue
        else:
            item, reason = "", "Invalid queue marker"
        rejected.append((Outcome(item, source, "rejected", reason=reason), owner))

    available = tuple(
        offer
        for offer in offers.values()
        if not offer.retired and offer.owner is None and active_lane(offer.scope) == offer.lane
    )
    awaiting_release = tuple(
        offer for offer in offers.values() if offer.owner is not None and active_lane(offer.scope) != offer.lane
    )
    return Queue(offers, available, awaiting_release, tuple(rejected), requests)


def registrations(thread: str, journal: Path, *, project: Path | None = None) -> dict[str, Owner]:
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
            if project is not None:
                peer_project = Path(registration["project"])
                if not peer_project.is_absolute() or peer_project.resolve(strict=True) != project:
                    continue
            owners.append(owner)
        except OSError, ValueError, KeyError, TypeError:
            continue
    return registered_by_session(owners)


def read_back(
    messages: Sequence[team.InboxMessage],
    registered: Mapping[str, Owner],
    owner: Owner,
    request: re.Match[str],
    receipt: str,
) -> Outcome:
    action, item, expected, key = request.groups()
    queue = replay_queue(messages, registered)
    result = queue.requests.get((owner, key))
    if result is None:
        return Outcome(item, None, "unknown", reason="Transition has no verified journal read-back")
    stored_action, stored_item, stored_expected, outcome = result
    if (stored_action, stored_item, stored_expected) != (action, item, expected):
        return Outcome(item, outcome.source, "rejected", reason="Retry key already used")
    if outcome.source != receipt:
        return Outcome(item, None, "unknown", reason="Receipt disagrees with the journal")
    if action == "Claims" and outcome.status == "accepted" and queue.offers[item].predecessor != outcome.source:
        current = queue.offers[item]
        return replace(
            outcome,
            status="rejected",
            winner=current.predecessor if current.owner else None,
            reason="Claim is no longer current",
        )
    if action == "Claims" and outcome.status == "accepted" and queue.offers[item] in queue.awaiting_release:
        return replace(outcome, status="rejected", reason="Claim scope is no longer active. Release the claim.")
    return outcome


def transition_command(args: argparse.Namespace, member: Path, owner: Owner) -> int:
    """Send one native append, then verify its result against journal replay."""
    action = "Claims" if args.action == "pull" else "Releases"
    line = f"{action}: {args.item} {args.expect} {args.key}"
    request = REQUEST.fullmatch(line)
    if not args.item or not args.expect or not args.key or request is None:
        raise ValueError("Supply --item, --expect MSG_ID and a stable --key")
    if native_owner(owner.host, os.environ.get(team.HOSTS[owner.host])) != owner:
        raise ValueError("Use the native session for the selected host")
    registration = json.loads((member / "registration.json").read_text())
    project = Path(registration["project"]).resolve(strict=True)
    journal = Path(registration["journal"]).resolve(strict=True)
    registered = registrations(args.thread, journal)
    if registered.get(owner.session) != owner:
        raise ValueError("Register the exact native session in this thread before changing the queue")

    payload = {
        "project_path": str(project),
        "reply_to": args.thread,
        "body": f"**{owner.host}:** {line}",
        "idempotency_key": f"team/{owner.session}/{args.key}",
    }
    outcome = Outcome(args.item, None, "unknown", reason="Retry with the same --key after checking thread history")
    try:
        sent = subprocess.run(
            [
                "plannotator",
                "inbox",
                "call",
                "--session",
                f"{team.INBOX_HOSTS[owner.host]}:{owner.session}",
                "send_message",
                "-",
            ],
            input=json.dumps(payload),
            text=True,
            check=True,
            cwd=project,
            stdout=subprocess.PIPE,
            timeout=5,
        )
        receipt = json.loads(sent.stdout)
        if receipt["thread_id"] == args.thread and team.THREAD_ID.fullmatch(receipt["message_id"]):
            messages = [record for _, record in team.journal_messages(journal, args.thread, strict=True)]
            if not messages or messages[0]["id"] != args.thread:
                raise ValueError("Thread root missing from the journal")
            outcome = read_back(messages, registrations(args.thread, journal), owner, request, receipt["message_id"])
    except OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError:
        pass
    if args.json:
        print(json.dumps(asdict(outcome)))
    else:
        print(
            " · ".join(
                filter(
                    None,
                    (
                        outcome.status,
                        outcome.item,
                        outcome.source,
                        f"Winner {outcome.winner}" if outcome.winner else None,
                        outcome.reason,
                    ),
                )
            )
        )
    return {"accepted": 0, "rejected": 1, "unknown": 2}[outcome.status]
