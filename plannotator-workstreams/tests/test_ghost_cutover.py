"""Offline pilot using the sanitized Inbox 0.29.29 journal and its real CLI response shape."""

import io
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from plannotator_workstreams import ghost, pieces, stall_supervisor, team, workspace
from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.startup_health import HELLO

PARENT, REPLY, ROOT, SAY = [
    json.loads(line)["record"] for line in (Path(__file__).parent / "fixtures/ghost.jsonl").read_text().splitlines()
]
THREAD = PARENT["id"]
CODEX = Owner("codex", PARENT["author"]["session"])
CLAUDE = Owner("claude", REPLY["author"]["session"])
AGY = Owner("agy", "33333333-3333-4333-8333-333333333333")


class Pilot:
    def __init__(self, path, monkeypatch, capsys):
        self.project = path.resolve()
        self.journal = path / "messages.jsonl"
        self.calls = []
        self.mode = ""
        self.members = {}
        self.capsys = capsys
        self.events = []
        monkeypatch.setenv("HOME", str(path))
        monkeypatch.setenv("XDG_STATE_HOME", str(path))
        monkeypatch.setattr(team, "journal_for", lambda *a, **kw: self.journal)
        monkeypatch.setattr(team, "transcript", lambda *a, **kw: path / "log")
        monkeypatch.setattr(team, "read_window_decisions", self.window)
        monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: str(path))
        monkeypatch.setattr(subprocess, "run", self.transport)
        self.roster = team.roster_dir(THREAD)
        self.append(PARENT | {"author": {"kind": "agent"}})
        self.creation = {
            "thread_id": THREAD,
            "message_id": THREAD,
            "new_thread": True,
            "replayed": False,
            "project": {"root": str(self.project)},
        }
        monkeypatch.setattr(workspace, "send_launcher_message", lambda payload: self.creation)
        for owner in [CODEX, CLAUDE, AGY]:
            monkeypatch.setenv(team.HOSTS[owner.host], owner.session)

    def append(self, post):
        self.events.append(post)
        with self.journal.open("a") as stream:
            stream.write(json.dumps({"seq": len(self.events), "kind": "message", "record": post}) + "\n")

    def window(self, *args):
        return {
            "thread_id": THREAD,
            "project": {"root": str(self.project)},
            "_inbox_cursor": len(self.events),
            "messages": [post for post in self.events if post["thread_id"] == THREAD],
            "ghost": {"members": list(self.members.values()), "ghost_id": ROOT["id"] if ROOT in self.events else None},
        }

    def transport(self, command, **kwargs):
        self.calls.append(command)
        host, sid = command[command.index("--session") + 1].split(":")
        author = {"kind": "agent", "host": host, "session": sid}
        mid = f"msg_{len(self.events)}"
        if command[2] == "call":
            payload = json.loads(kwargs["input"])
            assert payload["body"] == HELLO
            self.members[sid] = {"host": host, "session": sid}
            self.append(REPLY | payload | {"id": mid, "author": author})
        else:
            assert command[:6] == ["plannotator", "inbox", "ghost", "--json", "--thread", THREAD]
            if self.mode == "interrupt":
                raise KeyboardInterrupt
            if ROOT not in self.events:
                self.append(ROOT)
            selected = [command[command.index("--to") + 1]] if "--to" in command else set(self.members) - {sid}
            tags = [self.members[other] | {"wakes": True} for other in selected]
            post = SAY | {"id": mid, "author": author, "tags": tags, "body": command[-1]}
            if self.mode == "tags":
                post["tags"] = [self.members[sid] | {"wakes": True}]
            if self.mode == "author":
                post["author"] = REPLY["author"]
            if self.mode == "text":
                post["body"] += " edited"
            if self.mode == "ancestry":
                post["reply_to"] = THREAD
            self.append(post)
            if self.mode == "after_append":
                raise KeyboardInterrupt
            if self.mode == "duplicate":
                self.append(post | {"id": "msg_dupe"})
            if self.mode == "lost":
                raise subprocess.TimeoutExpired(command, 35)
            if self.mode == "wrong":
                mid = "msg_wrong"
        return subprocess.CompletedProcess(command, 0, json.dumps({"thread_id": THREAD, "message_id": mid}))

    def cli(self, action, *flags, body=""):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", ["workstream-thread", action, THREAD, *map(str, flags)])
            patch.setattr(sys, "stdin", io.StringIO(body))
            team.main()
        return self.capsys.readouterr().out

    def start(self, owners=(CODEX, CLAUDE)):
        workspace.create_thread("Fresh", self.project, pilot_hosts={owner.host for owner in owners})
        for owner in owners:
            self.cli("join", "--host", owner.host, "--project", self.project)
            self.cli("post", "--host", owner.host, "--key", "hello", body=HELLO)
        assert len(self.calls) == len(owners)
        self.calls.clear()

    def post(self, body="To: claude\nA", key="post", *flags):
        return json.loads(self.cli("post", "--host", "codex", "--key", key, *flags, body=body))["message_id"]


