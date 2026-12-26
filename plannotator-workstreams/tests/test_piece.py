import json
import os
import pty
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from plannotator_workstreams import pieces, team
from plannotator_workstreams.handoffs import Owner

THREAD = "msg_root"
CAPTURE = "msg_capture"
DRIVER = "msg_driver"
TOPIC = f"{CAPTURE}/T1"
CODEX = Owner("codex", "00000000-0000-0000-0000-000000000001")
CLAUDE = Owner("claude", "00000000-0000-0000-0000-000000000002")
AGY = Owner("agy", "00000000-0000-0000-0000-000000000003")
DSH = Owner("dsh", "session-00000000-0000-0000-0000-000000000005")
OTHER_CLAUDE = Owner("claude", "00000000-0000-0000-0000-000000000004")

CLI = [sys.executable, "-B", str(Path(__file__).resolve())]
CLI_TIMEOUT = 90
INPUT_TIMEOUT = 15

TRANSPORT = """
import fcntl, json, os, sys

mode = os.environ.get('TEST_MODE', '')
if mode == 'early-exit':
    sys.exit(29)
payload = json.load(sys.stdin)
host, session = sys.argv[sys.argv.index('--session') + 1].split(':', 1)
assert host in ('codex', 'claude-code', 'antigravity', 'dsh')
key = payload['idempotency_key']
kind = 'wake' if key.endswith('/wake') else 'piece'
with open(os.environ['TEST_JOURNAL'], 'a+') as journal:
    fcntl.flock(journal, fcntl.LOCK_EX)
    journal.seek(0)
    events = [json.loads(line) for line in journal]
    records = [event['record'] for event in events]
    with open(os.environ['TEST_CALLS'], 'a') as calls:
        calls.write(json.dumps([session, key]) + '\\n')
    source = next((record['id'] for record in records
                   if record.get('idempotency_key') == key and record['author'].get('session') == session), None)
    if source is None:
        seq = events[-1]['seq'] + 1
        source = f'msg_seq{seq}'
        record = {'id': source, 'thread_id': payload['reply_to'], 'body': payload['body'],
                  'author': {'kind': 'agent', 'host': host, 'session': session}, 'idempotency_key': key}
        if mode != f'silent-{kind}':
            journal.write(json.dumps({'seq': seq, 'kind': 'message', 'record': record}) + '\\n')
        if mode == f'partial-{kind}':
            journal.write('{"seq":')
    if mode == f'lost-{kind}':
        sys.exit(1)
    if mode == 'wrong-thread':
        print(json.dumps({'thread_id': 'msg_other', 'message_id': source}))
        sys.exit(0)
    receipt = 'msg_wrong' if mode == f'wrong-{kind}' else source
    print(json.dumps({'thread_id': payload['reply_to'], 'message_id': receipt}))
"""


def run_fake_transport(command, **kwargs):
    # Allow the fake Inbox process more time to start when test workers share a machine.
    return subprocess.run(command, **(kwargs | {"timeout": 30}))


FAKE_SUBPROCESS = SimpleNamespace(run=run_fake_transport, SubprocessError=subprocess.SubprocessError)


@dataclass
class Stream:
    path: Path
    journal: Path
    calls: Path

    def append(self, mid, body, owner=CODEX, *, thread=THREAD, key=None, host=None):
        record = {
            "id": mid,
            "thread_id": thread,
            "body": body,
            "author": {"kind": "agent", "session": owner.session, "host": host or owner.host},
            "idempotency_key": key,
        }
        seq = len(self.journal.read_text().splitlines()) + 1
        with self.journal.open("a") as journal:
            journal.write(json.dumps({"seq": seq, "kind": "message", "record": record}) + "\n")

    def member(self, owner):
        return self.path / "plannotator-workstreams" / THREAD / owner.host / owner.session

    def launch(self, owner, *, session=None, summary=None, mode="", topic=TOPIC, round_id=DRIVER, project=None):
        command = [
            *CLI,
            "piece",
            THREAD,
            "--host",
            owner.host,
            "--session",
            session or owner.session,
            "--topic",
            topic,
            "--round",
            round_id,
            "--frozen",
            str(self.path / f"{owner.host}.raw"),
            "--json",
        ]
        if project is not None:
            command += ["--project", str(project)]
        with tempfile.TemporaryFile(mode="w+") as body:
            body.write(summary or f"Private independent summary from {owner.host}")
            body.seek(0)
            return subprocess.Popen(
                command,
                env=os.environ | {team.HOSTS[owner.host]: owner.session, "TEST_MODE": mode},
                stdin=body,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self.path,
                text=True,
            )


