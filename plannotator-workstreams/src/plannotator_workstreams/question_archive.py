"""Reconstruct native question state from a saved pair of Inbox journals."""

import json
import re
from collections import Counter
from pathlib import Path

from . import team
from .native_idle import stamp
from .workstream_model import OPERATIONAL_CARDS

CARD_KEY = re.compile(r"[qa]-[A-Za-z0-9_-]{1,80}")
QUESTION_START = re.compile(r" {0,3}:::[ \t]*question\b")


def archived_questions(
    journal: Path,
    thread: str,
    until: int | None,
    *,
    expected_posts: list[dict] | None = None,
    references: set[str] | None = None,
) -> dict[str, list[dict]] | None:
    """Verify selected cards or require full thread coverage through the requested bound."""
    if not journal.name.endswith("messages.jsonl"):
        return None
    sidecar = journal.with_name(journal.name.removesuffix("messages.jsonl") + "questions.jsonl")
    try:
        with sidecar.open("rb") as stream:
            appends = list(team.journal_messages(journal, through=until, strict=True))
            messages = {post["id"]: post for _, post in appends}
            first = {}
            for seq, post in appends:
                first.setdefault(post["id"], seq)
            project = messages[thread]["project_id"]
            seqs = {seq for seq, _ in appends}
            if (
                not isinstance(project, str)
                or not project
                or messages[thread]["thread_id"] != thread
                or any(
                    post["project_id"] != project or not team.THREAD_ID.fullmatch(post["thread_id"])
                    for post in messages.values()
                )
            ):
                return None
            current = {}
            prior = 0
            for line in stream:
                if not line.endswith(b"\n"):
                    return None
                event = json.loads(line)
                seq = event["seq"]
                if type(seq) is not int or seq <= prior:
                    return None
                if until is not None and seq > until:
                    break
                prior = seq
                record = event["record"]
                mid, key = record["message_id"], record["key"]
                card_id = f"{mid}/{key}"
                if (
                    event["kind"] != "question"
                    or seq in seqs
                    or record["project_id"] != project
                    or not isinstance(record.get("kind"), str)
                    or not record["kind"]
                    or not team.THREAD_ID.fullmatch(mid)
                    or mid not in first
                    or seq <= first[mid]
                    or not CARD_KEY.fullmatch(key)
                    or event["id"] != card_id
                    or record["id"] != card_id
                ):
                    return None
                current[card_id] = record
    except OSError, ValueError, AttributeError, KeyError, TypeError:
        return None

    posts = {mid: post for mid, post in messages.items() if post["thread_id"] == thread}
    if expected_posts is not None and list(posts.values()) != [
        post for post in expected_posts if post["thread_id"] == thread
    ]:
        return None
    person_replies = {mid: post for mid, post in posts.items() if post["author"]["kind"] == "person"}
    recorded_replies = set()
    cards: dict[str, list[dict]] = {}
    positions = set()
    active_positions = set()
    for card_id, record in current.items():
        if references is not None and card_id not in references:
            continue
        mid, key = record["message_id"], record["key"]
        if mid not in posts or key.startswith("a-") or record.get("kind") in OPERATIONAL_CARDS:
            continue
        if posts[mid]["author"]["kind"] != "agent":
            return None
        card = question_state(record, posts, current, person_replies)
        if card is None:
            if references is not None:
                continue
            return None
        cards.setdefault(mid, []).append(card)
        position = mid, record["position"]
        positions.add(position)
        if card["state"] != "superseded":
            if position in active_positions:
                return None
            active_positions.add(position)
        if reply := card.get("sent_reply_id") or (card.get("answered_in_reply") or {}).get("reply_id"):
            recorded_replies.add(reply)

    if references is not None:
        return cards
    position_counts = Counter(mid for mid, _ in positions)
    for mid, post in posts.items():
        expected = sum(
            line is not None and QUESTION_START.match(line) is not None
            for line in team.unfenced_lines(post.get("body") or "")
        )
        if max(expected, bool(post.get("subject_question"))) > position_counts[mid]:
            return None
    for reply, person in person_replies.items():
        if reply not in recorded_replies and any(
            card["state"] in ("open", "picked") for card in cards.get(person.get("reply_to"), ())
        ):
            return None  # The raw card has no authoritative answer link for this prose reply.
    return cards


def question_state(record: dict, posts: dict, records: dict, person_replies: dict) -> dict | None:
    """Recognize persisted native state without deriving an answer from prose."""
    prompt, position = record.get("prompt"), record.get("position")
    revision, sent_revision = record.get("revision"), record.get("sent_revision")
    if (
        not isinstance(prompt, str)
        or not prompt.strip()
        or type(position) is not int
        or position < 0
        or type(revision) is not int
        or type(sent_revision) is not int
        or not 0 <= sent_revision <= revision
    ):
        return None
    card = {"key": record["key"], "prompt": prompt}
    if isinstance(parsed := record.get("parsed"), dict) and isinstance(context := parsed.get("context"), str):
        card["context"] = context
    superseded = record.get("superseded_by")
    reply = record.get("sent_reply_id")
    answer = record.get("answer")
    picked_at = record.get("picked_at")
    prose = record.get("answered_in_reply")
    if superseded is not None:
        if not isinstance(superseded, dict) or not isinstance(superseded.get("message_id"), str):
            return None
        mid, key = superseded["message_id"], superseded.get("key")
        target = f"{mid}/{key}"
        if mid not in posts or target == record["id"] or (key is not None and target not in records):
            return None
        return card | {"state": "superseded"}
    if reply is not None or sent_revision:
        if not isinstance(reply, str) or reply not in person_replies or not sent_revision:
            return None
        if answer is not None and (not isinstance(answer, dict) or not answer):
            return None
        if sent_revision == revision:
            return card | {"state": "sent", "sent_reply_id": reply}
        # An additional unsent pick can follow a previously submitted revision.
        if not isinstance(answer, dict) or stamp(picked_at) is None or record.get("stopped") is not None:
            return None
        return card | {"state": "picked"}
    if prose is not None:
        if not isinstance(prose, dict) or not isinstance(prose.get("reply_id"), str):
            return None
        person = person_replies.get(prose["reply_id"])
        if person is None or person.get("reply_to") != record["message_id"]:
            return None
        return card | {"state": "answered_in_reply", "answered_in_reply": {"reply_id": prose["reply_id"]}}
    if record.get("stopped") is not None:
        return None  # Without a verifiable disposition, the archive cannot attest to a stop.
    if picked_at is not None or answer is not None:
        if not isinstance(answer, dict) or not answer or stamp(picked_at) is None or revision == 0:
            return None
        return card | {"state": "picked"}
    if revision or record.get("picked_by") is not None:
        return None
    return card | {"state": "open"}
