import hashlib
import json
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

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


def launcher_message(mid, host, task):
    target = [ROOT, task] if host == "agy" else [ROOT, task, host]
    return message(
        mid,
        f"To: {host}\n\n{task}",
        author={"kind": "agent", "host": None, "session": None, "name": None},
        reply_to=ROOT,
        idempotency_key=f"workstream-task/{uuid5(NAMESPACE_URL, json.dumps(target))}",
    )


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


def test_range_includes_bare_replies_without_exposing_private_fields(tmp_path):
    path = journal(
        tmp_path,
        launcher_message("msg_launch", "agy", "Launch task."),
        message("msg_note", "Read this at /Users/demo/project.", attachments=[{"path": "PRIVATE ATTACHMENT"}]),
        message("msg_reply", "Bare peer reply.", reply_to="msg_note"),
        message("msg_person", "Go ahead.", author={"kind": "person", "name": "PRIVATE PERSON"}),
    )
    result = prepare_draft(path, ROOT, after="msg_capture", until="msg_person")
    part = result.markdown
    assert result.admitted_turns == 4
    assert "Launch task." in part and "Bare peer reply." in part and "Go ahead." in part
    assert "/Users/demo/project" in part and "Codex" in part
    assert "Produced with [plannotator-workstreams]" in result.pr_attribution
    assert "[Workstream transcript](GIST_URL)" in result.pr_attribution
    assert len(result.pr_attribution.splitlines()) == 1
    for private in ("PRIVATE ROOT", "Separate change", "PRIVATE ATTACHMENT", "Private local name", "PRIVATE PERSON"):
        assert private not in part


@pytest.mark.parametrize("host", ["agy", "claude", "codex"])
def test_launcher_task_turn_preserves_leading_headers_and_closes_fences(tmp_path, host):
    url = "http://localhost:63253/#thread=msg_private"
    task = f"Review: acceptance criteria\nTopic: {TOPIC}\n\n[Inbox]({url})\n\n```text\nopen example"
    seed = launcher_message("msg_task", host, task)
    end = message("msg_end", "Following turn.")
    root = message(ROOT, "Root")
    private = "\n".join(ChatMarkdown().render(root, [seed, end]))
    public = prepare_draft(journal(tmp_path, seed, end), ROOT, after=ROOT, until=end["id"]).markdown

    for markdown in (private, public):
        assert "## Workstream task · " in markdown
        assert f"Review: acceptance criteria\nTopic: {TOPIC}" in markdown
        assert f"To: {host}" not in markdown
        assert "```text\nopen example\n```\n\n## " in markdown
        assert "Following turn." in markdown
    assert url in private
    assert "[Inbox](#)" in public and "msg_private" not in public


@pytest.mark.parametrize(
    "fields",
    [
        {"author": {"kind": "person"}},
        {"author": {"kind": "agent", "host": "codex"}},
        {"author": {"kind": "agent", "session": "named-session"}},
        {"author": {"kind": "agent", "name": ""}},
        {"author": {"kind": "agent", "name": "Workstream task"}},
        {"reply_to": "msg_other"},
        {"idempotency_key": "workstream-task/not-a-uuid"},
        {"idempotency_key": team.launcher_task_key(ROOT, "Another task", "codex")},
        {"body": "To: codex\r\n\r\nReview: requested work\nDo the work."},
        {"body": "To: Codex\n\nReview: requested work\nDo the work."},
        {
            "body": "To: other\n\nReview: requested work\nDo the work.",
            "idempotency_key": team.launcher_task_key(ROOT, "Review: requested work\nDo the work.", "other"),
        },
        {"body": "To: codex\n\n  ", "idempotency_key": team.launcher_task_key(ROOT, "  ", "codex")},
    ],
)
def test_both_renderers_reject_launcher_task_lookalikes(tmp_path, fields):
    seed = launcher_message("msg_task", "codex", "Review: requested work\nDo the work.") | fields
    private = "\n".join(ChatMarkdown().render(message(ROOT, "Root"), [seed]))
    public = prepare_draft(journal(tmp_path, seed), ROOT, after=ROOT, until=seed["id"]).markdown
    assert "## Workstream task · " not in private
    assert "## Workstream task · " not in public


def test_private_history_qualifies_reserved_agent_names():
    root = launcher_message(ROOT, "agy", "Root")
    posts = [
        root,
        message("msg_agent", "Message from an agent.", author={"kind": "agent", "name": " pErSoN "}),
        message("msg_named", "Another agent.", author={"kind": "agent", "name": " wOrKsTrEaM  TaSk "}),
        message("msg_person", "Message from a person.", author={"kind": "person", "name": "Person"}),
    ]
    private = "\n".join(ChatMarkdown().render(root, posts))
    assert "## Workstream task · " not in private
    assert "## pErSoN (agent) · " in private
    assert "## wOrKsTrEaM  TaSk (agent) · " in private
    assert "## Person · " in private


