"""Freeze an independent return, then post and verify a round's native receipts."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from . import team
from .handoffs import Owner, native_owner
from .routing_compliance import POLICIES
from .workstream_model import COMPLETED_STAGES, TRACKED_CLASSES
from .workstream_queue import journal_owner, registrations

TOPIC = re.compile(rf"({team.THREAD_ID.pattern})/(T[1-9][0-9]*)")
FROZEN = re.compile(r"Frozen return: `(/[^`\r\n]+)` \(SHA-256 ([0-9a-f]{64})\)")


class UnconfirmedAppend(RuntimeError):
    """The transport and first journal append did not confirm the same event."""


def freeze(path: Path, raw: bytes) -> str:
    """Keep the exact return bytes before opening the journal, including on retries."""
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("Frozen return snapshot must be a regular file")
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError("This round already has a different frozen return for this session")
    else:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as dest:
            temp = Path(dest.name)
            try:
                dest.write(raw)
                dest.flush()
                os.fsync(dest.fileno())
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
    return hashlib.sha256(raw).hexdigest()


def round_roster(driver: team.InboxMessage, topic: str, registered: Mapping[str, Owner]) -> tuple[list[Owner], Owner]:
    """Read the exact linked Driver issued by a registered native session."""
    body = driver.get("body")
    if not isinstance(body, str):
        raise ValueError("Round requires a Driver with a text body")
    headers, *_ = team.record_headers(body)
    rounds, syntheses = headers.get("piece round", ()), headers.get("synthesis", ())
    if (
        journal_owner(driver, registered) is None
        or headers.get("topic") != [topic]
        or len(rounds) != 1
        or len(syntheses) != 1
    ):
        raise ValueError("Round requires a registered Driver with leading Topic, Piece round and Synthesis rows")

    contributors = []
    for identity in [*rounds[0].split(","), syntheses[0]]:
        identity = identity.strip()
        host, _, session = identity.partition("/")
        owner = native_owner(host, session)
        if owner is None or identity != f"{owner.host}/{owner.session}" or registered.get(session) != owner:
            raise ValueError("Round identities must match exact native registrations")
        contributors.append(owner)

    synthesis_owner = contributors.pop()
    by_host = {owner.host: owner for owner in contributors}
    if len(by_host) != len(contributors) or by_host.get(synthesis_owner.host, synthesis_owner) != synthesis_owner:
        raise ValueError("Round requires one native session per host, including the synthesis owner")
    return contributors, synthesis_owner


def first_messages(journal: Path, thread: str) -> team.JournalRows:
    first = {}
    for seq, record in team.journal_messages(journal, thread, strict=True):
        first.setdefault(record["id"], (seq, record))
    if not first or next(iter(first)) != thread:
        raise ValueError("Thread root missing from the registered journal")
    return first


def require_active_topic(first: team.JournalRows, scope: str) -> None:
    """Check whether a new contribution can proceed in the current topic lifecycle."""
    lifecycle = team.decision_entries({"messages": [record | {"questions": None} for _, record in first.values()]})
    if not any(
        entry.topic
        and entry.topic.key == scope
        and entry.topic.process in TRACKED_CLASSES
        and entry.stage not in COMPLETED_STAGES
        and (not entry.topic.revision or entry.topic.reopening)
        for entry in lifecycle
    ):
        raise ValueError(f"Topic {scope} is not active tracked work")


def receipts(
    first: team.JournalRows,
    driver_seq: int,
    topic: str,
    round_id: str,
    contributors: Sequence[Owner],
    synthesis: Owner,
    registered: Mapping[str, Owner],
) -> tuple[dict[Owner, team.InboxMessage], team.InboxMessage | None]:
    """Only first appends with reserved keys, valid native authors and exact scope count."""
    keys = {f"workstream-piece/{round_id}/{owner.session}": owner for owner in contributors}
    wake_key = f"workstream-piece/{round_id}/wake"
    pieces = {}
    wake = None
    for seq, record in first.values():
        key = record.get("idempotency_key")
        if key not in keys and key != wake_key:
            continue
        author = journal_owner(record, registered)
        if seq <= driver_seq or author is None or not isinstance(record.get("body"), str):
            raise ValueError("Round receipt lacks verified scope, body or native author")
        topic_row = f"**{author.host}:** Topic: {topic}"
        if key == wake_key:
            if (
                wake is not None
                or author == synthesis
                or author not in pieces
                or len(pieces) != len(contributors)
                or record["body"] != f"To: {synthesis.host}\n{topic_row}\nPieces ready: {round_id}"
            ):
                raise ValueError("Invalid or conflicting synthesis wake receipt")
            wake = record
            continue
        lines = record["body"].split("\n", 4)
        if (
            author != keys[key]
            or author in pieces
            or len(lines) != 5
            or lines[:2] != [topic_row, f"Piece: {round_id}"]
            or FROZEN.fullmatch(lines[2]) is None
            or lines[3]
            or not lines[4].strip()
        ):
            raise ValueError("Invalid or conflicting frozen piece receipt")
        pieces[author] = record
    return pieces, wake


def send(project: Path, thread: str, sender: Owner, key: str, body: str) -> str:
    """Submit a native reply and require a receipt addressed to the exact thread."""
    try:
        sent = subprocess.run(
            [
                "plannotator",
                "inbox",
                "call",
                "--session",
                f"{team.INBOX_HOSTS[sender.host]}:{sender.session}",
                "send_message",
                "-",
            ],
            input=json.dumps({"project_path": str(project), "reply_to": thread, "body": body, "idempotency_key": key}),
            text=True,
            check=True,
            cwd=project,
            capture_output=True,
            timeout=5,
        )
        receipt = json.loads(sent.stdout)
        if receipt["thread_id"] == thread and team.THREAD_ID.fullmatch(receipt["message_id"]):
            return receipt["message_id"]
    except OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError:
        pass
    raise UnconfirmedAppend("Inbox did not confirm the append. Retry with the same frozen return and summary.")


def post_piece(args: argparse.Namespace, member: Path, owner: Owner, summary: str) -> dict[str, str | list[str]]:
    match = TOPIC.fullmatch(args.topic or "")
    if match is None or not team.THREAD_ID.fullmatch(args.round or "") or args.frozen is None or not summary:
        raise ValueError("Supply --topic MSG_ID/Tn, --round DRIVER_MSG_ID, --frozen FILE and a summary on stdin")
    if native_owner(owner.host, os.environ.get(team.HOSTS[owner.host])) != owner:
        raise ValueError("Use the native session for the selected host")

    registration = json.loads((member / "registration.json").read_text())
    project = Path(registration["project"]).resolve(strict=True)
    journal = Path(registration["journal"]).resolve(strict=True)
    if args.project is not None and args.project.resolve(strict=True) != project:
        raise ValueError("Selected project differs from this session's registration")

    roster = team.roster_dir(args.thread)
    registered = registrations(args.thread, journal, project=project)
    if registered.get(owner.session) != owner:
        raise ValueError("Register the exact native session in this thread before posting a piece")

    raw = args.frozen.read_bytes()
    if not raw.strip():
        raise ValueError("Frozen return is empty")
    folder = member / "pieces"
    folder.mkdir(mode=0o700, exist_ok=True)
    saved = folder.resolve(strict=True) / f"{args.round}.raw"
    if re.search(r"[`\r\n]", str(saved)):
        raise ValueError("Frozen return citation path contains an unsupported character")

    with team.lock(roster / f"{args.round}.pieces.lock"):
        digest = freeze(saved, raw)
        first = first_messages(journal, args.thread)
        capture_id, slot = match.groups()
        if capture_id not in first or args.round not in first or first[capture_id][0] >= first[args.round][0]:
            raise ValueError("Topic capture and Driver must appear in order in the registered thread")
        capture = first[capture_id][1]
        if f"{capture_id}/{slot}" not in team.capture_ordinals([capture]):
            raise ValueError("Topic has no matching first-append capture")
        driver_seq, driver = first[args.round]
        contributors, synthesis = round_roster(driver, args.topic, registered)
        if owner not in contributors:
            raise ValueError("This native session is outside the Driver's contributor roster")

        heading = (
            f"**{owner.host}:** Topic: {args.topic}\nPiece: {args.round}\n"
            f"Frozen return: `{saved}` (SHA-256 {digest})\n\n"
        )
        body = heading + team.stamp_delegation_pins(summary)
        intent = folder / f"{args.round}.json"
        if intent.exists():
            stored = json.loads(intent.read_text())
            # Retries must resend the same body, including any pin added by an earlier install.
            if stored not in (body, heading + summary) and not any(
                stored == heading + team.stamp_delegation_pins(summary, table_pin=pin) for pin in POLICIES
            ):
                raise ValueError("This round already has a different summary for this session")
            body = stored

        def read_back(
            uncertain: str | None = None,
        ) -> tuple[team.JournalRows, dict[Owner, team.InboxMessage], team.InboxMessage | None]:
            try:
                evidence = first_messages(journal, args.thread)
                found_pieces, found_wake = receipts(
                    evidence, driver_seq, args.topic, args.round, contributors, synthesis, registered
                )
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                if uncertain is None:
                    raise
                raise UnconfirmedAppend(
                    f"Could not verify {uncertain} from the journal. Retry with the same inputs."
                ) from exc
            return evidence, found_pieces, found_wake

        pieces, wake = receipts(first, driver_seq, args.topic, args.round, contributors, synthesis, registered)
        new_piece = owner not in pieces
        if new_piece:
            require_active_topic(first, args.topic)
        elif pieces[owner]["body"] != body:
            raise ValueError("Stored piece differs from this frozen return or summary")
        if not intent.exists():
            team.save(intent, body)
        if new_piece:
            team.warn_piece_lint(body)
            receipt = send(project, args.thread, owner, f"workstream-piece/{args.round}/{owner.session}", body)
            first, pieces, wake = read_back("the piece receipt")
            own = pieces.get(owner)
            if own is None or own["id"] != receipt or own["body"] != body:
                raise UnconfirmedAppend("Piece receipt disagrees with the journal. Retry with the same inputs.")

        missing = [peer.host for peer in contributors if peer not in pieces]
        result: dict[str, str | list[str]] = {"status": "waiting", "piece": pieces[owner]["id"], "missing": missing}
        if missing:
            return result
        if wake is None and (owner == synthesis or next(reversed(pieces)) == synthesis):
            require_active_topic(first, args.topic)
            return result | {"status": "ready", "synthesis": synthesis.host}

        if wake is None:
            # Independently guard a new send with the latest append evidence.
            first, latest_pieces, wake = read_back("wake readiness" if new_piece else None)
            if latest_pieces != pieces:
                raise ValueError("Previously confirmed pieces changed before the synthesis wake")
        wake_intent = roster / f"{args.round}.wake.json"
        sender = json.loads(wake_intent.read_text()) if wake_intent.exists() else None
        if wake is not None:
            wake_owner = journal_owner(wake, registered)
            if wake_owner is None or (sender is not None and sender != wake_owner.session):
                raise ValueError("Synthesis wake receipt differs from the recorded sender")
            return result | {"status": "woken", "wake": wake["id"]}
        require_active_topic(first, args.topic)
        if sender is not None:
            if sender != owner.session:
                peer = next((peer for peer in contributors if peer.session == sender and peer != synthesis), None)
                if peer is None:
                    raise ValueError("Invalid recorded synthesis wake sender")
                raise UnconfirmedAppend(f"Retry the uncertain synthesis wake from its recorded {peer.host} session.")
        else:
            team.save(wake_intent, owner.session)
        wake_body = f"To: {synthesis.host}\n**{owner.host}:** Topic: {args.topic}\nPieces ready: {args.round}"
        receipt = send(project, args.thread, owner, f"workstream-piece/{args.round}/wake", wake_body)
        _, _, wake = read_back("the wake receipt")
        if wake is None or wake["id"] != receipt or journal_owner(wake, registered) != owner:
            raise UnconfirmedAppend("Wake receipt disagrees with the journal. Retry with the same inputs.")
        return result | {"status": "woken", "wake": wake["id"]}


def piece_command(args: argparse.Namespace, member: Path, owner: Owner) -> int:
    try:
        result = post_piece(args, member, owner, sys.stdin.read().strip())
    except UnconfirmedAppend as exc:
        result = {"status": "unknown", "reason": str(exc)}
    if args.json:
        print(json.dumps(result))
    else:
        print(result["status"], *(value for name, value in result.items() if name not in {"status", "missing"}))
        if result.get("missing"):
            print("Waiting for " + ", ".join(result["missing"]))
        if result["status"] == "ready":
            print(f"All pieces are present. Synthesis is with {result['synthesis']}.")
    return 2 if result["status"] == "unknown" else 0
