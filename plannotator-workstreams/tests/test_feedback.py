import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from plannotator_workstreams import feedback, workspace

THREAD = "msg_stream"
PREVIEW = "msg_preview"
REPLY = "msg_reply"
CARD = f"{PREVIEW}/q-review"


def test_github_send_requires_matching_native_answer_and_attempts_once(tmp_path, monkeypatch, capsys):
    journal = tmp_path / "messages.jsonl"
    questions = tmp_path / "questions.jsonl"
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(feedback.team, "journal_for", lambda project: journal)
    monkeypatch.setattr(feedback.shutil, "which", lambda name: name)
    text, digest = feedback.draft("Keep the closeout short.")
    preview = {
        "id": PREVIEW,
        "thread_id": THREAD,
        "project_id": "prj_test",
        "author": {"kind": "agent"},
        "body": feedback.github_card(text, digest),
        "idempotency_key": f"workstream-feedback/{THREAD}/{digest}",
    }
    reply = {
        "id": REPLY,
        "thread_id": THREAD,
        "project_id": "prj_test",
        "reply_to": PREVIEW,
        "author": {"kind": "agent"},
    }
    approval = {
        "id": CARD,
        "message_id": PREVIEW,
        "project_id": "prj_test",
        "key": "q-review",
        "revision": 1,
        "sent_revision": 1,
        "sent_reply_id": REPLY,
        "answer": {"key": "q-review", "kind": "single", "selected": [feedback.APPROVE]},
    }

    def write_journal():
        events = [{"seq": seq, "kind": "message", "record": row} for seq, row in enumerate((preview, reply), 1)]
        journal.write_text("".join(json.dumps(event) + "\n" for event in events))
        questions.write_text(json.dumps({"seq": 3, "kind": "question", "id": CARD, "record": approval}) + "\n")

    calls = []

    def gh(command, **keywords):
        if command[1] == "issue":
            assert keywords["input"] == text
            calls.append(command)
        return subprocess.CompletedProcess(command, 0, f"https://github.com/{feedback.REPO}/issues/2", "")

    monkeypatch.setattr(feedback.subprocess, "run", gh)
    write_journal()
    with pytest.raises(ValueError, match="No verified native approval"):
        feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD)
    reply["author"]["kind"] = "person"
    approval["answer"]["selected"] = ["Do not send"]
    write_journal()
    with pytest.raises(ValueError, match="No verified native approval"):
        feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD)
    approval["answer"]["selected"] = [feedback.APPROVE]
    write_journal()
    with pytest.raises(ValueError, match="No matching feedback preview"):
        feedback.feedback(THREAD, tmp_path, "Completely different note.", approval=CARD)
    assert not calls
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD)
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD)
    assert len(calls) == 1
    capsys.readouterr()
    monkeypatch.setattr(feedback.shutil, "which", lambda name: None)
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD)
    assert capsys.readouterr().out.strip() == f"https://github.com/{feedback.REPO}/issues/2"
    report = tmp_path / "report.md"
    report.write_text("Original")
    post = Mock()
    monkeypatch.setattr(feedback, "post", post)
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=None, attach=(report,))
    _, _, preview["body"], preview["idempotency_key"] = post.call_args.args
    write_journal()
    report.write_text("Changed")
    with pytest.raises(ValueError, match="No matching feedback preview"):
        feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD, attach=(report,))
    report.write_text("Original")
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=CARD, attach=(report,))
    assert capsys.readouterr().out.strip() == f"https://github.com/{feedback.REPO}/issues/2"
    assert calls[0][2:] == [
        "create",
        "--repo",
        f"github.com/{feedback.REPO}",
        "--title",
        feedback.TITLE,
        "--body-file",
        "-",
    ]