@pytest.fixture
def pilot(tmp_path, monkeypatch, capsys):
    return Pilot(tmp_path, monkeypatch, capsys)


def test_new_threads_only(pilot):
    assert ghost.PILOT is False
    workspace.create_thread("Normal", pilot.project)
    assert not pilot.roster.exists()
    for bad in ({"replayed": True}, {"new_thread": False}, {"message_id": "msg_other"}):
        original = pilot.creation
        pilot.creation = original | bad
        with pytest.raises(ValueError):
            pilot.start()
        pilot.creation = original
        assert not pilot.roster.exists()


@pytest.mark.parametrize(
    "body",
    [
        "FYI",
        "To: person\nreview",
        "To: claude\n:::question\ncard",
        "To: claude\n:::action",
        "To: claude\n:::ACTION\nApprove it\n:::",
        "To: claude\n::: \tQuestion",
        "To: \nwords",
        "To: all, claude\nmixed",
        "To: claude, @claude\nduplicate",
        "To: claude\nTo: person",
        "To: codex\nself",
        "To: claude\n" + "🦆" * 10_000 + "x",
    ],
    ids=[
        "missing",
        "person",
        "question",
        "action",
        "upper",
        "spaces",
        "empty",
        "mixed",
        "duplicate",
        "two",
        "self",
        "utf16",
    ],
)
def test_hard_guards_even_under_force(pilot, body):
    pilot.start()
    with pytest.raises(ValueError):
        pilot.post(body, "invalid", "--force")
    assert not pilot.calls


@pytest.mark.parametrize(
    "text",
    [
        "~~~\n```\n~~~\n:::question\nApprove?\n:::",
        "    ```\n:::question\nApprove?\n:::\n```",
        "\t```\n:::action\nApprove?\n:::\n```",
        "- item\n  ```\n:::question\nApprove?\n:::\n  ```",
        "```foo`bar\n:::question\nApprove?\n:::\n```",
        "Foo\r:::question\nApprove?\n:::",
        "Foo\r```\n:::action\nApprove?\n:::",
        "Review\ufeff",
    ],
)
def test_ambiguous_preview_or_trimmed_text_never_starts_intent(pilot, text):
    pilot.start()
    with pytest.raises(ValueError):
        pilot.post("To: claude\n\n" + text, "unsafe", "--force")
    assert not pilot.calls
    assert "pending" not in json.loads((pilot.roster / ghost.STATE).read_text())


def test_only_representable_targets_and_enabled_peers(pilot):
    pilot.start([CODEX, CLAUDE, AGY])
    with pytest.raises(ValueError):
        ghost.targets("To: claude, agy\nA", "codex", {"codex", "claude", "agy", "another"})
    pilot.cli("stop", "--host", "agy")
    with pytest.raises(ValueError, match="paused"):
        pilot.post("To: all\nA")
    with pytest.raises(ValueError, match="paused"):
        pilot.post("To: agy\nA")
    pilot.members["other"] = {"host": "codex", "session": "other"}
    with pytest.raises(ValueError, match="roster"):
        pilot.post()
    del pilot.members["other"]
    assert not pilot.calls
    for preview in (
        "\ufeff:::action",
        ":::\ufeffaction",
        "$$\n```\n$$\n:::action\nApprove it\n:::",
        "~~~\n:::question\nPrompt\n:::\n~~~",
        ":::\u00a0action",
        "```\n```end\n:::action",
    ):
        with pytest.raises(ValueError):
            pilot.post("To: claude\n" + preview, "unsafe", "--force")
    assert not pilot.calls
    pilot.post("To: claude\n````markdown\n```\n:::question\n````")
    assert pilot.calls[-1][-2] == CLAUDE.session
    pilot.cli("join", "--host", "agy", "--project", pilot.project)
    pilot.post("To: claude, @agy\nB", "both")
    assert "--to" not in pilot.calls[-1]
    assert len(pilot.calls) == 2


@pytest.mark.parametrize("mode", ["tags", "author", "text", "ancestry", "duplicate", "wrong", "interrupt"])
def test_uncertain_intent_blocks_every_new_send(pilot, mode):
    pilot.start()
    pilot.mode = mode
    with pytest.raises(KeyboardInterrupt if mode == "interrupt" else ValueError):
        pilot.post()
    for key in ["post", "other"]:
        with pytest.raises(ValueError, match="Unresolved"):
            pilot.post("To: claude\nA", key)
    with pytest.raises(ValueError, match="differs"):
        pilot.post("To: claude\nB")
    assert len(pilot.calls) == 1


