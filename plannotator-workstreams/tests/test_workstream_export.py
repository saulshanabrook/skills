import json
import os
import subprocess
import sys
from dataclasses import replace

import pytest

from plannotator_workstreams import handoffs, team, workstream_export

THREAD = "msg_thread"
SESSION = "53d1df66-19b0-4bb7-bb41-923d26fbaf83"
PRIVATE = "DO_NOT_EXPORT"
FOREIGN = "msg_ForeignSentinel"
MISSING = "msg_MissingSentinel"


def message(mid, hour, body, *, kind="agent", **fields):
    return {
        "id": mid,
        "thread_id": THREAD,
        "project_id": f"{PRIVATE}_PROJECT",
        "created_at": f"2026-12-01T{hour:02d}:00:00+01:00",
        "body": body,
        "author": {"kind": kind, "host": "codex", "session": SESSION, "name": f"{PRIVATE}_AUTHOR"},
        "subject": f"{PRIVATE}_SUBJECT",
        "thread_name": f"{PRIVATE}_TITLE",
        "attachments": [{"url": f"https://example.test/{PRIVATE}_ATTACHMENT"}],
        "extra": {"path": f"/Users/someone/{PRIVATE}_PATH", "token": f"{PRIVATE}_SECRET"},
    } | fields


def question(mid, **fields):
    card = {
        "id": f"{mid}/q-{PRIVATE}",
        "message_id": mid,
        "project_id": f"{PRIVATE}_PROJECT",
        "key": f"q-{PRIVATE}",
        "kind": "single",
        "position": 0,
        "prompt": f"{PRIVATE}_PROMPT",
        "revision": 0,
        "sent_revision": 0,
        "options": [{"text": f"{PRIVATE}_OPTION"}],
    }
    return card | fields


def write_journal(path, events, kind):
    path.write_text(
        "".join(
            json.dumps({"kind": kind, "seq": seq, "id": post["id"], "record": post}) + "\n" for seq, post in events
        ),
        encoding="utf-8",
    )


@pytest.fixture
def archive(tmp_path, monkeypatch):
    path = tmp_path / "inbox" / "projects" / f"{PRIVATE}_PROJECT"
    path.mkdir(parents=True)
    project = tmp_path / f"{PRIVATE}_DIRECTORY"
    project.mkdir()
    (path / "project.json").write_text(json.dumps({"record": {"root": str(project)}}), encoding="utf-8")
    journal = path / "messages.jsonl"
    sidecar = path / "questions.jsonl"
    capture = f"T1: {PRIVATE}_TOPIC — {PRIVATE}_NEED → EXPLORE\n\n:::question\n{PRIVATE}_TEXT\n:::"
    messages = [
        (1, message(THREAD, 1, f"{PRIVATE}_ROOT", kind="person")),
        (2, message("msg_capture", 2, capture)),
        (4, message("msg_foreign", 3, f"{PRIVATE}_FOREIGN", thread_id="msg_foreign")),
        (
            5,
            message(
                "msg_second",
                4,
                f"T1: {PRIVATE}_OTHER — {PRIVATE}_NEED → FIX\n\n:::question\n{PRIVATE}_TEXT2\n:::",
                questions={"raw": [f"{PRIVATE}_INLINE_CARD"]},
                steps=[{"title": f"{PRIVATE}_STEP", "state": {"name": f"{PRIVATE}_STATE"}}],
            ),
        ),
        (7, message("msg_answer", 5, f"{PRIVATE}_ANSWER", kind="person", reply_to="msg_capture")),
        (
            9,
            message(
                "msg_choice",
                6,
                f"Resolves: msg_capture/T1\ndecision: {PRIVATE}_CHOICE\n"
                f"Implementation: {PRIVATE}_EFFECT\nConsent: {PRIVATE}_CONSENT",
            ),
        ),
        (
            10,
            message(
                "msg_ship",
                7,
                f"Implements: msg_choice\nRef: /tmp/{PRIVATE}_DELIVERY\nReach: {PRIVATE}_REACH\n"
                f"Shipped: {PRIVATE}_OUTPUT\nDelegation: child={PRIVATE}_CHILD",
            ),
        ),
        (
            11,
            message(
                "msg_future",
                8,
                f"{PRIVATE}_AFTER",
                kind=f"{PRIVATE}_KIND",
                reply_to=f"msg_{PRIVATE.replace('_', '')}",
            ),
        ),
        (13, message("msg_capture", 2, capture.replace("EXPLORE", "CONSENT"))),
    ]
    opened = question("msg_capture")
    sent = opened | {
        "revision": 1,
        "sent_revision": 1,
        "sent_reply_id": "msg_answer",
        "answer": {"nested": [{"value": f"{PRIVATE}_CHOICE_VALUE"}]},
    }
    second = question("msg_second")
    picked = second | {
        "revision": 1,
        "picked_at": "2026-12-01T12:00:00+01:00",
        "answer": {"text": f"{PRIVATE}_PICKED_VALUE"},
    }
    write_journal(journal, messages, "message")
    write_journal(sidecar, [(3, opened), (6, second), (8, sent), (14, picked)], "question")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable = bin_dir / "plannotator"
    executable.write_text(
        '#!/bin/sh\n[ "$#" -eq 1 ] && [ "$1" = data-dir ] || exit 99\nprintf "%s\\n" "$EXPORT_TEST_DATA"\n',
        encoding="utf-8",
    )
    executable.chmod(0o700)
    monkeypatch.setenv("EXPORT_TEST_DATA", str(tmp_path))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return journal, sidecar, project