def test_launcher_task_credential_screen_runs_before_url_scrubbing(tmp_path):
    secret = "%67hp_" + "x" * 36
    task = f"Review: [Inbox](http://localhost:63253/#thread={secret})"
    path = journal(tmp_path, launcher_message("msg_task", "agy", task))
    with pytest.raises(TranscriptError, match=r"Possible credential in message msg_task, line 3") as exc:
        prepare_draft(path, ROOT, after=ROOT, until="msg_task")
    assert secret not in str(exc.value)


def test_inclusive_cutoff_uses_first_append_and_bounds_are_supported(tmp_path):
    path = journal(
        tmp_path,
        message("msg_first", T1 + "FIRST"),
        message("msg_end", T1 + "ORIGINAL END"),
        message("msg_end", T1 + "LATE EDIT"),
    )
    part = prepare_draft(path, ROOT, after="msg_first", until="msg_end").markdown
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
    part = prepare_draft(path, ROOT, after="msg_capture", until="msg_url").markdown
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
        "xoxb-" + "1" * 22,
        "glpat-" + "x" * 20,
        "AWS_SECRET_ACCESS_KEY=" + "x" * 39 + "+",
    ],
)
def test_secrets_fail_closed_without_echoing_the_value(tmp_path, value, capsys):
    path = journal(tmp_path, message("msg_safe", T1 + "First"), message("msg_secret", T1 + value))
    out = tmp_path / "output"
    args = [
        "workstream-thread",
        "export",
        ROOT,
        "--transcript",
        "--until",
        "msg_secret",
        "--journal",
        str(path),
        "--after",
        "msg_capture",
        "--out-dir",
        str(out),
    ]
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
    result = prepare_draft(journal(tmp_path, *posts), ROOT, after="msg_capture", until="msg_final")
    assert len(result.markdown.encode()) > 60_000
    assert result.markdown.count(source) == 2
    assert result.markdown.count("```") == 4
    assert result.markdown.index("First") < result.markdown.index("Second")
    assert "Finishes here." in result.markdown


def test_cli_writes_one_local_transcript_and_one_line_attribution(tmp_path, capsys):
    path = journal(tmp_path, message("msg_topic", T1 + "Public discussion."))
    out = tmp_path / "draft"
    args = [
        "workstream-thread",
        "export",
        ROOT,
        "--transcript",
        "--until",
        "msg_topic",
        "--journal",
        str(path),
        "--after",
        "msg_capture",
    ]
    with (
        patch("sys.argv", [*args, "--out-dir", str(out)]),
        patch.object(team.subprocess, "run", side_effect=AssertionError),
    ):
        team.main()
    assert sorted(item.name for item in out.iterdir()) == ["pr-attribution.md", "transcript.md"]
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
    assert result["sha256"] == hashlib.sha256(transcript.encode()).hexdigest()
    assert "omitted" not in result


