import hashlib
import json
import shlex
import sys
from uuid import uuid4

import pytest

from plannotator_workstreams import catchup, team


@pytest.fixture
def inbox(tmp_path, monkeypatch, capsys):
    project = tmp_path / "a person's 工作"
    project.mkdir()
    journal = tmp_path / "journal"
    session = str(uuid4())
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(team, "journal_for", lambda root: journal if root == project else pytest.fail("wrong project"))
    scope = json.dumps([str(project), "msg_1", "codex", session])
    bookmark = team.workstreams_state_dir() / "bookmarks" / (hashlib.sha256(scope.encode()).hexdigest() + ".json")
    base = [
        "workstream-thread",
        "catch-up",
        "msg_1",
        "--host",
        "codex",
        "--session",
        session,
        "--project",
        str(project),
    ]

    def append(cursor, body, author=None, **metadata):
        record = dict(id=f"msg_{cursor}", thread_id="msg_1", author=author or {"kind": "person"}, body=body, **metadata)
        with journal.open("a") as stream:
            print(json.dumps(dict(kind="message", seq=cursor, record=record)), file=stream)
        return record

    def run(*options, command=None, error=False):
        argv = (shlex.split(command) if command else base) + list(options)
        monkeypatch.setattr(sys, "argv", argv)
        if error:
            previous = bookmark.read_bytes() if bookmark.exists() else None
            with pytest.raises(SystemExit) as exc:
                team.main()
            assert exc.value.code == 2
            assert previous == (bookmark.read_bytes() if bookmark.exists() else None)
            return capsys.readouterr().err
        team.main()
        output = capsys.readouterr().out
        assert len(output.encode()) <= 8000
        return output

    return append, run, bookmark, base


def commands(output):
    footer = output.splitlines()[-1]
    return ["workstream-thread" + item.split(" | ")[0] for item in footer.split("workstream-thread")[1:]]


@pytest.mark.parametrize("host", team.HOSTS)
def test_audience(host):
    session = str(uuid4())
    other = "claude" if host == "codex" else "codex"
    address = f"To: {other}\n"
    agent = {"kind": "agent", "session": str(uuid4())}
    post = {"author": agent, "body": address + "other hosts"}
    assert catchup.compact_for(post, host, session)
    assert catchup.compact_for({"author": agent | {"session": session}, "body": "my post"}, host, session)
    for author in ({"kind": "agent"}, agent | {"session": " "}, agent | {"kind": "person", "session": session}):
        assert not catchup.compact_for(post | {"author": author}, host, session)
    for body in (
        "no address",
        "To: person",
        f"To: {other}, person",
        f"To: {other}, ???",
        f"To: {other},",
        address + f"To: {host}",
        "To: all",
        *(f"To: {other}, @{alias.upper()}\r\n" for alias in team.ADDRESS_ALIASES[host]),
    ):
        assert not catchup.compact_for(post | {"body": body}, host, session)
    for sender in (agent, agent | {"session": session}):
        for record in (
            "closed: fixed",
            "decision: approved",
            "Aim: guard",
            "Supersedes: msg_1",
            f"Asks: {host} (Review), {other} (Discuss)",
            f"details\nAsks: {other} (Discuss)\nAsks: {host} (Review)",
        ):
            body = address + "\n**codex:** Topic: msg_1/T1\n" + record
            assert not catchup.compact_for(dict(author=sender, body=body), host, session)


def test_compact_matches_history_after_long_headers(inbox):
    append, run, _, _ = inbox
    post = append(
        1,
        "To: @claude\n" + "Topic: msg_1/T1\n" * 40 + "The actual note\n" + "猫" * 160,
        {"kind": "agent", "session": str(uuid4())},
    )
    line = team.compact_history_row(1, post)
    assert line == run().splitlines()[0]
    assert "Topic:" not in line and "To: @claude" in line
    assert line.endswith("The actual note " + "猫" * 104 + "…")
    assert "reply to msg_2" in team.compact_history_row(1, post | {"reply_to": "msg_2"})


