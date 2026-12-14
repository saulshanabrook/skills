"""Prepare local Markdown drafts for a reviewed PR transcript."""

import os
import re
import shutil
import subprocess
from collections import defaultdict, deque
from contextlib import closing
from dataclasses import dataclass
from html import unescape
from pathlib import Path
from tempfile import TemporaryDirectory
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
    r"|sk-[A-Za-z0-9_-]{16,}|(?:AKIA|ASIA)[A-Z0-9]{16}"
    r"|xox[baprs]-[A-Za-z0-9-]{16,}|glpat-[A-Za-z0-9_-]{16,})\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:\bBearer[ \t]+[A-Za-z0-9._~+/=-]{12,})"
    r"|\bANTIGRAVITY_CSRF_TOKEN[\"']?[ \t]*(?:=|:)[ \t]*[\"']?[A-Za-z0-9_.+/=-]{8,}"
    r"|(?i:\baws_secret_access_key)[\"']?[ \t]*(?:=|:)[ \t]*[\"']?[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])",
)
BRACKET_LABEL = re.compile(r"\[((?:\\.|[^\[\]\\]){1,999})\]")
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
    admitted_turns: int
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


def topic_admission(
    messages: list[team.InboxMessage], topic: str, *, unlinked_replies: set[str] | None = None
) -> set[str]:
    """Admit witnessed sources and veto messages associated with other topics."""
    membership: dict[str, set[str]] = defaultdict(set)
    witnesses: set[str] = set()
    dependents: dict[str, set[str]] = defaultdict(set)
    entries = team.decision_entries({"messages": messages})
    if not any(entry.topic is not None and entry.topic.key == topic for entry in entries):
        raise TranscriptError("Topic is outside this thread")
    posts = {post["id"]: post for post in messages}
    for entry in entries:
        if entry.topic is not None:
            for mid in topic_sources(entry):
                membership[mid].add(entry.topic.key)
    linked: dict[str, dict[str, str | list[str]]] = {}

    def resolve_ref(mid: str, ref: str) -> set[str]:
        if team.LOCAL_TOPIC.fullmatch(ref):
            return {f"{mid}/{ref.upper()}"}
        return membership.get(ref) or {ref}

    for mid, post in posts.items():
        if post["author"]["kind"] != "agent":
            continue
        diagnostics: list[str] = []
        headers, _, _, _, body = team.record_headers(post.get("body") or "", link_diagnostics=diagnostics)
        linked[mid] = headers
        topics_in_header = {
            scope
            for ref in headers.get("topic", ())
            for scope in (
                resolve_ref(mid, ref) if ref in entries.revisions or team.LOCAL_TOPIC.fullmatch(ref) else {ref}
            )
        }
        explicit = topics_in_header | set(headers.get("resolves", ()))
        for ref in headers.get("topic", ()):
            if ref in entries.revisions:
                dependents[ref].add(mid)
        for line in team.unfenced_lines(body, skip_cards=True):
            if line and (capture := team.CAPTURE_LINE.fullmatch(line)):
                slot = capture[1].upper()
                # One explicitly scoped Tn line can reclassify that existing topic.
                if len(topics_in_header) != 1 or not next(iter(topics_in_header)).endswith(f"/{slot}"):
                    explicit.add(f"{mid}/{slot}")
        if topic in explicit:
            witnesses.add(mid)
        membership[mid].update(explicit)
        # A card can carry its own Topic header inside a message for another topic.
        # Check these source lines even when the saved question journal is incomplete.
        in_card = False
        for line in team.unfenced_lines(body):
            if line is None:
                continue
            if QUESTION.fullmatch(line):
                in_card = True
            elif line.strip() == ":::":
                in_card = False
            elif in_card and re.match(r"^ {0,3}Topic[ \t]*:", line, re.IGNORECASE):
                context = team.record_headers(line.lstrip(), link_diagnostics=diagnostics)[0]
                refs = context.get("topic", ()) or ("",)
                membership[mid].update(
                    f"{mid}/{ref.upper()}" if team.LOCAL_TOPIC.fullmatch(ref) else ref for ref in refs
                )
        if diagnostics or any(not headers[field] for field in ("supersedes", "topic", "resolves") if field in headers):
            membership[mid].add("")

    # Resolve decision pointers before collecting native card ownership and replies.
    for mid, headers in linked.items():
        for ref in headers.get("implements", ()):
            if ref in posts:
                dependents[ref].add(mid)
            scopes = resolve_ref(mid, ref)
            if topic in scopes and (ref == topic or ref in entries.revisions):
                witnesses.add(mid)
            membership[mid].update(scopes)
        for ref in headers.get("supersedes", ()):
            if ref in posts:
                dependents[ref].add(mid)
            membership[mid].update(resolve_ref(mid, ref))

    card_scopes = {}
    card_replies = []
    for mid in linked:
        for card in posts[mid].get("questions") or ():
            diagnostics = []
            context = team.record_headers(card.get("context") or "", link_diagnostics=diagnostics)[0]
            explicit = {
                f"{mid}/{ref.upper()}" if team.LOCAL_TOPIC.fullmatch(ref) else ref for ref in context.get("topic", ())
            }
            if diagnostics or ("topic" in context and not explicit):
                explicit.add("")
            # Ambiguous cards still veto their answers, even if the board leaves them unlinked.
            membership[mid].update(explicit)
            card_scopes[f"{mid}/{card['key']}"] = (mid, explicit)
            if reply := question_reply_id(card):
                card_replies.append((mid, explicit, reply))

    # Applies is a veto only. It never admits the referenced message to the transcript.
    for mid, headers in linked.items():
        for ref in headers.get("applies", ()):
            if "/" not in ref:
                if ref in posts:
                    dependents[ref].add(mid)
                else:
                    membership[mid].add(ref)
            elif card := card_scopes.get(ref):
                card_mid, explicit = card
                dependents[card_mid].add(mid)
                membership[mid].update(explicit | membership[card_mid] or {""})
            else:
                membership[mid].add("")
    for mid, explicit, reply in card_replies:
        dependents[mid].add(reply)
        scopes = explicit | membership[mid]
        membership[reply].update(scopes or {""})
        if topic in scopes and reply in posts and posts[reply]["author"]["kind"] == "person":
            witnesses.add(reply)
    # Propagate competing scope through typed links without admitting any new post.
    # This also covers a decision that cites a native answer established later in replay.
    pending = deque(membership)
    while pending:
        source = pending.popleft()
        for mid in dependents.get(source, ()):
            if extra := membership[source] - membership[mid]:
                membership[mid].update(extra)
                pending.append(mid)
    admitted = {mid for mid in witnesses if membership[mid] == {topic}}
    # Links to admissible posts explain some omissions without admitting the replies.
    if unlinked_replies is not None:
        target_scope = {topic}
        for mid, post in posts.items():
            if mid in admitted or membership[mid] - target_scope:
                continue
            parent = post.get("reply_to")
            reply_to_admitted = isinstance(parent, str) and parent in admitted
            applies = linked.get(mid, {}).get("applies", ())
            if reply_to_admitted or (applies and all(ref in admitted for ref in applies)):
                unlinked_replies.add(mid)
    return admitted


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
    lines = raw.split("\n")
    for token in reversed(renderer.parser.parse(raw)):
        if token.type == "fence" and token.level == 0 and token.map and len(token.markup) >= 4:
            start, end = token.map
            closing_fence = rf" {{0,3}}{re.escape(token.markup)}{re.escape(token.markup[0])}*[ \t]*"
            if (
                end - start > 2
                and re.fullmatch(closing_fence, lines[end - 1])
                and "\n".join(lines[start + 1 : end - 1]).rstrip("\n") in later_cards
            ):
                del lines[start:end]
    return "\n".join(lines)


