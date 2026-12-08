"""Render a private Inbox history as readable Markdown, one message at a time."""

import re
from typing import Any
from unicodedata import category

from markdown_it import MarkdownIt
from markdown_it.token import Token

from .native_idle import stamp
from .team import HOST_LABEL, InboxMessage, message_content

HOST_NAMES = {
    "agy": "Antigravity",
    "antigravity": "Antigravity",
    "claude": "Claude Code",
    "claude-code": "Claude Code",
    "codex": "Codex",
}
TRANSPORT = re.compile(
    r"^(?:\*\*)?(?:To|Topic|Applies|Ref|Reach|Review|Implements|Piece round|Synthesis|Asks|Handoff|Delegation|"
    r"Resolves|Supersedes):(?:\*\*)?[ \t]+\S",
    re.IGNORECASE,
)
BOOTSTRAP = {
    "Hello: registered and subscribed",
    "Workstream created.",
    "Workstream created. The team is waiting for a task.",
}
CONTAINER = re.compile(r"^(?:[ \t]*(?:>|[-+*](?=[ \t])|\d{1,9}[.)](?=[ \t])))*[ \t]*")
QUESTION = re.compile(r" {0,3}:::question(?:-text|-multi)?(?:[ \t]+(.*))?")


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
    lines = message_content(body).split("\n")
    for index, line in enumerate(lines):
        if line.strip() and not TRANSPORT.match(line):
            return "\n".join(lines[index:])
    return body


def contains_html(tokens: list[Token]) -> bool:
    return any(token.type in {"html_block", "html_inline"} or contains_html(token.children or []) for token in tokens)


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
            lines[start] = lines[start][:at] + level + " " + inline.content.replace("\n", " ")
            lines[start + 1 : end] = [""] * (end - start - 1)
    for token in tokens:
        if not token.map or token.type not in {"fence", "code_block"}:
            continue
        start, end = token.map
        code_lines.update(range(start, end))
        # A nested container closes naturally before the next top-level turn.
        if token.type != "fence" or token.level:
            continue
        closing = lines[end - 1].strip()
        if end == start + 1 or not closing.startswith(token.markup) or closing.strip(token.markup[0]):
            lines.insert(end, token.markup)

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


class ChatMarkdown:
    def __init__(self) -> None:
        self.parser = MarkdownIt("commonmark").enable("table")
        self.references: dict[str, tuple[str, str]] = {}

    @staticmethod
    def title(root: InboxMessage) -> str:
        title = heading_label(root.get("thread_name") or root.get("subject") or "") or "Workstream chat"
        return (
            f"# {title}\n\n"
            "*Private chat. Review before sharing. Use `workstream-thread export` for a redacted packet.*\n"
        )

    def turn(self, message: InboxMessage) -> str:
        author = message["author"]
        raw = (message.get("body") or "").replace("\r\n", "\n")
        body = raw
        host = author.get("host")
        if author.get("kind") == "agent":
            if inferred := HOST_LABEL.match(raw.lstrip("\r\n")):
                host = host or inferred[1]
            body = agent_body(raw)
            if body.strip() in BOOTSTRAP:
                return ""
        fallback = "Person" if author.get("kind") == "person" else HOST_NAMES.get(host, "Agent")
        name = heading_label(author.get("name") or "") or fallback
        time = stamp(message.get("created_at"))
        heading = f"## {name}" + (f" · {time:%Y-%m-%d %H:%M} UTC" if time else "")
        body = visible_text(body, multiline=True)
        env: dict[str, Any] = {}
        tokens = self.parser.parse(body, env)
        refs = {label: (ref["href"], ref["title"]) for label, ref in env.get("references", {}).items()}
        if contains_html(tokens):
            rendered = literal_turn(body, "raw HTML")
        elif any(label in self.references and self.references[label] != target for label, target in refs.items()):
            rendered = literal_turn(body, "conflicting reference links")
        else:
            self.references.update(refs)
            rendered = readable_body(body, tokens)
        return f"{heading}\n\n{rendered.rstrip()}\n"