def driver_body(contributors=(CODEX, CLAUDE), synthesis=AGY, topic=TOPIC):
    roster = ", ".join(f"{peer.host}/{peer.session}" for peer in contributors)
    return f"Topic: {topic}\nPiece round: {roster}\nSynthesis: {synthesis.host}/{synthesis.session}\n\nDriver: Need."


def result(proc, expected=0):
    stdout, stderr = proc.communicate(timeout=CLI_TIMEOUT)
    assert proc.returncode == expected, (stdout, stderr)
    return json.loads(stdout) if stdout else stderr


def wait_with_open_stdin(proc):
    try:
        return proc.wait(timeout=INPUT_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        raise


@pytest.fixture
def stream(tmp_path, monkeypatch):
    journal = tmp_path / "messages.jsonl"
    journal.touch()
    calls = tmp_path / "calls.jsonl"
    calls.touch()
    stream = Stream(tmp_path, journal, calls)
    for owner in (CODEX, CLAUDE, AGY, OTHER_CLAUDE, DSH):
        member = stream.member(owner)
        member.mkdir(parents=True)
        (member / "registration.json").write_text(
            json.dumps(
                dict(host=owner.host, session=owner.session, thread=THREAD, project=str(tmp_path), journal=str(journal))
            )
        )
        (tmp_path / f"{owner.host}.raw").write_bytes(f"Raw return from {owner.host}\r\n".encode())
    fake = tmp_path / "plannotator"
    fake.write_text(f"#!{sys.executable}\n" + TRANSPORT)
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("TEST_JOURNAL", str(journal))
    monkeypatch.setenv("TEST_CALLS", str(calls))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(pieces, "subprocess", FAKE_SUBPROCESS)
    stream.append(THREAD, "Root")
    stream.append(CAPTURE, "T1: Choose — Consider alternatives → EXPLORE")
    return stream


def test_dsh_round_requires_the_bound_root_even_with_explicit_session(stream, monkeypatch):
    stream.append(DRIVER, driver_body(contributors=(CODEX, DSH), synthesis=DSH))
    assert result(stream.launch(CODEX))["missing"] == ["dsh"]
    monkeypatch.setenv("WORKSTREAM_DSH_THREAD", THREAD)
    monkeypatch.setenv("DSH_WORKSTREAM_ROOT", "another-root")
    assert "root DSH" in result(stream.launch(DSH), expected=1)
    assert not (stream.member(DSH) / "pieces").exists()
    monkeypatch.setenv("DSH_WORKSTREAM_ROOT", DSH.session)
    assert result(stream.launch(DSH)) == {"status": "ready", "piece": "msg_seq5", "missing": [], "synthesis": "dsh"}


def test_raw_return_is_persisted_before_any_journal_decode(stream, monkeypatch):
    stream.append(DRIVER, driver_body())
    raw = stream.path / "codex.raw"
    member = stream.member(CODEX)
    saved = member / "pieces" / f"{DRIVER}.raw"
    args = SimpleNamespace(topic=TOPIC, round=DRIVER, frozen=raw, project=None, thread=THREAD)
    original = team.journal_messages
    checked = []

    def guarded_journal(*args, **kwargs):
        assert saved.read_bytes() == raw.read_bytes()
        checked.append(True)
        return original(*args, **kwargs)

    monkeypatch.setenv(team.HOSTS[CODEX.host], CODEX.session)
    monkeypatch.setattr(team, "journal_messages", guarded_journal)
    with pytest.raises(FileNotFoundError):
        pieces.post_piece(SimpleNamespace(**(vars(args) | {"frozen": raw.with_name("missing")})), member, CODEX, "Own")
    assert not saved.exists() and not checked
    assert pieces.post_piece(args, member, CODEX, "Own")["status"] == "waiting"
    assert checked == [True, True]

    raw.write_bytes(b"Changed return")
    with pytest.raises(ValueError, match="different frozen return"):
        pieces.post_piece(args, member, CODEX, "Own")
    assert checked == [True, True]


def test_piece_cli_rejects_missing_input_and_accepts_a_summary_file(stream):
    stream.append(DRIVER, driver_body())
    command = [
        *CLI,
        "piece",
        THREAD,
        "--host",
        "codex",
        "--topic",
        TOPIC,
        "--round",
        DRIVER,
        "--frozen",
        str(stream.path / "codex.raw"),
        "--json",
    ]
    env = os.environ | {team.HOSTS["codex"]: CODEX.session}
    for unclosed in (b"", b" \n", b"A complete line without EOF.\n"):
        with subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=stream.path
        ) as unused_pipe:
            # A tool shell may leave the write end open even after supplying partial input.
            unused_pipe.stdin.write(unclosed)
            unused_pipe.stdin.flush()
            assert wait_with_open_stdin(unused_pipe) == 2
            assert b"--body-file" in unused_pipe.stderr.read()
    master, terminal = pty.openpty()
    try:
        tty = subprocess.run(
            command, stdin=terminal, capture_output=True, env=env, cwd=stream.path, timeout=INPUT_TIMEOUT
        )
        assert tty.returncode == 2 and b"--body-file" in tty.stderr
    finally:
        os.close(master)
        os.close(terminal)
    empty = subprocess.run(command, input=b"", capture_output=True, env=env, cwd=stream.path, timeout=INPUT_TIMEOUT)
    assert empty.returncode == 2 and b"--body-file" in empty.stderr
    with subprocess.Popen(
        [*command, "--session", CLAUDE.session],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=stream.path,
    ) as wrong_owner:
        assert wait_with_open_stdin(wrong_owner) == 1
        assert b"native session" in wrong_owner.stderr.read()
    assert not stream.calls.read_text()

    summary = stream.path / "summary.md"
    summary.write_bytes(b"Summary passed by file.\r\nSecond line.")
    posted = subprocess.run(
        [*command, "--body-file", str(summary)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=env,
        cwd=stream.path,
        timeout=CLI_TIMEOUT,
    )
    assert posted.returncode == 0, posted.stderr
    assert json.loads(posted.stdout)["missing"] == ["claude"]
    assert "Summary passed by file." in stream.journal.read_text()
    retried = subprocess.run(
        command, input=summary.read_bytes(), capture_output=True, env=env, cwd=stream.path, timeout=CLI_TIMEOUT
    )
    assert retried.returncode == 0, retried.stderr
    assert json.loads(retried.stdout) == json.loads(posted.stdout)
    assert len(stream.calls.read_text().splitlines()) == 1


def test_pending_piece_round_discloses_only_missing_hosts_and_verified_timing(stream):
    stream.append(DRIVER, driver_body(contributors=(CODEX, CLAUDE, AGY)))
    result(stream.launch(CODEX))
    result(stream.launch(AGY))
    posts = [record for _, record in team.journal_messages(stream.journal, THREAD)]
    posts[2]["created_at"] = "2026-12-04T16:09:22Z"
    posts[3]["created_at"] = "2026-12-04T16:17:33Z"
    posts[4]["created_at"] = "2026-12-04T16:19:27Z"
    now = datetime(2026, 12, 4, 18, 19, 22, tzinfo=UTC)
    owners = {owner.session: owner for owner in (CODEX, CLAUDE, AGY)}

    def pending(messages):
        return pieces.pending_piece_rounds(messages, team.decision_entries({"messages": messages}), owners, now)

    assert pending(posts) == [
        {
            "source": DRIVER,
            "topic": TOPIC,
            "missing": ["claude"],
            "age_seconds": 7800,
            "progress_at": "2026-12-04T16:19:27+00:00",
        }
    ]
    assert pending([*posts, posts[2] | {"id": "msg_redo", "created_at": "2026-12-04T18:00:00Z"}])[0]["missing"] == [
        "agy",
        "claude",
        "codex",
    ]
    assert pending([*posts, posts[2] | {"id": "msg_close", "body": f"Resolves: {TOPIC}\nclosed: Done."}]) == []
    assert pending([*posts[:4], posts[4] | {"author": posts[3]["author"]}]) == []


def test_quiet_piece_then_exact_addressed_wake_and_idempotent_retries(stream):
    stream.append(DRIVER, driver_body())
    initial = result(stream.launch(CODEX))
    assert initial == {"status": "waiting", "piece": "msg_seq4", "missing": ["claude"]}
    same = result(stream.launch(CODEX))
    assert same == initial
    assert "different summary" in result(stream.launch(CODEX, summary="Changed"), expected=1)

    ready = result(stream.launch(CLAUDE))
    assert ready == {"status": "woken", "piece": "msg_seq5", "missing": [], "wake": "msg_seq6"}
    assert result(stream.launch(CLAUDE)) == ready
    assert result(stream.launch(CODEX))["wake"] == ready["wake"]
    records = [record for _, record in team.journal_messages(stream.journal, THREAD)]
    for record, owner in zip(records[3:5], (CODEX, CLAUDE), strict=True):
        assert record["body"].startswith(f"**{owner.host}:** Topic: {TOPIC}\nPiece: {DRIVER}\nFrozen return: ")
        assert record["body"].endswith(f"Private independent summary from {owner.host}")
    assert records[5]["body"] == f"To: agy\n**claude:** Topic: {TOPIC}\nPieces ready: {DRIVER}"
    stream.append("msg_closed", f"Resolves: {TOPIC}\nclosed: No more work")
    assert result(stream.launch(CLAUDE)) == ready
    assert len(stream.calls.read_text().splitlines()) == 3


def test_piece_warns_on_malformed_delegation_and_pins_canonical_records(stream):
    stream.append(DRIVER, driver_body())
    raw = stream.path / "codex.raw"
    summary = (
        "Delegation: leaf=Deep model=gpt-6.3-astra effort=high; reason=Check the proposal.\n"
        "Delegation: leaf=Deep model=gpt-6.2-sol effort=high route-table=2026-12-03; reason=Recheck history.\n"
        "Delegation: leaf=Deep model=opus effort=default child=private-root/private-agent; reason=Check references.\n"
        "Shipped: This piece mentions a result.\n"
        "```text\nDelegation: leaf=Deep model=gpt-6.2-sol effort=high; reason=Example.\nDelegation: Example.\n```\n"
        ":::question\nDelegation: Example.\n:::\n> Delegation: Example.\n    Delegation: Example."
    )
    proc = stream.launch(CODEX, summary=summary)
    stdout, stderr = proc.communicate(timeout=CLI_TIMEOUT)
    assert proc.returncode == 0, stderr
    assert stderr.splitlines() == [
        "workstream-thread piece: Put the native child ID without slashes in the Delegation child= field.",
        "workstream-thread piece: Set the Delegation effort= to one of "
        "none, minimal, low, medium, high, xhigh, max, ultra.",
    ]
    first = json.loads(stdout)
    assert result(stream.launch(CODEX, summary=summary)) == first
    folder = stream.member(CODEX) / "pieces"
    assert (folder / f"{DRIVER}.raw").read_bytes() == raw.read_bytes()
    body = list(team.journal_messages(stream.journal, THREAD))[-1][1]["body"]
    expected = summary.replace("high; reason=Check", f"high route-table={team.TABLE_PIN}; reason=Check", 1)
    assert body.endswith(expected)
    assert json.loads((folder / f"{DRIVER}.json").read_text()) == body
    assert len(stream.calls.read_text().splitlines()) == 1


@pytest.mark.parametrize("stored_pin", ["", " route-table=2026-11-30", " route-table=2026-12-03"])
def test_piece_retry_preserves_pending_summary_from_earlier_installs(stream, stored_pin):
    stream.append(DRIVER, driver_body())
    summary = "Delegation: leaf=Deep model=gpt-6.2-sol effort=high; reason=Check the proposal."
    folder = stream.member(CODEX) / "pieces"
    assert result(stream.launch(CODEX, summary=summary, mode="early-exit"), expected=2)["status"] == "unknown"
    intent = folder / f"{DRIVER}.json"
    old_body = json.loads(intent.read_text()).replace(f" route-table={team.TABLE_PIN}", stored_pin, 1)
    intent.write_text(json.dumps(old_body))

    assert result(stream.launch(CODEX, summary=summary))["status"] == "waiting"
    assert list(team.journal_messages(stream.journal, THREAD))[-1][1]["body"] == old_body
    assert json.loads(intent.read_text()) == old_body


def test_piece_recovers_when_transport_exits_before_reading(stream):
    stream.append(DRIVER, driver_body())
    summary = "x" * (1024 * 1024)
    unknown = result(stream.launch(CODEX, summary=summary, mode="early-exit"), expected=2)
    assert unknown == {
        "status": "unknown",
        "reason": "Inbox did not confirm the append. Retry with the same frozen return and summary.",
    }
    assert stream.calls.read_text() == ""
    assert result(stream.launch(CODEX, summary=summary))["status"] == "waiting"


def test_synthesis_owner_last_proceeds_directly(stream):
    stream.append(DRIVER, driver_body((CODEX, AGY)))
    assert result(stream.launch(CODEX))["missing"] == ["agy"]
    assert result(stream.launch(AGY)) == {"status": "ready", "piece": "msg_seq5", "missing": [], "synthesis": "agy"}
    assert result(stream.launch(CODEX))["status"] == "ready"
    stream.append("msg_closed", f"Resolves: {TOPIC}\nclosed: No more work")
    assert "not active tracked work" in result(stream.launch(AGY), expected=1)
    assert len(stream.calls.read_text().splitlines()) == 2


def test_synthesis_owner_cannot_supply_the_wake_receipt(stream):
    stream.append(DRIVER, driver_body((CODEX, AGY)))
    assert result(stream.launch(CODEX))["status"] == "waiting"
    assert result(stream.launch(AGY))["status"] == "ready"
    stream.append(
        "msg_selfWake",
        f"To: agy\n**agy:** Topic: {TOPIC}\nPieces ready: {DRIVER}",
        AGY,
        key=f"workstream-piece/{DRIVER}/wake",
    )
    assert "Invalid or conflicting synthesis wake receipt" in result(stream.launch(CODEX), expected=1)


def test_piece_receipts_require_exact_topic_and_round_headers(stream):
    stream.append(DRIVER, driver_body())
    stream.append(
        "msg_wrongTopic",
        f"**claude:** Topic: {CAPTURE}/T2\nPiece: {DRIVER}\nFrozen return: `/x` (SHA-256 {'f' * 64})\n\nSummary",
        CLAUDE,
        key=f"workstream-piece/{DRIVER}/{CLAUDE.session}",
    )
    assert "Invalid or conflicting frozen piece receipt" in result(stream.launch(CODEX), expected=1)
    assert not stream.calls.read_text()


def test_exact_native_sessions_cannot_be_replaced_by_host_or_label(stream):
    stream.append(DRIVER, driver_body())
    assert "native session" in result(stream.launch(OTHER_CLAUDE, session=CLAUDE.session), expected=1)
    assert "outside the Driver" in result(stream.launch(OTHER_CLAUDE), expected=1)
    stream.append(
        "msg_wrong",
        f"**claude:** Topic: {TOPIC}\nPiece: {DRIVER}\nFrozen return: `/x` (SHA-256 {'f' * 64})\n\nSpoofed",
        OTHER_CLAUDE,
        key=f"workstream-piece/{DRIVER}/{CLAUDE.session}",
    )
    assert "conflicting frozen piece" in result(stream.launch(CODEX), expected=1)
    assert not stream.calls.read_text()


@pytest.mark.parametrize(
    "case", ["thread", "slot", "another-project", "unregistered-driver", "duplicate-host", "synthesis-project"]
)
def test_incorrect_scope_cannot_send_piece(stream, case):
    if case == "thread":
        stream.append(DRIVER, driver_body(), thread="msg_another")
        opts = {}
    elif case == "slot":
        stream.append(DRIVER, driver_body(topic=f"{CAPTURE}/T2"))
        opts = {"topic": f"{CAPTURE}/T2"}
    elif case == "another-project":
        stream.append(DRIVER, driver_body())
        opts = {"project": stream.path.parent}
    elif case == "duplicate-host":
        stream.append(DRIVER, driver_body((CODEX, CLAUDE, OTHER_CLAUDE)))
        opts = {}
    elif case == "synthesis-project":
        registration = stream.member(AGY) / "registration.json"
        record = json.loads(registration.read_text())
        registration.write_text(json.dumps(record | {"project": str(stream.path.parent)}))
        stream.append(DRIVER, driver_body())
        opts = {}
    else:
        stream.append(DRIVER, driver_body(), CODEX, host="claude")
        opts = {}
    result(stream.launch(CODEX, **opts), expected=1)
    assert not stream.calls.read_text()


def test_driver_revision_and_stale_pieces_cannot_redirect_wake(stream):
    stream.append(DRIVER, driver_body())
    stream.append(DRIVER, driver_body((CODEX, CLAUDE), synthesis=CODEX))
    stream.append("msg_oldPiece", "Old piece", CLAUDE, key=f"workstream-piece/msg_old/{CLAUDE.session}")
    assert result(stream.launch(CODEX))["missing"] == ["claude"]
    assert result(stream.launch(CLAUDE))["status"] == "woken"
    assert "To: agy" in stream.journal.read_text().splitlines()[-1]


def test_driver_requires_an_earlier_capture(stream):
    capture = "msg_lateCapture"
    topic = f"{capture}/T1"
    stream.append(DRIVER, driver_body(topic=topic))
    stream.append(capture, "T1: Choose — Consider alternatives → EXPLORE")
    assert "capture and Driver must appear in order" in result(stream.launch(CODEX, topic=topic), expected=1)
    assert not stream.calls.read_text()


def test_same_message_capture_and_driver_supports_local_topic_and_pending_rounds(stream):
    combined = "msg_combinedDriver"
    topic = f"{combined}/T1"
    body = (
        f"Topic: T1\n"
        f"Piece round: codex/{CODEX.session}, claude/{CLAUDE.session}\n"
        f"Synthesis: agy/{AGY.session}\n\n"
        "T1: Choose — Consider alternatives → EXPLORE\n"
        "Driver: Pick one path."
    )
    stream.append(combined, body)
    messages = [record for _, record in team.journal_messages(stream.journal, THREAD, strict=True)]
    messages[-1]["created_at"] = "2026-12-17T22:00:00Z"
    entries = team.decision_entries({"messages": [m | {"questions": None} for m in messages]})
    registered = {owner.session: owner for owner in (CODEX, CLAUDE, AGY)}
    pending = pieces.pending_piece_rounds(messages, entries, registered, datetime(2026, 12, 17, 23, 0, tzinfo=UTC))
    assert len(pending) == 1
    assert pending[0]["source"] == combined
    assert pending[0]["topic"] == topic
    assert pending[0]["missing"] == ["claude", "codex"]

    # Counterexample: local Topic: T2 not captured in the same message must still fail.
    bad = "msg_badCombined"
    stream.append(
        bad,
        f"Topic: T2\nPiece round: codex/{CODEX.session}\nSynthesis: agy/{AGY.session}\n\n"
        "T1: Choose — Consider alternatives → EXPLORE\nDriver: Pick one path.",
    )
    assert "no matching first-append capture" in result(
        stream.launch(CODEX, topic=f"{bad}/T2", round_id=bad), expected=1
    )

    assert result(stream.launch(CODEX, topic=topic, round_id=combined))["status"] == "waiting"
    assert result(stream.launch(CLAUDE, topic=topic, round_id=combined))["status"] == "woken"


@pytest.mark.parametrize("fault", ["wrong topic", "duplicate roster"])
def test_driver_requires_the_exact_topic_and_one_roster(stream, fault):
    if fault == "wrong topic":
        driver = driver_body(topic="msg_other/T1")
    else:
        topic, roster, remainder = driver_body().split("\n", 2)
        driver = "\n".join((topic, roster, roster, remainder))
    stream.append(DRIVER, driver)
    assert "requires a registered Driver with leading Topic" in result(stream.launch(CODEX), expected=1)
    assert not stream.calls.read_text()


@pytest.mark.parametrize("process", ["NOTE", "ANSWER"])
def test_untracked_captures_cannot_send_pieces(stream, process):
    topic = "msg_untracked/T1"
    stream.append("msg_untracked", f"T1: Choice — Track this → {process}")
    stream.append(DRIVER, driver_body(topic=topic))
    assert "not active tracked work" in result(stream.launch(CODEX, topic=topic), expected=1)
    assert not stream.calls.read_text()


def test_first_append_decision_blocks_new_piece_until_reopened(stream):
    stream.append(DRIVER, driver_body())
    stream.append("msg_decision", f"Resolves: {TOPIC}\ndecision: Go ahead")
    stream.append("msg_decision", "Edited decision away")
    assert "not active tracked work" in result(stream.launch(CODEX), expected=1)
    assert not stream.calls.read_text()
    stream.append("msg_reopened", f"Topic: {TOPIC}\nreopened: Revisit the alternatives")
    assert result(stream.launch(CODEX))["status"] == "waiting"


def test_closure_between_piece_readback_and_wake_prevents_wake(stream, monkeypatch):
    stream.append(DRIVER, driver_body())
    assert result(stream.launch(CODEX))["status"] == "waiting"
    read = pieces.first_messages

    def close_after_last_piece(*args):
        first = read(*args)
        if "msg_seq5" in first and "msg_closed" not in first:
            stream.append("msg_closed", f"Resolves: {TOPIC}\nclosed: No more work")
        return first

    args = SimpleNamespace(topic=TOPIC, round=DRIVER, frozen=stream.path / "claude.raw", project=None, thread=THREAD)
    monkeypatch.setenv(team.HOSTS[CLAUDE.host], CLAUDE.session)
    monkeypatch.setattr(pieces, "first_messages", close_after_last_piece)
    with pytest.raises(ValueError, match="not active tracked work"):
        pieces.post_piece(args, stream.member(CLAUDE), CLAUDE, "Private independent summary from claude")
    assert "not active tracked work" in result(stream.launch(CLAUDE), expected=1)
    assert len(stream.calls.read_text().splitlines()) == 2


def test_disappearing_piece_between_readback_and_wake_prevents_wake(stream, monkeypatch):
    stream.append(DRIVER, driver_body())
    codex_piece = result(stream.launch(CODEX))["piece"]
    read = pieces.first_messages
    read_last_piece = False

    def journal_after_rotation(*args):
        nonlocal read_last_piece
        first = read(*args)
        if read_last_piece:
            first.pop(codex_piece, None)
        read_last_piece |= "msg_seq5" in first
        return first

    args = SimpleNamespace(topic=TOPIC, round=DRIVER, frozen=stream.path / "claude.raw", project=None, thread=THREAD)
    monkeypatch.setenv(team.HOSTS[CLAUDE.host], CLAUDE.session)
    monkeypatch.setattr(pieces, "first_messages", journal_after_rotation)
    with pytest.raises(ValueError, match="Previously confirmed pieces changed"):
        pieces.post_piece(args, stream.member(CLAUDE), CLAUDE, "Private independent summary from claude")
    assert len(stream.calls.read_text().splitlines()) == 2


def test_driver_allows_standard_leading_headers_in_any_order(stream):
    topic, roster, synthesis, body = driver_body().split("\n", 3)
    driver = "\n".join(
        (
            "To: claude",
            f"**codex:** {synthesis} \t",
            "Applies: msg_answer",
            topic + " ",
            roster + "  ",
            "Asks: claude (Read)",
            body,
        )
    )
    assert team.post_lint(driver) == []
    assert team.record_headers(driver)[0]["applies"] == ["msg_answer"]
    stream.append(DRIVER, driver)
    assert result(stream.launch(CODEX))["status"] == "waiting"


def test_attachment_only_driver_has_clear_error(stream):
    stream.append(DRIVER, None)
    assert "Driver with a text body" in result(stream.launch(CODEX), expected=1)
    assert not stream.calls.read_text()


@pytest.mark.parametrize("project", [None, {}, "", "missing"])
def test_malformed_unrelated_project_registration_does_not_block_piece(stream, project):
    path = stream.member(OTHER_CLAUDE) / "registration.json"
    record = json.loads(path.read_text())
    if project is None:
        del record["project"]
    else:
        record["project"] = project
    path.write_text(json.dumps(record))
    stream.append(DRIVER, driver_body())
    assert result(stream.launch(CODEX))["status"] == "waiting"


def test_concurrent_processes_post_once_and_wake_once(stream):
    stream.append(DRIVER, driver_body())
    processes = [stream.launch(owner) for owner in (CODEX, CLAUDE, CLAUDE, CODEX)]
    results = [result(proc) for proc in processes]
    assert sum(item["status"] == "woken" for item in results) >= 2
    assert len({item["piece"] for item in results}) == 2
    assert len({item["wake"] for item in results if "wake" in item}) == 1
    assert len(stream.calls.read_text().splitlines()) == 3


def test_missing_piece_readback_and_lost_wake_receipt_can_be_retried(stream):
    stream.append(DRIVER, driver_body())
    assert "disagrees with the journal" in result(stream.launch(CODEX, mode="silent-piece"), expected=2)["reason"]
    assert result(stream.launch(CODEX))["status"] == "waiting"
    assert result(stream.launch(CLAUDE, mode="lost-wake"), expected=2)["status"] == "unknown"
    assert result(stream.launch(CODEX))["wake"] == "msg_seq6"
    assert result(stream.launch(CLAUDE))["wake"] == "msg_seq6"
    calls = [json.loads(line) for line in stream.calls.read_text().splitlines()]
    assert [call for call in calls if call[1].endswith("/wake")] == [
        [CLAUDE.session, f"workstream-piece/{DRIVER}/wake"]
    ]


def test_unconfirmed_wake_is_retried_only_under_same_native_session(stream):
    stream.append(DRIVER, driver_body())
    assert result(stream.launch(CODEX))["status"] == "waiting"
    assert result(stream.launch(CLAUDE, mode="silent-wake"), expected=2)["status"] == "unknown"
    assert "recorded claude session" in result(stream.launch(CODEX), expected=2)["reason"]
    assert result(stream.launch(CLAUDE))["status"] == "woken"
    calls = [json.loads(line) for line in stream.calls.read_text().splitlines()]
    assert [session for session, key in calls if key.endswith("/wake")] == [CLAUDE.session, CLAUDE.session]


def test_wrong_native_receipt_does_not_confirm_piece_even_if_append_succeeded(stream):
    stream.append(DRIVER, driver_body())
    uncertain = result(stream.launch(CODEX, mode="wrong-piece"), expected=2)
    assert "disagrees with the journal" in uncertain["reason"]
    assert result(stream.launch(CODEX))["piece"] == "msg_seq4"
    assert len(stream.calls.read_text().splitlines()) == 1


def test_receipt_for_another_thread_does_not_confirm_piece(stream):
    stream.append(DRIVER, driver_body())
    uncertain = result(stream.launch(CODEX, mode="wrong-thread"), expected=2)
    assert uncertain == {
        "status": "unknown",
        "reason": "Inbox did not confirm the append. Retry with the same frozen return and summary.",
    }
    assert result(stream.launch(CODEX))["piece"] == "msg_seq4"
    assert len(stream.calls.read_text().splitlines()) == 1


def test_wrong_native_receipt_does_not_confirm_wake_even_if_append_succeeded(stream):
    stream.append(DRIVER, driver_body())
    assert result(stream.launch(CODEX))["status"] == "waiting"
    uncertain = result(stream.launch(CLAUDE, mode="wrong-wake"), expected=2)
    assert "Wake receipt disagrees with the journal" in uncertain["reason"]
    assert result(stream.launch(CLAUDE))["wake"] == "msg_seq6"
    assert len(stream.calls.read_text().splitlines()) == 3


@pytest.mark.parametrize("kind", ["piece", "wake"])
def test_torn_journal_after_send_is_unknown_until_the_journal_can_be_read(stream, kind):
    stream.append(DRIVER, driver_body())
    if kind == "wake":
        assert result(stream.launch(CODEX))["status"] == "waiting"
    owner = CODEX if kind == "piece" else CLAUDE
    assert result(stream.launch(owner, mode=f"partial-{kind}"), expected=2)["status"] == "unknown"
    assert "Incomplete Inbox journal append" in result(stream.launch(owner), expected=1)
    prefix, _, tail = stream.journal.read_bytes().rpartition(b"\n")
    assert tail == b'{"seq":'
    stream.journal.write_bytes(prefix + b"\n")
    expected = "waiting" if kind == "piece" else "woken"
    assert result(stream.launch(owner))["status"] == expected
    assert len(stream.calls.read_text().splitlines()) == (1 if kind == "piece" else 3)


@pytest.mark.parametrize("label", ["piece", "wake", "wake readiness"])
@pytest.mark.parametrize("fault", ["journal", "receipt"])
def test_readback_errors_after_send_are_unknown_and_retryable(stream, monkeypatch, capsys, label, fault):
    stream.append(DRIVER, driver_body())
    owner = CODEX if label == "piece" else CLAUDE
    if owner == CLAUDE:
        assert result(stream.launch(CODEX))["status"] == "waiting"

    checks = 0
    expected_calls = {"piece": 1, "wake": 3, "wake readiness": 2}[label]
    expected_read = 2 if label == "wake readiness" else 1

    def at_readback():
        nonlocal checks
        calls = stream.calls.read_text().splitlines()
        if len(calls) == expected_calls:
            checks += 1
        return checks == expected_read

    read = pieces.first_messages
    verify = pieces.receipts

    def journal_failure(*args):
        if at_readback():
            raise OSError("Transient journal I/O")
        return read(*args)

    def invalid_receipt(first, *args):
        if at_readback():
            source = next(reversed(first))
            seq, record = first[source]
            first = first | {source: (seq, record | {"body": None})}
        return verify(first, *args)

    summary = f"Private independent summary from {owner.host}"
    args = SimpleNamespace(
        topic=TOPIC, round=DRIVER, frozen=stream.path / f"{owner.host}.raw", project=None, thread=THREAD, json=True
    )
    args.body_file = stream.path / "summary.md"
    args.body_file.write_text(summary)
    with monkeypatch.context() as patched:
        patched.setenv(team.HOSTS[owner.host], owner.session)
        if fault == "journal":
            patched.setattr(pieces, "first_messages", journal_failure)
        else:
            patched.setattr(pieces, "receipts", invalid_receipt)
        assert pieces.piece_command(args, stream.member(owner), owner) == 2
    unknown = json.loads(capsys.readouterr().out)
    assert unknown["status"] == "unknown"
    assert label in unknown["reason"] and "same inputs" in unknown["reason"]
    recovered = result(stream.launch(owner))
    if label == "piece":
        assert recovered == {"status": "waiting", "piece": "msg_seq4", "missing": ["claude"]}
        assert len(stream.calls.read_text().splitlines()) == 1
    else:
        assert recovered == {"status": "woken", "piece": "msg_seq5", "missing": [], "wake": "msg_seq6"}
        assert len(stream.calls.read_text().splitlines()) == 3


if __name__ == "__main__":
    pieces.subprocess = FAKE_SUBPROCESS
    team.cli()
