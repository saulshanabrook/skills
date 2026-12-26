"""Render and acknowledge one bounded page of the current session's Inbox history."""

import hashlib
import json
import re
import shlex
from dataclasses import asdict, dataclass
from pathlib import Path

from . import team

PAGE_BYTES = 8000
ASK_MARKER = re.compile(r"(?<![a-z0-9])asks[*_` \t]*(?::|$)", re.IGNORECASE)
type Row = tuple[int, team.InboxMessage]


def compact_for(message: team.InboxMessage, host: str, session: str) -> bool:
    author = message["author"]
    sender = author.get("session")
    if author.get("kind") != "agent" or not isinstance(sender, str) or not sender.strip():
        return False
    body = message.get("body") or ""
    recipients = team.ADDRESS_LINE.fullmatch(body.partition("\n")[0].removesuffix("\r"))
    addressed = team.address_recipients(recipients[1]) if recipients else frozenset()
    aliases = team.ADDRESS_ALIASES[host]
    if aliases & addressed or "all" in addressed:
        return False
    own = sender == session and author.get("host") in (None, host, team.INBOX_HOSTS[host])
    if not own and (not addressed or "person" in addressed):
        return False
    content = team.message_content(body)
    headers, decision, closure, _, _ = team.record_headers(content)
    if decision or closure or "aim" in headers or "supersedes" in headers:
        return False
    ask_line = None
    for index, line in enumerate(team.unfenced_lines(content, skip_cards=True)):
        if not line or not line.strip():
            continue
        if team.ADDRESS_CANDIDATE.match(line):
            return False  # Conflicting address.
        if ask_line is not None and (index == ask_line + 1 or not line[0].isalnum() or team.ASK_LINT.match(line)):
            return False  # Possible wrapped list, including Markdown after a blank line.
        ask_line = None
        if ASK_MARKER.search(line):
            # Lint accepts arbitrary recipient names. Only a complete, unambiguous
            # list of known recipients can establish that an ask is for others.
            if not line.startswith("Asks: "):
                return False
            asks = line.removeprefix("Asks: ").rstrip()
            others = team.POST_LINT_RECIPIENTS - aliases - {"all"}
            end = 0
            for match in team.ASK_LINT.finditer(asks):
                if asks[end : match.start()].strip() != ("," if end else ""):
                    return False
                if match[1].strip().removeprefix("@").casefold() not in others:
                    return False
                end = match.end()
            if not end or end != len(asks):
                return False
            ask_line = index
    return True


@dataclass(frozen=True)
class Bookmark:
    cursor: int = 0
    gap: tuple[int, int] | None = None  # (exclusive start, inclusive end]

    @classmethod
    def read(cls, path: Path) -> Bookmark:
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            raise ValueError(f"Invalid catch-up bookmark: {path}") from exc
        if type(data) is int:  # Releases through 2.0.36 stored just the cursor.
            data = {"cursor": data, "gap": None}
        if isinstance(data, dict) and type(cursor := data.get("cursor")) is int and cursor >= 0:
            match data:
                case {"gap": None}:
                    return cls(cursor)
                case {"gap": [start, stop]} if type(start) is type(stop) is int and 0 <= start < stop < cursor:
                    return cls(cursor, (start, stop))
        raise ValueError(f"Invalid catch-up bookmark: {path}")

    def window(self, rows: list[Row], after: int | None) -> list[Row]:
        if after is None:
            return [row for row in rows if row[0] > self.cursor]
        if self.gap and after == self.gap[0]:
            return [row for row in rows if after < row[0] <= self.gap[1]]
        if after > self.cursor:
            return [row for row in rows if row[0] > after]
        team.usage_error("Use --after at the gap start or ahead of the bookmark. Use history --after otherwise.")

    def advance(self, rows: list[Row], after: int | None, end: int) -> Bookmark:
        if after is None:
            return Bookmark(end, self.gap)
        if self.gap and after == self.gap[0]:
            remaining = any(end < seq <= self.gap[1] for seq, _ in rows)
            return Bookmark(self.cursor, (end, self.gap[1]) if remaining else None)
        start = self.gap[0] if self.gap else self.cursor
        gap = (start, after) if any(start < seq <= after for seq, _ in rows) else None
        return Bookmark(end, gap)


@dataclass(frozen=True)
class Page:
    text: str
    cursors: list[int]
    parts: int = 1


