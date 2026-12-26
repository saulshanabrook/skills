import unittest
from datetime import UTC, datetime

from plannotator_workstreams.workspace import status_evidence
from plannotator_workstreams.workstream_health import health_snapshot


class QuestionFollowThroughTest(unittest.TestCase):
    def test_native_prose_keeps_sibling_cards_and_uses_the_persons_reply(self):
        def post(mid, minute, body, kind="agent", **fields):
            return {
                "id": mid,
                "created_at": f"2026-12-01T18:{minute:02d}:00Z",
                "author": {"kind": kind},
                "body": body,
                **fields,
            }

        proof = {
            "reply_id": "msg_person",
            "quote": "Keep retries local.",
            "message_id": "msg_closure",
            "at": "2026-12-01T18:04:00Z",
        }
        cards = [
            {"key": "q-open", "prompt": "Check retention?", "state": "open"},
            {"key": "q-picked", "prompt": "Try again?", "state": "picked", "answer": {"selected": ["Hidden draft"]}},
            {
                "key": "q-sent",
                "prompt": "Publish notes?",
                "state": "sent",
                "choices": [{"label": "Yes"}],
                "answer": {"selected": ["Yes"]},
                "sent_reply_id": "msg_sent",
            },
            {
                "key": "q-policy",
                "prompt": "Share retries?",
                "state": "answered_in_reply",
                "answer": None,
                "sent_reply_id": None,
                "answered_in_reply": proof,
            },
            {
                "key": "q-limit",
                "prompt": "Add a limit?",
                "state": "answered_in_reply",
                "answer": None,
                "sent_reply_id": None,
                "answered_in_reply": {**proof, "quote": "Use three attempts."},
            },
        ]
        messages = [
            post("msg_capture", 0, "T1: Retry policy — Agree on a default → EXPLORE"),
            post("msg_card", 1, "Topic: msg_capture/T1", questions=cards),
            post("msg_sent", 2, "Answered 1 question", "person"),
            post("msg_person", 3, "Keep retries local. Use three attempts. More context here.", "person"),
            post("msg_closure", 4, "Recorded the two prose answers."),
        ]
        thread = {"thread_id": "msg_capture", "messages": messages}
        evidence = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual(
            [(row["reply"], [card["id"] for card in row["cards"]]) for row in evidence["owed"]],
            [("msg_sent", ["msg_card/q-sent"]), ("msg_person", ["msg_card/q-policy", "msg_card/q-limit"])],
        )
        self.assertEqual(
            [(card["id"], card["state"]) for card in evidence["open_questions"]],
            [("msg_card/q-open", "open"), ("msg_card/q-picked", "picked")],
        )
        self.assertNotIn("Hidden draft", str(evidence))
        self.assertNotIn("More context here", str(evidence))

        messages.extend(
            [
                post("msg_wrong", 5, "Applies: msg_closure\nRecorded the closure."),
                post("msg_single", 6, "Applies: msg_sent\nRecorded the sent choice."),
                post("msg_applied", 7, "Applies: msg_person, msg_card/q-policy\nRecorded policy."),
                post("msg_bare", 8, "Applies: msg_person\nAlready handled."),
            ]
        )
        evidence = status_evidence(messages, cards_available=True, owners={})
        self.assertEqual([card["id"] for card in evidence["owed"][0]["cards"]], ["msg_card/q-limit"])
        now = datetime(2026, 12, 1, 18, 15, tzinfo=UTC)
        self.assertEqual(
            health_snapshot(thread, now, sessions=[])["follow_through"],
            [{"type": "apply_answer", "source": "msg_person"}],
        )
        messages.append(post("msg_final", 9, "Applies: msg_person, msg_card/q-limit\nRecorded limit."))
        self.assertFalse(health_snapshot(thread, now, sessions=[])["follow_through"])

    def test_closed_cards_keep_native_answer_sources_without_pending_advisories(self):
        capture = {
            "id": "msg_capture",
            "author": {"kind": "agent"},
            "created_at": "2026-12-01T18:00:00Z",
            "body": "T1: Retry policy — Agree on a default → EXPLORE",
            "questions": [
                {"key": "q-choice", "prompt": "Use defaults?", "state": "closed", "sent_reply_id": "msg_selection"},
                {
                    "key": "q-prose",
                    "prompt": "Which scope?",
                    "state": "closed",
                    "answered_in_reply": {"reply_id": "msg_prose", "quote": "Keep it local."},
                },
            ],
        }
        replies = [
            {
                "id": "msg_selection",
                "author": {"kind": "person"},
                "created_at": "2026-12-01T18:01:00Z",
                "body": "Use defaults.",
            },
            {
                "id": "msg_prose",
                "author": {"kind": "person"},
                "created_at": "2026-12-01T18:02:00Z",
                "body": "Keep it local.",
            },
        ]
        self.assertFalse(status_evidence([capture, *replies], cards_available=True, owners={})["owed"])

    def test_prose_without_a_native_person_source_has_no_follow_through(self):
        def post(mid, body, kind="agent", **fields):
            return {"id": mid, "body": body, "author": {"kind": kind}, "created_at": "2026-12-01T18:00:00Z", **fields}

        cards = [
            {
                "key": "q-agent",
                "prompt": "Proceed?",
                "state": "answered_in_reply",
                "sent_reply_id": "msg_person",
                "answered_in_reply": {"reply_id": "msg_agent", "message_id": "msg_person", "quote": "Go ahead."},
            },
            {
                "key": "q-missing",
                "prompt": "Continue?",
                "state": "answered_in_reply",
                "answered_in_reply": {"reply_id": "msg_missing", "message_id": "msg_person", "quote": "Continue."},
            },
            {"key": "q-noanswer", "prompt": "Keep this?", "state": "answered_in_reply", "answered_in_reply": None},
        ]
        messages = [
            post("msg_card", "Review choices", questions=cards),
            post("msg_agent", "Go ahead."),
            post("msg_person", "A separate discussion.", "person"),
        ]
        self.assertFalse(status_evidence(messages, cards_available=True, owners={})["owed"])
