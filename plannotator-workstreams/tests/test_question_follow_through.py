import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import team  # noqa: E402 - import the checked-out scripts
from workspace import decision_detail_sections, render_decision_overview  # noqa: E402 - import the checked-out scripts
from workstream_health import flow_and_outcomes  # noqa: E402 - import the checked-out scripts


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
        entries = team.decision_entries(thread)
        (entry,) = entries
        self.assertEqual(entry.stage, "Waiting")
        self.assertEqual(entry.activity, "2026-12-01T18:03:00Z")
        self.assertEqual(
            [card.status for card in entry.topic.questions],
            ["Open", "Pending (unsent pick)", "Answered", "Answered (in reply)", "Answered (in reply)"],
        )
        self.assertIn("msg_person", entry.topic.sources)
        self.assertNotIn("msg_closure", entry.topic.sources)
        overview = render_decision_overview(thread, entries, 100)
        self.assertIn("! answer needs follow-through", overview)
        self.assertIn("+2 more", overview)

        (detail,) = decision_detail_sections(thread, entries, entries, human=True)
        _, body, discussion, sources = detail
        self.assertIn("Answered (in reply)\n\nPending follow-through\n\n**Answer**\n\nKeep retries local.", body)
        self.assertIn("**Selected:** Yes", body)
        self.assertNotIn("Hidden draft", body)
        self.assertNotIn("More context here", body)
        self.assertIn("msg_person", [message_id for _, _, message_id in discussion])
        self.assertEqual([mid for label, mid in sources if label == "Reply"], ["msg_sent", "msg_person", "msg_person"])
        report = team.render_decisions(thread, entries)
        self.assertIn("Reply `msg_person`\n  > Keep retries local.", report)

        messages.extend(
            (
                post("msg_wrong", 5, "Applies: msg_closure\ndecision: Record the closure"),
                post("msg_single", 6, "Applies: msg_card/q-policy, msg_sent\ndecision: Record two answers"),
            )
        )
        entries = team.decision_entries(thread)
        self.assertEqual([card.question_key for card in entries[0].topic.pending_questions], ["q-limit"])
        now = datetime(2026, 12, 1, 18, 15, tzinfo=UTC)
        _, findings = flow_and_outcomes(thread, entries, now)
        self.assertEqual(findings, [{"type": "apply_answer", "source": "msg_person", "topic": "msg_capture/T1"}])

        messages.append(post("msg_applied", 7, "Applies: msg_person\nT1: Verify the limit — Check compliance → FIX"))
        entries = team.decision_entries(thread)
        self.assertEqual(entries[0].stage, "Waiting")
        self.assertFalse(entries[0].topic.pending_questions)
        self.assertFalse(flow_and_outcomes(thread, entries, now)[1])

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
        (entry,) = team.decision_entries({"messages": [capture, *replies]})
        self.assertTrue(all(reply["id"] in entry.topic.sources for reply in replies))
        self.assertEqual(entry.activity, capture["created_at"])
        self.assertFalse(entry.topic.pending_questions)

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
        (entry,) = team.decision_entries(
            {
                "messages": [
                    post("msg_card", "T1: Review choices — Check decisions → CONSENT", questions=cards),
                    post("msg_agent", "Go ahead."),
                    post("msg_person", "A separate discussion.", "person"),
                ]
            }
        )
        self.assertEqual(entry.stage, "Exploring")
        self.assertNotIn("msg_person", entry.topic.sources)
        self.assertFalse(entry.topic.pending_questions)