def cli(action, *args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "plannotator_workstreams.team", action, THREAD, *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )


def successful_output(action, *args):
    run = cli(action, *args)
    assert run.returncode == 0, run.stderr
    assert not run.stderr
    return run.stdout


def test_private_transcript_discloses_only_selected_bodies_and_names(archive):
    _, _, project = archive
    transcript = successful_output("history", "--project", project, "--markdown", "--limit", "2")
    transcript = transcript.replace(r"\_", "_")
    for suffix in ("_ROOT", "_TEXT", "_AUTHOR", "_TITLE"):
        assert PRIVATE + suffix in transcript
    for suffix in ("_SUBJECT", "_ATTACHMENT", "_SECRET", "_PROMPT", "_CHOICE_VALUE", "_FOREIGN", "_AFTER"):
        assert PRIVATE + suffix not in transcript
    assert SESSION not in transcript
    assert PRIVATE not in successful_output("export", "--metadata", "--project", project)


def test_export_latest_metadata_markdown_and_json_match_without_private_content(archive, tmp_path):
    journal, _, project = archive
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    stdout = successful_output("export", "--metadata", "--journal", journal, "--json")
    md = successful_output("export", "--metadata", "--journal", journal)
    assert stdout == successful_output("export", "--metadata", "--project", project, "--json")
    assert PRIVATE not in stdout + md
    assert SESSION not in stdout + md
    assert "msg_foreign" not in stdout + md
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "home").exists()

    data = json.loads(stdout)
    assert data["cutoff"] == {"mode": "latest", "source": "msg_capture", "cursor": 13}
    assert data["steps"] == {"coverage": "unavailable"}
    assert data["questions"] == {
        "boundary": "latest question journal",
        "coverage": "verified",
        "waiting_in_prefix": 1,
        "selected_states": [
            {"source": "msg_capture", "state": "sent", "reply": "msg_answer"},
            {"source": "msg_second", "state": "picked", "reply": None},
        ],
    }
    assert data["topics"][0]["stage"] == "Shipped"
    assert data["topics"][0]["process"] == "CONSENT"
    assert data["decisions"] == [
        {
            "source": "msg_choice",
            "stage": "Shipped",
            "superseded_by": None,
            "withdrawn_by": None,
            "sources": ["msg_choice", "msg_ship"],
        }
    ]
    assert data["timeline"][-1]["author"] == "other"
    assert data["timeline"][-1]["host"] is None
    assert data["timeline"][-1]["reply_to"] is None

    assert "latest · `msg_capture` · append 13" in md
    assert "Native steps unavailable" in md
    assert "Waiting on the person across the question prefix · 1" in md
    for row in data["timeline"]:
        assert (
            f"| {row['id']} | {row['at']} | {row['author']} | {row['host'] or '—'} | "
            f"{row['reply_to'] or '—'} | {', '.join(row['events']) or '—'} |"
        ) in md
    assert "| msg_capture/T1 | CONSENT | Shipped | msg_choice | msg_choice |" in md
    assert "| msg_choice | Shipped | — | — | msg_choice, msg_ship |" in md
    assert "| msg_capture | sent | msg_answer |" in md
    assert "| msg_second | picked | — |" in md


