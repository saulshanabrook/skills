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

    def run(*args, warn=False):
        with patch.object(sys, "argv", ["workstream-thread", *map(str, args)]):
            team.main()
        output = capsys.readouterr()
        if warn:
            assert len(output.err.splitlines()) == 1 and "Warning: ambiguous or conflicting Ghost" in output.err
        else:
            assert not output.err
        return output.out

    return journal, run


def test_history_keeps_native_identity_dupes_and_bounds(inbox):
    journal, run = inbox
    journal.write_bytes((FIXTURES / "ghost20.jsonl").read_bytes())
    events = [json.loads(line) for line in journal.read_text().splitlines()]
    thread = events[0]["id"]
    history = ["history", thread]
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
    assert len(run("history", "--all", "--json").splitlines()) == 3
    end = events[2]["record"] | {"id": "msg_end", "body": "Main cutoff"}
    with journal.open("a") as stream:
        stream.write(json.dumps({"seq": 10, "kind": "message", "record": end}) + "\n")
    draft = run(
        "export", thread, "--journal", journal, "--transcript", "--after", thread, "--until", "msg_end", "--json"
    )
    text = json.loads(draft)["markdown"]
    assert text.count("## source: ghost") == 4 and text.count("Review: repeated") == 2
    assert text.index("FYI") < text.index("Main cutoff")


def test_history_cutoff_fences_first_append_and_ghost_edits(inbox):
    journal, run = inbox
    journal.write_bytes((FIXTURES / "ghost.jsonl").read_bytes())
    main, reply, root, ghost = [json.loads(line)["record"] for line in journal.read_text().splitlines()]
    history = ("history", main["id"])
    with journal.open("a") as stream:
        for seq, post in enumerate((main, ghost, reply | {"id": "msg_end"}), 6):
            stream.write(json.dumps({"seq": seq, "kind": "message", "record": post | {"body": "Later"}}) + "\n")
    assert "Later" in run(*history, "--until", "msg_end")
    for args in (history, ("history", "--all")):
        text = run(*args, "--until", reply["id"], "--json")
        assert [json.loads(line)["cursor"] for line in text.splitlines()] == [2, 3]
        assert "Later" not in text
    for mode in ("--compact", "--markdown", "--json"):
        text = run(*history, "--after", reply["id"], "--until", ghost["id"], mode)
        assert "ghost" in text and "Later" not in text
    for args in (
        (*history, "--until", root["id"]),
        (*history, "--until", "msg_missing"),
        (*history, "--until", "msg_end", "--after", "11"),
        (*history, "--until", main["id"], "--after", reply["id"]),
        ("history", "--all", "--until", ghost["id"]),
    ):
        with pytest.raises(ValueError, match="--until|--after"):
            run(*args)


def test_companion_is_not_a_workstream(inbox):
    journal, _ = inbox
    journal.write_bytes((FIXTURES / "ghost.jsonl").read_bytes())
    parent, _, root, _ = [json.loads(line)["record"] for line in journal.read_text().splitlines()]
    assert workspace.resolve_thread(parent["subject"], journal.parent)[0] == parent["id"]
    with pytest.raises(ValueError, match="Expected one Inbox thread"):
        workspace.resolve_thread(root["id"], journal.parent)
    with pytest.raises(ValueError, match="main thread"):
        team.scan(journal, {"offset": 0, "seen": []}, root["id"], initial=True)


def test_only_one_companion_of_a_present_parent(inbox):
    journal, run = inbox
    events = (FIXTURES / "ghost.jsonl").read_text().splitlines(keepends=True)
    thread = json.loads(events[0])["id"]
    journal.write_text("".join(events[:2]))
    plain = run("history", thread)
    expected = "".join(
        json.dumps({"cursor": event["seq"], "message": event["record"]}) + "\n" for event in map(json.loads, events[:2])
    )
    assert run("history", thread, "--json") == expected
    journal.write_text("".join(events[2:]))
    with pytest.raises(ValueError, match="Thread not found"):
        run("history", thread)
    other = json.loads(events[2])["record"] | {"id": "msg_other", "thread_id": "msg_other"}
    journal.write_text("".join(events) + json.dumps({"seq": 6, "kind": "message", "record": other}) + "\n")
    assert plain == run("history", thread, warn=True)
    assert expected == run("history", thread, "--json", warn=True)
    assert "ghost_messages" not in json.loads(run("audit", thread, "--journal", journal, "--json", warn=True))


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


def test_conflicting_companion_history_never_merges(inbox, capsys, monkeypatch):
    journal, run = inbox
    parent, end, root, reply = [json.loads(line) for line in (FIXTURES / "ghost.jsonl").read_text().splitlines()]
    thread = parent["id"]
    other = root | {"record": root["record"] | {"ghost_of": "msg_elsewhere"}}
    export = ["export", thread, "--journal", journal, "--transcript", "--after", thread, "--until", end["id"]]
    audit = ["audit", thread, "--journal", journal, "--json"]
    duplicate = end | {"id": root["id"], "record": end["record"] | {"id": root["id"]}}
    moved = root | {"record": root["record"] | {"thread_id": "msg_elsewhere"}}
    record = {"thread_id": thread, "project": {"root": str(journal.parent)}, "_inbox_cursor": 10}
    monkeypatch.setattr(workspace.subprocess, "check_output", lambda *args, **kwargs: str(journal.parent))
    monkeypatch.setattr(team, "read_window_decisions", lambda *_: record)
    for edits in (
        [root, other, reply, root],
        [other, root, reply],
        [duplicate, root, reply],
        [root, reply, moved],
    ):
        events = [parent, *edits, end]
        journal.write_text("".join(json.dumps(e | {"seq": i}) + "\n" for i, e in enumerate(events, 1)))
        with pytest.raises(SystemExit):
            run(*export)
        refused = capsys.readouterr()
        assert not refused.out and "companion" in refused.err
        assert "consent" not in run("history", thread, warn=True)
        assert "ghost_messages" not in json.loads(run(*audit, warn=True))
        record["messages"] = [e["record"] for e in events if e["record"]["thread_id"] == thread]
        workspace.status_command(thread, as_json=True)
        status = capsys.readouterr()
        assert len(status.err.splitlines()) == 1 and "Warning: ambiguous or conflicting Ghost" in status.err
        assert "ghost_messages" not in json.loads(status.out) and "consent" not in status.out
    del reply["record"]["id"]
    journal.write_text("".join(json.dumps(e) + "\n" for e in [parent, end, root, reply]))
    assert "ghost_messages" not in json.loads(run(*audit, warn=True))