def test_feedback_routes_by_setting(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    posts = []
    monkeypatch.setattr(feedback, "post", lambda *args, **kwargs: posts.append((args, kwargs)))
    feedback.feedback(THREAD, tmp_path, "", approval=None)
    assert posts[0][0][0] == THREAD
    assert ":::question" in posts[0][0][2]
    note = "[visible label](https://example.org/actual-target)"
    text, digest = feedback.draft(note)
    assert f"\n    {note}\n" in feedback.github_card(text, digest)

    config = feedback.team.workstreams_state_dir() / "feedback.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps("thread:msg_receiver"))
    thread = {"project": {"root": str(tmp_path)}, "thread_name": "Reusable Stream", "messages": []}
    monkeypatch.setattr(feedback.team, "read_window_decisions", lambda *_: thread)
    monkeypatch.setattr(feedback.subprocess, "check_output", lambda *args, **kwargs: str(tmp_path))
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=None)
    (_, _, body, key), options = posts[1]
    assert posts[1][0][0] == "msg_receiver"
    assert body.startswith("To: agy\n### Workstreams feedback — Reusable Stream\n\n    Workstreams ")
    assert ":::question" not in body
    assert options == {"source": (THREAD, tmp_path), "attachments": []}
    assert f"source thread `{THREAD}`" in body
    thread["messages"] = [{"id": "msg_previous", "idempotency_key": key}]
    feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=None)
    assert capsys.readouterr().out == "msg_previous\n"
    for private_title in ("Source /Users/someone/private", "Source 11111111-1111-4111-8111-111111111111"):
        thread.update(thread_name=private_title, messages=[])
        feedback.feedback(THREAD, tmp_path, "Keep the closeout short.", approval=None)
        assert posts[-1][0][2].startswith("To: agy\n### Workstreams feedback\n\n    Workstreams ")
    config.write_text(json.dumps("off"))
    feedback.feedback(THREAD, tmp_path, "", approval=None)
    assert len(posts) == 4
    with pytest.raises(ValueError, match="Remove private"):
        feedback.draft("See /Users/someone/private")

    with pytest.raises(ValueError, match="Remove @mentions"):
        feedback.draft("Ask @someone to review.")

    with pytest.raises(ValueError, match="Remove Inbox card markers"):
        feedback.draft("An ordinary note.\n    :::question\nUnexpected card\n:::")


@pytest.mark.parametrize("target", ["github", "thread:msg_receiver"])
def test_long_file_and_reports_use_source_registration(tmp_path, monkeypatch, capsys, target):
    for key in feedback.team.HOSTS.values():
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(feedback, "setting", lambda: target)
    monkeypatch.setattr(workspace, "resolve_thread", lambda *args, **kwargs: (THREAD, "Example", tmp_path))
    journal = tmp_path / "messages.jsonl"
    monkeypatch.setattr(feedback.team, "journal_for", lambda project: journal)
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: str(tmp_path))
    dest = tmp_path / "other"
    window = {"project": {"root": str(dest)}, "messages": []}
    monkeypatch.setattr(feedback.team, "read_window_decisions", lambda *_: window)
    relay = target.startswith("thread:")
    recipient = "msg_receiver" if relay else THREAD
    receipt = json.dumps({"message_id": "msg_sent", "thread_id": recipient})
    send = Mock(return_value=subprocess.CompletedProcess([], 0, receipt))
    monkeypatch.setattr(subprocess, "run", send)
    note = tmp_path / "note.txt"
    note.write_text("Detailed evidence. " * 150 + "End of note.")
    first = tmp_path / "report.md"
    second = tmp_path / "logs.txt"
    first.write_text("Report contents")
    second.write_text("Other evidence")
    argv = ["workstream", "feedback", THREAD, "--note-file", note.name, "--attach", first.name, "--attach", second.name]
    monkeypatch.setattr(sys, "argv", argv)
    session = "11111111-1111-4111-8111-111111111111"
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
    monkeypatch.setenv("CODEX_THREAD_ID", "22222222-2222-4222-8222-222222222222")
    with pytest.raises(SystemExit):
        workspace.main()
    assert "registered native session" in capsys.readouterr().err
    send.assert_not_called()
    member = feedback.team.roster_dir(THREAD) / "claude" / session
    member.mkdir(parents=True)
    registration = dict(thread=THREAD, project=str(tmp_path), journal=str(journal), host="claude", session=session)
    (member / "registration.json").write_text(json.dumps(registration))
    workspace.main()
    assert capsys.readouterr().out == "msg_sent\n"
    send.assert_called_once()
    assert f"claude-code:{session}" in send.call_args.args[0]
    payload = json.loads(send.call_args.kwargs["input"])
    assert payload["attachments"] == [str(first.resolve()), str(second.resolve())]
    assert payload["reply_to"] == recipient
    assert payload["project_path"] == str(dest if relay else tmp_path)
    assert note.read_text() in payload["body"] and str(tmp_path) not in payload["body"]
    assert (THREAD in payload["body"]) == relay
    assert ("Attachments stay in Inbox" in payload["body"]) == (not relay)
    assert not (member / "enabled").exists()
    first.write_text("Changed evidence")
    workspace.main()
    assert json.loads(send.call_args.kwargs["input"])["idempotency_key"] != payload["idempotency_key"]
    send.reset_mock()
    for invalid in ("msg_private", "<example>", "@someone", ":::question", "ghp_private", "/Users/example"):
        note.write_text(invalid)
        with pytest.raises(SystemExit):
            workspace.main()
    monkeypatch.setattr(sys, "argv", [*argv, "--note", "other"])
    with pytest.raises(SystemExit):
        workspace.main()
    assert "Choose --note or --note-file" in capsys.readouterr().err
    send.assert_not_called()


