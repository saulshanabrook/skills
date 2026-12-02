"""Clock-free status projection of an append-ordered Inbox prefix."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import team
from handoffs import Owner, message_owner, native_owner, project_handoffs
from native_idle import stamp
from workstream_health import health_question_records
from workstream_model import question_reply_id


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
class AnswerCard:
    id: str
    title: str
    owner: Owner | None


@dataclass(frozen=True)
class LaneRow:
    id: str
    kind: Literal["question", "handoff", "topic", "decision", "answer", "rejected_record", "coordination"]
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

    @property
    def lanes(self) -> dict[str, Lane]:
        return {"you": self.you, "doing": self.doing, "queued": self.queued, "done": self.done, "owed": self.owed}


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
                if reply := question_reply_id(card.question):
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
        state = card.question["state"]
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
    rejected = [*entries.record_warnings, *((mid, "Unparsed topic capture") for mid in entries.unparsed_captures)]
    for mid, warning in dict.fromkeys(rejected):
        owed.append(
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
        owed.append(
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
    return Projection(
        through,
        entries,
        you=Lane(tuple(you.values()), card_coverage),
        doing=Lane(doing),
        queued=Lane(),  # The current journal grammar has no explicit queue offers.
        done=Lane(tuple(done)),
        owed=Lane(tuple(owed), card_coverage),
    )