def test_preview_elision_requires_verbatim_content_and_closed_fence(tmp_path):
    card = T1 + ":::question\nWhich path?\n- [ ] One\n- [ ] Two\n:::"
    path = journal(
        tmp_path,
        message("msg_exact", T1 + f"Before\u2028separator\n\n````\n{card}\n````\nAfter."),
        message("msg_indented", T1 + f"````\n {card}\n````"),
        message("msg_open", T1 + f"````\n{card}"),
        message("msg_card", card),
    )
    part = prepare_draft(path, ROOT, after="msg_capture", until="msg_card").markdown
    assert part.count("Which path?") == 3
    assert "After." in part


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    executable = bin_dir / "gh"
    executable.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = auth ]; then\n'
        '  [ "$*" = "auth token --hostname github.com --no-refresh" ] || exit 90\n'
        '  [ -f "$GH_CONFIG_DIR/hosts.yml" ] || exit 91\n'
        "  ! read -r draft || exit 92\n"
        '  printf "%s\\n" "${GH_TEST_TOKEN-fake-token}"\n'
        '  exit "${GH_TEST_AUTH_EXIT:-0}"\n'
        "fi\n"
        'printf "%s\\n" "$@" >> "$GH_TEST_CALLS"\n'
        'printf "%s\\n" "$GH_HOST" "$GH_PROMPT_DISABLED" >> "$GH_TEST_CALLS"\n'
        '[ "$GH_TOKEN" = "fake-token" ] && [ -d "$GH_CONFIG_DIR" ] || exit 93\n'
        '[ ! -e "$GH_CONFIG_DIR/hosts.yml" ] && [ ! -e "$GH_CONFIG_DIR/config.yml" ] || exit 94\n'
        '/bin/cat > "$GH_TEST_STDIN"\n'
        'printf "%s\\n" "$GH_TEST_URL"\n'
        'printf "%s\\n" "$GH_TEST_ERROR" >&2\n'
        'exit "${GH_TEST_EXIT:-0}"\n'
    )
    executable.chmod(0o700)
    config_dir = tmp_path / "gh-config"
    config_dir.mkdir()
    (config_dir / "hosts.yml").write_text("github.com:\n    api_host: other.example.invalid\n")
    (config_dir / "config.yml").write_text("http_unix_socket: /private/custom.sock\n")
    monkeypatch.setenv("GH_CONFIG_DIR", str(config_dir))
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("GH_HOST", "wrong-host.example")
    monkeypatch.setenv("GH_PROMPT_DISABLED", "0")
    monkeypatch.setenv("GH_TEST_URL", "https://gist.github.com/example/ae210eed")
    monkeypatch.setenv("GH_TEST_CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("GH_TEST_STDIN", str(tmp_path / "stdin"))
    return tmp_path / "calls", tmp_path / "stdin"


def run_export(*args):
    with patch("sys.argv", ["workstream-thread", "export", ROOT, *map(str, args)]):
        team.main()


def test_ghost_transcript_range_is_bounded_and_screened(tmp_path, fake_gh, capsys):
    calls, stdin = fake_gh
    root = message("msg_side", "", thread_id="msg_side", ghost_of=ROOT)
    side = message("msg_ghost", T1 + "PRIVATE CANARY", thread_id="msg_side")
    end = message("msg_end", T1 + "Public discussion.")
    first = message("msg_first", "Public start.")
    path = journal(tmp_path, first, end)
    bounds = ["--journal", path, "--after", ROOT, "--until", "msg_end"]
    run_export(*bounds, "--transcript", "--json")
    before = json.loads(capsys.readouterr().out)
    journal(
        tmp_path,
        root,
        side,
        first,
        side | {"id": "msg_more", "body": "Initial"},
        side | {"id": "msg_more", "body": "Edited"},
        end,
        side | {"id": "msg_more", "body": "Future"},
    )
    run_export(*bounds, "--transcript", "--json")
    preview = json.loads(capsys.readouterr().out)
    text = preview["markdown"]
    assert text.count("## source: ghost") == 2
    assert (
        text.index("PRIVATE CANARY")
        < text.index("Public start.")
        < text.index("Edited")
        < text.index("Public discussion.")
    )
    assert "Initial" not in text and "Future" not in text
    assert preview["sha256"] == hashlib.sha256(text.encode()).hexdigest() != before["sha256"]
    for lower, upper in [(ROOT, "msg_more"), ("msg_more", "msg_end")]:
        with pytest.raises(TranscriptError, match="parent messages"):
            prepare_draft(path, ROOT, after=lower, until=upper)
    with pytest.raises(SystemExit):
        run_export(*bounds, "--gist", "--sha256", before["sha256"])
    assert "differs from the approved preview" in capsys.readouterr().err
    path.write_text(path.read_text().replace("PRIVATE CANARY", "ghp_" + "x" * 36))
    run_export("--journal", path, "--after", "msg_first", "--until", "msg_end", "--transcript")
    assert "Edited" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run_export(*bounds, "--gist")
    output = capsys.readouterr()
    assert "Possible credential" in output.err and "ghp_" not in output.err and not output.out
    assert not calls.exists()
    path.write_text(path.read_text().replace("ghp_" + "x" * 36, "PRIVATE CANARY"))
    run_export(*bounds, "--gist", "--sha256", preview["sha256"])
    assert stdin.read_bytes() == text.encode()


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--json",),
        ("--after", ROOT, "--until", "msg_capture"),
        ("--after", ROOT, "--until", "msg_capture", "--json"),
    ],
)
def test_legacy_export_requires_explicit_mode(args, capsys):
    with pytest.raises(SystemExit) as failed:
        run_export(*args, "--journal", "/missing")
    assert failed.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    assert all(flag in output.err for flag in ("--transcript", "--gist"))


def test_removed_command_has_no_alias(capsys):
    with patch("sys.argv", ["workstream-thread", "pr-transcript", ROOT]), pytest.raises(SystemExit) as failed:
        team.main()
    assert failed.value.code != 0
    assert "pr-transcript" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [(), ("--transcript",)])