@pytest.mark.parametrize("reason", ["invalid_attachment: file refused", ""])
def test_feedback_refusal_preserves_reason_without_dumping_payload(tmp_path, monkeypatch, capsys, reason):
    session = "11111111-1111-4111-8111-111111111111"
    monkeypatch.setenv("CODEX_THREAD_ID", session)
    monkeypatch.setattr(feedback.team, "journal_for", lambda project: tmp_path / "messages.jsonl")
    monkeypatch.setattr(
        feedback, "registrations", Mock(return_value={session: feedback.native_owner("codex", session)})
    )
    stderr = f"{reason}\nprivate details" if reason else ""
    send = Mock(return_value=subprocess.CompletedProcess([], 1, "private output", stderr))
    monkeypatch.setattr(subprocess, "run", send)
    with pytest.raises(ValueError) as exc:
        feedback.post(THREAD, tmp_path, "private input", "key", source=(THREAD, tmp_path), attachments=["private.md"])
    assert (reason or "exit status 1") in str(exc.value)
    assert "Check the Inbox before retrying" in str(exc.value)
    assert "private" not in str(exc.value)
    assert not capsys.readouterr().out
    send.assert_called_once()


def test_approved_long_github_draft_never_leaks_reports_or_emits_an_oversized_url(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(feedback.team, "journal_for", lambda project: tmp_path / "journal")
    monkeypatch.setattr(feedback, "require_approval", Mock())
    monkeypatch.setattr(feedback.shutil, "which", lambda name: None)
    report = tmp_path / "local-only.md"
    report.write_text("Private Inbox context.")
    note = "More detail. " * 200
    with pytest.raises(ValueError, match="Authenticate gh"):
        feedback.feedback(THREAD, tmp_path, note, approval=CARD, attach=(report,))
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(feedback.shutil, "which", lambda name: name)
    gh = Mock(return_value=subprocess.CompletedProcess([], 0, f"https://github.com/{feedback.REPO}/issues/4"))
    monkeypatch.setattr(subprocess, "run", gh)
    feedback.feedback(THREAD, tmp_path, note, approval=CARD, attach=(report,))
    assert gh.call_args.kwargs["input"] == feedback.draft(note)[0]
    assert str(report) not in str(gh.call_args)
    feedback.feedback(THREAD, tmp_path, note, approval=CARD)
    assert gh.call_count == 2  # auth and one issue creation
