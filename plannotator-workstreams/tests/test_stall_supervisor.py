import fcntl
import json
import os
import sqlite3
import sys
import threading
from contextlib import closing, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest

from plannotator_workstreams import stall_supervisor as stalls
from plannotator_workstreams import team, workstream_health
from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.workspace import status_diagnostics
from plannotator_workstreams.workstream_audit import observe

THREAD = "msg_stall"
SOURCE = "msg_accept"
SID = str(UUID(int=1))
NOW = datetime(2026, 11, 30, 12, 20, tzinfo=UTC)
CODEX_CHILD_END = NOW - timedelta(seconds=1)


def event(mid=SOURCE, at="2026-11-30T12:05:00Z", **changes):
    return {
        "id": mid,
        "thread_id": THREAD,
        "created_at": at,
        "author": {"kind": "agent", "host": "agy", "session": SID},
        "body": "Handoff: review accept Review the candidate",
    } | changes


@pytest.fixture
def running(tmp_path, monkeypatch, request):
    host = getattr(request, "param", "agy")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    root = tmp_path.resolve()
    worker = stalls.Supervisor(THREAD, root, root)
    member = worker.roster / host / SID
    member.mkdir(parents=True)
    journal = root / "messages.jsonl"
    message = event(author={"kind": "agent", "host": host, "session": SID})
    journal.write_text(json.dumps({"seq": 1, "kind": "message", "record": message}) + "\n")
    if host == "claude":
        log = member / "session.jsonl"
        log.write_text(
            json.dumps(
                {
                    "type": "system",
                    "subtype": "turn_duration",
                    "isSidechain": False,
                    "sessionId": SID,
                    "timestamp": "2026-11-30T12:10:00Z",
                }
            )
            + "\n"
        )
        monkeypatch.setattr(workstream_health, "is_session_live", lambda _: True)
    elif host == "codex":
        parent_end = NOW.replace(minute=10)
        child = str(UUID(int=2))
        native = root / "sessions/2026/11/30"
        native.mkdir(parents=True)
        log = native / f"rollout-test-{SID}.jsonl"
        child_log = native / f"rollout-test-{child}.jsonl"
        for sid, path, source, ended in (
            (SID, log, "cli", parent_end),
            (child, child_log, {"subagent": {"thread_spawn": {"parent_thread_id": SID}}}, CODEX_CHILD_END),
        ):
            rows = [
                {"type": "session_meta", "payload": {"id": sid, "source": source}},
                {
                    "type": "event_msg",
                    "timestamp": ended.isoformat(),
                    "payload": {"type": "task_complete", "thread_id": sid, "turn_id": f"{sid}-turn"},
                },
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with closing(sqlite3.connect(root / "state_5.sqlite")) as state, state:
            state.executescript(
                """
                CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT);
                CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT PRIMARY KEY, status TEXT);
                """
            )
            state.executemany("INSERT INTO threads VALUES (?, ?)", [(SID, str(log)), (child, str(child_log))])
            state.execute("INSERT INTO thread_spawn_edges VALUES (?, ?, 'open')", (SID, child))
        with closing(sqlite3.connect(root / "queue_1.sqlite")) as queue, queue:
            queue.execute("CREATE TABLE queued_items (thread_id TEXT)")
    else:
        log = root / "brain" / SID / ".system_generated/logs/transcript.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({"type": "USER_INPUT", "created_at": "2026-11-30T12:04:00Z"}) + "\n")
        with closing(sqlite3.connect(root / "conversation_summaries.db")) as database, database:
            database.executescript(
                """
                    CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, status, not_fully_idle,
                        killed, last_modified_time, last_user_input_time, parent_conversation_id);
                    CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id);
                    """
            )
            database.execute(
                "INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_IDLE', 0, 0, ?, ?, '')",
                (SID, "2026-11-30T12:10:00Z", "2026-11-30T12:04:00Z"),
            )
    team.save(
        member / "registration.json",
        {
            "thread": THREAD,
            "project": str(root),
            "journal": str(journal),
            "log": str(log),
            "host": host,
            "session": SID,
        },
    )
    team.save(
        member / "cursor.json", {"offset": journal.stat().st_size, "seen": [SOURCE], "inode": journal.stat().st_ino}
    )
    (member / "enabled").touch()
    startup = worker.roster / "startup"
    startup.mkdir()
    team.save(
        startup / "test.json",
        {
            "attempt_id": "test",
            "started_at": "2026-11-30T10:00:00Z",
            "project": str(root),
            "hosts": {host: {"expects_hello": False, "resumed_session": SID, "prior_sessions": [SID]}},
        },
    )
    monkeypatch.setattr(stalls.subprocess, "Popen", Mock())
    stalls.start(THREAD, root)
    clock = Mock()
    clock.now.return_value = NOW
    window = {"thread_id": THREAD, "_inbox_cursor": 1, "messages": [message]}
    monkeypatch.setattr(team, "read_window_decisions", Mock(return_value=window))
    monkeypatch.setattr(team, "journal_for", Mock(return_value=journal))
    monkeypatch.setattr(stalls, "datetime", clock)
    monkeypatch.setattr(stalls, "refresh_quota", Mock())
    send = Mock(return_value={"thread_id": THREAD, "message_id": "msg_wake"})
    monkeypatch.setattr(team, "send_launcher_message", send)
    presence = root / ("thread-writer-locks" if host == "codex" else "presence")
    presence.mkdir()
    watcher = (member / "watch.lock").open("a+") if host in team.STALL_WATCH_HOSTS else nullcontext()
    with watcher as guard, team.lock(presence / f"{SID}.lock"):
        if guard:
            fcntl.flock(guard, fcntl.LOCK_EX)
        yield worker, root, member, journal, window, clock, send, guard


def test_verified_pending_round_uses_existing_nudge_and_respects_explicit_stop(running):
    worker, _, _, _, window, clock, send, _ = running
    topic = f"{THREAD}/T1"
    window["messages"][:] = [
        event(THREAD, at="2026-11-30T12:03:00Z", body="T1: Choose — Consider alternatives → EXPLORE"),
        event("msg_driver", body=f"To: agy\nTopic: {topic}\nPiece round: agy/{SID}\nSynthesis: agy/{SID}\n\nDriver."),
    ]
    steering = event("msg_steering", at="2026-11-30T12:06:00Z", author={"kind": "person"}, body="Please keep going.")
    window["messages"].append(steering)
    sample, _ = worker.tick(None)
    assert sample.candidate.source == "msg_steering"
    steering["reply_to"] = "msg_driver"
    before = observe(window, now=NOW, inspect_native=True)
    assert before["pending_pieces"][0]["missing"] == ["agy"]
    first, _ = worker.tick(None)
    assert first.candidate.source == "msg_driver"
    clock.now.return_value = NOW + stalls.MIN_SAMPLE_GAP
    second, _ = worker.tick(first)
    send.assert_called_once()
    assert send.call_args.args[0]["body"] == team.stall_body("agy", "msg_driver")
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(second)
    send.assert_called_once()
    window["messages"].append(event("msg_stop", at="2026-11-30T12:21:00Z", body="All finished."))
    assert worker.tick(second) == (None, True)


def test_only_open_supervisor_ticks_request_quota_refresh(running):
    worker, _, _, _, window, _, _, _ = running
    worker.tick(None)
    stalls.refresh_quota.assert_called_once_with()

    window["resolved_at"] = NOW.isoformat()
    assert worker.tick(None) == (None, False)
    assert worker.tick(None) == (None, False)
    stalls.refresh_quota.assert_called_once_with()


def test_real_observation_and_registered_watcher_deliver_exactly_one_nudge(running, monkeypatch):
    worker, _, member, journal, window, clock, send, guard = running
    sample, _ = worker.tick(None)
    assert sample.candidate.owner == Owner("agy", SID)
    clock.now.return_value = NOW + timedelta(seconds=29)
    worker.tick(sample)
    send.assert_not_called()
    clock.now.return_value = NOW + timedelta(seconds=30)
    team.read_window_decisions.side_effect = [window | {"_inbox_cursor": 2}, window | {"_inbox_cursor": 3}]
    worker.tick(sample)
    payload = send.call_args.args[0]
    wake = event(
        "msg_wake",
        author={"kind": "agent"},
        body=payload["body"],
        idempotency_key=payload["idempotency_key"],
        reply_to=THREAD,
    )
    other_session = str(UUID(int=2))
    other = member.parent / other_session
    other.mkdir()
    team.save(
        other / "registration.json", json.loads((member / "registration.json").read_text()) | {"session": other_session}
    )
    team.save(other / "cursor.json", json.loads((member / "cursor.json").read_text()))
    (other / "enabled").touch()
    with journal.open("a") as writer:
        writer.write(json.dumps({"seq": 2, "kind": "message", "record": wake}) + "\n")
        writer.write(
            json.dumps({"seq": 3, "kind": "message", "record": event("msg_sentinel", body="To: agy\nRead this")}) + "\n"
        )
    batch = team.wait_batch(member)
    assert "msg_wake " in batch["text"]
    assert team.wait_batch(member) == batch
    assert "msg_wake " not in team.wait_batch(other)["text"]

    # Serve consumes the persisted pending batch and hands it to the native agy command.
    def agentapi(command, **kwargs):
        assert command[-3:] == ["send-message", SID, batch["text"]]
        (member / "enabled").unlink()
        return Mock(returncode=0, stdout='{"response":{"sendMessage":{}}}', stderr="")

    transport = Mock(side_effect=agentapi)
    monkeypatch.setattr(team.subprocess, "run", transport)
    monkeypatch.setattr(
        sys,
        "argv",
        ["team", "serve", THREAD, "--host", "agy", "--session", SID, "--lock-fd", str(os.dup(guard.fileno()))],
    )
    team.main()
    transport.assert_called_once()
    assert "pending" not in json.loads((member / "cursor.json").read_text())
    notification, _ = team.notices([wake], SID, "agy")
    assert "the coordinator posts All finished." in notification
    for damaged in (wake | {"reply_to": SOURCE}, wake | {"body": "To: all\nWake everyone"}):
        assert team.notices([damaged], SID, "agy") == ("", None)


def test_competing_supervisors_and_restart_reclaim_only_stale_process_lock(running):
    worker, root, _, _, _, _, _, *_ = running
    launcher = stalls.subprocess.Popen
    launcher.reset_mock()
    held = []

    def inherit(*args, pass_fds, **kwargs):
        held.append(os.dup(pass_fds[0]))

    launcher.side_effect = inherit
    contender = threading.Barrier(2)

    def launch():
        contender.wait(timeout=5)
        stalls.start(THREAD, root)

    threads = [threading.Thread(target=launch) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    try:
        launcher.assert_called_once()
        epoch = stalls.lease_state(worker.path, root)["epoch"]
        stalls.pause(THREAD, root)
        stalls.start(THREAD, root)
        launcher.assert_called_once()
        resumed = stalls.lease_state(worker.path, root)["epoch"]
        assert resumed != epoch
        os.close(held.pop())
        stalls.start(THREAD, root)
        assert launcher.call_count == 2
        assert stalls.lease_state(worker.path, root)["epoch"] == resumed
    finally:
        for descriptor in held:
            os.close(descriptor)


def test_pause_during_send_validation_invalidates_sample_even_after_resume(running, monkeypatch):
    worker, root, _, _, _, clock, send, *_ = running
    previous, _ = worker.tick(None)
    sampled = worker.sample
    clock.now.return_value = NOW + timedelta(minutes=1)

    def pause_during_recheck(*args):
        recheck = sampled(*args)
        if worker.sample.call_count == 2:
            stalls.pause(THREAD, root)
            stalls.start(THREAD, root)
        return recheck

    monkeypatch.setattr(worker, "sample", Mock(side_effect=pause_during_recheck))
    worker.tick(previous)
    send.assert_not_called()
    assert stalls.lease_state(worker.path, root)["attempts"] == {}
    stalls.pause(THREAD, root)
    assert worker.tick(previous) == (None, False)


def test_in_flight_send_and_pause_share_the_same_gate(running):
    worker, root, _, _, _, clock, send, *_ = running
    previous, _ = worker.tick(None)
    clock.now.return_value += timedelta(minutes=1)
    entered = threading.Event()
    finish = threading.Event()
    paused = threading.Event()

    def transport(*args, **kwargs):
        entered.set()
        assert finish.wait(timeout=5)
        return {"thread_id": THREAD, "message_id": "msg_wake"}

    def pause():
        stalls.pause(THREAD, root)
        paused.set()

    send.side_effect = transport
    delivery = threading.Thread(target=worker.tick, args=(previous,))
    pauser = threading.Thread(target=pause)
    delivery.start()
    assert entered.wait(timeout=5)
    pauser.start()
    try:
        assert not paused.wait(timeout=0.05)
    finally:
        finish.set()
        delivery.join(timeout=5)
        pauser.join(timeout=5)
    assert paused.is_set()
    assert worker.tick(previous) == (None, False)
    send.assert_called_once()


@pytest.mark.parametrize("first_receipt", ("timeout", "wrong_thread"))
def test_restart_retries_same_key_after_uncertain_send_and_never_duplicates_confirmed(running, first_receipt):
    worker, root, _, _, _, clock, send, *_ = running
    delivered = set()

    def retry(payload, **kwargs):
        key = payload["idempotency_key"]
        if key not in delivered:
            delivered.add(key)
            if first_receipt == "timeout":
                raise ValueError("Transport confirmed delivery too late")
            return {"thread_id": "msg_other", "message_id": "msg_wake"}
        return {"thread_id": THREAD, "message_id": "msg_wake"}

    send.side_effect = retry
    previous, _ = worker.tick(None)
    clock.now.return_value = NOW + timedelta(minutes=1)
    with pytest.raises(ValueError, match="too late|unconfirmed"):
        worker.tick(previous)
    first = send.call_args.args[0]
    assert stalls.lease_state(worker.path, root)["attempts"][SOURCE] == {"key": first["idempotency_key"]}
    restarted = stalls.Supervisor(THREAD, root, root)
    clock.now.return_value += timedelta(minutes=13)
    previous, _ = restarted.tick(None)
    clock.now.return_value += timedelta(minutes=1)
    previous, _ = restarted.tick(previous)
    send.assert_called_once()
    clock.now.return_value += timedelta(minutes=1)
    restarted.tick(previous)
    assert send.call_count == 2
    assert send.call_args.args[0] == first
    clock.now.return_value += timedelta(minutes=20)
    previous, _ = restarted.tick(None)
    clock.now.return_value += timedelta(minutes=1)
    restarted.tick(previous)
    assert send.call_count == 2
    assert len(delivered) == 1


def test_new_unresolved_source_cannot_bypass_thread_cooldown(running):
    worker, _, _, _, window, clock, send, *_ = running
    previous, _ = worker.tick(None)
    clock.now.return_value += timedelta(minutes=1)
    worker.tick(previous)

    window["messages"].append(event("msg_other", body="Handoff: other accept Verify the follow-up"))
    clock.now.return_value += timedelta(minutes=13)
    changed, _ = worker.tick(None)
    assert changed.candidate.source == "msg_other"
    clock.now.return_value += timedelta(minutes=1)
    changed, _ = worker.tick(changed)
    send.assert_called_once()
    clock.now.return_value += timedelta(minutes=1)
    worker.tick(changed)
    assert send.call_count == 2
    assert f"/{THREAD}/msg_other/agy/{SID}" in send.call_args.args[0]["idempotency_key"]


@pytest.mark.parametrize(
    "change",
    (
        "person",
        "pause",
        "invalidated",
        "stale",
        "old_observation",
        "closure",
        "wrong_registration",
    ),
)
def test_no_nudge_without_fresh_affirmative_evidence(running, monkeypatch, change):
    worker, root, member, _, window, clock, send, *_ = running
    previous, _ = worker.tick(None)
    assert previous is not None
    clock.now.return_value += timedelta(minutes=1)
    if change == "person":
        window["messages"].append(event("msg_person", author={"kind": "person"}, body="Decide later"))
    elif change == "pause":
        (member / "enabled").unlink()
    elif change == "invalidated":
        team.read_window_decisions.side_effect = [window, window | {"resolved_at": NOW.isoformat()}]
    elif change == "stale":
        clock.now.return_value += timedelta(minutes=4)
    elif change == "old_observation":
        evidence = stalls.stall_evidence

        def delayed_evidence(thread, now):
            clock.now.return_value += stalls.MAX_SAMPLE_AGE + timedelta(seconds=1)
            return evidence(thread, now)

        monkeypatch.setattr(stalls, "stall_evidence", delayed_evidence)
    elif change == "closure":
        window["resolved_at"] = NOW.isoformat()
    elif change == "wrong_registration":
        registration = member / "registration.json"
        team.save(registration, json.loads(registration.read_text()) | {"journal": str(root / "other.jsonl")})
    worker.tick(previous)
    send.assert_not_called()
    state = stalls.lease_state(worker.path, root)
    assert state["attempts"] == {}
    assert (state["epoch"] is None) is (change == "closure")


def test_recipient_registration_is_checked_after_the_final_inbox_read(running):
    worker, root, member, _, window, clock, send, *_ = running
    previous, _ = worker.tick(None)
    clock.now.return_value += timedelta(minutes=1)

    def replace_identity(*args):
        if team.read_window_decisions.call_count == 3:
            registration = member / "registration.json"
            team.save(registration, json.loads(registration.read_text()) | {"session": str(UUID(int=2))})
        return window

    team.read_window_decisions.side_effect = replace_identity
    worker.tick(previous)
    send.assert_not_called()
    assert stalls.lease_state(worker.path, root)["attempts"] == {}


def test_newly_observed_edit_resets_quiet_time_even_if_message_date_stays_old(running):
    worker, _, _, _, window, clock, send, *_ = running
    previous, _ = worker.tick(None)
    window["messages"][0]["body"] = "Handoff: review accept Review the revised candidate"
    for seconds in (30, 60, 90):
        clock.now.return_value = NOW + timedelta(seconds=seconds)
        previous, _ = worker.tick(previous)
        send.assert_not_called()
    clock.now.return_value = NOW + timedelta(seconds=120)
    worker.tick(previous)
    send.assert_called_once()


@pytest.mark.parametrize("running", ("claude",), indirect=True)
def test_claude_enabled_only_handoff_has_no_exact_supervisor_route(running):
    worker, _, member, _, window, clock, send, _ = running
    observation = observe(window, clock.now(), inspect_native=True)
    assert observation["state"] == "active"
    assert observation["idle"] == "all_idle"
    assert (member / "enabled").is_file()
    assert not (member / "watch.lock").exists()
    assert worker.tick(None) == (None, True)
    clock.now.return_value += timedelta(minutes=1)
    assert worker.tick(None) == (None, True)
    send.assert_not_called()


def replace_fixture_posts(window, journal, members, messages):
    window["messages"] = messages
    journal.write_text(
        "".join(
            json.dumps({"seq": index, "kind": "message", "record": message}) + "\n"
            for index, message in enumerate(messages, 1)
        )
    )
    cursor = {"offset": journal.stat().st_size, "inode": journal.stat().st_ino, "seen": [m["id"] for m in messages]}
    for member in members:
        team.save(member / "cursor.json", cursor)


@pytest.mark.parametrize(
    "blocker", ("question", "holds_up", "negative_stop", "none", "optional", "unanswered_steering")
)
def test_display_blockers_do_not_hide_native_supervisor_eligibility(running, blocker):
    worker, _, member, journal, window, clock, send, _ = running
    source = SOURCE
    if blocker == "unanswered_steering":
        source = "msg_blocker"
        change = {"author": {"kind": "person"}, "body": "Choose the simpler path."}
    else:
        card = {"key": "q-choice", "kind": "question", "prompt": "Which option?", "state": "open"}
        if blocker == "holds_up":
            card["holds_up"] = "Presentation copy"
        elif blocker == "negative_stop":
            card["stopped"] = "no. Holds up: the next fix list."
        elif blocker in {"none", "optional"}:
            card.update(stopped=blocker, holds_up="Presentation copy")
        change = {"body": "Which option?", "questions": [card]}
    post = event("msg_blocker", "2026-11-30T12:07:00Z", **change)
    replace_fixture_posts(window, journal, (member,), [*window["messages"], post])
    display = observe(window, clock.now(), inspect_native=True)
    assert display["blockers"] and display["idle"] != "all_idle"

    first, _ = worker.tick(None)
    assert first.candidate.source == source
    clock.now.return_value += timedelta(seconds=30)
    worker.tick(first)
    send.assert_called_once()


@pytest.mark.parametrize(
    ("case", "expected_source"),
    (
        ("open", None),
        ("picked", None),
        ("person kickoff", None),
        ("card replies to kickoff", None),
        ("sibling first", SOURCE),
        ("sibling last", SOURCE),
        ("optional", SOURCE),
        ("negative stop", SOURCE),
        ("standalone decision", "msg_independent"),
        ("handoff", "msg_independent"),
        ("blind round", "msg_independent"),
        ("fresh answer", "msg_answer"),
        ("unapplied answer", "msg_answer"),
        ("applied answer", None),
        ("other person reply", "msg_answer"),
        ("work after closeout", "msg_independent"),
        ("legacy address", "msg_independent"),
        ("later partial", "msg_independent"),
        ("later scoped shipment", "msg_independent"),
    ),
)
def test_only_current_blocking_topics_suppress_stall_nudges(running, case, expected_source):
    worker, _, member, journal, window, clock, send, _ = running
    waiting = f"{SOURCE}/T1"
    capture = "T1: Choose a direction — Needs a decision → CONSENT"
    if case.startswith("sibling"):
        sibling = "T2: Verify the build — Independent check → FIX"
        capture = f"{sibling}\n{capture}" if case == "sibling first" else f"{capture}\n{sibling}"
    posts = []
    if case == "person kickoff":
        posts.append(event(THREAD, "2026-11-30T12:04:00Z", author={"kind": "person"}, body="Help me choose."))
        capture = f"Applies: {THREAD}\n\n{capture}"
    if case == "card replies to kickoff":
        posts.append(event("msg_kickoff", "2026-11-30T12:04:00Z", author={"kind": "person"}, body="Help me choose."))
    posts.append(event(SOURCE, body=capture))

    card = {"key": "q-choice", "kind": "question", "prompt": "Which route?", "state": "open"}
    if case == "picked":
        card["state"] = "picked"
    elif case == "optional":
        card["holds_up"] = "Report wording"
    elif case == "negative stop":
        card["stopped"] = "Optional."
    elif case in ("fresh answer", "unapplied answer", "applied answer"):
        card.update(state="sent", sent_reply_id="msg_answer")
    posts.append(
        event(
            "msg_card",
            "2026-11-30T12:06:00Z",
            body=f"Topic: {waiting}",
            questions=[card],
            reply_to="msg_kickoff" if case == "card replies to kickoff" else THREAD,
        )
    )
    if case in ("fresh answer", "unapplied answer", "applied answer", "other person reply"):
        posts.append(
            event("msg_answer", "2026-11-30T12:07:00Z", author={"kind": "person"}, body="Try the small option.")
        )
    if case == "applied answer":
        posts.append(
            event(
                "msg_applied",
                "2026-11-30T12:07:30Z",
                body=f"Topic: {waiting}\nApplies: msg_answer\n\nWe'll use the small option.",
            )
        )
    if case in ("unapplied answer", "applied answer"):
        posts.append(
            event(
                "msg_secondcard",
                "2026-11-30T12:08:00Z",
                body=f"Topic: {waiting}",
                questions=[card | {"key": "q-second", "state": "open", "sent_reply_id": None}],
            )
        )
    if case == "later scoped shipment":
        posts.insert(1, event("msg_other", "2026-11-30T12:05:10Z", body="T1: Fix cache — Avoid stale results → FIX"))
    if case == "work after closeout":
        posts.append(event("msg_done", "2026-11-30T12:07:00Z", body="All finished."))
    independent = {
        "standalone decision": "decision: Implement the unrelated fix",
        "handoff": "Handoff: review accept Check the candidate",
        "blind round": f"Topic: {waiting}\nPiece round: agy/{SID}\nSynthesis: agy/{SID}\n\nDriver",
        "work after closeout": "T1: Recheck the new patch — Confirm behavior → FIX",
        "legacy address": "To: release manager, all\n\nT1: Verify Linux — Tests still to run → FIX",
        "later partial": f"Topic: {waiting}\n\nPartial: Implementation is underway.",
        "later scoped shipment": "Implements: msg_other/T1\nRef: abcdef0\nReach: main\nShipped: Cache fixed.",
    }.get(case)
    if independent:
        posts.append(event("msg_independent", "2026-11-30T12:08:00Z", body=independent))

    replace_fixture_posts(window, journal, (member,), posts)
    activity = workstream_health.stall_evidence(window, NOW)
    if expected_source is None:
        assert activity == {"state": "settled"}
        assert worker.tick(None) == (None, True)
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
        assert worker.tick(None) == (None, True)
        send.assert_not_called()
    else:
        assert (activity["state"], activity["source"]) == ("active", expected_source)
        first, _ = worker.tick(None)
        assert first.candidate.source == expected_source
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
        worker.tick(first)
        send.assert_called_once()


@pytest.mark.parametrize("stop", ("all_finished", "stopped_card", "picked_stop"))
def test_explicit_stop_lifts_on_new_work_or_a_completed_answer(running, stop):
    worker, _, member, journal, window, clock, send, _ = running
    done = event("msg_stop", "2026-11-30T12:06:00Z", body="All finished.")
    if stop != "all_finished":
        done.update(
            body="Which option?",
            questions=[
                {
                    "key": "q-stop",
                    "kind": "question",
                    "prompt": "Which option?",
                    "state": "picked" if stop == "picked_stop" else "open",
                    "stopped": "No independent work can continue before the answer.",
                }
            ],
        )
    replace_fixture_posts(window, journal, (member,), [*window["messages"], done])
    assert worker.tick(None) == (None, True)
    clock.now.return_value += timedelta(seconds=30)
    assert worker.tick(None) == (None, True)
    send.assert_not_called()

    source = "msg_followup"
    body = "Proceed with the simpler option."
    if stop == "stopped_card":
        done["questions"][0].update(state="sent", sent_reply_id="msg_followup")
        body = ""
    later = event("msg_followup", "2026-11-30T12:08:00Z", author={"kind": "person"}, body=body)
    replace_fixture_posts(window, journal, (member,), [*window["messages"], later])
    first, _ = worker.tick(None)
    assert first.candidate.source == source
    clock.now.return_value += timedelta(seconds=30)
    worker.tick(first)
    send.assert_called_once()


@pytest.mark.parametrize("stop_kind", ["closeout", "card"])
def test_last_real_message_and_coordinator_control_the_stop(stop_kind):
    peer = str(UUID(int=3))
    agy = Owner("agy", SID)
    codex = Owner("codex", peer)
    stop = event("msg_stop", body="All finished.")
    if stop_kind == "card":
        stop.update(
            body="Which option?",
            questions=[
                {
                    "key": "q-stop",
                    "kind": "question",
                    "prompt": "Which option?",
                    "state": "open",
                    "stopped": "All work waits for the answer.",
                }
            ],
        )
    ack = event("msg_ack", body="Acknowledged.", author={"kind": "agent", "session": peer, "host": "codex"})
    person = event("msg_reply", body="Proceed.", author={"kind": "person"})
    envelope = event("msg_nudge", idempotency_key=f"{team.STALL_KEY_PREFIX}test")
    wrong_owner = stop | {"author": ack["author"]}

    def activity(posts, owners):
        return workstream_health.workstream_activity(
            posts, team.decision_entries({"messages": posts}), {}, owners, (), THREAD, for_stall=True
        )

    both = {SID: agy, peer: codex}
    assert activity([wrong_owner], both)["source"] == "msg_stop"
    assert activity([wrong_owner], {peer: codex})["state"] == "settled"
    assert activity([stop, envelope], both)["state"] == "settled"
    relay = event(
        "msg_feedback",
        body="Workstreams feedback\n\n    Workstreams 1.3.0 on Darwin arm64.",
        idempotency_key=f"{team.FEEDBACK_RELAY_KEY_PREFIX}msg_source/{THREAD}/{'a' * 64}",
    )
    assert activity([stop, relay], both)["state"] == "settled"
    new_relay = relay | {
        "body": "### Workstreams feedback — Source stream\n\n    Workstreams 1.3.0 on Darwin arm64.",
        "author": {"kind": "agent", "name": "An agent"},
    }
    assert activity([stop, new_relay], both)["state"] == "settled"
    assert activity([stop, new_relay | {"body": "To: agy\n" + new_relay["body"]}], both)["state"] == "settled"
    from_source = new_relay | {
        "body": "To: agy\n" + new_relay["body"] + "\n\nFor follow-up, reply in the source thread `msg_source`.",
        "author": ack["author"],
        "attachments": [{"name": "report.md"}],
    }
    assert activity([stop, from_source], both)["state"] == "settled"
    assert activity([stop, new_relay | {"idempotency_key": "ordinary"}], both)["source"] == "msg_feedback"
    assert activity([stop, relay | {"body": "Please take a look."}], both)["source"] == "msg_feedback"
    assert activity([stop, ack], both)["source"] == "msg_ack"
    assert activity([stop, person], both)["source"] == "msg_reply"
    assert activity([stop, ack, stop | {"id": "msg_restop"}], both)["state"] == "settled"


def test_later_scoped_delivery_supersedes_old_whole_thread_closeout(running):
    worker, _, member, journal, window, clock, send, _ = running
    done = event("msg_closed", "2026-11-30T12:06:00Z", body="All finished.")
    followup = event("msg_followup", "2026-11-30T12:07:00Z", body="T1: Follow-up — Check the result → FIX")
    delivered = event(
        "msg_delivered",
        "2026-11-30T12:08:00Z",
        body="Implements: msg_followup/T1\nShipped: Follow-up verified.\nRef: commit c0ffee1\nReach: local",
    )
    replace_fixture_posts(window, journal, (member,), [*window["messages"], done])
    assert worker.tick(None) == (None, True)
    replace_fixture_posts(window, journal, (member,), [*window["messages"], followup, delivered])
    first, _ = worker.tick(None)
    assert first.candidate.source == "msg_delivered"
    clock.now.return_value += timedelta(seconds=30)
    worker.tick(first)
    send.assert_called_once()


@pytest.mark.parametrize("pending", ("delivery", "journal", "child"))
def test_native_or_delivery_catchup_still_prevents_a_nudge(running, pending):
    worker, _, member, _, _, clock, send, _ = running
    first, _ = worker.tick(None)
    assert first is not None
    if pending == "child":
        (member / "handoffs").mkdir()
        team.save(member / "handoffs" / "design.json", {"child_id": "designer"})
    else:
        path = member / "cursor.json"
        cursor = json.loads(path.read_text())
        if pending == "delivery":
            cursor["pending"] = {"token": SOURCE, "text": "An undelivered wake"}
        else:
            cursor["offset"] -= 1
        team.save(path, cursor)
    clock.now.return_value += timedelta(seconds=30)
    assert worker.tick(first) == (None, True)
    send.assert_not_called()


def test_stale_watcher_file_with_no_held_lock_prevents_send(running):
    worker, _, member, _, _, clock, send, guard = running
    previous, _ = worker.tick(None)
    clock.now.return_value += timedelta(minutes=1)
    fcntl.flock(guard, fcntl.LOCK_UN)
    assert (member / "watch.lock").exists() and (member / "enabled").exists()
    worker.tick(previous)
    send.assert_not_called()


@pytest.mark.parametrize("watcher", ["stopped", "stale"])
def test_agy_alert_confirms_outage_once_until_recovery(running, watcher, monkeypatch):
    worker, root, member, _, _, clock, send, guard = running
    if watcher == "stale":
        team.save(member / "watcher.json", {"pid": os.getpid(), "ls_address": "127.0.0.1:1"})
        monkeypatch.setattr(team.socket, "create_connection", Mock(side_effect=ConnectionRefusedError))
    else:
        fcntl.flock(guard, fcntl.LOCK_UN)
    assert worker.tick(None) == (None, True)
    send.assert_not_called()
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(None)
    payload = send.call_args.args[0]
    assert payload["body"].startswith(f"To: person\n\nAntigravity push watcher {watcher}.")
    assert f"workstream-thread start {THREAD} --host agy" in payload["body"]
    assert "127.0.0.1" not in str(payload)
    assert team.STALL_ADVISORY_SEGMENT in payload["idempotency_key"]
    resumed = stalls.Supervisor(THREAD, root, root)
    for _ in range(2):
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
        resumed.tick(None)
    send.assert_called_once()
    (member / "watcher.json").unlink(missing_ok=True)
    fcntl.flock(guard, fcntl.LOCK_EX)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    resumed.tick(None)
    fcntl.flock(guard, fcntl.LOCK_UN)
    for _ in range(2):
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
        resumed.tick(None)
    assert send.call_count == 2
    assert send.call_args.args[0]["idempotency_key"] != payload["idempotency_key"]


@pytest.mark.parametrize("reason", ["offline", "paused", "uncertain", "recovered", "resolved"])
def test_agy_outage_cannot_alert_after_final_window_changes(running, reason, monkeypatch):
    worker, _, member, _, window, clock, send, guard = running
    fcntl.flock(guard, fcntl.LOCK_UN)
    worker.tick(None)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP

    def final_read(*args):
        if team.read_window_decisions.call_count == 3:
            if reason == "paused":
                (member / "enabled").unlink()
            elif reason == "offline":
                monkeypatch.setattr(workstream_health, "is_session_live", lambda _: False)
            elif reason == "uncertain":
                monkeypatch.setattr(workstream_health, "is_session_live", Mock(side_effect=PermissionError))
            elif reason == "recovered":
                fcntl.flock(guard, fcntl.LOCK_EX)
            else:
                return window | {"resolved_at": NOW.isoformat()}
        return window

    team.read_window_decisions.side_effect = final_read
    assert worker.tick(None) == (None, True)
    assert team.read_window_decisions.call_count == 3
    send.assert_not_called()


def test_unassigned_topic_routes_to_unique_live_facilitator(running):
    worker, _, _, _, window, clock, send, _ = running
    window["messages"][0]["body"] = "T1: Candidate — Verify the result → FIX"
    sample, _ = worker.tick(None)
    assert sample.candidate.owner == Owner("agy", SID)
    clock.now.return_value += timedelta(minutes=1)
    worker.tick(sample)
    send.assert_called_once()


def test_inconsistent_idle_observation_cannot_produce_a_candidate(running):
    _, root, _, journal, window, clock, _, _ = running
    registered = stalls.registrations(THREAD, journal, project=root)
    observation = workstream_health.stall_evidence(window, clock.now())
    assert stalls.candidate_for(window, observation, registered)
    observation["hosts"][0]["state"] = "unknown"
    assert stalls.candidate_for(window, observation, registered) is None


def test_two_exact_handoff_owners_for_the_source_scope_prevent_nudging(running):
    _, root, _, journal, window, clock, _, _ = running
    registered = stalls.registrations(THREAD, journal, project=root)
    observation = workstream_health.stall_evidence(window, clock.now())
    original = window["messages"][0]
    window["messages"] = [
        original | {"body": "T1: Candidate — Verify the result → FIX"},
        event("msg_first", body=f"Topic: {SOURCE}/T1\nHandoff: review accept Verify"),
    ]
    observation["basis"] = f"{SOURCE}/T1"
    assert stalls.candidate_for(window, observation, registered).owner == Owner("agy", SID)
    second_session = str(UUID(int=2))
    registered[second_session] = Owner("codex", second_session)
    observation["hosts"].append(observation["hosts"][0] | {"host": "codex", "sessions": [second_session]})
    window["messages"].append(
        event(
            "msg_second",
            body=f"Topic: {SOURCE}/T1\nHandoff: verify accept Verify independently",
            author={"kind": "agent", "host": "codex", "session": second_session},
        )
    )
    assert stalls.candidate_for(window, observation, registered) is None


def test_native_completion_must_be_sixty_seconds_old_before_both_qualifying_samples(running):
    worker, _, _, _, _, clock, send, _ = running
    completion = NOW.replace(minute=10)
    clock.now.return_value = completion + timedelta(seconds=59)
    assert worker.tick(None) == (None, True)
    clock.now.return_value = completion + timedelta(seconds=60)
    first, _ = worker.tick(None)
    assert first.observed_at - first.candidate.progress == timedelta(seconds=60)
    clock.now.return_value = completion + timedelta(seconds=89)
    worker.tick(first)
    send.assert_not_called()
    clock.now.return_value = completion + timedelta(seconds=90)
    worker.tick(first)
    send.assert_called_once()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_codex_child_progress_defers_a_nudge_and_keeps_the_parent_input_boundary(running):
    worker, _, _, _, window, clock, send, _ = running
    observed = observe(window, clock.now(), inspect_native=True)
    assert observed["idle"] == "all_idle"
    assert observed["sessions"][0]["idle_evidence"]["completion"] == {
        "kind": "task_complete",
        "at": NOW.replace(minute=10).isoformat(),
        "progress_at": CODEX_CHILD_END.isoformat(),
    }
    newer_input = window["messages"][0] | {"created_at": NOW.replace(minute=12).isoformat()}
    assert observe(window | {"messages": [newer_input]}, clock.now(), inspect_native=True)["idle"] == "unknown"

    clock.now.return_value = CODEX_CHILD_END + stalls.STALL_AFTER - timedelta(seconds=1)
    assert worker.tick(None) == (None, True)
    send.assert_not_called()

    clock.now.return_value = CODEX_CHILD_END + stalls.STALL_AFTER
    first, _ = worker.tick(None)
    assert first.candidate.progress == CODEX_CHILD_END
    send.assert_not_called()
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(first)
    send.assert_called_once()


def test_uncertain_source_nudge_is_never_retargeted(running):
    worker, root, _, _, _, clock, send, _ = running
    initial = stalls.lease_state(worker.path, root)
    former = str(UUID(int=2))
    old_key = f"{team.STALL_KEY_PREFIX}{THREAD}/{SOURCE}/agy/{former}"
    team.save(
        worker.path,
        initial | {"last_attempt": (NOW - timedelta(minutes=30)).isoformat(), "attempts": {SOURCE: {"key": old_key}}},
    )
    first, _ = worker.tick(None)
    assert first.candidate.owner == Owner("agy", SID)
    clock.now.return_value += timedelta(minutes=1)
    worker.tick(first)
    send.assert_not_called()
    assert stalls.lease_state(worker.path, root)["attempts"][SOURCE] == {"key": old_key}


@pytest.fixture
def implementation(running, monkeypatch, request):
    worker, root, agy, journal, window, clock, send, _ = running
    host = getattr(request, "param", "codex")
    owner = Owner(host, str(UUID(int=2)))
    peer = worker.roster / host / owner.session
    peer.mkdir(parents=True)
    registration = json.loads((agy / "registration.json").read_text())
    team.save(peer / "registration.json", registration | {"host": host, "session": owner.session})
    (peer / "enabled").touch()
    (peer / "watch.lock").touch()
    startup = worker.roster / "startup" / "test.json"
    receipt = json.loads(startup.read_text())
    receipt["hosts"][host] = {
        "expects_hello": False,
        "resumed_session": owner.session,
        "prior_sessions": [owner.session],
    }
    team.save(startup, receipt)

    native = workstream_health.native_observations
    presence = workstream_health.is_session_live

    def observation(path, native_host, session, now=None, **options):
        if (native_host, session) == (host, owner.session):
            end = {"at": "2026-11-30T12:10:00Z", "kind": "task_complete" if host == "codex" else "turn_duration"}
            return {"completion": end, "idle_completion": end}
        return native(path, native_host, session, now, **options)

    monkeypatch.setattr(workstream_health, "native_observations", observation)
    owner_still_idle = worker.owner_still_idle

    def still_idle(target, row):
        return target == owner or owner_still_idle(target, row)

    monkeypatch.setattr(worker, "owner_still_idle", still_idle)
    monkeypatch.setattr(
        workstream_health, "is_session_live", lambda reg: reg["session"] == owner.session or presence(reg)
    )
    decision = [
        event(body="T1: Candidate — Verify the result → CONSENT"),
        event("msg_revision", "2026-11-30T12:06:00Z", body=f"Resolves: {SOURCE}/T1\ndecision: Build the candidate"),
    ]
    partial = event(
        "msg_partial", "2026-11-30T12:08:00Z", body="Implements: msg_revision\nPartial: Implementation underway."
    )

    def record_work(*posts, include_partial=True):
        messages = [*decision, *posts, *([partial] if include_partial else [])]
        replace_fixture_posts(window, journal, (agy, peer), messages)
        observed = observe(window, clock.now(), inspect_native=True)
        assert (observed["state"], observed["idle"], observed["source"], observed["basis"]) == (
            "active",
            "all_idle",
            "msg_partial" if include_partial else "msg_revision",
            f"{SOURCE}/T1",
        )

    with team.lock(peer / "watch.lock"):
        yield worker, root, journal, window, clock, send, peer, owner, record_work


@pytest.mark.parametrize(
    ("implementation", "watching", "nudged", "include_partial"),
    [
        ("claude", False, False, True),
        ("claude", False, False, False),
        ("codex", False, False, True),
        ("codex", True, True, True),
    ],
    indirect=["implementation"],
)
def test_exact_implements_handoff_prevents_fallback_to_live_agy(implementation, watching, nudged, include_partial):
    worker, _, _, _, clock, send, peer, owner, record_work = implementation
    obligation = event(
        "msg_obligation",
        "2026-11-30T12:07:00Z",
        body="Implements: msg_revision\nHandoff: review accept Verify the candidate",
        author={"kind": "agent", "host": owner.host, "session": owner.session},
    )
    if owner.host == "claude":
        record_work(
            obligation | {"body": obligation["body"].replace("msg_revision", "msg_unrelated")},
            include_partial=include_partial,
        )
        assert worker.tick(None)[0].candidate.owner == Owner("agy", SID)
    record_work(obligation, include_partial=include_partial)
    sample, _ = worker.tick(None)
    if owner.host == "claude":
        assert sample is None
    else:
        assert sample.candidate.owner == owner
    clock.now.return_value += timedelta(minutes=1)
    if watching or owner.host == "claude":
        worker.tick(sample)
    else:
        (peer / "watch.lock").rename(peer / "previous-watch.lock")
        assert worker.tick(sample) == (None, True)
    if nudged:
        send.assert_called_once()
        assert send.call_args.args[0]["idempotency_key"].endswith(f"/msg_partial/codex/{owner.session}")
    else:
        send.assert_not_called()


def test_detached_supervisor_checks_reconnected_watcher_on_new_port(running, monkeypatch):
    worker, _, member, _, _, clock, send, _ = running
    monkeypatch.setenv(team.HOSTS["agy"], SID)
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:1111")
    team.save(member / "watcher.json", {"pid": os.getpid(), "ls_address": "127.0.0.1:2222"})
    connect = Mock(return_value=nullcontext())
    monkeypatch.setattr(team.socket, "create_connection", connect)
    assert team.watcher_status(member) == "stale"  # Inside the original pane, the address matters.
    with (worker.roster / "stall-run.lock").open("a+") as handle:
        descriptor = os.dup(handle.fileno())
    monkeypatch.setattr(sys, "argv", ["stall_supervisor", THREAD, str(worker.project), str(descriptor)])
    monkeypatch.setattr(stalls.subprocess, "check_output", lambda *args, **kwargs: str(worker.data))

    def advance(_):
        if clock.now() > NOW:
            raise KeyboardInterrupt
        clock.now.return_value += stalls.MIN_SAMPLE_GAP

    monkeypatch.setattr(stalls, "sleep", advance)
    with pytest.raises(KeyboardInterrupt):
        stalls.main()
    send.assert_called_once()
    assert send.call_args.args[0]["body"].startswith("To: agy\n")  # Ordinary stall wake, no person alert.
    assert connect.call_args.args[0] == ("127.0.0.1", 2222)


def test_worker_logs_error_location_without_the_exception_message(running, monkeypatch, capsys):
    worker, *_ = running
    run_lock = worker.roster / "stall-run.lock"
    with run_lock.open("a+") as handle:
        descriptor = os.dup(handle.fileno())
    monkeypatch.setattr(sys, "argv", ["stall_supervisor", THREAD, str(worker.project), str(descriptor)])
    monkeypatch.setattr(stalls.subprocess, "check_output", lambda *args, **kwargs: str(worker.data))

    def sample(self, previous):
        raise ValueError("private fake payload")

    monkeypatch.setattr(stalls.Supervisor, "tick", sample)
    monkeypatch.setattr(stalls, "sleep", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        stalls.main()
    error = capsys.readouterr().err
    stamp, _, detail = error.partition(" ")
    assert datetime.fromisoformat(stamp).utcoffset() == timedelta()
    assert "ValueError in test_stall_supervisor.py:" in detail
    assert "(sample)" in detail
    assert "private fake payload" not in detail


def test_unknown_coverage_and_unanswered_person_post_stay_in_status(running):
    worker, root, member, _, window, clock, send, _ = running
    (member / "cursor.json").unlink()
    post = event("msg_person", author={"kind": "person"}, body="Can you check the draft?")
    window["messages"].append(post)
    clock.now.return_value += timedelta(hours=3)
    worker.tick(None)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    stalls.Supervisor(THREAD, root, root).tick(None)
    assert stalls.degraded_status(THREAD, root) is None
    worker.tick(None)
    assert "cannot verify native idle" in stalls.degraded_status(THREAD, root)["reason"]
    assert not stalls.lease_state(worker.path, root).get("advisories")
    send.assert_not_called()


def test_many_historical_handoffs_and_later_agent_turn_do_not_ping_the_person(running):
    worker, root, member, journal, window, clock, send, _ = running
    for index in range(60):
        window["messages"].append(event(f"msg_old{index}", body=f"Handoff: old{index} accept Verify the candidate"))
    window["messages"].append(event("msg_answer", body="I reviewed the candidate."))
    replace_fixture_posts(window, journal, (member,), window["messages"])
    clock.now.return_value += timedelta(days=5)
    for _ in range(65):
        worker.tick(None)
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
    assert not stalls.lease_state(worker.path, root).get("advisories")
    send.assert_not_called()


def test_owner_nudge_retries_with_the_original_key(running):
    worker, root, _, _, _, clock, send, _ = running
    previous, _ = worker.tick(None)
    send.side_effect = OSError("unconfirmed")
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    with pytest.raises(OSError, match="unconfirmed"):
        worker.tick(previous)
    pending = stalls.lease_state(worker.path, root)["attempts"][SOURCE]
    send.reset_mock(side_effect=True)
    clock.now.return_value += timedelta(hours=2)
    sample, _ = worker.tick(None)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(sample)
    send.assert_called_once()
    assert send.call_args.args[0]["idempotency_key"] == pending["key"]
    assert send.call_args.args[0]["body"].startswith("To: agy")


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_auth_advisory_rechecks_window_and_survives_repeated_failed_wakes(running, monkeypatch):
    worker, _, _, _, window, clock, send, _ = running
    codex = {
        "host": "codex",
        "sessions": [SID],
        "current_session": SID,
        "auth_failures": [
            {"kind": "unauthorized", "at": (NOW - timedelta(seconds=1)).isoformat(), "session": SID},
            {"kind": "unauthorized", "at": NOW.isoformat(), "session": str(UUID(int=3))},
        ],
    }
    observation = {"state": "active", "source": SOURCE, "idle": "unknown", "hosts": [codex], "person_wait": True}
    monkeypatch.setattr(stalls, "stall_evidence", lambda *_: observation)
    assert worker.tick(None) == (None, True)
    send.assert_not_called()
    observation["person_wait"] = False
    team.read_window_decisions.side_effect = [window, window | {"resolved_at": NOW.isoformat()}]
    assert worker.tick(None) == (None, True)
    send.assert_not_called()
    team.read_window_decisions.side_effect = None
    assert worker.tick(None) == (None, True)
    assert "Sign in again in Codex" in send.call_args.args[0]["body"]
    clock.now.return_value += timedelta(minutes=5)
    codex["auth_failures"][0]["at"] = clock.now().isoformat()
    observation["source"] = "msg_second"
    window["messages"].append(event("msg_second", clock.now().isoformat()))
    assert worker.tick(None) == (None, True)
    send.assert_called_once()

    # An independently verified successful completion ends the auth outage.
    del codex["auth_failures"]
    codex["successful_turns"] = {SID: clock.now().isoformat()}
    worker.tick(None)
    clock.now.return_value += timedelta(minutes=5)
    codex["auth_failures"] = [{"kind": "unauthorized", "at": clock.now().isoformat(), "session": SID}]
    worker.tick(None)
    assert send.call_count == 2


@pytest.mark.parametrize("running", ["codex"], indirect=True)
@pytest.mark.parametrize("concurrent", [False, True])
def test_stale_auth_does_not_ping_after_restart_or_during_ambiguity(running, concurrent):
    worker, root, member, journal, window, clock, send, _ = running
    previous = str(UUID(int=7))
    old_member = member.parent / previous
    old_member.mkdir()
    current = json.loads((member / "registration.json").read_text())
    old_log = Path(current["log"]).with_name(f"rollout-test-{previous}.jsonl")
    old_log.write_text(
        "\n".join(
            json.dumps(row)
            for row in (
                {"type": "session_meta", "payload": {"id": previous, "source": "cli"}},
                {
                    "type": "event_msg",
                    "timestamp": (NOW - timedelta(days=2)).isoformat(),
                    "payload": {
                        "type": "task_complete",
                        "turn_id": "old-turn",
                        "error": {"codex_error_info": "unauthorized"},
                    },
                },
            )
        )
        + "\n"
    )
    team.save(old_member / "registration.json", current | {"session": previous, "log": str(old_log)})
    if concurrent:
        (old_member / "enabled").touch()
    launch = worker.roster / "startup" / "test.json"
    receipt = json.loads(launch.read_text())
    receipt["hosts"]["codex"]["prior_sessions"].append(previous)
    team.save(launch, receipt)
    earlier = event(
        "msg_old",
        (NOW - timedelta(days=2)).isoformat(),
        author={"kind": "agent", "host": "codex", "session": previous},
        body="Earlier work.",
    )
    replace_fixture_posts(window, journal, (member,), [earlier, *window["messages"]])
    clock.now.return_value += stalls.STALL_AFTER
    coverage = workstream_health.stall_evidence(window, clock.now())
    status = observe(window, now=clock.now(), inspect_native=True)
    (codex,) = coverage["hosts"]
    if concurrent:
        assert "ambiguous registration" in codex["reasons"]
        assert status["ambiguous_registrations"] == ["codex"]
        assert "current_session" not in codex
        old_status = next(row for row in status["sessions"] if row["session"] == previous)
        assert old_status["auth_current"] is False
        assert worker.tick(None) == (None, True)
        send.assert_not_called()
        return
    assert codex["current_session"] == SID
    assert codex["sessions"] == [SID]
    assert status.get("ambiguous_registrations") is None
    sample, _ = worker.tick(None)
    assert sample.candidate.owner == Owner("codex", SID)
    send.assert_not_called()
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(sample)
    send.assert_called_once()
    assert send.call_args.args[0]["body"].startswith("To: codex\n")
    assert not stalls.lease_state(worker.path, root).get("advisories")


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_auth_receipt_retries_once_across_restart_and_ignores_legacy_advisories(running):
    worker, root, member, _, _, clock, send, _ = running
    log = Path(json.loads((member / "registration.json").read_text())["log"])
    header, terminal = [json.loads(line) for line in log.read_text().splitlines()]
    terminal["payload"]["error"] = {"codex_error_info": "unauthorized"}
    log.write_text(json.dumps(header) + "\n" + json.dumps(terminal) + "\n")
    state = stalls.lease_state(worker.path, root)
    legacy = {"at": NOW.isoformat(), "key": "legacy", "body": "Old silence advisory"}
    state["advisories"] = {SOURCE: legacy.copy(), f"handoff/{SOURCE}/codex/{SID}": legacy.copy()}
    team.save(worker.path, state)

    send.side_effect = OSError("unconfirmed")
    with pytest.raises(OSError, match="unconfirmed"):
        worker.tick(None)
    key = send.call_args.args[0]["idempotency_key"]
    send.side_effect = None
    resumed = stalls.Supervisor(THREAD, root, root)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    resumed.tick(None)
    assert send.call_args.args[0]["idempotency_key"] == key
    resumed.tick(None)
    assert send.call_count == 2
    advisory_state = stalls.lease_state(worker.path, root)["advisories"]
    assert advisory_state[SOURCE] == legacy
    assert advisory_state[f"handoff/{SOURCE}/codex/{SID}"] == legacy


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_new_duplicate_at_final_inbox_read_vetoes_auth_alert(running):
    worker, _, member, _, window, _, send, _ = running
    registration = json.loads((member / "registration.json").read_text())
    log = Path(registration["log"])
    header, terminal = [json.loads(line) for line in log.read_text().splitlines()]
    terminal["payload"]["error"] = {"codex_error_info": "unauthorized"}
    log.write_text(json.dumps(header) + "\n" + json.dumps(terminal) + "\n")
    read = team.read_window_decisions

    def final_window(*args, **kwargs):
        if read.call_count == 2:
            second = str(UUID(int=8))
            folder = member.parent / second
            folder.mkdir()
            team.save(folder / "registration.json", registration | {"session": second})
            (folder / "enabled").touch()
        return window

    read.side_effect = final_window
    worker.tick(None)
    assert read.call_count == 2
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_current_auth_alert_is_immediate_even_with_unknown_coverage(running, monkeypatch):
    worker, _, _, _, _, clock, send, _ = running
    codex = {
        "host": "codex",
        "sessions": [SID],
        "current_session": SID,
        "reasons": ["native idle boundary unavailable"],
    }
    observation = {"state": "active", "source": SOURCE, "idle": "unknown", "hosts": [codex]}
    monkeypatch.setattr(stalls, "stall_evidence", lambda *_: observation)
    clock.now.return_value += timedelta(hours=2)
    worker.tick(None)
    send.assert_not_called()

    codex["auth_failures"] = [{"kind": "unauthorized", "at": NOW.isoformat(), "session": SID}]
    worker.tick(None)
    assert "Sign in again in Codex" in send.call_args.args[0]["body"]
    send.assert_called_once()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_codex_aborted_turn_with_later_metadata_is_not_a_working_owner(running):
    worker, _, member, _, window, clock, send, _ = running
    log = Path(json.loads((member / "registration.json").read_text())["log"])
    with log.open("a") as handle:
        for offset, payload in enumerate(
            [
                {"type": "task_started", "turn_id": "aborted-turn"},
                {"type": "turn_aborted", "turn_id": "aborted-turn"},
                {"type": "context_compacted"},
            ]
        ):
            handle.write(
                json.dumps(
                    {
                        "type": "event_msg",
                        "timestamp": (NOW + timedelta(seconds=offset)).isoformat(),
                        "payload": payload | {"thread_id": SID},
                    }
                )
                + "\n"
            )
    clock.now.return_value += timedelta(hours=3)
    coverage = workstream_health.stall_evidence(window, clock.now())
    assert coverage["idle"] == "unknown"
    assert "working_sessions" not in coverage["hosts"][0]
    worker.tick(None)
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_bounded_status_can_report_offline_codex_auth_failure(running, monkeypatch):
    worker, _, member, _, window, clock, _, _ = running
    registration = json.loads((member / "registration.json").read_text())
    log = worker.project / registration["log"]
    meta, terminal = [json.loads(line) for line in log.read_text().splitlines()]
    terminal["payload"]["error"] = {"codex_error_info": "unauthorized"}
    log.write_text(json.dumps(meta) + "\n" + json.dumps(terminal) + "\n")
    monkeypatch.setattr(workstream_health, "is_session_live", lambda _: False)
    monkeypatch.setattr(workstream_health, "STATUS_NATIVE_SECONDS", 1)
    project_dir = worker.data / "inbox" / "projects" / "prj_test"
    project_dir.mkdir(parents=True)
    team.save(project_dir / "project.json", {"root": str(worker.project)})
    expected_journal = project_dir / "messages.jsonl"
    expected_journal.write_text("")
    window["project"] = {"root": str(worker.project)}
    team.journal_for.return_value = expected_journal
    wrong_journal_status = observe(window, now=clock.now(), bounded_native=True, data_dir=worker.data)
    assert "auth_failure" not in wrong_journal_status["sessions"][0]

    team.save(member / "registration.json", registration | {"journal": str(expected_journal)})
    status = observe(window, now=clock.now(), bounded_native=True, data_dir=worker.data)
    assert status["sessions"][0]["presence"] == "offline"
    assert status["sessions"][0]["auth_failure"] == {"kind": "unauthorized", "at": terminal["timestamp"]}


def test_recent_agy_native_progress_is_retained(running):
    worker, root, _, _, window, clock, send, _ = running
    clock.now.return_value += timedelta(hours=2)
    recent = clock.now() - timedelta(minutes=2)
    with closing(sqlite3.connect(root / "conversation_summaries.db")) as database, database:
        database.execute(
            "UPDATE conversation_summaries "
            "SET status='CASCADE_RUN_STATUS_RUNNING', not_fully_idle=1, last_modified_time=?",
            (recent.isoformat(),),
        )
    observation = workstream_health.stall_evidence(window, clock.now())
    assert observation["idle"] == "unknown"
    assert observation["hosts"][0]["progress_at"] == recent.isoformat()
    worker.tick(None)
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
@pytest.mark.parametrize("change", ["queued", "late_completion"])
def test_final_codex_root_read_rejects_new_native_progress(running, change):
    worker, root, member, _, window, clock, send, _ = running
    clock.now.return_value += stalls.STALL_AFTER
    sample, _ = worker.tick(None)
    assert sample.candidate.owner == Owner("codex", SID)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    read = team.read_window_decisions

    def final_window(*args, **kwargs):
        if read.call_count != 3:
            return window
        if change == "queued":
            with closing(sqlite3.connect(root / "queue_1.sqlite")) as queue, queue:
                queue.execute("INSERT INTO queued_items VALUES (?)", (SID,))
        else:
            log = Path(json.loads((member / "registration.json").read_text())["log"])
            with log.open("a") as stream:
                event = {
                    "type": "event_msg",
                    "timestamp": clock.now().isoformat(),
                    "payload": {
                        "type": "item_completed",
                        "thread_id": SID,
                        "turn_id": f"{SID}-turn",
                        "item": {
                            "type": "SubAgentActivity",
                            "kind": "completed",
                            "id": "child-activity",
                            "agent_thread_id": str(UUID(int=2)),
                        },
                        "started_at_ms": int(CODEX_CHILD_END.timestamp() * 1000),
                        "completed_at_ms": int(clock.now().timestamp() * 1000),
                    },
                }
                stream.write(json.dumps(event) + "\n")
        return window

    read.side_effect = final_window
    worker.tick(sample)
    assert read.call_count == 3
    send.assert_not_called()
    assert stalls.lease_state(worker.path, worker.project)["last_attempt"] is None


@pytest.mark.parametrize("change", ["working", "expired", "unreadable", "invalid_registration", "none", "large_record"])
def test_final_owner_read_checks_progress_without_spending_cooldown(running, monkeypatch, change):
    worker, root, member, _, window, clock, send, _ = running
    if change == "large_record":
        log = Path(json.loads((member / "registration.json").read_text())["log"])
        row = {
            "type": "GENERIC",
            "status": "DONE",
            "created_at": "2026-11-30T12:09:00Z",
            "content": "x" * (workstream_health.STATUS_LOG_BYTES + 1),
        }
        with log.open("a") as stream:
            stream.write(json.dumps(row) + "\n")
    sample, _ = worker.tick(None)
    assert sample.candidate.owner == Owner("agy", SID)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    before = clock.now()
    original_read = team.read_window_decisions

    def final_window(*args, **kwargs):
        if original_read.call_count == 3:
            if change == "working":
                with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
                    db.execute("UPDATE conversation_summaries SET not_fully_idle=1")
            if change == "unreadable":
                (root / "conversation_summaries.db").rename(root / "native-away.db")
            if change == "invalid_registration":
                registration = member / "registration.json"
                team.save(registration, json.loads(registration.read_text()) | {"log": "~missing-user/session.jsonl"})
        return window

    original_read.side_effect = final_window
    observe_native = worker.owner_still_idle

    def observe_owner(*args, **kwargs):
        result = observe_native(*args, **kwargs)
        if change == "expired":
            clock.now.return_value = before + stalls.MAX_SAMPLE_AGE + timedelta(seconds=1)
        return result

    monkeypatch.setattr(worker, "owner_still_idle", observe_owner)
    worker.tick(sample)
    assert original_read.call_count == 3
    state = stalls.lease_state(worker.path, worker.project)
    if change in {"none", "large_record"}:
        send.assert_called_once()
    else:
        send.assert_not_called()
        assert state["last_attempt"] is None
        assert state["attempts"] == {}


def test_verified_working_coverage_clears_degradation_without_pinging_person(running):
    worker, root, _, _, window, clock, send, _ = running
    window["messages"][0]["body"] = "Investigating the candidate."
    with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
        db.execute("UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_RUNNING', not_fully_idle=1")
    observation = workstream_health.stall_evidence(window, clock.now())
    assert observation["idle"] != "all_idle"
    assert observation["hosts"][0]["state"] == "working"
    assert not observation["hosts"][0].get("reasons")
    state = stalls.lease_state(worker.path, worker.project)
    worker.record_degradation(state["epoch"], "test gap")
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.record_degradation(state["epoch"], "test gap")
    assert stalls.lease_state(worker.path, worker.project).get("degraded")
    worker.tick(None)
    assert not stalls.lease_state(worker.path, worker.project).get("degraded")
    send.assert_not_called()

    clock.now.return_value += timedelta(hours=2)
    worker.tick(None)
    send.assert_not_called()


@pytest.mark.parametrize("implementation", ["claude"], indirect=True)
def test_working_peer_and_another_owners_open_handoff_stay_quiet(implementation):
    worker, root, _, window, clock, send, _, owner, record_work = implementation
    obligation = event(
        "msg_obligation",
        "2026-11-30T12:07:00Z",
        body="Implements: msg_revision\nHandoff: review accept Verify the candidate",
        author={"kind": "agent", "host": owner.host, "session": owner.session},
    )
    record_work(obligation)
    with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
        db.execute("UPDATE conversation_summaries SET not_fully_idle=1")
    clock.now.return_value += timedelta(hours=2)
    coverage = workstream_health.stall_evidence(window, clock.now())
    assert {row["host"]: row["state"] for row in coverage["hosts"]} == {"agy": "working", "claude": "idle"}
    assert worker.check(None, stalls.lease_state(worker.path, worker.project)["epoch"])[2] is None
    send.assert_not_called()


def test_full_health_reports_an_agy_owner_with_verified_idle_evidence(running):
    _, _, _, _, window, clock, _, _ = running
    status = observe(window, now=clock.now(), inspect_native=True)
    assert status["handoff_coverage"]["observed_stopped_owing"] == 1
    assert any(row["type"] == "stopped_owing" and row["handoff"] == "review" for row in status["findings"])


def test_person_attributed_advisory_does_not_change_agent_idle_boundary(running):
    _, _, _, _, window, clock, _, _ = running
    before = workstream_health.stall_evidence(window, clock.now())
    notice = event(
        "msg_advice",
        clock.now().isoformat(),
        author={"kind": "person"},
        body="To: person\n\nWorkstreams could not verify progress",
        idempotency_key=f"{team.STALL_KEY_PREFIX}{THREAD}/{SOURCE}{team.STALL_ADVISORY_SEGMENT}{UUID(int=4)}",
    )
    window["messages"].append(notice)
    after = workstream_health.stall_evidence(window, clock.now())
    assert before["idle"] == after["idle"] == "all_idle"
    assert before["hosts"] == after["hosts"]


def test_repeated_window_errors_report_local_degradation_and_clear_on_recovery(running):
    worker, root, _, _, _, clock, send, _ = running
    team.read_window_decisions.side_effect = ValueError("private window error")
    with pytest.raises(ValueError, match="private window error"):
        worker.tick(None)
    assert stalls.degraded_status(THREAD, root) is None
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    with pytest.raises(ValueError, match="private window error"):
        worker.tick(None)
    assert stalls.degraded_status(THREAD, root) == {
        "first_at": NOW.isoformat(),
        "reason": "Stall supervision could not read the Inbox or complete a sample.",
    }
    send.assert_not_called()
    team.read_window_decisions.side_effect = None
    worker.tick(None)
    assert stalls.degraded_status(THREAD, root) is None
    team.read_window_decisions.side_effect = ValueError("private window error")
    for _ in range(2):
        clock.now.return_value += stalls.MIN_SAMPLE_GAP
        with pytest.raises(ValueError):
            worker.tick(None)
    stalls.pause(THREAD, root)
    assert stalls.degraded_status(THREAD, root) is None
    assert "degraded" not in stalls.lease_state(worker.path, root)


def test_unknown_coverage_after_window_error_keeps_degraded_start(running, monkeypatch):
    worker, root, _, _, _, clock, send, _ = running
    team.read_window_decisions.side_effect = ValueError("private window error")
    with pytest.raises(ValueError):
        worker.tick(None)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    team.read_window_decisions.side_effect = None
    monkeypatch.setattr(
        stalls, "stall_evidence", lambda *_: {"state": "active", "source": SOURCE, "idle": "unknown", "hosts": []}
    )
    worker.tick(None)
    assert stalls.degraded_status(THREAD, root) == {
        "first_at": NOW.isoformat(),
        "reason": "Stall supervision cannot verify native idle coverage.",
    }
    send.assert_not_called()


SECOND_CODEX = str(UUID(int=8))


def write_codex_auth_failure(member):
    registration = json.loads((member / "registration.json").read_text())
    log = Path(registration["log"])
    header, terminal = [json.loads(line) for line in log.read_text().splitlines()]
    terminal["payload"]["error"] = {"codex_error_info": "unauthorized"}
    log.write_text(json.dumps(header) + "\n" + json.dumps(terminal) + "\n")
    return registration


@pytest.mark.parametrize("running", ["codex"], indirect=True)
@pytest.mark.parametrize("other_reg", ["missing", "foreign_project"])
def test_enabled_second_codex_without_matching_registration_still_suppresses_auth(running, other_reg):
    worker, root, member, journal, window, clock, send, _ = running
    registration = write_codex_auth_failure(member)
    window["project"] = {"root": str(root)}
    other = member.parent / SECOND_CODEX
    other.mkdir()
    (other / "enabled").touch()
    if other_reg == "foreign_project":
        team.save(other / "registration.json", registration | {"session": SECOND_CODEX, "project": str(root.parent)})
    history = event(
        "msg_other",
        "2026-11-30T12:06:00Z",
        author={"kind": "agent", "host": "codex", "session": SECOND_CODEX},
        body="Observed reply from the other Codex pane.",
    )
    replace_fixture_posts(window, journal, (member,), [window["messages"][0], history])
    worker.tick(None)
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_status_retains_ambiguity_without_active_work(running):
    _, _, member, journal, window, clock, _, _ = running
    registration = write_codex_auth_failure(member)
    other = member.parent / SECOND_CODEX
    other.mkdir()
    (other / "enabled").touch()
    team.save(other / "registration.json", registration | {"session": SECOND_CODEX})
    messages = [
        window["messages"][0],
        event(
            "msg_done",
            "2026-11-30T12:07:00Z",
            body="all finished",
            author={"kind": "agent", "host": "codex", "session": SID},
        ),
    ]
    replace_fixture_posts(window, journal, (member,), messages)
    status = observe(window, now=clock.now(), inspect_native=True)
    assert status["state"] == "settled"
    assert status["ambiguous_registrations"] == ["codex"]
    assert any("Multiple registrations" in line for line in status_diagnostics(status))


@pytest.mark.parametrize("running", ["agy"], indirect=True)
def test_explicit_peer_with_no_local_registration_keeps_quorum_unknown(running):
    worker, _, member, journal, window, clock, send, _ = running
    peer = event(
        "msg_other",
        "2026-11-30T12:07:00Z",
        body="A second host responds to the active handoff.",
        author={"kind": "agent", "host": "codex", "session": SECOND_CODEX},
    )
    replace_fixture_posts(window, journal, (member,), [window["messages"][0], peer])
    previous, _ = worker.tick(None)
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    worker.tick(previous)
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_hostless_recorded_handoff_survives_registration_loss(running):
    worker, _, member, journal, window, clock, _, _ = running
    registration = json.loads((member / "registration.json").read_text())
    launch = worker.roster / "startup" / "test.json"
    receipt = json.loads(launch.read_text())
    receipt["hosts"]["codex"]["prior_sessions"].append(SECOND_CODEX)
    team.save(launch, receipt)
    old_member = member.parent / SECOND_CODEX
    old_member.mkdir()
    old_registration = old_member / "registration.json"
    team.save(old_registration, registration | {"session": SECOND_CODEX})
    messages = [
        event(
            SOURCE,
            "2026-11-30T09:00:00Z",
            body="Handoff: prior accept Original assignment",
            author={"kind": "agent", "session": SECOND_CODEX},
        ),
        event(
            "msg_hello",
            "2026-11-30T10:30:00Z",
            body="Hello: registered and subscribed",
            author={"kind": "agent", "host": "codex", "session": SID},
        ),
    ]
    replace_fixture_posts(window, journal, (member,), messages)
    active = workstream_health.stall_evidence(window, clock.now())
    assert active["basis"] == "handoff prior"
    old_registration.unlink()
    active = workstream_health.stall_evidence(window, clock.now())
    assert active["basis"] == "handoff prior"


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_final_reread_must_confirm_recovery_to_rearm_auth(running):
    worker, root, member, _, window, clock, send, _ = running
    registration = write_codex_auth_failure(member)
    log = Path(registration["log"])
    first_outage = log.read_text()
    worker.tick(None)
    send.assert_called_once()
    old_advisory = stalls.lease_state(worker.path, root)["advisories"][SID]
    base_turn = {"type": "task_complete", "thread_id": SID}
    recovery = {
        "type": "event_msg",
        "timestamp": (NOW + timedelta(seconds=1)).isoformat(),
        "payload": base_turn | {"turn_id": "recovery"},
    }
    failure = {
        "type": "event_msg",
        "timestamp": (NOW + timedelta(seconds=2)).isoformat(),
        "payload": base_turn | {"turn_id": "new-failure", "error": {"codex_error_info": "unauthorized"}},
    }
    clock.now.return_value += stalls.MIN_SAMPLE_GAP
    remains_unrecovered = first_outage + json.dumps(failure) + "\n"
    log.write_text(first_outage + json.dumps(recovery) + "\n" + json.dumps(failure) + "\n")
    read = team.read_window_decisions
    initial_count = read.call_count

    def final_window(*args):
        if read.call_count == initial_count + 2:
            log.write_text(remains_unrecovered)
        return window

    read.side_effect = final_window
    worker.tick(None)
    send.assert_called_once()
    assert stalls.lease_state(worker.path, root)["advisories"][SID] == old_advisory


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_final_registration_read_must_still_show_unique_codex(running, monkeypatch):
    worker, _, member, _, _, _, send, _ = running
    registration = write_codex_auth_failure(member)
    lookup = stalls.registrations
    lookup_count = 0

    def join_during_final_lookup(*args, **kwargs):
        nonlocal lookup_count
        lookup_count += 1
        if lookup_count == 2:
            other = member.parent / SECOND_CODEX
            other.mkdir()
            team.save(other / "registration.json", registration | {"session": SECOND_CODEX})
            (other / "enabled").touch()
        return lookup(*args, **kwargs)

    monkeypatch.setattr(stalls, "registrations", join_during_final_lookup)
    worker.tick(None)
    send.assert_not_called()


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_unreadable_launch_directory_is_not_evidence_of_absence(running):
    worker, _, member, _, _, _, send, _ = running
    write_codex_auth_failure(member)
    startup = worker.roster / "startup"
    startup.chmod(0)
    try:
        with pytest.raises(PermissionError):
            list(startup.iterdir())
        worker.tick(None)
        send.assert_not_called()
    finally:
        startup.chmod(0o700)


@pytest.mark.parametrize("running", ["codex"], indirect=True)
@pytest.mark.parametrize("earlier_receipt", [False, True])
def test_status_command_keeps_original_hostless_handoff_owner(running, monkeypatch, capsys, earlier_receipt):
    from plannotator_workstreams import workspace

    worker, root, member, journal, window, clock, _, _ = running
    launch = worker.roster / "startup" / "test.json"
    receipt = json.loads(launch.read_text())
    if earlier_receipt:
        earlier_member = receipt["hosts"]["codex"] | {"resumed_session": SECOND_CODEX, "prior_sessions": [SECOND_CODEX]}
        team.save(
            launch.with_name("old.json"),
            receipt
            | {
                "attempt_id": "old",
                "started_at": "2026-11-30T08:00:00Z",
                "hosts": {"codex": earlier_member},
            },
        )
    else:
        receipt["hosts"]["codex"]["prior_sessions"].append(SECOND_CODEX)
        team.save(launch, receipt)
        (member.parent / SECOND_CODEX).mkdir()
    messages = [
        event(
            SOURCE,
            "2026-11-30T09:00:00Z",
            body="Handoff: prior accept Original assignment",
            author={"kind": "agent", "session": SECOND_CODEX},
        ),
        event(
            "msg_new",
            "2026-11-30T10:30:00Z",
            body="Handoff: prior accept Later assignment",
            author={"kind": "agent", "host": "codex", "session": SID},
        ),
    ]
    replace_fixture_posts(window, journal, (member,), messages)
    monkeypatch.setattr(workspace, "resolve_status_target", lambda *_: (THREAD, root))
    monkeypatch.setattr(workspace.subprocess, "check_output", lambda *args, **kwargs: str(root))
    monkeypatch.setattr(workspace, "status_appends", lambda *_: (messages, None, None, {}))
    assert workstream_health.stall_evidence(window, clock.now())["source"] == SOURCE
    workspace.status_command(THREAD, as_json=True)
    status = json.loads(capsys.readouterr().out)
    assert status["handoffs"][0]["owner"] == {"host": "codex", "session": SECOND_CODEX}


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_unreadable_prior_registration_is_not_proof_delivery_is_disabled(running):
    worker, _, member, _, _, _, send, _ = running
    registration = write_codex_auth_failure(member)
    old = member.parent / SECOND_CODEX
    old.mkdir()
    team.save(old / "registration.json", registration | {"session": SECOND_CODEX})
    (old / "enabled").touch()
    launch = worker.roster / "startup" / "test.json"
    receipt = json.loads(launch.read_text())
    receipt["hosts"]["codex"]["prior_sessions"].append(SECOND_CODEX)
    team.save(launch, receipt)
    old.chmod(0)
    try:
        with pytest.raises(PermissionError):
            (old / "enabled").stat()
        worker.tick(None)
        send.assert_not_called()
    finally:
        old.chmod(0o700)


@pytest.mark.parametrize("running", ["codex"], indirect=True)
def test_unreadable_other_host_does_not_mask_current_codex_auth(running):
    worker, _, member, _, _, _, send, _ = running
    write_codex_auth_failure(member)
    other = worker.roster / "agy"
    other.mkdir()
    other.chmod(0)
    try:
        with pytest.raises(PermissionError):
            list(other.iterdir())
        worker.tick(None)
        send.assert_called_once()
        assert "Sign in again in Codex" in send.call_args.args[0]["body"]
    finally:
        other.chmod(0o700)
