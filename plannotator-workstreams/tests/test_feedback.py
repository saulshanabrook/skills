import json
import subprocess

import pytest

from plannotator_workstreams import feedback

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
    assert options == {"sessionless": True}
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
