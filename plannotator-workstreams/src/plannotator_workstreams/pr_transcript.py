"""Prepare local Markdown drafts for a reviewed PR transcript."""

import os
import re
import shutil
import subprocess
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
from .workstream_audit import inbox_interval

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
    rf"\A\*\*(?:{'|'.join(team.HOSTS)}):\*\* Topic: [^\n]+\nPiece: {team.THREAD_ID.pattern}\n"
    r"Frozen return: `[^\n`]+` \(SHA-256 [0-9a-f]{64}\)\n\n"
)


class TranscriptError(ValueError):
    """An actionable error safe to print without echoing transcript content."""


@dataclass(frozen=True)
class TranscriptDraft:
    markdown: str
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
    after: str,
    until: str,
) -> TranscriptDraft:
    renderer = ChatMarkdown()
    if not after or not until:
        raise TranscriptError("A range transcript requires both parent message bounds")
    with closing(team.journal_messages(journal, strict=True, allow_incomplete_tail=True)) as appends:
        rows, boundary = team.ghost_history(appends, thread, until=until)
        if any(rows[mid][1]["thread_id"] != thread for mid in (after, until) if mid in rows):
            raise TranscriptError("Both transcript bounds must be parent messages")
    if thread not in rows or boundary is None:
        raise TranscriptError("Thread was not found in the selected journal")
    messages = [post for _, post in rows.values()]
    for index, post in enumerate(messages, 1):
        team.validate_message(post, index)
    _, selected, _, _ = inbox_interval({"messages": messages}, after, until)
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
    sections = ["# Workstream transcript", *reversed(turns)]
    return TranscriptDraft("\n\n".join(sections) + "\n", len(turns))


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