def test_gist_receives_only_the_screened_markdown(tmp_path, fake_gh, capsys, flags):
    calls, stdin = fake_gh
    path = journal(tmp_path, message("msg_topic", T1 + "Screened non-ASCII discussion: é."))
    args = ["--journal", path, "--after", "msg_capture", "--until", "msg_topic"]
    run_export(*args, "--transcript", "--json")
    preview = json.loads(capsys.readouterr().out)
    assert preview["sha256"] == hashlib.sha256(preview["markdown"].encode()).hexdigest()
    assert not calls.exists()
    run_export(*args, "--gist", "--sha256", preview["sha256"], "--json", *flags)
    uploaded = json.loads(capsys.readouterr().out)
    assert uploaded["gist_url"] == "https://gist.github.com/example/ae210eed"
    assert uploaded["gist_url"] in uploaded["pr_attribution"]
    assert "GIST_URL" not in uploaded["pr_attribution"]
    assert uploaded["sha256"] == preview["sha256"]
    assert calls.read_text().splitlines() == ["gist", "create", "--filename", "transcript.md", "-", "github.com", "1"]
    assert stdin.read_bytes() == preview["markdown"].encode()
    assert str(path) not in uploaded["markdown"]
    assert "omitted" not in uploaded


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        (("--sha256", "0" * 64), "differs from the approved preview"),
        (("--metadata",), "--metadata"),
        (("--topic", TOPIC), "--topic"),
    ],
)
def test_gist_rejects_invalid_modes_and_digests_before_gh(tmp_path, fake_gh, capsys, flags, expected):
    calls, _ = fake_gh
    path = journal(tmp_path, message("msg_topic", T1 + "Discussion."))
    with pytest.raises(SystemExit):
        run_export("--journal", path, "--after", "msg_capture", "--until", "msg_topic", "--gist", *flags)
    output = capsys.readouterr()
    assert not output.out and not calls.exists()
    assert expected in output.err


@pytest.mark.parametrize(
    ("body", "diagnostic"),
    [
        ("", "No transcript turns were admitted"),
        (T1 + "ghp_" + "x" * 36, "Possible credential"),
    ],
)
def test_gist_zero_turn_and_credential_guards(tmp_path, fake_gh, capsys, body, diagnostic):
    calls, _ = fake_gh
    path = journal(tmp_path, message("msg_topic", body))
    with pytest.raises(SystemExit):
        run_export("--journal", path, "--after", "msg_capture", "--until", "msg_topic", "--gist")
    output = capsys.readouterr()
    assert diagnostic in output.err and not output.out
    assert "ghp_" not in output.err and not calls.exists()


@pytest.mark.parametrize(("token", "status"), [("", "0"), ("private\nmultiline", "0"), ("private", "1")])
def test_gist_requires_valid_auth_before_upload(tmp_path, fake_gh, monkeypatch, capsys, token, status):
    calls, stdin = fake_gh
    path = journal(tmp_path, message("msg_topic", T1 + "Discussion."))
    monkeypatch.setenv("GH_TEST_TOKEN", token)
    monkeypatch.setenv("GH_TEST_AUTH_EXIT", status)
    with pytest.raises(SystemExit):
        run_export("--journal", path, "--after", "msg_capture", "--until", "msg_topic", "--gist")
    output = capsys.readouterr()
    assert "No Gist upload was attempted" in output.err and "private" not in output.err
    assert not output.out and not calls.exists() and not stdin.exists()


@pytest.mark.parametrize(
    ("url", "status"),
    [
        ("https://gist.github.com.evil.test/user/abc", "0"),
        ("https://gist.github.com/user/abc\nsecond line", "0"),
        ("https://gist.github.com/user/abc", "1"),
        ("", "0"),
    ],
)
def test_gist_uncertain_result_is_not_retried_or_echoed(tmp_path, fake_gh, monkeypatch, capsys, url, status):
    calls, _ = fake_gh
    path = journal(tmp_path, message("msg_topic", T1 + "Discussion."))
    monkeypatch.setenv("GH_TEST_URL", url)
    monkeypatch.setenv("GH_TEST_EXIT", status)
    monkeypatch.setenv("GH_TEST_ERROR", "PRIVATE CHILD DIAGNOSTIC")
    with pytest.raises(SystemExit):
        run_export("--journal", path, "--after", "msg_capture", "--until", "msg_topic", "--gist")
    output = capsys.readouterr()
    assert "Could not verify" in output.err and "PRIVATE CHILD" not in output.err
    assert not output.out
    assert calls.read_text().splitlines().count("gist") == 1


def test_gist_reports_missing_gh(tmp_path, monkeypatch, capsys):
    path = journal(tmp_path, message("msg_topic", T1 + "Discussion."))
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(SystemExit):
        run_export("--journal", path, "--after", "msg_capture", "--until", "msg_topic", "--gist")
    output = capsys.readouterr()
    assert "Install GitHub CLI" in output.err and not output.out