def test_export_exact_selected_interval_and_topic_match_audit_and_leave_history_raw(archive):
    journal, _, project = archive
    for scope, ids in (
        (("--after", "msg_answer", "--until", "msg_choice"), ["msg_choice"]),
        (("--topic", "msg_capture/T1"), ["msg_capture", "msg_answer", "msg_choice", "msg_ship"]),
    ):
        data = json.loads(successful_output("export", "--metadata", "--journal", journal, "--json", *scope))
        audit = json.loads(successful_output("audit", "--journal", journal, "--json", *scope))
        assert [row["id"] for row in data["timeline"]] == [row["id"] for row in audit["timeline"]] == ids
        assert data["questions"]["waiting_in_prefix"] == audit["interval"]["question_count"] == 1
        assert [row["state"] for row in data["questions"]["selected_states"]] == [
            row["state"] for row in audit["questions"]
        ]
        if scope[0] == "--after":
            assert data["cutoff"] == {"mode": "message", "source": "msg_choice", "cursor": 9}
            assert data["interval"]["after_at"] == "2026-12-01T04:00:00+00:00"
            assert data["interval"]["until_at"] == "2026-12-01T05:00:00+00:00"
            assert data["topics"][0]["process"] == "EXPLORE"
            assert data["topics"][0]["stage"] == "Decided"
            assert data["questions"]["selected_states"] == []
            assert data["questions"]["boundary"] == "message cutoff"
        else:
            assert [row["id"] for row in data["topics"]] == ["msg_capture/T1"]
    raw = successful_output("history", "--project", project, "--json")
    history = [json.loads(line) for line in raw.splitlines()]
    assert history[0]["message"]["body"] == f"{PRIVATE}_ROOT"
    assert history[1]["cursor"] == 2
    assert "CONSENT" in history[1]["message"]["body"]
    assert f"{PRIVATE}_STEP" in raw


def test_export_unknown_cards_and_append_cutoff(archive):
    journal, sidecar, _ = archive
    data = json.loads(
        successful_output("export", "--metadata", "--journal", journal, "--until", "msg_capture", "--json")
    )
    assert data["cutoff"] == {"mode": "message", "source": "msg_capture", "cursor": 2}
    assert data["questions"] == {
        "boundary": "message cutoff",
        "coverage": "unknown",
        "waiting_in_prefix": None,
        "selected_states": None,
    }
    assert [row["id"] for row in data["timeline"]] == [THREAD, "msg_capture"]

    with journal.open("ab") as stream:
        stream.write(b'{"kind":"message","seq":14,"record":{"body":"DO_NOT_EXPORT_INCOMPLETE')
    data = json.loads(successful_output("export", "--metadata", "--journal", journal, "--json"))
    assert data["cutoff"] == {"mode": "latest", "source": "msg_capture", "cursor": 13}
    assert data["questions"]["coverage"] == "unknown"

    sidecar.write_text(f'{{"record":{{"unexpected":"{PRIVATE}_MALFORMED"}}}}\n', encoding="utf-8")
    md = successful_output("export", "--metadata", "--journal", journal, "--until", "msg_choice")
    assert PRIVATE not in md
    assert "Coverage unknown" in md