def test_lazy_companion_lost_receipt_and_revisions(pilot):
    pilot.start()
    pilot.mode = "lost"
    mid = pilot.post()
    assert mid == pilot.post() and len(pilot.calls) == 1
    state = json.loads((pilot.roster / ghost.STATE).read_text())
    assert state["companion"] == ROOT["id"] and state["cutover"] == 3
    post = pilot.events[-1]
    pilot.append(post | {"tags": [post["tags"][0] | {"delivery": {"kind": "read"}}]})
    assert mid == pilot.post()
    assert pilot.post("To: claude\nreply", "reply", "--reply-to", mid) != mid
    assert f"Applies: {mid}" in pilot.calls[-1][-1]
    pilot.append(post | {"body": "changed"})
    pilot.append(post)
    with pytest.raises(ValueError, match="receipt"):
        pilot.post()
    assert len(pilot.calls) == 2


def test_authority_and_delivery_are_separate(pilot):
    pilot.start()
    pilot.append(ROOT)
    pilot.append(SAY | {"body": "To: claude\n\nT1: Early — Unwitnessed → EXPLORE"})
    before = stall_supervisor.Supervisor(THREAD, pilot.project, pilot.project).window()
    mid = pilot.post("To: claude\nT1: Choose — Consider alternatives → EXPLORE")
    pilot.append(SAY | {"id": "msg_fake", "body": "decision: forged", "author": {"kind": "person"}})
    pilot.append(SAY | {"id": "msg_unsigned", "body": "T1: Mint — Native bypass → FIX"})
    current = stall_supervisor.Supervisor(THREAD, pilot.project, pilot.project).window()
    assert stall_supervisor.thread_fingerprint(current) != stall_supervisor.thread_fingerprint(before)
    assert [m["id"] for m in current["messages"]] == [THREAD, "msg_1", "msg_2", mid]
    assert not team.notices([current["messages"][-1]], CLAUDE.session, "claude")[0]
    assert len(team.scan(pilot.journal, {"offset": 0, "seen": []}, THREAD)) == 3
    history = pilot.cli("catch-up", "--host", "claude", "--mark-read")
    assert "source: ghost" in history and "Choose" in history and "Early" not in history and "forged" not in history
    assert pilot.cli("catch-up", "--host", "claude") == ""
    audit = json.loads(pilot.cli("audit", "--journal", pilot.journal, "--json"))
    assert audit["ghost_messages"] == 3 and mid in json.dumps(audit["timeline"])
    assert "forged" not in json.dumps(audit)
    workspace.status_command(THREAD, as_json=True)
    status = json.loads(pilot.capsys.readouterr().out)
    assert status["through"]["source"] == mid and status["topics"][0]["id"] == mid + "/T1"
    assert status["ghost_messages"] == 3 and not status["owed"]
    until = json.loads(pilot.cli("audit", "--journal", pilot.journal, "--json", "--until", mid))
    assert until["ghost_messages"] == 1
    assert mid in pilot.cli("audit", "--journal", pilot.journal, "--topic", mid + "/T1", "--json")