def test_person_rows_name_recorded_addressees_only(inbox):
    append, run, _, _ = inbox
    routing = {
        "delivery": {"state": "delivered", "host": "dsh"},
        "tags": [{"host": "claude-code", "wakes": False}, {"host": "antigravity"}, {"host": None}],
    }
    post = append(1, "To: codex\nWhich one?", **routing)
    assert team.compact_history_row(1, post).endswith("  To: dsh, claude, agy  To: codex Which one?")
    assert run().splitlines()[0].endswith("  To: dsh, claude, agy")
    unrouted = append(2, "To: codex\nWhich one?")
    assert team.compact_history_row(2, unrouted).endswith("  To: unrecorded  To: codex Which one?")
    assert team.full_history_row(2, unrouted).splitlines()[0].endswith("  To: unrecorded")
    agent = post | {"author": {"kind": "agent", "name": "Codex"}}
    assert team.compact_history_row(1, agent).endswith("  Codex  To: codex  Which one?")


def test_interruption_invalid_end_and_no_inheritance(inbox):
    append, run, bookmark, base = inbox
    append(1, "A" * 3100)
    append(2, "The person's request")
    append(3, "B" * 3100)
    append(4, "C" * 2000)
    original = run()
    assert "1 unread left (1 person)" in original
    assert "--mark-read 3" in original
    assert not bookmark.exists()
    for flags in (
        ("--limit", "1"),
        ("--json",),
        ("--compact",),
        ("--mark-read",),
        ("--mark-read=true",),
        ("--mark-read", "4"),
        ("--mark-read", "1.1"),
        ("--after", "3", "--mark-read", "2"),
    ):
        run(*flags, error=True)
    cut = original.replace("The person's request", "")
    assert commands(cut) == commands(original)
    assert run() == original
    saved = run(command=commands(original)[0])
    assert "C" * 2000 in saved and "A" * 3100 not in saved
    assert run(command=commands(original)[0]) == saved
    new_session = shlex.join([str(uuid4()) if tok == base[6] else tok for tok in base])
    assert "The person's request" in run(command=new_session)
    project = shlex.join(["--all" if tok == "msg_1" else tok for tok in base])
    run("--mark-read", "3", command=project)
    assert "The person's request" in run(command=new_session.replace("msg_1", "--all"))


def test_legacy_jump_backfill_and_new_arrival(inbox):
    append, run, bookmark, _ = inbox
    append(1, "thread")
    append(10, "read")
    append(12, "X" * 5100, {"kind": "agent"})
    append(15, "Person reply " + "Y" * 3100)
    append(20, "skipped", {"kind": "agent"})
    append(25, "recent")
    bookmark.parent.mkdir(parents=True)
    bookmark.write_text("10")
    assert "Person reply" not in run("--after", "msg_20")
    assert bookmark.read_text() == "10"
    jump = ("--after", "20", "--mark-read", "25")
    empty = run(*jump)
    assert empty == run(*jump) == run()
    assert "Gap: 3 unread (1 person)" in empty
    assert "--after 10" in empty
    for args in (("--after", "12"), ("--after", "21"), ("--after", "bad")):
        assert "history --after" in run(*args, error=True)
    run("--mark-read", "15", error=True)
    run("--mark-read", "25.7", error=True)
    for start in ("5", "10", "12"):
        assert "history --after" in run("--after", start, "--mark-read", "25", error=True)
    run("--after", "10", "--mark-read", "15", error=True)
    backfill = run(command=commands(empty)[0])
    assert "X" * 5100 in backfill and "recent" not in backfill
    assert "--after 10 --mark-read 12" in backfill
    assert run() == empty
    append(30, "new arrival")
    partial = run(command=commands(backfill)[0])
    assert "Person reply" in partial and "new arrival" not in partial
    assert run(command=commands(backfill)[0]) == partial
    assert "Gap: 2 unread (1 person)" in run()
    closed = run(command=commands(partial)[0])
    assert "new arrival" in closed and "Gap:" not in closed
    assert json.loads(bookmark.read_text()) == {"cursor": 25, "gap": None}
    assert closed == run(command=commands(partial)[0])


def test_supervisor_notice_is_visible_but_not_counted_as_a_person(inbox):
    append, run, _, _ = inbox
    append(1, "X" * 5100, {"kind": "agent"})
    notice = "Supervisor notice " + "Y" * 3100
    append(2, notice, idempotency_key="workstream-stall/fixture")
    append(3, "Actual person reply")
    append(4, "Recent", {"kind": "agent"})
    assert "3 unread left (1 person)" in run()
    empty = run("--after", "3", "--mark-read", "4")
    assert "Gap: 3 unread (1 person)" in empty
    first = run(command=commands(empty)[0])
    assert "2 unread left (1 person)" in first
    assert notice in run(command=commands(first)[0])


