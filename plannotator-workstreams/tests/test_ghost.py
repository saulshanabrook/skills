"""Read-only replay of disposable Inbox 0.29.29 captures. Only base_path was normalized."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from plannotator_workstreams import team, workspace

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def inbox(tmp_path, monkeypatch, capsys):
    journal = tmp_path / "messages.jsonl"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(team, "journal_for", lambda *args, **kwargs: journal)

    def run(*args):
        with patch.object(sys, "argv", ["workstream-thread", *map(str, args)]):
            team.main()
        return capsys.readouterr().out

    return journal, run


def test_history_keeps_native_identity_dupes_and_bounds(inbox):
    journal, run = inbox
    journal.write_bytes((FIXTURES / "ghost20.jsonl").read_bytes())
    events = [json.loads(line) for line in journal.read_text().splitlines()]
    thread = events[0]["id"]
    history = ["history", thread, "--ghost"]
    rows = [json.loads(line) for line in run(*history, "--json").splitlines()]
    assert [row["cursor"] for row in rows] == [2, 3, 4, 6, 7, 8, 9]
    assert [row["source"] for row in rows] == ["main"] * 3 + ["ghost"] * 4
    assert [row["message"] for row in rows] == [e["record"] for e in events if e["seq"] != 5]
    assert run(*history).count("source: ghost") == 4
    assert run(*history, "--markdown").count("## source: ghost") == 4
    assert run(*history, "--after", events[4]["id"], "--limit", 1, "--compact").startswith("source: ghost  [7]")
    assert "Review: repeated" not in run(*history, "--tail", 2)
    assert "Review: repeated" not in run(
        "catch-up", thread, "--host", "claude", "--session", events[1]["record"]["author"]["session"]
    )
    assert not team.workstreams_state_dir().exists()
    assert len(team.scan(journal, {"offset": 0, "seen": []}, thread)) == 3
    assert "ghost: 4 messages, informational" in run("audit", thread, "--journal", journal)
    with pytest.raises(SystemExit):
        run("history", "--all", "--ghost")


def test_only_one_companion_of_a_present_parent(inbox):
    journal, run = inbox
    events = (FIXTURES / "ghost.jsonl").read_text().splitlines(keepends=True)
    thread = json.loads(events[0])["id"]
    journal.write_text("".join(events[:2]))
    plain = run("history", thread)
    assert plain == run("history", thread, "--ghost")
    assert run("history", thread, "--json") == run("history", thread, "--ghost", "--json")
    journal.write_text("".join(events[2:]))
    with pytest.raises(ValueError, match="parent"):
        run("history", thread, "--ghost")
    other = json.loads(events[2])["record"] | {"id": "msg_other", "thread_id": "msg_other"}
    journal.write_text("".join(events) + json.dumps({"seq": 6, "kind": "message", "record": other}) + "\n")
    with pytest.raises(ValueError, match="companion"):
        run("history", thread, "--ghost")
    assert plain == run("history", thread)
    assert "ghost_messages" not in json.loads(run("audit", thread, "--journal", journal, "--json"))


def test_ghost_consent_is_informational_only(inbox, monkeypatch, capsys):
    journal, run = inbox
    events = (FIXTURES / "ghost.jsonl").read_text().splitlines(keepends=True)
    parent = [json.loads(line)["record"] for line in events[:2]]
    thread = parent[0]["id"]
    audit = ["audit", thread, "--journal", journal]
    metadata = ["export", thread, "--journal", journal, "--metadata", "--json"]
    journal.write_text("".join(events[:2]))
    before = json.loads(run(*audit, "--json"))
    packet = run(*metadata)
    assert "ghost_messages" not in before
    journal.write_text("".join(events))
    after = json.loads(run(*audit, "--json"))
    assert after["ghost_messages"] == 1
    assert after["evidence_digest"] == before["evidence_digest"]
    assert after["timeline"] == before["timeline"]
    assert packet == run(*metadata)
    assert "ghost: 1 message, informational" in run(*audit)
    assert "ghost_messages" not in json.loads(run(*audit, "--until", parent[1]["id"], "--json"))
    boundary = parent[1] | {"id": "msg_end", "body": "Main thread cutoff"}
    later = json.loads(events[-1])["record"] | {"id": "msg_later"}
    with journal.open("a") as stream:
        for seq, post in enumerate([boundary, later, boundary | {"id": "msg_last"}], 6):
            stream.write(json.dumps({"seq": seq, "kind": "message", "record": post}) + "\n")
    assert json.loads(run(*audit, "--until", "msg_end", "--json"))["ghost_messages"] == 1
    assert json.loads(run(*audit, "--after", "msg_end", "--json"))["ghost_messages"] == 1

    record = {"thread_id": thread, "messages": parent, "project": {"root": str(journal.parent)}, "_inbox_cursor": 4}
    monkeypatch.setattr(workspace.subprocess, "check_output", lambda *args, **kwargs: str(journal.parent))
    monkeypatch.setattr(team, "read_window_decisions", lambda *_: record)
    workspace.status_command(thread, as_json=True)
    assert json.loads(capsys.readouterr().out)["ghost_messages"] == 0
    record["_inbox_cursor"] = 5
    workspace.status_command(thread, as_json=True)
    result = json.loads(capsys.readouterr().out)
    assert result["ghost_messages"] == 1
    assert result["through"] == {"count": 2, "source": parent[1]["id"]}
    assert not result["owed"] and not result["topics"] and not result["handoffs"]
    assert "consent" not in json.dumps(result)
    workspace.status_command(thread)
    assert "ghost: 1 message, informational" in capsys.readouterr().out


def test_conflicting_companion_history_never_merges(inbox):
    journal, run = inbox
    parent, end, root, reply = [json.loads(line) for line in (FIXTURES / "ghost.jsonl").read_text().splitlines()]
    thread = parent["id"]
    other = root | {"record": root["record"] | {"ghost_of": "msg_elsewhere"}}
    export = ["export", thread, "--journal", journal, "--transcript", "--after", thread, "--until", end["id"]]
    audit = ["audit", thread, "--journal", journal, "--json"]
    duplicate = end | {"id": root["id"], "record": end["record"] | {"id": root["id"]}}
    moved = root | {"record": root["record"] | {"thread_id": "msg_elsewhere"}}
    for edits in (
        [root, other, reply, root],
        [other, root, reply],
        [duplicate, root, reply],
        [root, reply, moved],
    ):
        events = [parent, *edits, end]
        journal.write_text("".join(json.dumps(e | {"seq": i}) + "\n" for i, e in enumerate(events, 1)))
        with pytest.raises(SystemExit):
            run(*export, "--include-ghost")
        assert "consent" not in run(*export)
        assert "ghost_messages" not in json.loads(run(*audit))
    del reply["record"]["id"]
    journal.write_text("".join(json.dumps(e) + "\n" for e in [parent, end, root, reply]))
    assert "ghost_messages" not in json.loads(run(*audit))
