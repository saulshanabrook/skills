"""Render a private Inbox history as readable Markdown, one message at a time."""

import re
from collections import ChainMap
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any
from unicodedata import category

from markdown_it import MarkdownIt
from markdown_it.token import Token

from .native_idle import stamp
from .team import ADDRESS_LINE, HOST_LABEL, InboxMessage, address_recipients, launcher_task, message_content

HOST_NAMES = {
    "agy": "Antigravity",
    "antigravity": "Antigravity",
    "claude": "Claude Code",
    "claude-code": "Claude Code",
    "codex": "Codex",
    "dsh": "DSH",
}
TRANSPORT = re.compile(
    r"^(?:\*\*)?(?:Topic|Applies|Ref|Reach|Review|Implements|Piece round|Synthesis|Asks|Handoff|Delegation|"
    r"Resolves|Supersedes):(?:\*\*)?[ \t]+\S",
    re.IGNORECASE,
)
BOOTSTRAP = {
    "Hello: registered and subscribed",
    "Workstream created.",
    "Workstream created. The team is waiting for a task.",
}
CONTAINER = re.compile(r"^(?:[ \t]*(?:>|[-+*](?=[ \t])|\d{1,9}[.)](?=[ \t])))*[ \t]*")
QUESTION = re.compile(r" {0,3}:::[ \t]*question(?:-text|-multi)?(?:[ \t]+(.*))?")


def visible_text(text: str, *, multiline: bool = False) -> str:
    """Expose terminal controls and directional formatting without changing ordinary text."""
    permitted = "\n\t\u200c\u200d" if multiline else "\u200c\u200d"
    return "".join(
        char.encode("unicode_escape").decode("ascii")
        if char not in permitted and category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        else char
        for char in text
    )


def heading_label(text: str) -> str:
    # Labels come from the journal, not the author of the generated heading.
    return re.sub(r"([\\`*_{}\[\]<>()#!|~&])", r"\\\1", visible_text(text).strip())


def agent_body(body: str) -> str:
    """Remove a leading transport prefix without dropping semantic records."""
    address = ADDRESS_LINE.match(body)
    if address and not address_recipients(address[1]):
        return body
    lines = message_content(body).split("\n")
    for index, line in enumerate(lines):
        # Historical transcripts can also have a bold To header.
        if (
            address := re.fullmatch(r"\*\*To:(?:\*\*)?([^\r\n]*?)(?:\*\*)?", line.removesuffix("\r"), re.IGNORECASE)
        ) and (address_recipients(address[1])):
            continue
        if line.strip() and not TRANSPORT.match(line):
            return "\n".join(lines[index:])
    return body


def walk_tokens(tokens: list[Token]) -> Iterator[Token]:
    for token in tokens:
        yield token
        if token.children:
            yield from walk_tokens(token.children)


def literal_turn(body: str, reason: str) -> str:
    longest = max((len(run[0]) for run in re.finditer(r"`+", body)), default=0)
    fence = "`" * max(3, longest + 1)
    source = body.removesuffix("\n")
    return f"*Shown as source because this turn contains {reason}.*\n\n{fence}\n{source}\n{fence}"


def readable_body(body: str, tokens: list[Token]) -> str:
    lines = body.split("\n")
    code_lines = set()
    headings = [
        (token, tokens[i + 1], span)
        for i, token in enumerate(tokens)
        if token.type == "heading_open" and (span := token.map)
    ]
    shift = max(0, 3 - min((int(token.tag[1:]) for token, _, _ in headings), default=3))
    for token, inline, (start, end) in headings:
        if not shift:
            continue
        level = "#" * min(6, int(token.tag[1:]) + shift)
        prefix = CONTAINER.match(lines[start])
        assert prefix is not None
        at = prefix.end()
        if token.markup.startswith("#"):
            lines[start] = lines[start][:at] + level + lines[start][at + len(token.markup) :]
        else:
            title = re.sub(r"(?<!\\)((?:\\\\)*)\\\n| {2,}\n", r"\1 ", inline.content).replace("\n", " ")
            # A trailing hash is literal in Setext, but can close an ATX heading.
            title = re.sub(r"(?<= )(#++)$", r"\\\1", title)
            lines[start] = lines[start][:at] + level + " " + title
            lines[start + 1 : end] = [""] * (end - start - 1)
    for token in tokens:
        if not token.map or token.type not in {"fence", "code_block"}:
            continue
        start, end = token.map
        code_lines.update(range(start, end))
    # Leave examples in code and incomplete directives as authored prose.
    question_start = None
    for index, line in enumerate(lines):
        if index in code_lines:
            continue
        if question := QUESTION.fullmatch(line):
            question_start = index, question[1]
        elif question_start is not None and line.strip() == ":::":
            start, label = question_start
            lines[start] = "> **Question**" + (f" · {label}" if label else "") + "\n>"
            lines[start + 1 : index] = ["> " + text if text else ">" for text in lines[start + 1 : index]]
            lines[index] = ""
            question_start = None
    return "\n".join(lines)


