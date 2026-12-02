import json
import sys
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import UUID

import pytest

from plannotator_workstreams import team, workspace, workstream_health, workstream_monitor

THREAD = "msg_monitor"
SESSION = str(UUID(int=1))
NOW = datetime(2026, 11, 30, 16, tzinfo=UTC)


@pytest.fixture
def monitored_thread(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(workstream_health, "is_session_live", lambda _: True)
    monkeypatch.setattr(workstream_monitor, "sleep", Mock())
    real_observe = workstream_monitor.observe
    monkeypatch.setattr(workstream_monitor, "observe", lambda thread, **kw: real_observe(thread, NOW, **kw))
    member = team.roster_dir(THREAD) / "claude" / SESSION
    member.mkdir(parents=True)
    log = tmp_path / "native.jsonl"
    log.write_text(
        json.dumps(
            {
                "type": "system",
                "subtype": "turn_duration",
                "isSidechain": False,
                "sessionId": SESSION,
                "timestamp": "2026-11-30T12:30:00Z",
                "pendingBackgroundAgentCount": 0,
            }
        )
        + "\n"
    )
    journal = tmp_path / "messages.jsonl"
    journal.touch()
    (member / "registration.json").write_text(
        json.dumps(
            {
                "project": str(tmp_path),
                "journal": str(journal),
                "log": str(log),
                "thread": THREAD,
                "host": "claude",
                "session": SESSION,
            }
        )
    )
    (member / "enabled").touch()
    (member / "cursor.json").write_text(json.dumps({"offset": 0, "inode": journal.stat().st_ino}))
    startup = team.roster_dir(THREAD) / "startup"
    startup.mkdir()
    (startup / "test.json").write_text(
        json.dumps(
            {
                "attempt_id": "test",
                "started_at": "2026-11-30T10:00:00Z",
                "project": str(tmp_path),
                "hosts": {
                    "claude": {
                        "cwd": str(tmp_path),
                        "expects_hello": False,
                        "resumed_session": SESSION,
                        "prior_sessions": [SESSION],
                    }
                },
            }
        )
    )
    thread = {
        "thread_id": THREAD,
        "_inbox_cursor": 3,
        "messages": [
            {
                "id": "msg_topic",
                "created_at": "2026-11-30T12:00:00Z",
                "author": {"kind": "agent", "host": "claude", "session": SESSION},
                "body": "T1: Private topic — Need → FIX",
            }
        ],
    }
    read = Mock(return_value=thread)
    monkeypatch.setattr(team, "read_window_decisions", read)
    return thread, member, log, read


def test_advisory_requires_active_work_and_only_reports_idle_witnesses():
    boundary = {"kind": "turn_duration", "at": NOW.isoformat()}
    witness = {
        "host": "claude",
        "session": SESSION,
        "idle": "idle",
        "idle_evidence": {"source": "msg_input", "completion": boundary | {"path": "private transcript"}},
    }
    observation = {
        "state": "settled",
        "idle": "all_idle",
        "as_of": NOW.isoformat(),
        "source": "msg_topic",
        "sessions": [witness, witness | {"host": "agy", "idle": "unknown"}],
    }
    assert workstream_monitor.idle_advisory(THREAD, observation) is None
    advisory = workstream_monitor.idle_advisory(THREAD, observation | {"state": "active"})
    assert advisory["hosts"] == [{"host": "claude", "session": SESSION, "source": "msg_input", "completion": boundary}]


def test_monitor_emits_one_advisory_with_citable_evidence(monitored_thread, tmp_path, capsys):
    _, _, _, read = monitored_thread
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    workstream_monitor.monitor(tmp_path / "inbox.json", THREAD, tmp_path, interval=5, samples=2)
    output = capsys.readouterr()
    assert not output.err
    assert [json.loads(line) for line in output.out.splitlines()] == [
        {
            "type": "all_idle",
            "thread_id": THREAD,
            "as_of": NOW.isoformat(),
            "source": "msg_topic",
            "hosts": [
                {
                    "host": "claude",
                    "session": SESSION,
                    "source": "msg_topic",
                    "completion": {"kind": "turn_duration", "at": "2026-11-30T12:30:00+00:00"},
                }
            ],
        }
    ]
    assert read.call_count == 3
    workstream_monitor.sleep.assert_called_once_with(5)
    assert before == {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("change", ("running_child", "delivery_pending", "paused", "resolved"))
def test_monitor_stays_quiet_without_an_affirmative_active_idle_result(monitored_thread, tmp_path, capsys, change):
    thread, member, log, read = monitored_thread
    if change == "running_child":
        log.write_text(log.read_text().replace('"pendingBackgroundAgentCount": 0', '"pendingBackgroundAgentCount": 1'))
    elif change == "delivery_pending":
        cursor = member / "cursor.json"
        cursor.write_text(json.dumps(json.loads(cursor.read_text()) | {"pending": {"token": "t"}}))
    elif change == "paused":
        (member / "enabled").unlink()
    else:
        thread["resolved_at"] = NOW.isoformat()
    workstream_monitor.monitor(tmp_path / "inbox.json", THREAD, None, interval=5, samples=1)
    assert capsys.readouterr() == ("", "")
    assert read.call_count == 1


def test_monitor_discards_an_observation_if_the_window_changes(monitored_thread, tmp_path, capsys):
    thread, _, _, read = monitored_thread
    read.side_effect = [thread, thread | {"_inbox_cursor": 4}]
    workstream_monitor.monitor(tmp_path / "inbox.json", THREAD, None, interval=5, samples=1)
    assert capsys.readouterr() == ("", "")
    assert read.call_count == 2


def test_monitor_rejects_invalid_message_metadata_before_observing(monitored_thread, monkeypatch, tmp_path, capsys):
    thread, _, _, _ = monitored_thread
    thread["messages"][0]["body"] = ["private malformed text"]
    observe = Mock()
    monkeypatch.setattr(workstream_monitor, "observe", observe)
    workstream_monitor.monitor(tmp_path / "inbox.json", THREAD, tmp_path, interval=5, samples=1)
    observe.assert_not_called()
    output = capsys.readouterr()
    assert not output.out
    assert "Monitor could not sample msg_monitor (ValueError)" in output.err
    assert "private" not in output.err


def test_monitor_reports_repeated_read_errors_once_and_recovers(monitored_thread, tmp_path, capsys):
    thread, _, _, read = monitored_thread
    read.side_effect = [ValueError("private path"), ValueError("private body"), thread, thread]
    workstream_monitor.monitor(tmp_path / "inbox.json", THREAD, None, interval=5, samples=3)
    output = capsys.readouterr()
    assert output.err.count("Monitor could not sample msg_monitor (ValueError)") == 1
    assert "private" not in output.err
    assert json.loads(output.out)["type"] == "all_idle"
    assert workstream_monitor.sleep.call_count == 2


def test_monitor_cli_resolves_the_name_without_writing_state(monitored_thread, monkeypatch, tmp_path):
    thread, _, _, _ = monitored_thread
    opener = thread["messages"][0] | {"id": THREAD, "thread_id": THREAD, "thread_name": "Exact name"}
    journal = tmp_path / "messages.jsonl"
    journal.write_text(json.dumps({"kind": "message", "seq": 1, "record": opener}) + "\n")
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}
    check_output = Mock(return_value=str(tmp_path))
    monitor = Mock()
    monkeypatch.setattr(workspace.subprocess, "check_output", check_output)
    monkeypatch.setattr(workspace, "monitor", monitor)
    monkeypatch.setattr(sys, "argv", ["workstream", "monitor", "Exact name", "--interval", "15", "--samples", "2"])
    workspace.main()
    check_output.assert_called_once_with(["plannotator", "data-dir"], text=True, timeout=2)
    monitor.assert_called_once_with(tmp_path / "inbox" / "inbox.json", THREAD, tmp_path, interval=15, samples=2)
    assert before == {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize(
    "args",
    (
        ("status", THREAD, "--samples", "1"),
        ("monitor", THREAD, "--interval", "4"),
        ("monitor", THREAD, "--interval", "3601"),
        ("monitor", THREAD, "--samples", "0"),
        ("monitor", THREAD, "--host", "codex"),
    ),
)
def test_monitor_rejects_misplaced_or_invalid_options(monkeypatch, args):
    monkeypatch.setattr(sys, "argv", ["workstream", *args])
    with pytest.raises(SystemExit) as exc:
        workspace.main()
    assert exc.value.code == 2
