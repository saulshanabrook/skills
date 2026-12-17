"""Freeze an independent return, then post and verify a round's native receipts."""

import argparse
import hashlib
import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TypedDict

from . import ghost, team
from .handoffs import Owner, journal_owner, native_owner, registrations
from .native_idle import stamp
from .routing_compliance import POLICIES
from .workstream_model import COMPLETED_STAGES, TRACKED_CLASSES

TOPIC = re.compile(rf"{team.THREAD_ID.pattern}/{team.LOCAL_TOPIC.pattern}")
FROZEN = re.compile(r"Frozen return: `(/[^`\r\n]+)` \(SHA-256 ([0-9a-f]{64})\)")


FREEZE_WAIT = 30
PIECE_USAGE = "Supply --topic MSG_ID/Tn, --round MSG_ID, --frozen FILE and a summary via --body-file FILE or stdin"


class PendingPieceRound(TypedDict):
    source: str
    topic: str
    missing: list[str]
    age_seconds: float
    progress_at: str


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


def resolve_driver_topic(driver: team.InboxMessage, raw_topic: str) -> str:
    """Resolve a same-message local Topic: Tn header against the Driver's message ID."""
    driver_id = driver.get("id")
    if isinstance(driver_id, str) and team.LOCAL_TOPIC.fullmatch(raw_topic):
        return f"{driver_id}/{raw_topic.upper()}"
    return raw_topic


