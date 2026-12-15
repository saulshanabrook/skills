"""Pilot-only peer transport. The journal witnesses sends; retries never invoke an uncertain write."""

import json
import os
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import team
from .handoffs import Owner, enabled_owners, native_owner, registrations
from .startup_health import HELLO

# Only a separately approved fresh-session pilot may enable this at creation.
PILOT = False
STATE = "ghost.json"


class UnresolvedSend(ValueError):
    """A non-idempotent send has no unique journal receipt."""


UNRESOLVED = "Unresolved Ghost send. Check the journal and retry the original key and exact text. No resend."


def create(thread: str, project: Path, hosts: set[str]) -> None:
    roster = team.roster_dir(thread)
    roster.mkdir(mode=0o700, parents=True, exist_ok=False)
    team.save(
        roster / STATE,
        {
            "thread": thread,
            "journal": str(team.journal_for(project).resolve()),
            "project": str(project.resolve()),
            "hosts": sorted(hosts),
            "members": {},
            "companion": None,
            "cutover": None,
            "operations": {},
        },
    )


def load(path: Path, journal: Path) -> dict[str, Any]:
    state = json.loads(path.read_text())
    if (
        state["thread"] != path.parent.name
        or state["journal"] != str(journal.resolve())
        or len(set(state["hosts"])) < 2
        or not set(state["hosts"]) <= team.HOSTS.keys()
        or not state["members"].keys() <= set(state["hosts"])
        or any(native_owner(host, sid) != Owner(host, sid) for host, sid in state["members"].items())
        or len(set(state["members"].values())) != len(state["members"])
        or state["operations"]
        and (type(state["cutover"]) is not int or state["cutover"] < 1)
    ):
        raise ValueError("Ghost enrollment belongs to another thread or journal")
    return state


def enroll(path: Path, journal: Path, project: Path, owner: Owner) -> None:
    with team.lock(path.with_suffix(".lock")):
        state = load(path, journal)
        members = state["members"]
        if (
            str(project) != state["project"]
            or native_owner(owner.host, os.environ.get(team.HOSTS[owner.host])) != owner
            or owner.host not in state["hosts"]
            or members.get(owner.host, owner.session) != owner.session
            or any(host != owner.host and sid == owner.session for host, sid in members.items())
        ):
            raise ValueError("Use the native session of a planned Ghost participant")
        members[owner.host] = owner.session
        team.save(path, state)


def targets(body: str, sender: str, hosts: set[str]) -> list[str]:
    """Only a single native --to or the complete peer set is representable."""
    if len(body.encode("utf-16-le")) > 40_000 or "\0" in body:
        raise ValueError("Ghost text must fit 20,000 UTF-16 code units without NUL")
    if body != body.strip("\ufeff"):
        raise ValueError("Inbox would trim the Ghost message's edge BOM")
    line, _, rest = body.partition("\n")
    match = team.ADDRESS_LINE.fullmatch(line)
    if not match or not rest.strip():
        raise ValueError("Ghost requires a first-line To: and non-empty text")
    # Inbox directive scanning recognizes only backticks and accepts trailing
    # text on a closing fence. A Markdown tilde fence still contains live cards.
    fence = 0
    # An unusual line break can expose a directive to Markdown without
    # starting a new fence line in Inbox. Trust fences only on LF or CRLF.
    rest = rest.replace("\r\n", "\n")
    lines = rest.splitlines()
    simple = lines == rest.split("\n")
    for value in lines:
        # Match JS trim (including BOM). Only trust top-level backtick fences:
        # display math, HTML or directives can consume an apparent opener.
        stripped = value.replace("\ufeff", " ").lstrip()
        ticks = len(stripped) - len(stripped.lstrip("`"))
        if fence:
            if ticks >= fence:
                fence = 0
            continue
        if simple and re.fullmatch(r"`{3,}[^`]*", value):
            fence = ticks
            continue
        if stripped.startswith(("$$", "\\[", "<", ":::", "```", "~~~")):
            simple = False
        if team.ADDRESS_CANDIDATE.match(value) or re.search(
            r"(?:^|\$\$|\\\])\s*:::\s*(question|action)\b", stripped, re.I
        ):
            raise ValueError("Use one To: and send person cards on main with send_message")
    names = [name.strip().removeprefix("@").casefold() for name in match[1].split(",")]
    peers = hosts - {sender}
    if names == ["all"]:
        selected = peers
    else:
        selected = [host for name in names for host in peers if name in team.ADDRESS_ALIASES.get(host, ())]
        if len(set(selected)) != len(names) or (len(names) > 1 and set(selected) != peers):
            raise ValueError("Address one other registered host or all peers. Use send_message for the person.")
    if not selected:
        raise ValueError("No Ghost peers")
    return sorted(selected)


