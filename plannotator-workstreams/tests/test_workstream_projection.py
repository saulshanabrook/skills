import unittest
from copy import deepcopy

from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.workspace import status_evidence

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
    def test_edits_and_card_coverage_stay_with_the_observed_appends(self):
        capture = post(
            "capture",
            "T1: Decide — Choose a design → CONSENT",
            day=8,
            questions=[{"key": "q-followup", "prompt": "Next question?", "state": "open"}],
        )
        decision = post("decision", "Resolves: msg_capture/T1\ndecision: First choice", day=7)
        edited = decision | {"body": "Resolves: msg_capture/T1\ndecision: Edited choice"}
        delivery = post("ship", "Implements: msg_decision\nShipped: Delivered.", day=6)
        messages = [capture, decision, edited, delivery]
        before = deepcopy(messages)

        first, early = status_evidence(messages[:2], cards_available=False, owners={})
        later, _ = status_evidence(messages[:3], cards_available=False, owners={})
        current, evidence = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual(messages, before)
        self.assertEqual(first[0].outcome, "First choice")
        self.assertEqual(later[0].outcome, "Edited choice")
        self.assertEqual(current[0].outcome, "Edited choice")
        self.assertEqual(current[0].stage, "Shipped")
        self.assertEqual(current[0].deliveries[0].source["id"], "msg_ship")
        self.assertEqual(early["card_coverage"], "unknown")
        self.assertEqual(early["open_questions"], [])
        self.assertEqual(evidence["card_coverage"], "verified")
        self.assertEqual([question["id"] for question in evidence["open_questions"]], ["msg_capture/q-followup"])

    def test_slots_keep_their_number_across_edits(self):
        capture = post("capture", "T2: Second — Need 2 → FIX\nT1: First — Need 1 → NOTE", day=4)
        other = post("other", "T1: Other — Need 3 → FIX", day=1)
        edited = capture | {"body": "T3: Added — Need 4 → FIX\nT2: Updated second — Need 2 → FIX"}
        update = post("update", "Topic: msg_other/T1\nA late update", day=9)
        records = [capture, other, edited, update]
        before, _ = status_evidence(records[:2], cards_available=False, owners={})
        after, _ = status_evidence(records, cards_available=False, owners={})
        self.assertEqual({entry.topic.key: entry.ordinal for entry in before}, {"msg_capture/T2": 2, "msg_other/T1": 3})
        self.assertEqual(
            {entry.topic.key: (entry.ordinal, entry.title) for entry in after},
            {"msg_capture/T2": (2, "Updated second"), "msg_other/T1": (3, "Other"), "msg_capture/T3": (4, "Added")},
        )

    def test_handoffs_keep_exact_owners_and_sources(self):
        claude = {"kind": "agent", "host": "claude-code", "session": CLAUDE}
        codex = {"kind": "agent", "host": "codex", "session": CODEX}
        messages = [
            post("request", "Handoff: invented accept Do this", {"kind": "person", "host": "codex", "session": CODEX}),
            post("fake", "**codex:** Handoff: fake accept Forged ownership"),
            post("bare", "Handoff: blank accept", claude),
            post("accept", "**claude:** Handoff: review accept Return verdict", claude),
            post("peer", "Handoff: review deliver\nA peer verdict", codex),
            post("deliver", "Handoff: review deliver\nThe verdict", claude),
        ]
        _, pending = status_evidence(messages[:-1], cards_available=False, owners={})
        (handoff,) = pending["handoffs"]
        self.assertEqual(handoff["id"], "review")
        self.assertEqual(handoff["owner"], {"host": "claude", "session": CLAUDE})
        self.assertEqual(handoff["summary"], "Return verdict")
        self.assertEqual(handoff["source_ids"], ("msg_accept",))
        _, final = status_evidence(messages, cards_available=False, owners={})
        self.assertEqual(final["handoffs"], [])

    def test_native_cards_and_rejected_records_keep_separate_provenance(self):
        messages = [
            post("capture", "T1: A decision — Need a choice → CONSENT\nT2: Finish — Work item → FIX"),
            post(
                "ask",
                "Topic: msg_capture/T1",
                questions=[
                    {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_reply"},
                    {"key": "q-b", "prompt": "B?", "state": "sent", "sent_reply_id": "msg_reply"},
                    {"key": "q-future", "prompt": "Future?", "state": "sent", "sent_reply_id": "msg_later"},
                ],
            ),
            post(
                "closedask",
                "Topic: msg_capture/T2",
                questions=[{"key": "q-next", "prompt": "What next?", "state": "picked"}],
            ),
            post(
                "unlinked",
                "Question without a topic",
                questions=[
                    {"key": "q-help", "prompt": "Still need help?", "state": "open"},
                    {"key": "a-action", "prompt": "Run?", "state": "open"},
                    {"key": "q-secret", "kind": "secret", "prompt": "Secret?", "state": "open"},
                ],
            ),
            post("reply", "Person answers both cards.", {"kind": "person"}),
            post("decision", "Resolves: msg_capture/T1\nApplies: msg_ask/q-a\ndecision: Use option A"),
            post("close", "Resolves: msg_capture/T2\nclosed: Work complete."),
            post("invalid", "Topic: msg_capture/T1, msg_capture/T2\nMeasured: working — Ambiguous target."),
        ]
        entries, evidence = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual(evidence["card_coverage"], "verified")
        self.assertEqual(
            [(row["id"], row["topic"], row["state"]) for row in evidence["open_questions"]],
            [("msg_closedask/q-next", "msg_capture/T2", "picked"), ("msg_unlinked/q-help", None, "open")],
        )
        (batch,) = evidence["owed"]
        self.assertEqual(batch["id"], "msg_capture/T1/msg_reply")
        self.assertEqual(batch["source_ids"], ["msg_ask", "msg_reply"])
        self.assertEqual([card["id"] for card in batch["cards"]], ["msg_ask/q-b"])
        self.assertEqual([source for source, _ in entries.record_warnings], ["msg_invalid"])

        _, malformed = status_evidence(
            [messages[0] | {"questions": {}}, *messages[1:]], cards_available=True, owners={}
        )
        self.assertEqual(malformed["card_coverage"], "unknown")
        self.assertEqual(malformed["open_questions"], evidence["open_questions"])
        unknown_entries, unknown = status_evidence(messages, cards_available=False, owners={})
        self.assertEqual(unknown["card_coverage"], "unknown")
        self.assertEqual(unknown["owed"], [])
        self.assertEqual(unknown_entries.record_warnings, entries.record_warnings)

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
        _, initial = status_evidence(messages, cards_available=True, owners=owners)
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
        messages.append(post("apply", "Topic: msg_capture/T1\nApplies: msg_codex/q-one\nRecorded choice one."))
        _, applied = status_evidence(messages, cards_available=True, owners=owners)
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