def page(rows: list[Row], host: str, session: str, budget: int, part: int = 1) -> Page:
    chunks = []
    cursors = []
    remaining = budget
    for seq, message in rows:
        if compact_for(message, host, session):
            text = team.compact_history_row(seq, message)
        else:
            text = team.full_history_row(seq, message)
            if message.get("attachments") and not (message.get("body") or "").strip():
                text += "[attachments]"
        text = re.sub(r"[\ud800-\udfff]", "�", text)
        encoded = text.encode()
        if len(encoded) > remaining:
            if chunks:
                break
            # Only split a singleton, and never divide a UTF-8 code point.
            pieces = []
            offset = 0
            while offset < len(encoded):
                stop = min(offset + budget, len(encoded))
                while stop < len(encoded) and encoded[stop] & 0xC0 == 0x80:
                    stop -= 1
                pieces.append(encoded[offset:stop])
                offset = stop
            if part > len(pieces):
                team.usage_error("--mark-read END is outside this post")
            return Page(pieces[part - 1].decode(), [seq], len(pieces))
        chunks.append(text)
        cursors.append(seq)
        remaining -= len(encoded) + 2  # blank line between rows
    return Page("\n\n".join(chunks), cursors)


def person_count(rows: list[Row]) -> int:
    """Supervisor notices have a native person author but are automated."""
    return sum(
        message["author"]["kind"] == "person"
        and not (message.get("idempotency_key") or "").startswith(team.STALL_KEY_PREFIX)
        for _, message in rows
    )


def catch_up(
    history: team.JournalRows,
    project: Path,
    thread: str | None,
    host: str,
    session: str,
    after: int | None,
    mark: str | None,
) -> None:
    scope = json.dumps([str(project), thread, host, session])
    path = team.workstreams_state_dir() / "bookmarks" / (hashlib.sha256(scope.encode()).hexdigest() + ".json")
    command = shlex.join(
        [
            "workstream-thread",
            "catch-up",
            thread or "--all",
            "--host",
            host,
            "--session",
            session,
            "--project",
            str(project),
        ]
    )
    # Reserve both commands and the widest counters even without a gap. Appending
    # another message must never move a byte across a part boundary.
    budget = PAGE_BYTES - 480 - 2 * len(command.encode())
    if budget < 4:
        team.usage_error("Project path too long for a catch-up footer")
    rows = list(history.values())
    bookmark = Bookmark.read(path)
    part = 1
    if mark is not None:
        match = re.fullmatch(r"([1-9][0-9]*)(?:\.([1-9][0-9]*))?", mark)
        if not match:
            team.usage_error("Use --mark-read END as shown in the page footer")
        end = int(match[1])
        acknowledged = int(match[2] or 1)
        gap = bookmark.gap
        # Retrying a saved page, including a jump or backfill, must not jump again.
        saved = end <= bookmark.cursor and not (gap and gap[0] < end <= gap[1])
        if saved and after is not None and (after >= end or (gap and after < gap[1] < end)):
            team.usage_error("Invalid --after for this END. Use history --after for other ranges.")
        window = [row for row in rows if row[0] == end] if saved else bookmark.window(rows, after)
        shown = page(window, host, session, budget, acknowledged)
        if end not in shown.cursors or (shown.parts > 1) != bool(match[2]):
            team.usage_error("--mark-read END is not on this page. Run catch-up without --mark-read.")
        if saved:
            after = gap[0] if after is not None and gap and end <= gap[0] else None
        elif acknowledged < shown.parts:
            part = acknowledged + 1
        else:
            updated = bookmark.advance(rows, after, end)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with team.lock(path.with_suffix(".lock")):
                if Bookmark.read(path) != bookmark:
                    team.usage_error("Bookmark changed. Run catch-up again.")
                team.save(path, asdict(updated))
            after = updated.gap[0] if updated.gap and gap and after == gap[0] else None
            bookmark = updated

    window = bookmark.window(rows, after)
    shown = page(window, host, session, budget, part)
    rest = window if part < shown.parts else window[len(shown.cursors) :]
    footer = f"{len(rest)} unread left ({person_count(rest)} person)"
    if shown.cursors:
        first, last = shown.cursors[0], shown.cursors[-1]
        label = f"[{first}-{last}]"
        token = str(last)
        if shown.parts > 1:
            label += f" part {part}/{shown.parts}"
            token += f".{part}"
        jump = "" if after is None else f" --after {after}"
        footer = (
            f"{label} {footer}. Not saved. Open a line before relying on it. Never acknowledge a cut page. "
            f"{command}{jump} --mark-read {token}"
        )
    if bookmark.gap:
        start, stop = bookmark.gap
        skipped = [row for row in rows if start < row[0] <= stop]
        footer += f" | Gap: {len(skipped)} unread ({person_count(skipped)} person). {command} --after {start}"
    output = f"{shown.text}\n\n{footer}\n" if shown.cursors else footer + "\n"
    if len(output.encode()) > PAGE_BYTES:
        team.usage_error("Catch-up footer exceeds reserved space")
    print(output, end="")