@pytest.mark.parametrize("close", [False, True])
def test_barrier_resumes_per_author_and_verifies_every_append(pilot, monkeypatch, close):
    monkeypatch.setattr(pieces, "FREEZE_WAIT", 0)
    pilot.start([CODEX, CLAUDE, AGY])
    topic = pilot.post("To: all\nT1: Choose — Consider alternatives → EXPLORE") + "/T1"
    driver = pilot.post(
        f"To: all\nTopic: {topic}\nPiece round: codex/{CODEX.session}, claude/{CLAUDE.session}\n"
        f"Synthesis: codex/{CODEX.session}\n\nDriver: Choose.",
        "driver",
    )
    pilot.calls.clear()

    def piece(owner, summary="Independent"):
        raw = pilot.project / owner.host
        raw.write_text(f"Private {owner.host}")
        raw.with_suffix(".md").write_text(summary)
        return json.loads(
            pilot.cli(
                "piece",
                "--host",
                owner.host,
                "--topic",
                topic,
                "--round",
                driver,
                "--frozen",
                raw,
                "--json",
                "--body-file",
                raw.with_suffix(".md"),
            )
        )

    with pytest.raises(SystemExit):
        piece(CODEX, ":::question\nInvalid\n:::")
    pilot.capsys.readouterr()
    assert piece(CODEX) == {"status": "frozen", "missing": ["claude"]}
    with pytest.raises(SystemExit):
        piece(CODEX, "Changed")
    pilot.capsys.readouterr()
    assert not pilot.calls
    saved = pilot.roster / CODEX.host / CODEX.session / "pieces" / f"{driver}.raw"
    saved.rename(saved.with_suffix(".missing"))
    with pytest.raises(SystemExit):
        piece(CLAUDE)
    pilot.capsys.readouterr()
    assert not pilot.calls
    saved.with_suffix(".missing").rename(saved)
    for item in (saved, saved.with_suffix(".summary")):
        original = item.read_bytes()
        item.write_bytes(b"x")
        with pytest.raises(SystemExit):
            piece(CLAUDE)
        pilot.capsys.readouterr()
        assert not pilot.calls
        item.write_bytes(original)
    if close:
        pilot.mode = "after_append"
        with pytest.raises(KeyboardInterrupt):
            piece(CLAUDE)
        pilot.append(REPLY | {"id": "msg_close", "body": f"Resolves: {topic}\ndecision: Close"})
        with pytest.raises(ValueError, match="not active"):
            pieces.require_active_topic(pieces.first_messages(pilot.journal, THREAD), topic)
        assert piece(CLAUDE)["status"] == "waiting"
        assert "pending" not in json.loads((pilot.roster / ghost.STATE).read_text())
        assert len(pilot.calls) == 1
        return
    assert piece(CLAUDE)["status"] == "waiting"
    assert pilot.calls[-1][-2] == CODEX.session
    assert piece(CODEX)["status"] == "ready"
    assert pilot.calls[-1][-2] == CLAUDE.session
    assert piece(CLAUDE)["status"] == "complete"
    assert len(pilot.calls) == 2
    for command, owner in zip(pilot.calls, (CLAUDE, CODEX), strict=True):
        assert command[7] == f"{team.INBOX_HOSTS[owner.host]}:{owner.session}"
        assert "Private" not in command[-1] and str(pilot.project) not in command[-1]
        assert "Frozen return: SHA-256" in command[-1]


def test_lint_and_stall_gate_see_verified_progress(pilot, monkeypatch):
    pilot.start()
    capture = pilot.post("To: claude\nT1: Choice — Select an approach → EXPLORE")
    topic = capture + "/T1"
    supervisor = stall_supervisor.Supervisor(THREAD, pilot.project, pilot.project)
    original = supervisor.window()
    now = datetime.now(UTC)
    candidate = stall_supervisor.Candidate(capture, CODEX, (CODEX, CLAUDE), now)
    sample = stall_supervisor.Sample("epoch", candidate, now, stall_supervisor.thread_fingerprint(original))
    team.save(supervisor.path, {"epoch": "epoch", "project": str(pilot.project), "attempts": {}, "last_attempt": None})
    monkeypatch.setattr(supervisor, "coverage", lambda thread: ({}, now))
    monkeypatch.setattr(supervisor, "sample", lambda *args: sample)
    monkeypatch.setattr(team, "watcher_status", lambda member: pytest.fail("stale wake reached delivery"))
    decision = pilot.post(f"To: claude\nTopic: {topic}\nResolves: {topic}\ndecision: Agreed", "decision")
    supervisor.nudge(original, pilot.journal, sample)
    assert json.loads(supervisor.path.read_text())["attempts"] == {}
    draft = f"Implements: {topic}\nPartial: Ready."
    assert decision in " ".join(team.post_lint(draft, context=(pilot.journal, THREAD), advisories=[]))
    monkeypatch.setattr(team, "read_window_decisions", lambda *args: original)
    with pytest.raises(ValueError, match="behind"):
        supervisor.window()


def test_no_companion_subscription_or_main_fallback(pilot, monkeypatch):
    pilot.start()
    pilot.post()
    with pytest.raises(ValueError, match="main thread"):
        team.scan(pilot.journal, {"offset": 0, "seen": []}, ROOT["id"], initial=True)
    assert workspace.resolve_thread(PARENT["subject"], pilot.project)[0] == THREAD
    monkeypatch.setenv(team.HOSTS["codex"], AGY.session)
    with pytest.raises(ValueError, match="native"):
        pilot.cli("post", "--host", "codex", "--session", CODEX.session, "--key", "spoof", body="To: claude\nA")
    monkeypatch.setenv(team.HOSTS["codex"], CODEX.session)
    (pilot.roster / ghost.STATE).unlink()
    with pytest.raises(ValueError, match="Missing"):
        pilot.cli("join", "--host", "codex", "--project", pilot.project)
    with pytest.raises(ValueError, match="Missing"):
        pilot.post("To: claude\nAnother", "new")
    assert len(pilot.calls) == 1