def test_second_jump_widens_one_gap_from_existing_start(inbox):
    append, run, bookmark, _ = inbox
    for seq in (1, 4, 6, 8, 10):
        append(seq, f"post {seq}")
    preview = run("--after", "5")
    append(11, "later")
    run(command=commands(preview)[0])
    assert "later" in run()
    append(15, "latest")
    result = run("--after", "12", "--mark-read", "15")
    assert json.loads(bookmark.read_text()) == {"cursor": 15, "gap": [0, 12]}
    assert "Gap: 6 unread (6 person)" in result
    again = run(command=commands(result)[0])
    assert "post 1" in again and "later" in again and "latest" not in again
    assert "Gap:" not in run(command=commands(again)[0])


@pytest.mark.parametrize("char", ["x", "é", "猫", "🪶"])
def test_multipart_utf8_stable_during_append(inbox, char):
    append, run, bookmark, _ = inbox
    append(1, "earlier")
    message = append(2, char * 16000)
    for seq in range(3, 12):
        append(seq, "next")
    preview = run("--after", "1")
    for end in ("2", "2.0", "2.1000", "3"):
        run("--after", "1", "--mark-read", end, error=True)
    content = []
    more = preview
    while not bookmark.exists():
        text, footer = more.rsplit("\n\n", 1)
        content.append(text)
        assert f"--mark-read 2.{len(content)}" in footer
        if len(content) == 1:
            append(12, "new arrival")  # 9 -> 10 in footer
        if len(content) == 2:
            assert run("--after", "1").startswith(content[0])
        more = run(command=commands(more)[0])
    assert "".join(content) == team.full_history_row(2, message)
    assert "Gap: 1 unread (1 person)" in more and "new arrival" in more
    assert json.loads(bookmark.read_text()) == {"cursor": 2, "gap": [0, 1]}


@pytest.mark.parametrize(
    "asks",
    [
        "Asks: claude (Review); codex (Hold the merge)",
        "Asks: codex and claude (Hold the merge)",
        "Asks: codex/agy (Hold the merge)",
        "Asks: everyone (Hold the merge)",
        "**Asks:** codex (Hold the merge)",
        "- **Asks**: codex (Hold the merge)",
        "Asks: claude (Review),\n  codex (Hold the merge)",
        "Asks: claude (Review)\n- codex (Hold the merge)",
        "Asks:\n\n- codex (Hold the merge)",
        "Asks: claude (Review)\n\n- codex (Hold the merge)",
        "Asks: claude (Review)\n\ncodex (Hold\nthis now)",
    ],
)
def test_unclear_asks_after_prose_open_in_full(inbox, asks):
    append, run, _, _ = inbox
    body = "To: claude\n" + "Long context. " * 20 + "\n" + asks
    append(1, body, {"kind": "agent", "session": str(uuid4())})
    assert body in run()


def test_clear_asks_for_known_others_stay_compact(inbox):
    append, run, _, _ = inbox
    body = "To: claude\nAsks: claude (Review), @agy (Plan, discuss), person (Choose)\n\n" + "Prose. " * 40
    post = append(1, body, {"kind": "agent", "session": str(uuid4())})
    assert team.compact_history_row(1, post) == run().splitlines()[0]


def test_blank_attachment_post_shows_marker_only_in_catch_up(inbox):
    append, run, _, _ = inbox
    message = append(1, None, attachments=[{"name": "report.txt"}])
    append(2, "body", attachments=[{"name": "example.txt"}])
    assert "[attachments]" not in team.full_history_row(1, message)
    assert run().count("[attachments]") == 1


def test_lone_surrogate_preserves_surrounding_text(inbox):
    append, run, _, _ = inbox
    append(1, "before\ud800after")
    assert "before�after" in run()


def test_corrupt_bookmark_names_path(inbox):
    append, run, bookmark, _ = inbox
    append(1, "first")
    bookmark.parent.mkdir(parents=True)
    bookmark.write_text("{")
    with pytest.raises(ValueError) as exc:
        run()
    assert str(bookmark) in str(exc.value)