def test_export_saved_headers_link_only_witnessed_records(archive):
    journal, sidecar, _ = archive
    topics = f"msg_capture/T1, {FOREIGN}/T1, {MISSING}/T1"
    references = f"{FOREIGN}, {MISSING}"
    write_journal(
        journal,
        [
            (1, message(THREAD, 1, "Request", kind="person")),
            (2, message("msg_capture", 2, "T1: Export — Record evidence → CONSENT\n\n:::question\nProceed?\n:::")),
            (3, message(FOREIGN, 3, "decision: Elsewhere\nT1: Foreign — Other work → FIX", thread_id=FOREIGN)),
            (5, message("msg_answer", 4, "Proceed", kind="person", reply_to="msg_capture")),
            (7, message("msg_original", 5, f"Resolves: {topics}\ndecision: First revision")),
            (
                8,
                message(
                    "msg_replacement",
                    6,
                    f"Supersedes: msg_original, {references}\nResolves: {topics}\n"
                    f"Applies: msg_answer, {FOREIGN}, {MISSING}/q-missing\ndecision: New revision",
                ),
            ),
            (
                9,
                message(
                    "msg_report", 7, f"Implements: msg_replacement, {references}\nShipped: Exported", reply_to=FOREIGN
                ),
            ),
            (
                10,
                message(
                    "msg_withdrawal",
                    8,
                    f"Topic: msg_replacement, {references}\nWithdrawn: Scope changed",
                    reply_to=MISSING,
                ),
            ),
        ],
        "message",
    )
    card = question("msg_capture")
    sent = card | {"revision": 1, "sent_revision": 1, "sent_reply_id": "msg_answer"}
    write_journal(sidecar, [(4, card), (6, sent)], "question")

    stdout = successful_output("export", "--metadata", "--journal", journal, "--json")
    md = successful_output("export", "--metadata", "--journal", journal)
    assert FOREIGN not in stdout + md
    assert MISSING not in stdout + md
    data = json.loads(stdout)
    assert data["questions"]["coverage"] == "verified"
    assert [row["id"] for row in data["topics"]] == ["msg_capture/T1"]
    assert data["topics"][0]["revisions"] == ["msg_original", "msg_replacement"]
    assert data["decisions"] == [
        {
            "source": "msg_original",
            "stage": "Superseded",
            "superseded_by": "msg_replacement",
            "withdrawn_by": None,
            "sources": ["msg_original", "msg_replacement"],
        },
        {
            "source": "msg_replacement",
            "stage": "Withdrawn",
            "superseded_by": None,
            "withdrawn_by": "msg_withdrawal",
            "sources": ["msg_replacement", "msg_report", "msg_withdrawal"],
        },
    ]


@pytest.mark.parametrize("reply", [FOREIGN, MISSING])
@pytest.mark.parametrize("reply_field", ["sent_reply_id", "answered_in_reply"])
def test_export_unverifiable_sidecar_reply_leaves_coverage_unknown(archive, reply, reply_field):
    journal, sidecar, _ = archive
    foreign = message(FOREIGN, 9, "Answer", kind="person", thread_id=FOREIGN, reply_to="msg_capture")
    with journal.open("a", encoding="utf-8") as stream:
        print(json.dumps({"kind": "message", "seq": 15, "record": foreign}), file=stream)
    sent = {"sent_revision": 1, "sent_reply_id": reply}
    prose = {"answered_in_reply": {"reply_id": reply}}
    card = question("msg_capture", revision=1, **(sent if reply_field == "sent_reply_id" else prose))
    write_journal(sidecar, [(8, card), (14, question("msg_second"))], "question")

    stdout = successful_output("export", "--metadata", "--journal", journal, "--json")
    md = successful_output("export", "--metadata", "--journal", journal)
    assert reply not in stdout + md
    assert json.loads(stdout)["questions"] == {
        "boundary": "latest question journal",
        "coverage": "unknown",
        "waiting_in_prefix": None,
        "selected_states": None,
    }
    assert "Coverage unknown" in md


