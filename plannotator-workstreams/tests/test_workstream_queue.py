import json
import os
import subprocess
import sys

from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.workstream_projection import (
    AppendBoundary,
    CardSnapshot,
    OwnerSnapshot,
    QueueSnapshot,
    project,
)
from plannotator_workstreams.workstream_queue import REQUEST, read_back, registrations, replay_queue

THREAD = "msg_root"
CODEX = Owner("codex", "00000000-0000-0000-0000-000000000001")
CODEX_PEER = Owner("codex", "00000000-0000-0000-0000-000000000002")
CLAUDE = Owner("claude", "00000000-0000-0000-0000-000000000003")
REGISTERED = {owner.session: owner for owner in (CODEX, CODEX_PEER, CLAUDE)}


def post(mid, body, owner=CODEX, *, key=None, thread=THREAD):
    return {
        "id": mid,
        "thread_id": thread,
        "created_at": "2026-12-01T00:00:00Z",
        "author": {"kind": "agent", "host": owner.host, "session": owner.session},
        "body": body,
        "idempotency_key": f"team/{owner.session}/{key}" if key is not None else None,
    }


def test_first_append_controls_eligibility_claim_wip_and_retirement():
    root = post(THREAD, "T1: Fix — First → FIX\nT2: Fix — Second → FIX\nT3: Fix — Third → FIX")
    offer = post("msg_offer", "Offers: one msg_root/T1 — First result")
    claim = post("msg_claim", "Claims: one msg_offer start", key="start")
    wrong = post("msg_wrong", "Releases: one msg_claim wrong", CODEX_PEER, key="wrong")
    no_authority = post("msg_wrongCancel", "Cancels: one msg_claim — Premature", CODEX_PEER)
    unauthorized = post("msg_badOffer", "Offers: unauthorized msg_root/T2 — Bad offer", CLAUDE)
    expired = post("msg_expired", "Resolves: msg_root/T1\nclosed: Obsolete work")
    appends = [
        root,
        offer,
        claim,
        wrong,
        no_authority,
        unauthorized,
        expired,
        post("msg_second", "Offers: two msg_root/T2 — Second result"),
        post("msg_twoClaim", "Claims: two msg_second second", CODEX_PEER, key="second"),
        post("msg_third", "Offers: three msg_root/T3 — Third result"),
        post("msg_old", "T1: Older capture — Still open → EXPLORE"),
        post("msg_foreign", "Offers: foreign msg_root/T3 — Cross-thread grant", thread="msg_other"),
        root | {"body": "Edited away all scopes", "author": claim["author"] | {"session": CLAUDE.session}},
        offer | {"body": "Edited away the offer"},
        claim | {"body": "Edited away the claim", "author": wrong["author"]},
        wrong
        | {
            "body": "Releases: one msg_claim wrong",
            "author": claim["author"],
            "idempotency_key": f"team/{CODEX.session}/wrong",
        },
        unauthorized | {"author": claim["author"]},
        expired | {"body": "Edited away the closure"},
        post("msg_full", "Claims: three msg_third third", key="third"),
    ]

    def view(appends):
        cutoff = AppendBoundary(len(appends), appends[-1]["id"])
        return project(appends, CardSnapshot(cutoff, {}), None, owners=OwnerSnapshot(cutoff, REGISTERED))

    board = view(appends)
    assert [(row.id, row.item, row.owner) for row in board.doing.rows] == [("msg_second/two", "two", CODEX_PEER)]
    (waiting,) = board.owed.rows
    assert waiting.state == "release_required"
    assert (waiting.id, waiting.item, waiting.owner, waiting.predecessor) == (
        "msg_offer/one",
        "one",
        CODEX,
        "msg_claim",
    )
    assert "Release the claim" in waiting.next_action
    assert board.queue_counts == {"decide": 0, "build": 1}
    assert [(row.item, row.predecessor) for row in board.queued.rows] == [("three", "msg_third")]
    assert {row.source_ids[0] for row in board.warnings.rows} >= {
        "msg_wrong",
        "msg_wrongCancel",
        "msg_badOffer",
        "msg_full",
    }

    # Only the original offer authority can retire a held claim and free its WIP slot.
    after = view(
        [
            *appends,
            post("msg_cancel", "Cancels: one msg_claim — Authorized cancellation"),
            post("msg_next", "Claims: three msg_third next", key="next"),
        ]
    )
    assert [(row.item, row.owner) for row in after.doing.rows] == [("two", CODEX_PEER), ("three", CODEX)]
    assert not any(row.state == "release_required" for row in after.owed.rows)


