"""Portable Inbox evidence with an explicit allowlist at every output field."""

from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import Any

from . import team
from .handoffs import message_owner
from .native_idle import stamp
from .question_archive import archived_questions
from .workstream_audit import inbox_interval, inbox_topic_selection, topic_sources
from .workstream_health import health_question_records
from .workstream_model import QUESTION_STATES, question_reply_id
from .workstream_projection import validate_message

EXPORT_STAGES = frozenset(
    (
        "Captured",
        "Exploring",
        "Waiting",
        "Reopened",
        "Decided",
        "Implementation reported",
        "Shipped",
        "Closed",
        "Superseded",
        "Withdrawn",
    )
)
EXPORT_PROCESSES = frozenset(("EXPLORE", "CONSENT", "FIX", "ANSWER", "NOTE"))


def export_evidence(
    journal: Path, thread_id: str, *, after: str | None = None, until: str | None = None, topic: str | None = None
) -> dict[str, Any]:
    """Read the Inbox journals only and project their allowlisted portable facts."""
    if not isinstance(thread_id, str) or not team.THREAD_ID.fullmatch(thread_id):
        raise ValueError("Supply an Inbox thread ID")
    if topic is not None and (after is not None or until is not None):
        raise ValueError("Use --topic or message bounds")
    with closing(team.journal_messages(journal, thread_id, strict=True, allow_incomplete_tail=True)) as appends:
        rows, boundary = team.replay_history(appends, until=until)
    if thread_id not in rows or boundary is None:
        raise ValueError("Thread was not found in the selected journal")
    messages = [post for _, post in rows.values()]
    for index, post in enumerate(messages, start=1):
        validate_message(post, index)
    _, selected, lower, upper = inbox_interval({"messages": messages}, after, until)
    cursor, cutoff_id = boundary

    try:
        cards = archived_questions(journal, thread_id, cursor if until is not None else None, expected_posts=messages)
    except AttributeError, KeyError, TypeError, ValueError:
        cards = None
    if cards is not None:
        question_projection, malformed = health_question_records(
            {"messages": [post | {"questions": cards.get(post["id"], [])} for post in messages]}
        )
        if malformed:
            cards = None
        else:
            prefix = question_projection
    if cards is None:
        prefix = {"messages": [post | {"questions": []} for post in messages]}

    entries = team.decision_entries(prefix)
    topics, selected = inbox_topic_selection(entries, selected, topic)
    known_ids = rows.keys()
    topic_rows = []
    revisions = set()
    events = defaultdict(set)
    for entry in topics:
        current_topic = entry.topic
        assert current_topic is not None
        # Compose topic identity only from a witnessed message and a canonical slot.
        capture, _, slot = current_topic.key.partition("/")
        if capture not in known_ids or not team.LOCAL_TOPIC.fullmatch(slot) or slot != slot.upper():
            continue
        sources = topic_sources(entry) & known_ids
        topic_revisions = [revision for revision in current_topic.revisions if revision in known_ids]
        revisions.update(topic_revisions)
        events[capture].add("capture")
        topic_rows.append(
            {
                "id": f"{capture}/{slot}",
                "process": current_topic.process if current_topic.process in EXPORT_PROCESSES else None,
                "stage": entry.stage if entry.stage in EXPORT_STAGES else "Unknown",
                "decision": current_topic.revision if current_topic.revision in known_ids else None,
                "revisions": topic_revisions,
                "sources": sorted(sources),
            }
        )

    decision_rows = []
    decisions = []
    for source, entry in entries.revisions.items():
        if source not in known_ids or (topic is not None and source not in revisions):
            continue
        decisions.append(entry)
        events[source].add("decision")
        sources = {
            source,
            *entry.related,
            entry.replaced_by,
            entry.withdrawal_source,
            *(delivery.source["id"] for delivery in entry.deliveries),
            *(check.source["id"] for check in entry.checks),
        }
        decision_rows.append(
            {
                "source": source,
                "stage": entry.stage if entry.stage in EXPORT_STAGES else "Unknown",
                "superseded_by": entry.replaced_by if entry.replaced_by in known_ids else None,
                "withdrawn_by": entry.withdrawal_source if entry.withdrawal_source in known_ids else None,
                "sources": sorted(sources & known_ids),
            }
        )
    for entry in (*topics, *decisions):
        for delivery in entry.deliveries:
            events[delivery.source["id"]].add("delivery")
        for check in entry.checks:
            events[check.source["id"]].add("measurement")

    timeline = []
    for post in selected:
        source = post["id"]
        kind = post["author"]["kind"]
        owner = message_owner(post, None)
        if kind == "agent":
            _, _, closed, reopened, _ = team.record_headers(post.get("body") or "")
            if closed:
                events[source].add("closure marker")
            if reopened:
                events[source].add("reopen marker")
        reply = post.get("reply_to")
        created = stamp(post["created_at"])
        assert created is not None
        timeline.append(
            {
                "id": source,
                "at": created.isoformat(),
                "author": "agent" if kind == "agent" else "person" if kind == "person" else "other",
                "host": owner.host if owner and owner.host in ("codex", "claude", "agy") else None,
                "reply_to": reply if isinstance(reply, str) and reply in known_ids else None,
                "events": sorted(events[source]),
            }
        )

    waiting = question_rows = None
    if cards is not None:
        waiting = sum(QUESTION_STATES[card["state"]][2] for records in cards.values() for card in records)
        question_rows = []
        for post in selected:
            source = post["id"]
            for card in cards.get(source, ()):
                reply = question_reply_id(card)
                question_rows.append(
                    {"source": source, "state": card["state"], "reply": reply if reply in known_ids else None}
                )

    return {
        "version": 1,
        "thread_id": thread_id,
        "interval": {
            "after": after,
            "after_at": lower.isoformat() if lower else None,
            "until": until,
            "until_at": upper.isoformat() if upper else None,
            "topic": topic,
        },
        "cutoff": {"mode": "message" if until is not None else "latest", "source": cutoff_id, "cursor": cursor},
        "timeline": timeline,
        "topics": topic_rows,
        "decisions": decision_rows,
        "questions": {
            "boundary": "message cutoff" if until is not None else "latest question journal",
            "coverage": "verified" if cards is not None else "unknown",
            "waiting_in_prefix": waiting,
            "selected_states": question_rows,
        },
        "steps": {"coverage": "unavailable"},
    }