@dataclass
class Snapshot:
    main: list[tuple[int, team.InboxMessage]]
    side: team.JournalRows
    companion: str | None
    highwater: int
    versions: dict[str, list[team.InboxMessage]]

    def matches(self, mid: str, op: dict[str, Any], members: dict[str, str]) -> bool:
        """Delivery annotations may change. Attribution, recipients, ancestry and text cannot."""
        seq, _ = self.side[mid]
        expected = sorted((team.INBOX_HOSTS[h], members[h]) for h in op["targets"])
        sender = op["sender"]
        if seq <= op["after"] or not expected:
            return False
        for post in self.versions[mid]:
            author = post["author"]
            tags = post.get("tags") or []
            if (
                post.get("reply_to") != self.companion
                or post.get("ghost_of")
                or post.get("body") != op["body"]
                or post.get("idempotency_key") is not None
                or author.get("kind") != "agent"
                or author.get("host") != team.INBOX_HOSTS[sender]
                or author.get("session") != members[sender]
                or author.get("machine")
                or any(tag.get("wakes") is not True or tag.get("machine") for tag in tags)
                or sorted((tag.get("host"), tag.get("session")) for tag in tags) != expected
            ):
                return False
        return True


def snapshot(
    appends: Iterable[tuple[int, team.InboxMessage]], state: dict[str, Any], *, until: str | None = None
) -> Snapshot:
    thread = state["thread"]
    rows = []
    for seq, post in appends:
        rows.append((seq, post))
        if until is not None and post["id"] == until:
            break
    main, side = team.split_ghost(rows, thread, keep_root=True)
    if not main or main[0][1]["id"] != thread:
        raise ValueError("Missing Ghost parent")
    project = main[0][1]["project_id"]
    versions: dict[str, list[team.InboxMessage]] = {}
    for seq, post in rows:
        mid = post["id"]
        if post["thread_id"] == thread or side and mid in side:
            team.validate_message(post, seq)
            if not project or post.get("project_id") != project or "_ghost_key" in post:
                raise ValueError("Conflicting Ghost project")
            versions.setdefault(mid, []).append(post)
    root = None
    if side:
        root = next(iter(side))
        if (
            any(
                post.get("body") != "" or post["author"]["kind"] != "person" or post.get("reply_to") is not None
                for post in versions[root]
            )
            or side[root][0] <= main[0][0]
        ):
            raise ValueError("Invalid native Ghost root")
        del side[root]
    if root and state["companion"] not in (None, root):
        raise ValueError("Ghost companion changed")
    return Snapshot(main, side or {}, root, rows[-1][0], versions)


def verify_enrollment(view: Snapshot, state: dict[str, Any], through: int) -> None:
    """Require an original main-thread greeting per pinned session before the cutover."""
    members = state["members"]
    greeted = set()
    seen = set()
    for seq, post in view.main:
        mid = post["id"]
        if seq > through or mid in seen:
            continue
        seen.add(mid)
        author = post["author"]
        if post.get("body") == HELLO and post.get("reply_to") == state["thread"] and author["kind"] == "agent":
            greeted.add((author.get("host"), author.get("session")))
    if (
        set(members) != set(state["hosts"])
        or not {(team.INBOX_HOSTS[host], session) for host, session in members.items()} <= greeted
    ):
        raise ValueError("Wait for all planned Ghost participants to join and post Hello on main")


def verified(view: Snapshot, state: dict[str, Any], *, through: int | None = None) -> team.JournalRows:
    """Only confirmed local operations can contribute authority, including in historical projections."""
    result: team.JournalRows = {}
    if state["cutover"] is None or through is not None and through <= state["cutover"]:
        return result
    verify_enrollment(view, state, state["cutover"])
    for key, op in state["operations"].items():
        if "seq" not in op or through is not None and op["seq"] > through:
            continue
        mid = op["id"]
        if (
            not state["companion"]
            or view.companion != state["companion"]
            or op["after"] < state["cutover"]
            or mid in result
            or mid not in view.side
            or view.side[mid][0] != op["seq"]
            or not view.matches(mid, op, state["members"])
        ):
            raise ValueError("Ghost receipt could not be verified against the journal")
        # Do not import native question state or a purported person reply from a companion.
        first = view.versions[mid][0]
        result[mid] = op["seq"], first | {"questions": None, "_ghost_key": key}
    return result


def evidence(
    journal: Path,
    thread: str,
    *,
    until: str | None = None,
    through: int | None = None,
    allow_pending: bool = False,
    require_current: bool = False,
) -> tuple[list[tuple[int, team.InboxMessage]], team.JournalRows | None]:
    """Return authoritative appends and a separate informational-only companion count source."""
    path = team.roster_dir(thread) / STATE
    if not path.exists():
        return team.split_ghost(
            team.journal_messages(journal, through=through, strict=through is not None),
            thread,
            until=until,
            optional=True,
        )
    state = load(path, journal)
    if state.get("pending") and not allow_pending:
        raise UnresolvedSend(UNRESOLVED)
    if (
        require_current
        and through is not None
        and any(op.get("seq", 0) > through for op in state["operations"].values())
    ):
        raise ValueError("Inbox window is behind a confirmed Ghost receipt")
    view = snapshot(team.journal_messages(journal, through=through, strict=True), state, until=until)
    bound = view.highwater if until else through
    peers = verified(view, state, through=bound)
    if state != load(path, journal):
        raise ValueError("Ghost enrollment or receipts changed during this read. Read again.")
    other = {mid: row for mid, row in view.side.items() if mid not in peers}
    return sorted([*view.main, *peers.values()], key=lambda row: row[0]), other or None