def test_claim_and_release_require_matching_native_retry_key():
    messages = [
        post(THREAD, "T1: Fix — Ship the result → FIX"),
        post("msg_offer", "Offers: one msg_root/T1 — Result"),
        post("msg_fakeclaim", "Claims: one msg_offer start", key="different"),
        post("msg_claim", "Claims: one msg_offer start", key="start"),
        post("msg_fakerelease", "Releases: one msg_claim release"),
    ]
    queue = replay_queue(messages, REGISTERED)
    assert queue.offers["one"].owner == CODEX
    assert queue.offers["one"].predecessor == "msg_claim"
    assert [(row.source, row.reason) for row, _ in queue.rejected] == [
        ("msg_fakeclaim", "Unauthenticated transition"),
        ("msg_fakerelease", "Unauthenticated transition"),
    ]


def test_claim_readback_requires_the_exact_receipt():
    request = REQUEST.fullmatch("Claims: one msg_offer start")
    assert request
    messages = [
        post(THREAD, "T1: Fix — Ship the result → FIX"),
        post("msg_offer", "Offers: one msg_root/T1 — Result"),
        post("msg_claim", request[0], key="start"),
    ]
    assert read_back(messages, REGISTERED, CODEX, request, "msg_claim").status == "accepted"
    mismatch = read_back(messages, REGISTERED, CODEX, request, "msg_other")
    assert (mismatch.status, mismatch.source, mismatch.reason) == (
        "unknown",
        None,
        "Receipt disagrees with the journal",
    )


def test_duplicate_native_retry_append_cannot_replace_first_accepted_event():
    messages = [
        post(THREAD, "T1: Fix — Ship the result → FIX"),
        post("msg_offer", "Offers: one msg_root/T1 — Result"),
        post("msg_claim", "Claims: one msg_offer start", key="start"),
        post("msg_repeat", "Claims: one msg_offer start", key="start"),
    ]
    queue = replay_queue(messages, REGISTERED)
    assert queue.requests[CODEX, "start"][-1].source == "msg_claim"
    assert queue.offers["one"].predecessor == "msg_claim"
    assert not queue.rejected


def test_unregistered_native_author_cannot_claim():
    unregistered = Owner("codex", "00000000-0000-0000-0000-000000000004")
    messages = [
        post(THREAD, "T1: Fix — Ship the result → FIX"),
        post("msg_offer", "Offers: one msg_root/T1 — Result"),
        post("msg_unregistered", "Claims: one msg_offer start", unregistered, key="start"),
    ]
    queue = replay_queue(messages, REGISTERED)
    assert len(queue.available) == 1
    ((rejection, owner),) = queue.rejected
    assert (rejection.source, rejection.reason, owner) == ("msg_unregistered", "Unauthenticated transition", None)