def close_fences(body: str, tokens: list[Token]) -> str:
    """Close top-level fences after shaping has settled the container boundaries."""
    lines = body.split("\n")
    for token in reversed(tokens):
        if token.type != "fence" or token.level or not token.map:
            continue
        start, end = token.map
        closing = rf" {{0,3}}{re.escape(token.markup)}{re.escape(token.markup[0])}*[ \t]*"
        if end == start + 1 or not re.fullmatch(closing, lines[end - 1]):
            lines.insert(end, token.markup)
    return "\n".join(lines)


def inline_values(tokens: list[Token]) -> list[tuple[str, Any]]:
    """Preserve destinations and literal inline code when reshaping source lines."""
    return [
        (token.type, token.content if token.type == "code_inline" else token.attrs)
        for token in walk_tokens(tokens)
        if token.type in {"link_open", "image", "code_inline"}
    ]


@dataclass
class Turn:
    heading: str
    source: str
    body: str
    references: dict[str, Any]
    fallback: str | None = None


class ChatMarkdown:
    def __init__(self) -> None:
        self.parser = MarkdownIt("commonmark", {"store_labels": True}).enable("table")

    @staticmethod
    def title(root: InboxMessage) -> str:
        title = heading_label(root.get("thread_name") or root.get("subject") or "") or "Workstream chat"
        return (
            f"# {title}\n\n"
            "*Private chat. Review before sharing. Use `workstream-thread export --metadata` for a redacted packet.*\n"
        )

    def prepare_turn(self, message: InboxMessage, *, task: str | None = None, ghost: bool = False) -> Turn | None:
        author = message["author"]
        if task is not None:
            body = task.replace("\r\n", "\n")
            name = "Workstream task"
        else:
            body = (message.get("body") or "").replace("\r\n", "\n")
            host = author.get("host")
            if author.get("kind") == "agent":
                if inferred := HOST_LABEL.match(body.lstrip("\r\n")):
                    host = host or inferred[1]
                body = agent_body(body)
                if body.strip() in BOOTSTRAP:
                    return None
            fallback = "Person" if author.get("kind") == "person" else HOST_NAMES.get(host, "Agent")
            name = heading_label(author.get("name") or "") or fallback
            if author.get("kind") == "agent" and " ".join(name.split()).casefold() in {"person", "workstream task"}:
                name += " (agent)"
        time = stamp(message.get("created_at"))
        if ghost:
            name = f"source: ghost · {name}"
        heading = f"## {name}" + (f" · {time:%Y-%m-%d %H:%M} UTC" if time else "")
        source = visible_text(body, multiline=True)
        env: dict[str, Any] = {}
        tokens = self.parser.parse(source, env)
        if any(token.type in {"html_block", "html_inline"} for token in walk_tokens(tokens)):
            return Turn(heading, source, source, {}, "raw HTML")
        body = readable_body(source, tokens)
        if body != source:
            env = {}
            shaped = self.parser.parse(body, env)
            if any(token.type in {"html_block", "html_inline"} for token in walk_tokens(shaped)):
                return Turn(heading, source, source, {}, "raw HTML")
            if inline_values(tokens) != inline_values(shaped):
                return Turn(heading, source, source, {}, "Markdown that changes meaning when reformatted")
            tokens = shaped
        return Turn(heading, source, close_fences(body, tokens), env.get("references", {}))

    def render(self, root: InboxMessage, messages: Iterable[InboxMessage]) -> Iterator[str]:
        yield self.title(root)
        turns = []
        for message in messages:
            ghost = message.get("thread_id", root["id"]) != root["id"]
            task = None if ghost else launcher_task(message, root["id"])
            if (turn := self.prepare_turn(message, task=task, ghost=ghost)) is not None:
                turns.append(turn)
        if not turns:
            yield "No messages match this selection."
            return

        # Markdown reference definitions are global in an assembled document, even
        # when the defining turn comes after the link. Inspect the selected turns only.
        references: dict[str, Any] = {}
        for turn in turns:
            if turn.fallback:
                continue
            if any(
                label in references
                and (ref["href"], ref["title"]) != (references[label]["href"], references[label]["title"])
                for label, ref in turn.references.items()
            ):
                turn.fallback = "conflicting reference links"
            else:
                references.update(turn.references)

        for turn in turns:
            if not turn.fallback and "[" in turn.body and len(references) > len(turn.references):
                shared = ChainMap(turn.references, references)
                tokens = self.parser.parse(turn.body, {"references": shared})
                if any(
                    (label := token.meta.get("label")) is not None and label not in turn.references
                    for token in walk_tokens(tokens)
                ):
                    turn.fallback = "reference links defined in other turns"
            body = literal_turn(turn.source, turn.fallback) if turn.fallback else turn.body
            content = body.rstrip("\n")
            yield f"{turn.heading}\n\n{content}\n"
