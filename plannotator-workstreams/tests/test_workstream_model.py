import json
from copy import deepcopy
from pathlib import Path
from random import Random
import subprocess
import sys
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import team
import workstream_model as model


class WorkstreamModelTest(unittest.TestCase):
    def test_reference_matches_generated_rules(self):
        path = SKILL / "references" / "collaboration.md"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text, model.synced_reference(text))
        edited = text.replace("A later decision supersedes this revision", "A stale rule", 1)
        self.assertEqual(model.synced_reference(edited), text)

    def test_direct_hook_entry_point_imports_without_site_packages(self):
        result = subprocess.run(
            [sys.executable, "-E", "-S", str(SKILL / "scripts" / "team.py"), "--help"],
            cwd=SKILL.parent, capture_output=True, text=True, check=True,
        )
        self.assertIn("subscriptions", result.stdout)
        self.assertIn("wait", result.stdout)

    def test_decision_and_topic_guards_cover_precedence(self):
        for facts, expected in (
            ((True, True, True), "Superseded"),
            ((False, True, True), "Shipped"),
            ((False, False, True), "Implementation reported"),
            ((False, False, False), "Decided"),
        ):
            replaced, attested, reported = facts
            actual = model.project_stage(model.DECISION_RULES, replaced=replaced, attested=attested, reported=reported)
            self.assertEqual(actual, expected)
        for facts, expected in (
            (("Shipped", True, True, True), "Shipped"),
            (("", True, True, True), "Closed"),
            (("", False, True, True), "Waiting"),
            (("", False, False, True), "Exploring"),
            (("", False, False, False), "Captured"),
        ):
            revision_stage, closed, waiting, exploring = facts
            actual = model.project_stage(model.TOPIC_RULES, revision_stage=revision_stage,
                                         closed=closed, waiting=waiting, exploring=exploring)
            self.assertEqual(actual, expected)

    def test_fixture_prefixes_with_seeded_native_question_updates(self):
        fixture_path = SKILL / "tests" / "fixtures" / "topic-lifecycle.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        random = Random(42)
        observed = set()
        for prefix in range(len(fixture["messages"]) + 1):
            for _ in range(8):
                messages = deepcopy(fixture["messages"][:prefix])
                for message in messages:
                    for question in message.get("questions", ()):
                        question["state"] = random.choice(("open", "picked", "sent", "closed", "superseded"))
                entries = team.decision_entries({**fixture, "messages": messages})
                for entry in entries:
                    self.assertIn(entry.stage, model.STAGE_STYLES)
                    if entry.topic:
                        observed.add(entry.stage)
                        if entry.topic.revision == "msg_revise":
                            self.assertTrue(all(report["id"] != "msg_late" for report, _ in entry.deliveries))
        self.assertEqual(observed, {"Captured", "Exploring", "Waiting", "Decided",
                                    "Implementation reported", "Shipped", "Superseded", "Closed"})

    def test_person_markers_remain_prose_and_native_questions_still_work(self):
        def post(mid, body, kind="person", **fields):
            return {"id": mid, "created_at": "2026-01-01T12:00:00Z",
                    "author": {"kind": kind}, "body": body, **fields}

        thread = {"messages": [
            post("msg_capture", "T1: Make a choice — A documented outcome → EXPLORE", "agent"),
            post("msg_q", "Topic: msg_capture/T1", "agent", questions=[
                {"key": "q", "prompt": "Choose?", "state": "sent",
                 "answer": {"selected": ["Yes"]}, "sent_reply_id": "msg_answer"},
            ]),
            post("msg_answer", "T1: A quote — This remains prose → EXPLORE"),
            post("msg_resolve", "decision: Recorded choice\nResolves: msg_capture/T1", "agent"),
            post("msg_reclass", "Topic: msg_capture/T1\nT1: An example — Just discussing the format → NOTE"),
            post("msg_unlinked", "Topic: msg_capture/T1\nNative card", questions=[
                {"key": "q2", "prompt": "Other question?", "state": "future_state",
                 "context": "Topic: msg_capture/T1"},
            ]),
            post("msg_replace", "decision: Quoted outcome\nSupersedes: msg_resolve\nResolves: msg_capture/T1"),
            post("msg_closed", "closed: An example\nResolves: msg_capture/T1"),
            post("msg_dropped", "dropped: An example\nResolves: msg_capture/T1"),
            post("msg_report", "Implements: msg_resolve\n\nShipped: An example"),
        ]}
        topic, standalone = team.decision_entries(thread)
        self.assertEqual(topic.topic.key, "msg_capture/T1")
        self.assertEqual(topic.topic.revision, "msg_resolve")
        self.assertEqual(topic.stage, "Decided")
        self.assertFalse(topic.deliveries)
        self.assertEqual(topic.topic.questions[0].stage, "Answered")
        self.assertIn("msg_answer", topic.topic.sources)
        self.assertEqual(standalone.stage, "Unknown")
        self.assertEqual(standalone.status, "Unknown (future_state)")