def round_roster(driver: team.InboxMessage, topic: str, registered: Mapping[str, Owner]) -> tuple[list[Owner], Owner]:
    """Read the exact linked Driver issued by a registered native session."""
    body = driver.get("body")
    if not isinstance(body, str):
        raise ValueError("Round requires a Driver with a text body")
    headers, *_ = team.record_headers(body)
    rounds, syntheses = headers.get("piece round", ()), headers.get("synthesis", ())
    topics = [resolve_driver_topic(driver, ref) for ref in headers.get("topic", ())]
    if (
        journal_owner(driver, registered) is None
        or topics != [topic]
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
    if (team.roster_dir(thread) / ghost.STATE).exists():
        appends, _ = ghost.evidence(journal, thread, allow_pending=True)
    else:
        appends = team.journal_messages(journal, thread, strict=True)
    for seq, record in appends:
        first.setdefault(record["id"], (seq, record))
    if not first or next(iter(first)) != thread:
        raise ValueError("Thread root missing from the registered journal")
    return first


def require_capture_witness(first: team.JournalRows, topic: str, driver_id: str) -> tuple[int, team.InboxMessage]:
    """Find the Driver only when its exact topic was captured in the same or an earlier first append."""
    capture = first.get(topic.partition("/")[0])
    driver = first.get(driver_id)
    if capture is None or driver is None or capture[0] > driver[0]:
        raise ValueError("Topic capture and Driver must appear in order in the registered thread")
    if topic not in team.capture_ordinals([capture[1]]):
        raise ValueError("Topic has no matching first-append capture")
    return driver


def active_piece_topics(entries: team.DecisionEntries) -> set[str]:
    return {
        entry.topic.key
        for entry in entries
        if entry.topic
        and entry.topic.process in TRACKED_CLASSES
        and entry.stage not in COMPLETED_STAGES
        and (not entry.topic.revision or entry.topic.reopening)
    }


def require_active_topic(first: team.JournalRows, scope: str) -> None:
    lifecycle = team.decision_entries({"messages": [record | {"questions": None} for _, record in first.values()]})
    if scope not in active_piece_topics(lifecycle):
        raise ValueError(f"Topic {scope} is not active tracked work")


def destination(owner: Owner, contributors: Sequence[Owner], synthesis: Owner) -> Owner:
    if owner != synthesis:
        return synthesis
    for peer in contributors:
        if peer != synthesis:
            return peer
    raise ValueError("A contributing synthesis owner needs another contributor for Ghost delivery")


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
    pilot = "_ghost_key" in first[round_id][1]
    for seq, record in first.values():
        key = record.get("_ghost_key" if pilot else "idempotency_key")
        if key not in keys and key != wake_key:
            continue
        author = journal_owner(record, registered)
        if seq <= driver_seq or author is None or not isinstance(record.get("body"), str):
            raise ValueError("Round receipt lacks verified scope, body or native author")
        topic_row = f"**{author.host}:** Topic: {topic}"
        if pilot:
            lines = record["body"].split("\n", 5)
            if (
                author != keys.get(key)
                or author in pieces
                or len(lines) != 6
                or lines[:3]
                != [f"To: {destination(author, contributors, synthesis).host}", topic_row, f"Piece: {round_id}"]
                or not re.fullmatch(r"Frozen return: SHA-256 [0-9a-f]{64}", lines[3])
                or lines[4]
                or not lines[5].strip()
            ):
                raise ValueError("Invalid Ghost piece receipt")
            pieces[author] = record
            continue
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


def pending_piece_rounds(
    messages: Sequence[team.InboxMessage],
    entries: team.DecisionEntries,
    registered: Mapping[str, Owner],
    now: datetime,
) -> list[PendingPieceRound]:
    """Project only verified round and receipt metadata, never piece content."""
    active = active_piece_topics(entries)
    if not active:
        return []
    first: team.JournalRows = {}
    for index, message in enumerate(messages):
        first.setdefault(message["id"], (index, message))
    latest = {}
    for mid, (index, message) in first.items():
        body = message.get("body") or ""
        if "piece round:" not in body.casefold():
            continue
        headers, *_ = team.record_headers(body)
        topics = [resolve_driver_topic(message, ref) for ref in headers.get("topic", ())]
        if len(topics) != 1 or topics[0] not in active:
            continue
        topic = topics[0]
        try:
            require_capture_witness(first, topic, mid)
            contributors, synthesis = round_roster(message, topic, registered)
        except ValueError:
            continue
        latest[topic] = (index, mid, message, contributors, synthesis)

    pending = []
    for topic, (index, mid, message, contributors, synthesis) in sorted(latest.items(), key=lambda row: row[1][0]):
        started = stamp(message.get("created_at"))
        if started is None or started > now:
            continue
        try:
            submitted, _ = receipts(first, index, topic, mid, contributors, synthesis, registered)
        except ValueError:
            continue
        missing = sorted(owner.host for owner in contributors if owner not in submitted)
        if missing:
            progress = max(
                [started, *(at for post in submitted.values() if (at := stamp(post.get("created_at"))) and at <= now)]
            )
            pending.append(
                PendingPieceRound(
                    source=mid,
                    topic=topic,
                    missing=missing,
                    age_seconds=(now - started).total_seconds(),
                    progress_at=progress.isoformat(),
                )
            )
    return pending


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
        if (message_id := team.inbox_receipt_message_id(sent.stdout, thread)) is not None:
            return message_id
    except OSError, subprocess.SubprocessError, ValueError:
        pass
    raise UnconfirmedAppend("Inbox did not confirm the append. Retry with the same frozen return and summary.")


def validate_piece_input(args: argparse.Namespace, owner: Owner) -> None:
    if (
        TOPIC.fullmatch(args.topic or "") is None
        or not team.THREAD_ID.fullmatch(args.round or "")
        or args.frozen is None
    ):
        raise ValueError(PIECE_USAGE)
    if native_owner(owner.host, os.environ.get(team.HOSTS[owner.host])) != owner:
        raise ValueError("Use the native session for the selected host")


def ghost_piece(
    args: argparse.Namespace,
    owner: Owner,
    registered: Mapping[str, Owner],
    journal: Path,
    saved: Path,
    raw: bytes,
    summary: str,
) -> dict[str, str | list[str]]:
    """Freeze privately, then release only this author's words when all local snapshots exist."""
    roster = team.roster_dir(args.thread)
    gate = roster / f"{args.round}.pieces.lock"
    with team.lock(gate):
        digest = freeze(saved, raw)
        first = first_messages(journal, args.thread)
        driver_seq, driver = require_capture_witness(first, args.topic, args.round)
        if "_ghost_key" not in driver:
            raise ValueError("Use a verified Ghost Driver for this round")
        contributors, synthesis = round_roster(driver, args.topic, registered)
        if owner not in contributors:
            raise ValueError("This native session is outside the Driver's contributor roster")
        recipient = destination(owner, contributors, synthesis)
        body = (
            f"To: {recipient.host}\n**{owner.host}:** Topic: {args.topic}\nPiece: {args.round}\n"
            f"Frozen return: SHA-256 {digest}\n\n{team.stamp_delegation_pins(summary)}"
        )
        ghost.targets(body, owner.host, {peer.host for peer in registered.values()})
        summary_digest = freeze(saved.with_suffix(".summary"), summary.encode())
        # Commit last. The barrier hashes files privately and exposes no peer text.
        markers = {peer: roster / peer.host / peer.session / "pieces" / f"{args.round}.ready" for peer in contributors}
        freeze(markers[owner], f"{digest} {summary_digest} {hashlib.sha256(body.encode()).hexdigest()}".encode())

    deadline = time.monotonic() + FREEZE_WAIT
    while missing := [peer.host for peer, marker in markers.items() if not marker.is_file()]:
        if time.monotonic() >= deadline:
            return {"status": "frozen", "missing": missing}
        time.sleep(0.2)

    with team.lock(gate):
        if any(
            item.is_symlink() or not item.is_file() or not item.stat().st_size
            for marker in markers.values()
            for item in (marker, marker.with_suffix(".raw"), marker.with_suffix(".summary"))
        ):
            raise ValueError("Missing or invalid local piece freeze")
        for marker in markers.values():
            hashes = marker.read_bytes().split()
            if len(hashes) != 3:
                raise ValueError("Invalid piece witness")
            for suffix, expected in zip((".raw", ".summary"), hashes[:2], strict=True):
                with marker.with_suffix(suffix).open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest().encode() != expected:
                        raise ValueError("Changed local piece freeze")
        first = first_messages(journal, args.thread)
        if require_capture_witness(first, args.topic, args.round) != (driver_seq, driver):
            raise ValueError("Round Driver changed after freeze")
        scope = (driver_seq, args.topic, args.round, contributors, synthesis, registered)
        posted, _ = receipts(first, *scope)
        if owner not in posted:
            key = f"workstream-piece/{args.round}/{owner.session}"
            # Closing a topic bars new appends, never confirmation of an interrupted one.
            if ghost.load(roster / ghost.STATE, journal).get("pending") != key:
                require_active_topic(first, args.topic)
            team.warn_piece_lint(body)
            mid = ghost.send(journal, args.thread, owner, key, body)
            first = first_messages(journal, args.thread)
            posted, _ = receipts(first, *scope)
            if owner not in posted or posted[owner]["id"] != mid:
                raise UnconfirmedAppend("Ghost piece did not match its verified receipt")
        if posted[owner]["body"] != body:
            raise ValueError("Stored piece differs from this frozen return or summary")
        missing = [peer.host for peer in contributors if peer not in posted]
        result: dict[str, str | list[str]] = {"piece": posted[owner]["id"], "missing": missing}
        if missing:
            return result | {"status": "waiting"}
        # The directed native deliveries are the only wakes. Record readiness exactly once per Driver.
        ready = roster / f"{args.round}.ready.json"
        receipt_ids = [posted[peer]["id"] for peer in contributors]
        if ready.exists():
            if json.loads(ready.read_text()) != receipt_ids:
                raise ValueError("Synthesis receipt set changed")
            return result | {"status": "complete"}
        require_active_topic(first, args.topic)
        team.save(ready, receipt_ids)
        return result | {"status": "ready", "synthesis": synthesis.host}


def post_piece(args: argparse.Namespace, member: Path, owner: Owner, summary: str) -> dict[str, str | list[str]]:
    validate_piece_input(args, owner)
    if not summary:
        raise ValueError(PIECE_USAGE)

    registration = json.loads((member / "registration.json").read_text())
    project = Path(registration["project"]).resolve(strict=True)
    journal = Path(registration["journal"]).resolve(strict=True)
    if args.project is not None and args.project.resolve(strict=True) != project:
        raise ValueError("Selected project differs from this session's registration")

    roster = team.roster_dir(args.thread)
    registered = registrations(args.thread, journal, project=project)
    if registered.get(owner.session) != owner:
        raise ValueError("Register the exact native session in this thread before posting a piece")

    raw = args.frozen.expanduser().read_bytes()
    if not raw.strip():
        raise ValueError("Frozen return is empty")
    folder = member / "pieces"
    folder.mkdir(mode=0o700, exist_ok=True)
    saved = folder.resolve(strict=True) / f"{args.round}.raw"
    if (roster / ghost.STATE).exists():
        return ghost_piece(args, owner, registered, journal, saved, raw, summary)
    if registration.get("ghost"):
        raise ValueError("Missing Ghost pilot state")
    if re.search(r"[`\r\n]", str(saved)):
        raise ValueError("Frozen return citation path contains an unsupported character")

    with team.lock(roster / f"{args.round}.pieces.lock"):
        digest = freeze(saved, raw)
        first = first_messages(journal, args.thread)
        driver_seq, driver = require_capture_witness(first, args.topic, args.round)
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


def read_summary_stdin() -> str:
    """Drain normal redirected input, but refuse a terminal or a pipe that stops sending."""
    if sys.stdin.isatty():
        team.usage_error(PIECE_USAGE)
    data = bytearray()
    fd = sys.stdin.fileno()
    while select.select([fd], [], [], 1)[0]:
        chunk = os.read(fd, 64 * 1024)
        if not chunk:
            return data.decode(sys.stdin.encoding or "utf-8", errors=sys.stdin.errors or "strict").strip()
        data.extend(chunk)
    team.usage_error(PIECE_USAGE)


def piece_command(args: argparse.Namespace, member: Path, owner: Owner) -> int:
    validate_piece_input(args, owner)
    if not args.frozen.expanduser().is_file():
        team.usage_error("--frozen must name a readable file")
    if args.body_file is not None:
        summary = args.body_file.expanduser().read_text(encoding="utf-8", newline="").strip()
    else:
        summary = read_summary_stdin()
    if not summary:
        team.usage_error(PIECE_USAGE)
    try:
        result = post_piece(args, member, owner, summary)
    except (UnconfirmedAppend, ghost.UnresolvedSend) as exc:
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
