import json
import unittest

from plannotator_workstreams import team
from plannotator_workstreams.owners import Owner
from plannotator_workstreams.workspace import status_appends, status_evidence

CODEX = "00000000-0000-0000-0000-000000000001"
CLAUDE = "00000000-0000-0000-0000-000000000002"
AGENT = {"kind": "agent"}


def post(suffix, body, author=AGENT, *, day=1, **fields):
    return {
        "id": f"msg_{suffix}",
        "created_at": f"2026-12-{day:02d}T00:00:00Z",
        "author": author,
        "body": body,
        **fields,
    }


class StatusEvidenceTest(unittest.TestCase):
    def test_unscoped_cards_and_incomplete_coverage(self):
        messages = [
            post(
                "ask",
                "Questions",
                questions=[
                    {"key": "q-open", "prompt": "A?", "state": "open"},
                    {"key": "q-picked", "prompt": "B?", "state": "picked"},
                    {"key": "q-closed", "prompt": "C?", "state": "closed"},
                    {"key": "a-action", "prompt": "Run?", "state": "open"},
                    {"key": "q-secret", "kind": "secret", "prompt": "Secret?", "state": "open"},
                ],
            ),
        ]
        result = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual(result["card_coverage"], "verified")
        self.assertEqual([card["id"] for card in result["open_questions"]], ["msg_ask/q-open", "msg_ask/q-picked"])
        unknown = status_evidence(messages, cards_available=False, owners={})
        self.assertEqual(unknown, {"open_questions": [], "owed": [], "card_coverage": "unknown"})
        malformed = status_evidence([*messages, post("extra", "Broken", questions={})], cards_available=True, owners={})
        self.assertEqual(malformed, result | {"card_coverage": "unknown"})

    def test_only_a_later_explicit_current_answer_link_counts(self):
        card = {"key": "q-one", "prompt": "One?", "state": "sent", "sent_reply_id": "msg_answer"}
        messages = [
            post("ask", "Choose", questions=[card]),
            post("early", "Applies: msg_answer"),
            post("answer", "Yes", {"kind": "person"}),
            post("okay", "OK", reply_to="msg_answer"),
            post("note", "Applies: msg_answer", {"kind": "person"}),
            post("quoted", "> Applies: msg_answer"),
            post("late", "Prose\nApplies: msg_answer"),
            post("fenced", "~~~\nApplies: msg_answer\n~~~"),
            post("wrong", "Applies: msg_answer, msg_ask/q-other"),
            post("bare", "Applies: msg_ask/q-one"),
        ]
        result = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual([batch["reply"] for batch in result["owed"]], ["msg_answer"])
        messages.append(post("apply", "To: all\n\n**codex:** Topic: msg_old/T1\nApplies: msg_answer\nDone."))
        self.assertFalse(status_evidence(messages, cards_available=True, owners={})["owed"])
        revised = card | {"sent_reply_id": "msg_new"}
        messages.extend(
            [
                post("new", "Actually, no", {"kind": "person"}),
                post("ask", "Choose", questions=[revised]),
                post("stale", "Applies: msg_answer, msg_ask/q-one"),
            ]
        )
        self.assertEqual(status_evidence(messages, cards_available=True, owners={})["owed"][0]["reply"], "msg_new")
        messages.append(post("current", "Applies: msg_new, msg_ask/q-one"))
        self.assertFalse(status_evidence(messages, cards_available=True, owners={})["owed"])

    def test_shared_reply_cannot_become_a_single_card_receipt_after_sibling_revision(self):
        first = {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_answer"}
        second = first | {"key": "q-b", "prompt": "B?"}
        original = post("ask", "Questions", questions=[first, second])
        revised = post("ask", "Questions", questions=[first | {"sent_reply_id": "msg_new"}, second])
        messages = [
            post("answer", "Both", {"kind": "person"}),
            post("receipt", "Applies: msg_answer"),
            post("new", "Change A", {"kind": "person"}),
        ]
        for history in ([original, *messages, revised], [revised, *messages]):
            result = status_evidence(history, cards_available=True, owners={})
            self.assertEqual(
                [(row["reply"], row["cards"][0]["id"]) for row in result["owed"]],
                [
                    ("msg_new", "msg_ask/q-a"),
                    ("msg_answer", "msg_ask/q-b"),
                ],
            )

    def test_inactive_sibling_remains_evidence_that_a_reply_was_shared(self):
        first = {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_answer"}
        for state in ("picked", "closed", "superseded"):
            for reference in ({"sent_reply_id": "msg_answer"}, {"answered_in_reply": {"reply_id": "msg_answer"}}):
                with self.subTest(state=state, reference=reference):
                    sibling = {"key": "q-b", "prompt": "B?", "state": state} | reference
                    messages = [
                        post("ask", "Two choices", questions=[first, sibling]),
                        post("answer", "Both", {"kind": "person"}),
                        post("receipt", "Applies: msg_answer"),
                    ]
                    result = status_evidence(messages, cards_available=True, owners={})
                    self.assertEqual(result["card_coverage"], "verified")
                    self.assertEqual([card["id"] for row in result["owed"] for card in row["cards"]], ["msg_ask/q-a"])
                    self.assertEqual(
                        [card["id"] for card in result["open_questions"]], ["msg_ask/q-b"] if state == "picked" else []
                    )
                    messages.append(post("exact", "Applies: msg_answer, msg_ask/q-a"))
                    self.assertFalse(status_evidence(messages, cards_available=True, owners={})["owed"])

    def test_each_applies_line_keeps_its_own_card_selectors(self):
        first = {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_shared"}
        messages = [
            post("ask", "Two choices", questions=[first, first | {"key": "q-b"}]),
            post("other", "Unrelated", questions=[first | {"sent_reply_id": "msg_single"}]),
            post("shared", "Both", {"kind": "person"}),
            post("single", "Yes", {"kind": "person"}),
            post("mixed", "Applies: msg_single, msg_ask/q-a\nApplies: msg_shared, msg_other/q-a"),
        ]
        result = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual([len(batch["cards"]) for batch in result["owed"]], [2, 1])
        messages.append(post("exact", "Applies: msg_single\nApplies: msg_shared, msg_ask/q-b"))
        result = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual([card["id"] for row in result["owed"] for card in row["cards"]], ["msg_ask/q-a"])

    def test_answer_batches_keep_exact_cards_and_their_independent_owners(self):
        owners = {CODEX: Owner("codex", CODEX)}
        codex = {"kind": "agent", "session": CODEX}
        claude = {"kind": "agent", "host": "claude-code", "session": CLAUDE}
        record = {"key": "q-one", "prompt": "One?", "state": "sent", "sent_reply_id": "msg_reply"}
        messages = [
            post("capture", "T1: A decision — Need a choice → CONSENT"),
            post("codex", "Topic: msg_capture/T1", codex, questions=[record, record]),
            post("claude", "Topic: msg_capture/T1", claude, questions=[record | {"prompt": "Two?"}]),
            post("reply", "Person answers both cards.", {"kind": "person"}),
        ]
        initial = status_evidence(messages, cards_available=True, owners=owners)
        (batch,) = initial["owed"]
        self.assertIsNone(batch["owner"])
        self.assertEqual(batch["source_ids"], ["msg_codex", "msg_claude", "msg_reply"])
        self.assertEqual(
            [(card["id"], card["owner"]) for card in batch["cards"]],
            [
                ("msg_codex/q-one", {"host": "codex", "session": CODEX}),
                ("msg_claude/q-one", {"host": "claude", "session": CLAUDE}),
            ],
        )
        messages.append(
            post("apply", "Topic: msg_capture/T1\nApplies: msg_reply, msg_codex/q-one\nRecorded choice one.")
        )
        applied = status_evidence(messages, cards_available=True, owners=owners)
        (remaining,) = applied["owed"]
        self.assertEqual(remaining["id"], batch["id"])
        self.assertEqual(remaining["owner"], {"host": "claude", "session": CLAUDE})
        self.assertEqual([card["id"] for card in remaining["cards"]], ["msg_claude/q-one"])
        self.assertEqual(remaining["source_ids"], ["msg_claude", "msg_reply"])

    def test_validation_checks_every_supplied_append(self):
        capture = post("capture", "T1: Decide — Choose a design → CONSENT")
        for malformed in (
            {},
            capture | {"id": "other"},
            capture | {"created_at": "2026-12-01T00:00:00"},
            capture | {"author": {"kind": False}},
            capture | {"body": []},
        ):
            with (
                self.subTest(malformed=malformed),
                self.assertRaisesRegex(ValueError, "Invalid Inbox message metadata at append 2"),
            ):
                status_evidence([capture, malformed], cards_available=False, owners={})


def test_cursor_bounded_sidecar_distinguishes_separate_answers_from_shared_revisions(tmp_path, monkeypatch):
    journal = tmp_path / "messages.jsonl"
    monkeypatch.setattr(team, "journal_for", lambda *args, **kwargs: journal)
    first = {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_new"}
    second = first | {"key": "q-b", "prompt": "B?", "sent_reply_id": "msg_answer"}
    posts = [
        post("ask", "Two choices"),
        post("answer", "Choose B", {"kind": "person"}),
        post("receipt", "Applies: msg_answer"),
        post("new", "Choose A", {"kind": "person"}),
    ]
    posts = [message | {"thread_id": "msg_ask", "project_id": "project"} for message in posts]
    journal.write_text(
        "".join(
            json.dumps({"kind": "message", "seq": i * 10, "record": message}) + "\n"
            for i, message in enumerate(posts, 1)
        )
    )
    record = {
        "thread_id": "msg_ask",
        "project": {"root": str(tmp_path)},
        "messages": [posts[0] | {"questions": [first, second]}, *posts[1:]],
        "_inbox_cursor": 45,
    }
    for shared in (True, False):
        links = [(21, second), (41, first)]
        links.insert(1 if shared else 2, (22 if shared else 46, first | {"sent_reply_id": "msg_answer"}))
        events = []
        for seq, card in links:
            key = f"msg_ask/{card['key']}"
            native = card | {"id": key, "message_id": "msg_ask", "kind": "single", "project_id": "project"}
            events.append(json.dumps({"kind": "question", "id": key, "seq": seq, "record": native}) + "\n")
        (tmp_path / "questions.jsonl").write_text("".join(events))
        messages, cursor, _, _, history = status_appends(record, tmp_path)
        assert cursor == 45
        assert history["msg_new"] == {"msg_ask/q-a"}
        result = status_evidence(messages, cards_available=True, owners={}, reply_cards=history)
        assert [row["reply"] for row in result["owed"]] == (["msg_new", "msg_answer"] if shared else ["msg_new"])
