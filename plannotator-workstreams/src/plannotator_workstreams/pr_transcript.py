"""Prepare local Markdown drafts for a reviewed PR transcript."""

import re
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from urllib.parse import unquote

from markdown_it.common.utils import normalizeReference

from . import team
from .chat_markdown import (
    BOOTSTRAP,
    HOST_NAMES,
    QUESTION,
    ChatMarkdown,
    inline_values,
    literal_turn,
    walk_tokens,
)
from .question_archive import archived_questions
from .workstream_audit import inbox_interval, topic_sources
from .workstream_model import question_reply_id

PR_ATTRIBUTION = (
    "Produced with [plannotator-workstreams]"
    "(https://github.com/saulshanabrook/skills/tree/main/plannotator-workstreams) · [Workstream transcript](GIST_URL)"
)
INBOX_URL = re.compile(
    r"https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?/#thread=[^\s)<>\]'\"\x60]+", re.IGNORECASE
)
CREDENTIAL = re.compile(
    r"(?<![\w-])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-(?:[A-Za-z0-9_-]{16,})|(?:AKIA|ASIA)[A-Z0-9]{16})\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:\bBearer[ \t]+[A-Za-z0-9._~+/=-]{12,})"
    r"|\bANTIGRAVITY_CSRF_TOKEN[\"']?[ \t]*(?:=|:)[ \t]*[\"']?[A-Za-z0-9_.+/=-]{8,}",
)
BRACKET_LABEL = re.compile(r"(?<!\\)\[((?:\\.|[^\[\]\\]){1,999})\]")
PIECE_RECEIPT = re.compile(
    rf"\A\*\*(?:codex|claude|agy):\*\* Topic: [^\n]+\nPiece: {team.THREAD_ID.pattern}\n"
    r"Frozen return: `[^\n`]+` \(SHA-256 [0-9a-f]{64}\)\n\n"
)


class TranscriptError(ValueError):
    """An actionable error safe to print without echoing transcript content."""


@dataclass(frozen=True)
class TranscriptDraft:
    markdown: str
    omitted: dict[str, list[str]]
    pr_attribution: str = PR_ATTRIBUTION


def check_secrets(text: str, source: str) -> None:
    for number, line in enumerate(text.splitlines(), 1):
        decoded = line
        for _ in range(3):
            if CREDENTIAL.search(decoded):
                raise TranscriptError(
                    f"Possible credential in {source}, line {number}. No transcript draft was emitted."
                )
            decoded = unquote(unescape(decoded))


def topic_admission(messages: list[team.InboxMessage], topic: str) -> set[str]:
    """Admit witnessed sources and veto messages associated with other topics."""
    membership: dict[str, set[str]] = defaultdict(set)
    witnesses: set[str] = set()
    entries = team.decision_entries({"messages": messages})
    if not any(entry.topic is not None and entry.topic.key == topic for entry in entries):
        raise TranscriptError("Topic is outside this thread")
    person_posts = {post["id"] for post in messages if post["author"]["kind"] == "person"}
    for entry in entries:
        if entry.topic is None:
            continue
        for mid in topic_sources(entry):
            membership[mid].add(entry.topic.key)
        if entry.topic.key == topic:
            for card in entry.topic.questions:
                if card.question is not None and (reply := question_reply_id(card.question)) and reply in person_posts:
                    witnesses.add(reply)
    for post in messages:
        if post["author"]["kind"] != "agent":
            continue
        mid = post["id"]
        headers, _, _, _, body = team.record_headers(post.get("body") or "")
        explicit = set()
        for line in team.unfenced_lines(body, skip_cards=True):
            if line and (capture := team.CAPTURE_LINE.fullmatch(line)):
                explicit.add(f"{mid}/{capture[1].upper()}")
        for field in ("topic", "resolves", "implements"):
            for ref in headers.get(field, ()):
                if team.LOCAL_TOPIC.fullmatch(ref):
                    explicit.add(f"{mid}/{ref.upper()}")
                elif "/" in ref or ref not in membership:
                    explicit.add(ref)
                else:
                    explicit.update(membership[ref])
        if topic in explicit:
            witnesses.add(mid)
        membership[mid].update(explicit)
    return {mid for mid in witnesses if membership[mid] == {topic}}


