"""Clock-free status projection of an append-ordered Inbox prefix."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from . import team
from .handoffs import Owner, message_owner, native_owner, project_handoffs
from .native_idle import stamp
from .workstream_health import health_question_records
from .workstream_model import question_reply_id
from .workstream_queue import replay_queue


@dataclass(frozen=True)
class AppendBoundary:
    count: int
    source: str | None


@dataclass(frozen=True)
class CardSnapshot:
    """Native card records from the exact boundary, keyed by their message IDs.

    A missing key in an available snapshot means the message has no cards.
    An unavailable snapshot is represented by None.
    """

    through: AppendBoundary
    records: Mapping[str, object]


@dataclass(frozen=True)
class OwnerSnapshot:
    """Unambiguous native registrations at the same boundary."""

    through: AppendBoundary
    sessions: Mapping[str, Owner]


@dataclass(frozen=True)
class QueueSnapshot:
    """Immutable journal evidence for the exact rendered boundary."""

    through: AppendBoundary
    appends: Sequence[dict]
    owners: Mapping[str, Owner]


@dataclass(frozen=True)
class AnswerCard:
    id: str
    title: str
    owner: Owner | None


@dataclass(frozen=True)
class LaneRow:
    id: str
    kind: Literal["question", "handoff", "topic", "decision", "answer", "rejected_record", "coordination", "offer"]
    title: str
    state: str
    source_ids: tuple[str, ...]
    because: str
    topic: str | None = None
    ordinal: int | None = None
    owner: Owner | None = None
    dependency: str | None = None
    reply: str | None = None
    cards: tuple[AnswerCard, ...] = ()
    next_action: str | None = None
    host: str | None = None
    attempt: str | None = None
    predecessor: str | None = None
    item: str | None = None


@dataclass(frozen=True)
class Lane:
    rows: tuple[LaneRow, ...] = ()
    complete: bool = True

    @property
    def count(self) -> int | None:
        return len(self.rows) if self.complete else None


@dataclass(frozen=True)
class Projection:
    through: AppendBoundary
    entries: team.DecisionEntries
    you: Lane
    doing: Lane
    queued: Lane
    done: Lane
    owed: Lane
    warnings: Lane

    @property
    def lanes(self) -> dict[str, Lane]:
        return {
            "you": self.you,
            "doing": self.doing,
            "queued": self.queued,
            "done": self.done,
            "owed": self.owed,
            "warnings": self.warnings,
        }

    @property
    def queue_counts(self) -> dict[str, int | None]:
        return {
            state: sum(row.state == state for row in self.queued.rows) if self.queued.complete else None
            for state in ("decide", "build")
        }


def with_coordination(projection: Projection, findings: Sequence[dict]) -> Projection:
    """Add explicitly observed coordination evidence without consulting the clock or filesystem."""
    actions = {
        "not_started": ("No matching registration", "Start or register the expected host."),
        "silent_joiner": ("Registration has no matching hello", "Post the registration hello."),
        "launch_failed": ("Launch failed", "Inspect the launch attempt and retry the launch."),
        "paused_owner": ("Delivery paused with an open handoff", "Resume delivery or transfer the handoff."),
        "stopped_owing": ("Turn ended with an open handoff", "Deliver the promised result or record the dependency."),
        "stale_claim": ("Claim is stale", "Check the claim with its owner and record its disposition."),
    }
    added = {}
    for finding in findings:
        kind = finding["type"]
        if kind not in actions:
            continue
        source, attempt = finding.get("source"), finding.get("attempt")
        key = source or attempt
        if not key:
            continue
        host = finding.get("host")
        title, next_action = actions[kind]
        row_id = "/".join(part for part in (key, finding.get("handoff"), host if attempt else None, kind) if part)
        added[row_id] = LaneRow(
            row_id,
            "coordination",
            title,
            kind,
            (source,) if source else (),
            title,
            owner=native_owner(host, finding.get("session")),
            host=host,
            next_action=next_action,
            attempt=attempt,
        )
    return replace(projection, owed=Lane((*projection.owed.rows, *added.values()), projection.owed.complete))


def validate_message(message: object, index: int) -> None:
    if isinstance(message, Mapping):
        mid, author, body = message.get("id"), message.get("author"), message.get("body")
        if (
            isinstance(mid, str)
            and team.THREAD_ID.fullmatch(mid)
            and isinstance(author, Mapping)
            and isinstance(author.get("kind"), str)
            and author["kind"]
            and (body is None or isinstance(body, str))
            and stamp(message.get("created_at")) is not None
        ):
            return
    raise ValueError(f"Invalid Inbox message metadata at append {index}")


def done_row(entry: team.DecisionEntry) -> LaneRow | None:
    topic = entry.topic
    revision = entry.agreement.revision if entry.agreement else None
    stage = entry.stage
    if stage == "Closed" and topic and topic.closure_source:
        sources, because = (topic.closure_source,), "Linked closure"
    elif stage == "Superseded" and entry.replaced_by:
        sources, because = (entry.replaced_by,), "Successor decision supersedes this revision"
    elif stage == "Withdrawn" and entry.withdrawal_source:
        sources, because = (entry.withdrawal_source,), "Exact decision revision withdrawn"
    elif stage == "Shipped":
        sources = tuple(report.source["id"] for report in entry.deliveries if report.attested and not report.late)
        because = "Linked report attests full delivery"
    elif stage == "Decided" and entry.agreement and entry.agreement.no_delivery:
        sources, because = (), "Decision explicitly requires no delivery"
    else:
        return None
    source_ids = tuple(dict.fromkeys(filter(None, (entry.message_id, revision, *sources))))
    return LaneRow(
        topic.key if topic else entry.message_id,
        "topic" if topic else "decision",
        entry.title,
        stage,
        source_ids,
        because,
        topic=topic.key if topic else None,
        ordinal=entry.ordinal,
    )


def project(
    messages: Sequence[dict],
    cards: CardSnapshot | None,
    until: int | None,
    *,
    owners: OwnerSnapshot | None = None,
    queue_snapshot: QueueSnapshot | None = None,
    queue_verified: bool = True,
) -> Projection:
    """Replay the first `until` message appends, or the whole input if None.

    Source order is authoritative. An edit replaces the content of its first
    append through this cutoff. Neither a timestamp nor a later snapshot can
    add evidence to the prefix.
    """
    stop = len(messages) if until is None else until
    if not 0 <= stop <= len(messages):
        raise ValueError("Projection cutoff is outside the supplied append stream")
    appends = messages[:stop]
    for index, message in enumerate(appends, start=1):
        validate_message(message, index)
    through = AppendBoundary(stop, appends[-1]["id"] if appends else None)
    by_id = {message["id"]: message for message in appends}
    cards_available = cards is not None and cards.through == through
    card_records = cards.records if cards is not None and cards_available else {}
    prefix = [{**message, "questions": card_records.get(mid)} for mid, message in by_id.items()]
    thread, malformed_cards = health_question_records({"messages": prefix})
    card_coverage = cards_available and not malformed_cards and card_records.keys() <= by_id.keys()
    prior_ordinals = team.capture_ordinals(appends) if len(by_id) < stop else None
    entries = team.decision_entries(thread, ordinals=prior_ordinals)

    questions = [(card, None) for card in entries.unlinked_questions]
    registered = owners.sessions if owners is not None and owners.through == through else None
    owed = []
    done = []
    for entry in entries:
        topic = entry.topic
        if topic is not None:
            questions.extend((card, topic.key) for card in topic.questions)
            batches = {}
            for card in topic.pending_questions:
                # Only native question entries enter pending_questions.
                if reply := question_reply_id(card.question):  # ty: ignore[invalid-argument-type]
                    card_id = f"{card.message_id}/{card.question_key}"
                    batches.setdefault(reply, {})[card_id] = AnswerCard(
                        card_id, card.title, message_owner(by_id[card.message_id], registered)
                    )
            for reply, pending in batches.items():
                batch = tuple(pending.values())
                sources = (*dict.fromkeys(card.id.partition("/")[0] for card in batch), reply)
                batch_owners = {card.owner for card in batch}
                owed.append(
                    LaneRow(
                        f"{topic.key}/{reply}",
                        "answer",
                        topic.title,
                        "unapplied",
                        sources,
                        "Native person reply has unapplied cards",
                        topic=topic.key,
                        ordinal=entry.ordinal,
                        owner=batch[0].owner if len(batch_owners) == 1 else None,
                        reply=reply,
                        cards=batch,
                        next_action="Record how the answer was applied on this topic with a leading Applies header.",
                    )
                )
        if row := done_row(entry):
            done.append(row)

    you = {}
    order = {mid: index for index, mid in enumerate(by_id)}
    topic_ordinals = {entry.topic.key: entry.ordinal for entry in entries if entry.topic}
    for card, topic_key in sorted(questions, key=lambda pair: order[pair[0].message_id]):
        # The question lists are populated only by question_entry.
        state = card.question["state"]  # ty: ignore[not-subscriptable]
        if state not in ("open", "picked"):
            continue
        card_id = f"{card.message_id}/{card.question_key}"
        you.setdefault(
            card_id,
            LaneRow(
                card_id,
                "question",
                card.title,
                state,
                (card.message_id,),
                "Native question awaits submission" if state == "picked" else "Native question awaits input",
                topic=topic_key,
                ordinal=topic_ordinals.get(topic_key),
            ),
        )

    rejected_acceptances = []
    handoffs = project_handoffs(prefix, registered_sessions=registered, rejected_acceptances=rejected_acceptances)
    doing = tuple(
        LaneRow(
            handoff_id,
            "handoff",
            handoff.summary,
            handoff.state,
            handoff.source_ids,
            "Accepted handoff waiting on a named dependency" if handoff.dependency else "Accepted handoff",
            owner=handoff.owner,
            dependency=handoff.dependency or None,
        )
        for handoff_id, handoff in handoffs.items()
        if handoff.state != "delivered"
    )
    warnings = []
    invalid_reach = {mid for mid, warning in entries.record_warnings if warning == "Unparsed delivery field: reach"}
    reports = {report.source["id"]: report for entry in entries for report in entry.deliveries} if invalid_reach else {}
    corrected_reach = set()
    for mid, report in reports.items():
        if not ((report.attested or report.partial) and report.reference and report.reach):
            continue
        targets = set(team.record_headers(report.source["body"])[0].get("implements", ()))
        for line in team.unfenced_lines(report.body, skip_cards=True):
            if not line or not line.lower().startswith("sources:"):
                continue
            refs = [ref.strip().strip("`") for ref in line.partition(":")[2].split(",")]
            if not all(team.MESSAGE_OR_TOPIC.fullmatch(ref) for ref in refs):
                continue
            for ref in invalid_reach.intersection(refs):
                if order[ref] < order[mid] and targets == set(team.record_headers(by_id[ref]["body"])[0]["implements"]):
                    corrected_reach.add(ref)
    rejected = [*entries.record_warnings, *((mid, "Unparsed topic capture") for mid in entries.unparsed_captures)]
    for mid, warning in dict.fromkeys(rejected):
        if warning == "Unparsed delivery field: reach" and mid in corrected_reach:
            continue
        warnings.append(
            LaneRow(
                f"{mid}/{warning}",
                "rejected_record",
                warning,
                "rejected",
                (mid,),
                warning,
                owner=message_owner(by_id[mid], registered),
                next_action="Inspect the source and post a corrected record.",
            )
        )
    for mid, handoff_id, owner in rejected_acceptances:
        warnings.append(
            LaneRow(
                f"{mid}/handoff-accept",
                "rejected_record",
                f"Handoff {handoff_id} acceptance lacks a result",
                "rejected",
                (mid,),
                "A bare acceptance does not create an obligation",
                owner=owner,
                next_action=f"Name the promised result on the Handoff: {handoff_id} accept line.",
            )
        )
    queued = []
    queue_verified = queue_verified and (queue_snapshot is None or queue_snapshot.through == through)
    if queue_verified:
        queue = replay_queue(
            appends if queue_snapshot is None else queue_snapshot.appends,
            (registered or {}) if queue_snapshot is None else queue_snapshot.owners,
        )
        for offer in (*queue.available, *(item for item in queue.offers.values() if item.owner)):
            topic = offer.scope if "/" in offer.scope else None
            awaiting_release = offer in queue.awaiting_release
            row = LaneRow(
                f"{offer.source}/{offer.item}",
                "offer",
                offer.title if offer.source in by_id else f"Queue item {offer.item}",
                "release_required" if awaiting_release else "claimed" if offer.owner else offer.lane,
                tuple(dict.fromkeys((offer.scope.partition("/")[0], offer.source, offer.predecessor))),
                "Claim scope is no longer active"
                if awaiting_release
                else "Accepted queue claim"
                if offer.owner
                else "Explicit offer",
                topic=topic,
                ordinal=topic_ordinals.get(topic),
                owner=offer.owner,
                next_action="Release the claim with its current predecessor." if awaiting_release else None,
                predecessor=offer.predecessor,
                item=offer.item,
            )
            if awaiting_release:
                owed.append(row)
            elif offer.owner:
                doing += (row,)
            else:
                queued.append(row)
        for result, owner in queue.rejected:
            if result.source and result.reason:
                warnings.append(
                    LaneRow(
                        f"{result.source}/queue",
                        "rejected_record",
                        f"Queue transition for {result.item}" if result.item else "Queue transition",
                        "rejected",
                        (result.source,),
                        result.reason,
                        owner=owner,
                        next_action="Inspect the cited append before submitting a corrected transition.",
                        predecessor=result.predecessor,
                    )
                )
    return Projection(
        through,
        entries,
        you=Lane(tuple(you.values()), card_coverage),
        doing=Lane(doing, queue_verified),
        queued=Lane(tuple(queued), queue_verified),
        done=Lane(tuple(done)),
        owed=Lane(tuple(owed), card_coverage and queue_verified),
        # Warnings count the rejected records actually observed at this boundary.
        warnings=Lane(tuple(warnings)),
    )
