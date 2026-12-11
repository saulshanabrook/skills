import json
from unittest.mock import patch

import pytest

from plannotator_workstreams import team
from plannotator_workstreams.chat_markdown import ChatMarkdown, walk_tokens
from plannotator_workstreams.pr_transcript import TranscriptError, prepare_draft

ROOT = "msg_thread"
TOPIC = "msg_capture/T1"
T1 = f"Topic: {TOPIC}\n\n"


def message(mid, body, **fields):
    return {
        "id": mid,
        "thread_id": ROOT,
        "created_at": "2026-12-11T18:00:00Z",
        "author": {"kind": "agent", "host": "codex", "name": "Private local name"},
        "body": body,
    } | fields


def journal(tmp_path, *posts):
    path = tmp_path / "messages.jsonl"
    records = [
        message(ROOT, "PRIVATE ROOT"),
        message("msg_capture", "T1: Public change — Verify output → FIX\nT2: Separate change — Unrelated → FIX"),
        *posts,
    ]
    path.write_text(
        "".join(
            json.dumps({"seq": seq, "kind": "message", "record": post}) + "\n" for seq, post in enumerate(records, 1)
        )
    )
    return path


def draft(path, **options):
    return prepare_draft(path, ROOT, **({"after": None, "until": None, "topic": TOPIC} | options))


def test_strict_topic_excludes_shared_and_unlinked_messages(tmp_path):
    path = journal(
        tmp_path,
        message("msg_pair", T1.replace("/T1", "/T1, msg_capture/T2") + "UNRELATED CANARY"),
        message("msg_topic", T1 + "Read this at /Users/demo/project.", attachments=[{"path": "PRIVATE ATTACHMENT"}]),
        message("msg_reply", "UNLINKED REPLY", reply_to="msg_topic"),
    )
    result = draft(path)
    part = result.markdown
    assert "/Users/demo/project" in part
    assert "Codex" in part
    assert "Produced with [plannotator-workstreams]" in result.pr_attribution
    assert "[Workstream transcript](GIST_URL)" in result.pr_attribution
    assert len(result.pr_attribution.splitlines()) == 1
    for private in (
        "PRIVATE ROOT",
        "UNRELATED CANARY",
        "Separate change",
        "PRIVATE ATTACHMENT",
        "Private local name",
        "UNLINKED REPLY",
    ):
        assert private not in part
    assert set(result.omitted["outside_or_ambiguous_scope"]) == {"msg_capture", "msg_pair", "msg_reply"}


def test_inclusive_cutoff_uses_first_append_and_bounds_are_supported(tmp_path):
    path = journal(
        tmp_path,
        message("msg_first", T1 + "FIRST"),
        message("msg_end", T1 + "ORIGINAL END"),
        message("msg_end", T1 + "LATE EDIT"),
    )
    part = draft(path, after="msg_first", until="msg_end").markdown
    assert "ORIGINAL END" in part
    assert "FIRST" not in part
    assert "LATE EDIT" not in part


def test_preview_noise_links_and_details_are_safe(tmp_path):
    card = T1 + ":::question\nWhich path?\n- [ ] One\n- [ ] Two\n:::"
    path = journal(
        tmp_path,
        message("msg_hello", T1 + "Hello: registered and subscribed"),
        message("msg_nudge", T1 + "STALL NOISE", idempotency_key="workstream-stall/msg_thread/msg_card/agy/example"),
        message("msg_preview", T1 + f"Review this:\n\n````\n{card}\n````"),
        message("msg_card", card),
        message("msg_html", T1 + "</details><details open>\n\nRAW HTML FIXTURE"),
        message("msg_refs", T1 + "Read [design][ref]. [missing][pr].\n\n[ref]: https://example.test/right"),
        message("msg_url", T1 + "[Inbox](http://localhost:63253/#thread=msg_sample)\n\nFinal text."),
    )
    part = draft(path).markdown
    assert part.count("Which path?") == 1
    assert "Review this:" in part and "Final text." in part
    assert not any(value in part for value in ("STALL NOISE", "Hello: registered", "localhost", "msg_sample"))
    other = "[ref]: https://example.test/wrong\n[pr]: https://example.test/wrong\n\n"
    tokens = list(walk_tokens(ChatMarkdown().parser.parse(other + part)))
    assert all(token.type != "html_block" for token in tokens)
    assert sum(token.type == "fence" and "RAW HTML FIXTURE" in token.content for token in tokens) == 1
    assert all(token.attrGet("href") != "https://example.test/wrong" for token in tokens if token.type == "link_open")