def test_export_filters_unwitnessed_ids_and_new_labels_from_projection(archive, monkeypatch):
    journal, _, _ = archive
    # The current decision model derives IDs and labels from the replayed prefix.
    capture = team.Topic(
        "msg_capture/T1", "", "", PRIVATE, "", True, revision=FOREIGN, revisions=["msg_choice", MISSING]
    )
    topic = team.DecisionEntry("msg_capture", "", "", "", PRIVATE, topic=capture, related=(FOREIGN,))
    invalid_keys = (f"{FOREIGN}/T1", "msg_capture/T0", "msg_capture/t2")
    invalid_topics = [replace(topic, topic=replace(capture, key=key)) for key in invalid_keys]
    entries = team.DecisionEntries([topic, *invalid_topics], ())
    decision = team.DecisionEntry("msg_choice", "", "", "", PRIVATE, replaced_by=FOREIGN, withdrawal_source=MISSING)
    entries.revisions = {"msg_choice": decision, FOREIGN: replace(decision, message_id=FOREIGN)}
    monkeypatch.setattr(team, "decision_entries", lambda _: entries)
    monkeypatch.setitem(handoffs.HOST_ALIASES, "codex", PRIVATE)

    data = workstream_export.export_evidence(journal, THREAD)
    assert all(row["host"] is None for row in data["timeline"])
    assert data["topics"] == [
        {
            "id": "msg_capture/T1",
            "process": None,
            "stage": "Unknown",
            "decision": None,
            "revisions": ["msg_choice"],
            "sources": ["msg_capture", "msg_choice"],
        }
    ]
    assert data["decisions"] == [
        {
            "source": "msg_choice",
            "stage": "Unknown",
            "superseded_by": None,
            "withdrawn_by": None,
            "sources": ["msg_choice"],
        }
    ]


def test_export_filters_unwitnessed_reply_from_sidecar_projection(archive, monkeypatch):
    journal, _, _ = archive
    # The archive currently verifies that the reply is present in the same thread.
    cards = {"msg_capture": [{"key": "q-1", "prompt": "Proceed?", "state": "sent", "sent_reply_id": FOREIGN}]}
    monkeypatch.setattr(workstream_export, "archived_questions", lambda *args, **kwargs: cards)
    data = workstream_export.export_evidence(journal, THREAD)
    assert data["questions"]["selected_states"] == [{"source": "msg_capture", "state": "sent", "reply": None}]


@pytest.mark.parametrize("bound", ["after", "until"])
def test_export_evidence_rejects_topic_with_message_bounds(archive, bound):
    journal, _, _ = archive
    with pytest.raises(ValueError, match="Use --topic or message bounds"):
        workstream_export.export_evidence(journal, THREAD, topic="msg_capture/T1", **{bound: "msg_choice"})


@pytest.mark.parametrize("metadata", [{"author": {"kind": []}}, {"body": [PRIVATE]}, {"created_at": PRIVATE}])
def test_export_cli_rejects_invalid_message_metadata(archive, metadata):
    journal, _, _ = archive
    root = message(THREAD, 1, "Request", kind="person")
    invalid = message("msg_invalid", 2, "Invalid record") | metadata
    write_journal(journal, [(1, root), (2, invalid)], "message")
    result = cli("export", "--metadata", "--journal", journal, "--json")
    assert result.returncode == 1
    assert result.stderr == "Invalid Inbox message metadata at append 2\n"
    assert not result.stdout


@pytest.mark.parametrize(
    "flags",
    [
        ("--mark-read",),
        ("--raw",),
        ("--topic", "msg_capture/T1", "--until", "msg_choice"),
        ("--topic", "msg_foreign/T1"),
        ("--after", "msg_foreign"),
        ("--after", "3"),
        ("--after", "msg_choice", "--until", "msg_answer"),
    ],
)
def test_export_rejects_unsupported_options_and_invalid_boundaries(archive, flags):
    journal, _, _ = archive
    result = cli("export", "--metadata", "--journal", journal, *flags)
    assert result.returncode != 0
    assert not result.stdout


def test_export_rejects_multiple_sources_and_suppresses_bad_record_paths(archive):
    journal, _, project = archive
    assert cli("export", "--metadata", "--project", project, "--journal", journal).returncode == 2
    journal.unlink()
    result = cli("export", "--metadata", "--journal", journal)
    assert result.returncode == 1
    assert result.stderr == "Unable to read the selected Inbox journal\n"
    assert not result.stdout