def message_body(post: team.InboxMessage) -> str | None:
    raw = (post.get("body") or "").replace("\r\n", "\n")
    key = post.get("idempotency_key") or ""
    if key.startswith(team.STALL_KEY_PREFIX):
        return None
    if post["author"]["kind"] == "agent":
        content = team.message_content(raw).strip()
        if content in BOOTSTRAP:
            return None
        if key.startswith("workstream-piece/"):
            round_id, _, sender = key.removeprefix("workstream-piece/").partition("/")
            if sender == "wake" and content.endswith(f"\nPieces ready: {round_id}"):
                return None
            if receipt := PIECE_RECEIPT.match(raw):
                prefix = raw[: receipt.end()].splitlines()[0]
                raw = prefix + "\n\n" + raw[receipt.end() :]
    return raw


def strip_witnessed_previews(raw: str, later_cards: set[str], renderer: ChatMarkdown) -> str:
    """Remove a literal preview only when its complete text was sent later as a card."""
    lines = raw.splitlines(keepends=True)
    for token in reversed(renderer.parser.parse(raw)):
        if (
            token.type == "fence"
            and token.level == 0
            and token.map
            and len(token.markup) >= 4
            and token.content.strip() in later_cards
        ):
            start, end = token.map
            del lines[start:end]
    return "".join(lines)


def safe_turn(post: team.InboxMessage, body: str, renderer: ChatMarkdown) -> str | None:
    speaker = post["author"]
    generic = "Person" if speaker["kind"] == "person" else HOST_NAMES.get(speaker.get("host"), "Agent")
    text = INBOX_URL.sub("#", body)
    turn = renderer.prepare_turn(post | {"body": text, "author": {"kind": speaker["kind"], "name": generic}})
    if turn is None or not turn.body.strip():
        return None
    tokens = renderer.parser.parse(turn.body)
    # Resolve every plausible bracket label in a synthetic surrounding document.
    # Any newly active reference must stay inert, as must local definitions which
    # a PR summary could override. Ordinary inline links keep their destinations.
    references = {
        normalizeReference(match[1]): {"href": "https://example.invalid/reference", "title": ""}
        for match in BRACKET_LABEL.finditer(turn.body)
    }
    with_refs = renderer.parser.parse(turn.body, {"references": references})
    reason = turn.fallback
    if turn.references or inline_values(tokens) != inline_values(with_refs):
        reason = "Markdown references"
    if any(token.type == "image" for token in walk_tokens(tokens)):
        reason = "embedded images"
    return f"{turn.heading}\n\n" + (literal_turn(turn.source, reason) if reason else turn.body).rstrip()


def prepare_draft(
    journal: Path,
    thread: str,
    *,
    after: str | None,
    until: str | None,
    topic: str | None,
) -> TranscriptDraft:
    renderer = ChatMarkdown()
    with closing(team.journal_messages(journal, thread, strict=True, allow_incomplete_tail=True)) as appends:
        rows, boundary = team.replay_history(appends, until=until)
    if thread not in rows or boundary is None:
        raise TranscriptError("Thread was not found in the selected journal")
    messages = [post for _, post in rows.values()]
    for index, post in enumerate(messages, 1):
        team.validate_message(post, index)
    _, selected, _, _ = inbox_interval({"messages": messages}, after, until)
    admitted = None
    if topic:
        cards = archived_questions(journal, thread, boundary[0], expected_posts=messages)
        scoped = [post | {"questions": (cards or {}).get(post["id"], [])} for post in messages]
        admitted = topic_admission(scoped, topic)

    omitted: dict[str, list[str]] = defaultdict(list)
    later_cards: set[str] = set()
    turns = []
    for post in reversed(selected):
        mid = post["id"]
        if mid == thread or post["author"]["kind"] not in ("person", "agent"):
            continue
        if admitted is not None and mid not in admitted:
            omitted["outside_or_ambiguous_scope"].append(mid)
            continue
        raw = message_body(post)
        if raw is None:
            continue
        check_secrets(raw, f"message {mid}")
        body = strip_witnessed_previews(raw, later_cards, renderer)
        if body and (turn := safe_turn(post, body, renderer)) is not None:
            turns.append(turn)
        if body == raw and any(QUESTION.fullmatch(line) for line in team.unfenced_lines(raw) if line is not None):
            later_cards.add(raw.strip())
    for mids in omitted.values():
        mids.reverse()
    sections = ["# Workstream transcript", *reversed(turns)]
    return TranscriptDraft("\n\n".join(sections) + "\n", dict(omitted))