@pytest.mark.parametrize(
    "value",
    [
        "ghp_" + "x" * 36,
        "```sh\nexport T=sk-" + "x" * 24 + "\n```",
        "[Open](https://example.test/?access=%67hp_" + "x" * 36 + ")",
        "AKIA" + "X" * 16,
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "Authorization: Bearer " + "x" * 20,
        "ANTIGRAVITY_CSRF_TOKEN=local-fixture-12345",
    ],
)
def test_secrets_fail_closed_without_echoing_the_value(tmp_path, value, capsys):
    path = journal(tmp_path, message("msg_safe", T1 + "First"), message("msg_secret", T1 + value))
    out = tmp_path / "output"
    args = ["workstream-thread", "pr-transcript", ROOT, "--journal", str(path), "--topic", TOPIC, "--out-dir", str(out)]
    with patch("sys.argv", args), pytest.raises(SystemExit) as failed:
        team.main()
    assert failed.value.code == 1
    captured = capsys.readouterr()
    assert not captured.out and not out.exists()
    assert "msg_secret" in captured.err and "line" in captured.err and value not in captured.err


def test_long_utf8_draft_keeps_complete_turns(tmp_path):
    source = "é" * 16_000
    posts = [
        message("msg_first", T1 + f"First\n\n```\n{source}\n```"),
        message("msg_second", T1 + f"Second\n\n```\n{source}\n```"),
        message("msg_final", T1 + "Finishes here."),
    ]
    result = draft(journal(tmp_path, *posts))
    assert len(result.markdown.encode()) > 60_000
    assert result.markdown.count(source) == 2
    assert result.markdown.count("```") == 4
    assert result.markdown.index("First") < result.markdown.index("Second")
    assert "Finishes here." in result.markdown


def test_empty_scope(tmp_path):
    path = journal(tmp_path)
    with pytest.raises(TranscriptError, match="Topic is outside"):
        draft(path, topic="msg_unknown/T1")


def test_cli_writes_one_local_transcript_and_one_line_attribution(tmp_path, capsys):
    path = journal(tmp_path, message("msg_topic", T1 + "Public discussion."))
    out = tmp_path / "draft"
    args = ["workstream-thread", "pr-transcript", ROOT, "--journal", str(path), "--topic", TOPIC]
    with (
        patch("sys.argv", [*args, "--out-dir", str(out)]),
        patch.object(team.subprocess, "run", side_effect=AssertionError),
    ):
        team.main()
    assert sorted(item.name for item in out.iterdir()) == ["omissions.json", "pr-attribution.md", "transcript.md"]
    transcript = (out / "transcript.md").read_text()
    attribution = (out / "pr-attribution.md").read_text()
    assert "Public discussion." in transcript
    assert "GIST_URL" not in transcript
    assert attribution.count("\n") == 1 and "(GIST_URL)" in attribution
    assert out.stat().st_mode & 0o777 == 0o700
    with patch("sys.argv", [*args, "--json"]):
        team.main()
    result = json.loads(capsys.readouterr().out)
    assert result["markdown"] == transcript
    assert result["pr_attribution"] == attribution.rstrip()
    assert result["omitted"]["outside_or_ambiguous_scope"] == ["msg_capture"]


def test_scope_can_include_verified_person_answer_without_native_card_metadata(tmp_path):
    path = journal(
        tmp_path,
        message("msg_card", T1 + ":::question\nWhich outcome?\n- [ ] Use it\n:::"),
        message(
            "msg_answer",
            "Use the reviewed result.",
            author={"kind": "person", "name": "PRIVATE PERSON"},
            reply_to="msg_card",
        ),
        message("msg_cutoff", T1 + "Applied the answer."),
    )
    appends = [json.loads(line) for line in path.read_text().splitlines()]
    for event in appends:
        event["seq"] *= 10
        event["record"]["project_id"] = "fixture-project"
    path.write_text("".join(json.dumps(event) + "\n" for event in appends))
    card = {
        "id": "msg_card/q-check",
        "message_id": "msg_card",
        "project_id": "fixture-project",
        "key": "q-check",
        "kind": "single",
        "position": 0,
        "prompt": "Native-only prompt",
        "revision": 1,
        "sent_revision": 1,
        "sent_reply_id": "msg_answer",
        "answer": {"selected": ["NATIVE VALUE"]},
    }
    path.with_name("questions.jsonl").write_text(
        json.dumps({"kind": "question", "seq": 45, "id": card["id"], "record": card}) + "\n"
    )
    assert "Use the reviewed result." not in draft(path, until="msg_answer").markdown
    result = draft(path, until="msg_cutoff")
    assert "Use the reviewed result." in result.markdown
    assert all(detail not in result.markdown for detail in ("PRIVATE PERSON", "Native-only prompt", "NATIVE VALUE"))