def safe_turn(
    post: team.InboxMessage, body: str, renderer: ChatMarkdown, *, workstream_task: bool = False, ghost: bool = False
) -> str | None:
    speaker = post["author"]
    generic = "Person" if speaker["kind"] == "person" else HOST_NAMES.get(speaker.get("host"), "Agent")
    text = INBOX_URL.sub("#", body)
    turn = renderer.prepare_turn(
        post | {"body": text, "author": {"kind": speaker["kind"], "name": generic}},
        task=text if workstream_task else None,
        ghost=ghost,
    )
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
    include_ghost: bool = False,
) -> TranscriptDraft:
    renderer = ChatMarkdown()
    if include_ghost and (topic is not None or not after or not until):
        raise TranscriptError("--include-ghost requires a parent message range because ghosts lack topic scope")
    scope = None if include_ghost else thread
    with closing(team.journal_messages(journal, scope, strict=True, allow_incomplete_tail=True)) as appends:
        if include_ghost:
            rows, boundary = team.ghost_history(appends, thread, until=until)
            if any(rows[mid][1]["thread_id"] != thread for mid in (after, until) if mid and mid in rows):
                raise TranscriptError("Both transcript bounds must be parent messages")
        else:
            rows, boundary = team.replay_history(appends, until=until)
    if thread not in rows or boundary is None:
        raise TranscriptError("Thread was not found in the selected journal")
    messages = [post for _, post in rows.values()]
    for index, post in enumerate(messages, 1):
        team.validate_message(post, index)
    _, selected, _, _ = inbox_interval({"messages": messages}, after, until)
    admitted = None
    unlinked_replies: set[str] = set()
    if topic:
        cards = archived_questions(journal, thread, boundary[0] if until else None, expected_posts=messages)
        scoped = [post | {"questions": (cards or {}).get(post["id"], [])} for post in messages]
        admitted = topic_admission(scoped, topic, unlinked_replies=unlinked_replies)

    omitted: dict[str, list[str]] = defaultdict(list)
    later_cards: set[str] = set()
    turns = []
    for post in reversed(selected):
        mid = post["id"]
        if mid == thread or post["author"]["kind"] not in ("person", "agent"):
            continue
        if post["thread_id"] != thread:
            raw = post.get("body") or ""
            check_secrets(raw, f"message {mid}")
            if (turn := safe_turn(post, raw, renderer, ghost=True)) is not None:
                turns.append(turn)
            continue
        launch = team.launcher_task(post, thread)
        if admitted is not None and mid not in admitted:
            if launch is not None:
                reason = "launcher_task"
            elif mid in unlinked_replies:
                reason = "unlinked_reply"
            else:
                reason = "outside_or_ambiguous_scope"
            omitted[reason].append(mid)
            continue
        if launch is not None:
            check_secrets(post["body"], f"message {mid}")
            if (turn := safe_turn(post, launch, renderer, workstream_task=True)) is not None:
                turns.append(turn)
            continue
        raw = message_body(post)
        if raw is None:
            continue
        check_secrets(raw, f"message {mid}")
        body = strip_witnessed_previews(raw, later_cards, renderer)
        if body and (turn := safe_turn(post, body, renderer)) is not None:
            turns.append(turn)
        if body == raw and any(QUESTION.fullmatch(line) for line in team.unfenced_lines(raw) if line is not None):
            later_cards.add(raw.rstrip("\n"))
    for mids in omitted.values():
        mids.reverse()
    sections = ["# Workstream transcript", *reversed(turns)]
    return TranscriptDraft("\n\n".join(sections) + "\n", dict(omitted), len(turns))