def window_appends(
    record: team.InboxThread, journal: Path, *, require_current: bool = False
) -> tuple[list[team.InboxMessage], int, int | None]:
    """Merge only against a matching main-thread window, retaining native main card state."""
    visible = {post["id"]: post for post in record["messages"]}
    cursor = record["_inbox_cursor"]
    rows, informational = evidence(journal, record["thread_id"], through=cursor, require_current=require_current)
    if any("_ghost_key" in post and post["id"] in visible for _, post in rows):
        raise ValueError("Ghost message cannot supply a main-thread card")
    appends = [post for _, post in rows if post["id"] in visible or "_ghost_key" in post]
    latest = {post["id"]: post for post in appends if post["id"] in visible}
    if tuple(latest) != tuple(visible) or any(
        latest[mid].get("body") != post.get("body")
        or latest[mid]["created_at"] != post["created_at"]
        or latest[mid]["author"]["kind"] != post["author"]["kind"]
        for mid, post in visible.items()
    ):
        raise ValueError("Inbox window does not match the journal")
    last_append = {post["id"]: index for index, post in enumerate(appends)}
    return (
        [visible.get(post["id"], post) if i == last_append[post["id"]] else post for i, post in enumerate(appends)],
        cursor,
        len(informational) if informational is not None else None,
    )


def send(journal: Path, thread: str, owner: Owner, key: str, body: str) -> str:
    """Pin a single intent before invoking the non-idempotent CLI, then prove the append."""
    roster = team.roster_dir(thread)
    path = roster / STATE
    with team.lock(path.with_suffix(".lock")):
        state = load(path, journal)
        members = state["members"]
        project = Path(state["project"])
        if (
            native_owner(owner.host, os.environ.get(team.HOSTS[owner.host])) != owner
            or members.get(owner.host) != owner.session
        ):
            raise ValueError("Use the enrolled native Ghost session")
        selected = targets(body, owner.host, set(state["hosts"]))
        intent = {"sender": owner.host, "targets": selected, "body": body}
        view = snapshot(team.journal_messages(journal, strict=True), state)
        verified(view, state)
        op = state["operations"].get(key)
        if op is not None:
            if any(op[name] != value for name, value in intent.items()):
                raise ValueError("Ghost retry differs from the recorded sender, recipients or text")
            if "id" in op:
                return op["id"]
        if state.get("pending") and state["pending"] != key:
            raise UnresolvedSend(UNRESOLVED)
        if op is None:
            verify_enrollment(view, state, view.highwater)
            expected = {sid: Owner(host, sid) for host, sid in members.items()}
            if registrations(thread, journal, project=project) != expected:
                raise ValueError("Ghost roster differs from local registration")
            data = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=5).strip())
            window = team.read_window_decisions(data / "inbox/inbox.json", thread, project)
            wire = window.get("ghost") or {}
            actual = [(row["host"], row["session"]) for row in wire.get("members", [])]
            if (
                window.get("swarm")
                or window.get("resolved_at")
                or "ghost_id" not in wire
                or wire["ghost_id"] != view.companion
                or sorted(actual) != sorted((team.INBOX_HOSTS[host], sid) for host, sid in members.items())
                or window.get("_inbox_cursor", -1) < view.highwater
            ):
                raise ValueError("Native Ghost roster, companion or cursor does not match the journal")
            enabled = enabled_owners(roster)
            if owner not in enabled or any(expected[members[h]] not in enabled for h in selected):
                raise ValueError("Cannot send as or to a paused Ghost participant")
            after = window["_inbox_cursor"]
            if state["cutover"] is None:
                state["cutover"] = after
            state["pending"] = key
            state["operations"][key] = op = intent | {"after": after, "root": view.companion}
            team.save(path, state)
            command = [
                "plannotator",
                "inbox",
                "ghost",
                "--json",
                "--thread",
                thread,
                "--session",
                f"{team.INBOX_HOSTS[owner.host]}:{owner.session}",
            ]
            if len(selected) == 1:
                command += ["--to", members[selected[0]]]
            try:
                result = subprocess.run([*command, body], text=True, capture_output=True, cwd=project, timeout=35)
            except OSError, subprocess.SubprocessError, UnicodeError:
                pass  # A lost CLI answer can still be confirmed from one exact journal append.
            else:
                if result.stdout.strip():
                    op["claimed"] = team.inbox_receipt_message_id(result.stdout, thread)
                    team.save(path, state)
            view = snapshot(team.journal_messages(journal, strict=True), state)
        candidates = [mid for mid in view.side if view.matches(mid, op, members)]
        if (
            len(candidates) != 1
            or op["root"] not in (None, view.companion)
            or ("claimed" in op and op["claimed"] != candidates[0])
        ):
            raise UnresolvedSend(UNRESOLVED)
        mid = candidates[0]
        op.update(id=mid, seq=view.side[mid][0])
        state["companion"] = view.companion
        del state["pending"]
        verified(view, state)
        team.save(path, state)
        return mid