def export_markdown(packet: dict[str, Any]) -> str:
    """Present exactly the evidence in the portable packet."""
    scope, cutoff, questions = packet["interval"], packet["cutoff"], packet["questions"]
    lines = [
        "# Workstream evidence",
        "",
        f"- Version {packet['version']}",
        f"- Thread `{packet['thread_id']}`",
        f"- Message cutoff {cutoff['mode']} · `{cutoff['source']}` · append {cutoff['cursor']}",
        f"- After {scope['after'] or 'start'} · {scope['after_at'] or '—'}",
        f"- Until {scope['until'] or 'latest'} · {scope['until_at'] or '—'}",
        f"- Topic {scope['topic'] or 'all'}",
        f"- Native steps {packet['steps']['coverage']}",
        "",
        "## Timeline",
        "",
        "| Message | UTC time | Author | Host | Reply to | Events |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in packet["timeline"]:
        lines.append(
            f"| {row['id']} | {row['at']} | {row['author']} | {row['host'] or '—'} | "
            f"{row['reply_to'] or '—'} | {', '.join(row['events']) or '—'} |"
        )
    lines.extend(
        (
            "",
            "## Topic stages from the prefix",
            "",
            "| Topic | Process | Stage | Current decision | Revisions | Sources |",
            "| --- | --- | --- | --- | --- | --- |",
        )
    )
    for row in packet["topics"]:
        lines.append(
            f"| {row['id']} | {row['process'] or '—'} | {row['stage']} | {row['decision'] or '—'} | "
            f"{', '.join(row['revisions']) or '—'} | {', '.join(row['sources'])} |"
        )
    lines.extend(
        (
            "",
            "## Decision stages from the prefix",
            "",
            "| Decision | Stage | Superseded by | Withdrawn by | Sources |",
            "| --- | --- | --- | --- | --- |",
        )
    )
    for row in packet["decisions"]:
        lines.append(
            f"| {row['source']} | {row['stage']} | {row['superseded_by'] or '—'} | "
            f"{row['withdrawn_by'] or '—'} | {', '.join(row['sources'])} |"
        )
    waiting = questions["waiting_in_prefix"]
    waiting_text = str(waiting) if waiting is not None else "unknown"
    lines.extend(
        (
            "",
            "## Questions",
            "",
            f"- Coverage {questions['coverage']} · {questions['boundary']}",
            f"- Waiting on the person across the question prefix · {waiting_text}",
        )
    )
    if questions["selected_states"] is not None:
        lines.extend(("", "| Question source in selection | State | Reply |", "| --- | --- | --- |"))
        for row in questions["selected_states"]:
            lines.append(f"| {row['source']} | {row['state']} | {row['reply'] or '—'} |")
    return "\n".join(lines)