def test_project_filter_ignores_peers_from_another_project_before_session_matching(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    journal = tmp_path / "messages.jsonl"
    project = tmp_path / "project"
    other_project = tmp_path / "other"
    for host, directory in ((CODEX.host, project), (CLAUDE.host, other_project)):
        directory.mkdir()
        member = tmp_path / "plannotator-workstreams" / THREAD / host / CODEX.session
        member.mkdir(parents=True)
        (member / "registration.json").write_text(
            json.dumps(
                dict(host=host, session=CODEX.session, thread=THREAD, project=str(directory), journal=str(journal))
            )
        )
    assert registrations(THREAD, journal, project=project.resolve()) == {CODEX.session: CODEX}
    assert registrations(THREAD, journal) == {}


def test_shipped_claim_moves_to_owed_and_holds_its_slot_until_release():
    request = REQUEST.fullmatch("Claims: one msg_offer start")
    assert request
    messages = [
        post(THREAD, "T1: Fix — Deliver one → FIX\nT2: Fix — Deliver two → FIX\nT3: Fix — Deliver three → FIX"),
        post("msg_offer", "Offers: one msg_root/T1 — First result"),
        post("msg_claim", request[0], key="start"),
        post("msg_second", "Offers: two msg_root/T2 — Second result"),
        post("msg_twoClaim", "Claims: two msg_second second", key="second"),
        post("msg_shipping", "Implements: msg_root/T1\nShipped: Delivered."),
        post("msg_third", "Offers: three msg_root/T3 — Third result"),
        post("msg_full", "Claims: three msg_third third", key="third"),
    ]
    queue = replay_queue(messages, REGISTERED)
    assert [offer.item for offer in queue.awaiting_release] == ["one"]
    assert queue.requests[CODEX, "third"][-1].reason == "Host WIP limit reached"
    assert read_back(messages, REGISTERED, CODEX, request, "msg_claim").status == "rejected"

    messages.extend(
        (
            post("msg_release", "Releases: one msg_claim done", key="done"),
            post("msg_new", "Claims: three msg_third new", key="new"),
        )
    )
    queue = replay_queue(messages, REGISTERED)
    assert not queue.awaiting_release
    assert queue.offers["three"].predecessor == "msg_new"
    assert not any(row.item == "one" for row in queue.available)


def test_queue_scope_uses_exact_current_revision_and_snapshot_cutoff():
    topic = post(THREAD, "T1: Choice — Choose → CONSENT", CLAUDE)
    first = post("msg_offer", "Offers: choice msg_root/T1 — Decide", CLAUDE)
    decision = post("msg_decision", "Resolves: msg_root/T1\ndecision: Build this", CLAUDE)
    wrong_scope = post("msg_wrong", "Offers: arbitrary msg_decision — Unauthorized decision scope")
    build = post("msg_build", "Offers: implementation msg_decision — Implement this", CLAUDE)
    replacement = post("msg_replacement", "Resolves: msg_root/T1\ndecision: Build the other one", CLAUDE)
    claim = post("msg_claim", "Claims: implementation msg_build start", key="start")
    appends = [topic, first, decision, wrong_scope, build, replacement, claim]

    cutoff = AppendBoundary(2, "msg_offer")
    early = project(appends, None, 2, owners=OwnerSnapshot(cutoff, REGISTERED))
    assert early.queue_counts == {"decide": 1, "build": 0}
    later = AppendBoundary(len(appends), "msg_claim")
    future_witness = QueueSnapshot(later, appends, REGISTERED)
    incomplete = project(appends, None, 2, queue_snapshot=future_witness)
    assert incomplete.doing.count is None and incomplete.queued.count is None
    board = project(appends, None, None, owners=OwnerSnapshot(later, REGISTERED))
    assert board.queued.count == board.doing.count == 0
    assert not board.owed.rows
    assert {row.source_ids[0] for row in board.warnings.rows} >= {"msg_wrong", "msg_claim"}


TRANSPORT = """
import fcntl
import json
import os
import sys

payload = json.load(sys.stdin)
host, session = sys.argv[sys.argv.index('--session') + 1].split(':', 1)
assert host in ('codex', 'claude-code', 'antigravity')
with open(os.environ['WORKSTREAM_QUEUE_TEST_JOURNAL'], 'a+') as journal:
    fcntl.flock(journal, fcntl.LOCK_EX)
    journal.seek(0)
    events = [json.loads(line) for line in journal]
    key = payload['idempotency_key']
    source = next((event['record']['id'] for event in events if event['record'].get('idempotency_key') == key), None)
    if source is None:
        seq = events[-1]['seq'] + 1
        source = f'msg_seq{seq}'
        record = {'id': source, 'thread_id': payload['reply_to'],
                  'created_at': '2026-12-01T00:00:00Z', 'body': payload['body'],
                  'author': {'kind': 'agent', 'host': host, 'session': session}, 'idempotency_key': key}
        if os.environ.get('WORKSTREAM_QUEUE_TEST_SEND') != 'silent':
            journal.write(json.dumps({'seq': seq, 'kind': 'message', 'record': record}) + '\\n')
            journal.flush()
    if os.environ.get('WORKSTREAM_QUEUE_TEST_SEND') == 'wrong-thread':
        print(json.dumps({'thread_id': 'msg_other', 'message_id': source}))
        sys.exit(0)
    if os.environ.get('WORKSTREAM_QUEUE_TEST_SEND') == 'no-receipt':
        sys.exit(1)
    print(json.dumps({'thread_id': payload['reply_to'], 'message_id': source}))
"""


def test_cli_process_races_retry_fencing_and_readback(tmp_path):
    journal = tmp_path / "messages.jsonl"
    initial = [post(THREAD, "T1: Work — Shared available work → FIX")] + [
        post(f"msg_{item}", f"Offers: {item} msg_root/T1 — Result for {item}") for item in ("a", "b", "c", "d", "e")
    ]
    journal.write_text(
        "".join(
            json.dumps({"seq": seq, "kind": "message", "record": record}) + "\n"
            for seq, record in enumerate(initial, 1)
        )
    )
    for owner in REGISTERED.values():
        member = tmp_path / "plannotator-workstreams" / THREAD / owner.host / owner.session
        member.mkdir(parents=True)
        (member / "registration.json").write_text(
            json.dumps(
                {
                    "thread": THREAD,
                    "project": str(tmp_path),
                    "journal": str(journal),
                    "host": owner.host,
                    "session": owner.session,
                }
            )
        )
    binary = tmp_path / "plannotator"
    binary.write_text(f"#!{sys.executable}\n" + TRANSPORT)
    binary.chmod(0o755)
    env = os.environ | {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "XDG_STATE_HOME": str(tmp_path),
        "WORKSTREAM_QUEUE_TEST_JOURNAL": str(journal),
    }

    def launch(owner, item, expected, key, *, action="pull", send="", session=None):
        env_key = "CODEX_THREAD_ID" if owner.host == "codex" else "CLAUDE_CODE_SESSION_ID"
        return subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-m",
                "plannotator_workstreams.team",
                action,
                THREAD,
                "--item",
                item,
                "--expect",
                expected,
                "--key",
                key,
                "--host",
                owner.host,
                "--session",
                session or owner.session,
                "--json",
            ],
            env=env | {env_key: owner.session, "WORKSTREAM_QUEUE_TEST_SEND": send},
            cwd=tmp_path,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def result(process):
        stdout, stderr = process.communicate(timeout=10)
        assert not stderr, stderr
        payload = json.loads(stdout)
        assert process.returncode == {"accepted": 0, "rejected": 1, "unknown": 2}[payload["status"]]
        return payload

    race = [(owner, launch(owner, "a", "msg_a", "race")) for owner in (CODEX, CLAUDE)]
    outcomes = {value["status"]: (owner, value) for owner, proc in race if (value := result(proc))}
    winner, accepted = outcomes["accepted"]
    assert outcomes["rejected"][1]["winner"] == accepted["source"]
    assert result(launch(winner, "a", "msg_a", "race")) == accepted
    assert result(launch(winner, "b", "msg_b", "race"))["reason"] == "Retry key already used"

    if winner == CLAUDE:
        assert result(launch(CODEX, "b", "msg_b", "initial"))["status"] == "accepted"
    attempts = [launch(owner, item, f"msg_{item}", item) for owner, item in ((CODEX, "c"), (CODEX_PEER, "d"))]
    outcomes = {value["status"]: value for proc in attempts if (value := result(proc))}
    assert outcomes["rejected"]["reason"] == "Host WIP limit reached"
    assert outcomes["accepted"]["winner"] == outcomes["accepted"]["source"]

    other = CODEX_PEER if winner == CODEX else CODEX
    claim = accepted["source"]
    denied = result(launch(other, "a", claim, "wrong", action="release"))
    assert denied["status"] == "rejected" and denied["winner"] == claim
    release = result(launch(winner, "a", claim, "release", action="release"))
    unknown = result(launch(winner, "a", release["source"], "again", send="silent"))
    assert unknown["status"] == "unknown" and unknown["source"] is None
    unknown = result(launch(winner, "a", release["source"], "again", send="no-receipt"))
    assert unknown["status"] == "unknown"
    unknown = result(launch(winner, "a", release["source"], "again", send="wrong-thread"))
    assert unknown["status"] == "unknown"
    assert unknown["reason"] == "Retry with the same --key after checking thread history"
    claimed = result(launch(winner, "a", release["source"], "again"))
    assert claimed["status"] == "accepted"
    stale = result(launch(winner, "a", claim, "stale", action="release"))
    assert stale["status"] == "rejected" and stale["winner"] == claimed["source"]
    old = result(launch(winner, "a", "msg_a", "race"))
    assert old["status"] == "rejected" and old["winner"] == claimed["source"]

    before = journal.read_bytes()
    spoof = launch(CODEX, "e", "msg_e", "spoof", session=CODEX_PEER.session)
    _, stderr = spoof.communicate(timeout=10)
    assert spoof.returncode and "native session" in stderr and journal.read_bytes() == before