def create_gist(markdown: bytes) -> str:
    """Send one screened draft and require a single GitHub Gist receipt."""
    gh = shutil.which("gh")
    if gh is None:
        raise TranscriptError("Install GitHub CLI to upload a Gist. No Gist upload was attempted.")
    env = os.environ | {"GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1"}
    auth_error = (
        "Could not read GitHub.com authentication. Update GitHub CLI and check its login. No Gist upload was attempted."
    )
    try:
        auth = subprocess.run(
            [gh, "auth", "token", "--hostname", "github.com", "--no-refresh"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            env=env,
        )
    except OSError, subprocess.SubprocessError:
        raise TranscriptError(auth_error) from None
    token = auth.stdout.strip()
    if auth.returncode or not re.fullmatch(rb"[!-~]+", token):
        raise TranscriptError(auth_error)

    # GitHub CLI's api_host and http_unix_socket configuration can override GH_HOST.
    config_error = "Could not isolate GitHub CLI configuration. No Gist upload was attempted."
    try:
        config = TemporaryDirectory(prefix="workstreams-gist-")
    except OSError:
        raise TranscriptError(config_error) from None
    uncertain = "Could not verify the Gist upload. Check your Gists before trying again."
    try:
        with config as config_dir:
            result = subprocess.run(
                [gh, "gist", "create", "--filename", "transcript.md", "-"],
                input=markdown,
                capture_output=True,
                timeout=30,
                env=env | {"GH_CONFIG_DIR": config_dir, "GH_TOKEN": token.decode("ascii")},
            )
    except OSError, subprocess.SubprocessError:
        raise TranscriptError(uncertain) from None
    url = result.stdout.strip()
    if result.returncode or not re.fullmatch(rb"https://gist\.github\.com/(?:[A-Za-z0-9-]+/)?[0-9a-fA-F]+", url):
        raise TranscriptError(uncertain)
    return url.decode("ascii")
