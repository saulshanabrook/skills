"""Offer Workstreams feedback at closeout and verify native approval before sending."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from textwrap import indent
from urllib.parse import urlencode, urlparse

from . import team
from .native_session import require_dsh_root, session_id
from .question_archive import CARD_KEY

REPO = "saulshanabrook/skills"
TITLE = "Workstreams feedback"
APPROVE = "Send as shown"
PRIVATE_NOTE_PARTS = ("/users/", "/home/", "~/", "ghp_", "github_pat_", "sk-ant-", "sk-proj-", "msg_")
NATIVE_SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def setting() -> str:
    path = team.workstreams_state_dir() / "feedback.json"
    if not path.exists():
        return "github"
    return validate_setting(json.loads(path.read_text()))


def validate_setting(value: object) -> str:
    if isinstance(value, str) and (
        value in {"github", "off"} or (value.startswith("thread:") and team.THREAD_ID.fullmatch(value[7:]))
    ):
        return value
    raise ValueError("Feedback destination must be github, thread:<thread-id>, or off.")


def draft(note: str) -> tuple[str, str]:
    """Include environment labels and an explicit note. Never read logs or thread bodies for feedback."""
    note = note.strip()
    if len(note) > 1200 or ">" in note or "<" in note or any(ord(char) < 32 and char != "\n" for char in note):
        raise ValueError("Use a plain-text feedback note of at most 1,200 characters.")
    if re.search(r"(?m)^ *:::", note):
        raise ValueError("Remove Inbox card markers from the feedback note.")
    if re.search(r"(?<!\w)@[\w-]", note):
        raise ValueError("Remove @mentions from the feedback note.")
    if any(part in note.casefold() for part in PRIVATE_NOTE_PARTS):
        raise ValueError("Remove private paths, native message IDs, and credentials from the feedback note.")
    text = f"Workstreams {version('plannotator-workstreams')} on {platform.system()} {platform.machine()}."
    if note:
        text += f"\n\n{note}"
    digest = hashlib.sha256(f"{REPO}\n{TITLE}\n{text}".encode()).hexdigest()
    return text, digest


def github_card(text: str, digest: str) -> str:
    # Show literal text so the preview can't hide links or load remote images.
    preview = indent(text, "    ")
    return (
        f"Feedback for {REPO}\n\n**{TITLE}**\n\n{preview}\n\nSHA-256 `{digest}`\n\n"
        ":::question\nSend this exact feedback draft to GitHub?\n"
        f"- {APPROVE}\n- Edit first\n- Do not send\nRecommended: Do not send\n:::"
    )


def require_approval(journal: Path, thread: str, approval: str, expected: str, digest: str) -> None:
    """Match a native submitted answer to an unchanged preview issued by this command."""
    message_id, _, key = approval.partition("/")
    if not team.THREAD_ID.fullmatch(message_id) or not CARD_KEY.fullmatch(key) or not key.startswith("q-"):
        raise ValueError("Provide a native question ID (message ID and card key).")
    messages = dict((row["id"], (seq, row)) for seq, row in team.journal_messages(journal, thread, strict=True))
    seq, message = messages.get(message_id, (0, {}))
    if (
        message.get("author", {}).get("kind") != "agent"
        or message.get("body") != expected
        or message.get("idempotency_key") != f"workstream-feedback/{thread}/{digest}"
    ):
        raise ValueError("No matching feedback preview in this workstream.")
    selected = None
    prior = 0
    with journal.with_name("questions.jsonl").open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                raise ValueError("Inbox question journal append is incomplete. Retry after it settles.")
            row = json.loads(line)
            cursor = row["seq"]
            if type(cursor) is not int or cursor <= prior:
                raise ValueError("Inbox question journal is out of append order.")
            prior = cursor
            if row.get("kind") == "question" and row.get("id") == approval:
                selected = row["record"] if cursor > seq else None
    if selected is not None:
        answer = selected.get("answer") or {}
        revision = selected.get("revision")
        reply_seq, reply = messages.get(selected.get("sent_reply_id"), (0, {}))
        if (
            selected.get("id") == approval
            and selected.get("message_id") == message_id
            and selected.get("key") == key
            and selected.get("project_id") == message.get("project_id") == reply.get("project_id")
            and selected.get("superseded_by") is None
            and type(revision) is int
            and revision > 0
            and selected.get("sent_revision") == revision
            and answer.get("key") == key
            and answer.get("kind") == "single"
            and answer.get("selected") == [APPROVE]
            and not answer.get("other")
            and reply_seq > seq
            and (reply.get("author") or {}).get("kind") == "person"
            and reply.get("reply_to") == message_id
        ):
            return
    raise ValueError("No verified native approval to send this exact feedback draft.")


def post(thread: str, project: Path, body: str, key: str, *, sessionless: bool = False) -> None:
    payload: dict[str, str | None] = {
        "project_path": str(project),
        "reply_to": thread,
        "body": body,
        "idempotency_key": key,
    }
    if sessionless:
        receipt = team.send_launcher_message(payload, timeout=10)
    else:
        host = next((name for name, key in team.HOSTS.items() if os.environ.get(key)), None)
        if host is None:
            raise ValueError("Run workstream feedback from the coordinator's native agent session.")
        session = os.environ[team.HOSTS[host]]
        if host == "dsh":
            require_dsh_root(session_id(host, session))
        result = subprocess.run(
            ["plannotator", "inbox", "call", "--session", f"{team.INBOX_HOSTS[host]}:{session}", "send_message", "-"],
            input=json.dumps(payload),
            capture_output=True,
            check=True,
            text=True,
            timeout=10,
        )
        receipt = json.loads(result.stdout)
    if receipt.get("thread_id") != thread or not team.THREAD_ID.fullmatch(receipt.get("message_id", "")):
        raise ValueError("Feedback draft post was unconfirmed. Check the Inbox before retrying.")
    print(receipt["message_id"])


def feedback(thread: str, project: Path, note: str, *, approval: str | None, target: str | None = None) -> None:
    target = setting() if target is None else target
    if target == "off":
        return
    text, digest = draft(note)
    key = f"workstream-feedback/{thread}/{digest}"
    if target.startswith("thread:"):
        if approval is not None:
            raise ValueError("Configured Inbox feedback posts a note at closeout without a send step.")
        destination = target.removeprefix("thread:")
        data_dir = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
        inbox_file = data_dir / "inbox" / "inbox.json"
        destination_thread = team.read_window_decisions(inbox_file, destination, None)
        relay_key = f"{team.FEEDBACK_RELAY_KEY_PREFIX}{thread}/{destination}/{digest}"
        for message in destination_thread["messages"]:
            if message.get("idempotency_key") == relay_key:
                print(message["id"])
                return
        source_thread = team.read_window_decisions(inbox_file, thread, project)
        title = " ".join((source_thread.get("thread_name") or source_thread.get("subject") or "").split())
        heading = team.FEEDBACK_RELAY_HEADING
        if (
            re.fullmatch(r"[^\W_][\w .-]{0,79}", title)
            and not NATIVE_SESSION_ID.search(title)
            and not any(part in title.casefold() for part in PRIVATE_NOTE_PARTS)
        ):
            heading += f" — {title}"
        body = "To: agy\n" + heading + "\n\n" + indent(text, "    ")
        post(destination, Path(destination_thread["project"]["root"]), body, relay_key, sessionless=True)
        return
    body = github_card(text, digest)
    if approval is None:
        post(thread, project, body, key)
        return
    require_approval(team.journal_for(project), thread, approval, body, digest)
    # GitHub issue creation has no retry key. Preserve an uncertain attempt for manual reconciliation.
    attempt = team.roster_dir(thread) / "feedback" / f"{digest}.json"
    attempt.parent.mkdir(parents=True, exist_ok=True)
    with team.lock(attempt.with_suffix(".lock")):
        if attempt.exists():
            prior = json.loads(attempt.read_text())
            if isinstance(prior, str) and prior.startswith(f"https://github.com/{REPO}/issues/"):
                print(prior)
                return
            raise ValueError("This feedback draft was already attempted. Check GitHub before sending again.")
        gh = shutil.which("gh")
        if (
            not gh
            or subprocess.run(
                [gh, "auth", "status", "--hostname", "github.com"], capture_output=True, timeout=10
            ).returncode
        ):
            query = urlencode({"title": TITLE, "body": text})
            print(f"https://github.com/{REPO}/issues/new?{query}")
            return
        team.save(attempt, "attempted")
        result = subprocess.run(
            [gh, "issue", "create", "--repo", f"github.com/{REPO}", "--title", TITLE, "--body-file", "-"],
            input=text,
            capture_output=True,
            text=True,
            timeout=30,
        )
        url = result.stdout.strip()
        parsed = urlparse(url)
        if (
            result.returncode
            or parsed.scheme != "https"
            or parsed.netloc != "github.com"
            or not parsed.path.startswith(f"/{REPO}/issues/")
            or not parsed.path.rsplit("/", 1)[-1].isdigit()
        ):
            raise ValueError("GitHub submission was unconfirmed. Check GitHub before sending again.")
        team.save(attempt, url)
        print(url)
