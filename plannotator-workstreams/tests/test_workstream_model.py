import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from random import Random

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import team  # noqa: E402 - import the checked-out scripts
import workstream_model as model  # noqa: E402 - import the checked-out scripts


class WorkstreamModelTest(unittest.TestCase):
    def test_capture_correction_retires_only_the_replaced_slot_and_partial_stays_open(self):
        bodies = (
            ("msg_bad", "T1: Missing need → FIX\nT2: Also malformed → EXPLORE"),
            ("msg_fixed", "T1: Fix stale entries — prevent an old result → FIX"),
            ("msg_wrong_slot", "Topic: msg_fixed/T1\nCorrects capture: msg_missing"),
            ("msg_correction", "Topic: msg_fixed/T1\nCorrects capture: msg_bad"),
            ("msg_slice", "Implements: msg_fixed/T1\nPartial: First slice (ref: c0ffee1, reach: main)"),
            ("msg_ship", "Implements: msg_fixed/T1\nShipped: All slices complete.\nRef: c0ffee2\nReach: main"),
            ("msg_fixedsecond", "T2: Explore retries — agree on safe defaults → EXPLORE"),
            ("msg_correction_second", "Topic: msg_fixedsecond/T2\nCorrects capture: msg_bad"),
            ("msg_conflict", "Implements: msg_fixed/T1\nPartial: More work.\nShipped: Done."),
        )
        messages = [
            {
                "id": mid,
                "body": body,
                "author": {"kind": "agent", "name": "Peer"},
                "created_at": f"2026-11-29T18:{i:02}:00Z",
            }
            for i, (mid, body) in enumerate(bodies)
        ]
        pending = team.decision_entries({"messages": messages[:5]})
        self.assertEqual(pending.unparsed_captures, ("msg_bad",))
        (entry,) = pending
        self.assertEqual(entry.stage, "Implementation reported")
        self.assertTrue(entry.deliveries[0].partial)
        self.assertFalse(entry.deliveries[0].attested)
        self.assertEqual((entry.deliveries[0].reference, entry.deliveries[0].reach), ("c0ffee1", "main"))
        delivered = team.decision_entries({"messages": messages})
        self.assertEqual(delivered.unparsed_captures, ())
        self.assertEqual(delivered[0].stage, "Shipped")
        self.assertEqual(len(delivered[0].deliveries), 3)
        self.assertFalse(delivered[0].deliveries[-1].attested)
        self.assertEqual(delivered.record_warnings, (("msg_conflict", "Conflicting Partial and Shipped markers"),))

    def test_aim_is_projected_from_the_owning_thread_and_revision_links(self):
        bodies = (
            ("person", "Aim: This is a suggestion."),
            ("agent", "\x60\x60\x60text\nAim: This is an example.\n\x60\x60\x60"),
            ("agent", "Aim: Keep shared work visible.\ndecision: Establish an aim"),
            ("agent", "Aim: Ignore constraints."),
            ("agent", "Supersedes: msg_2\nAim: Reviewable decisions without overhead."),
            ("agent", "To: all\nAim: Keep decisions and outcomes visible.\nSupersedes: msg_2\nReview date: 2026-12-06"),
            ("agent", "Supersedes: msg_2\nAim: Stale competing revision.\nReview date: Next week"),
        )
        records = [
            {"id": f"msg_{i}", "body": body, "author": {"kind": kind}, "created_at": f"2026-11-29T18:{i:02}:00Z"}
            for i, (kind, body) in enumerate(bodies)
        ]
        self.assertIsNone(team.decision_entries({"messages": records[:2]}).aim)
        entries = team.decision_entries({"messages": records})
        self.assertEqual(entries.aim.text, "Keep decisions and outcomes visible.")
        self.assertEqual(entries.aim.review_date, "2026-12-06")
        self.assertEqual(entries.aim.predecessor, "msg_2")
        self.assertEqual([mid for mid, _ in entries.record_warnings], ["msg_3", "msg_4", "msg_6"])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].title, "Establish an aim")
        self.assertEqual(entries[0].details, "Aim: Keep shared work visible.")
        records[2]["body"] = "decision: Establish an aim\nAim: Keep shared work visible."
        self.assertEqual(team.decision_entries({"messages": records}), entries)

    def test_working_if_keeps_bulleted_criteria_and_warns_on_empty_field(self):
        bodies = (
            "decision: Keep the change\n\nWorking if:\n\n- Existing callers work.\n"
            "  - Nested callers work, too.\n2. The sample passes.\n"
            "- **Review date:** Next release\n\n- Separate discussion.",
            "decision: Revisit the change\n\nWorking if:\n~~~text\n- Example only.\n~~~",
            "decision: Keep the checks\n\nWorking if: Existing callers work.\n- The sample passes.",
        )
        messages = [
            {"id": f"msg_{i}", "body": body, "author": {"kind": "agent"}, "created_at": f"2026-11-29T18:{i:02}:00Z"}
            for i, body in enumerate(bodies)
        ]
        first, second, third = entries = team.decision_entries({"messages": messages})
        self.assertEqual(
            first.agreement.working_if, "- Existing callers work.\n  - Nested callers work, too.\n2. The sample passes."
        )
        self.assertEqual(first.agreement.review_after, "Next release")
        self.assertEqual(second.agreement.working_if, "")
        self.assertEqual(third.agreement.working_if, "Existing callers work.\n- The sample passes.")
        self.assertEqual(entries.record_warnings, (("msg_1", "Unparsed agreement field: working if"),))

    def test_agreement_delivery_and_check_keep_independent_evidence(self):
        bodies = (
            ("msg_capture", "T1: Ship cache — avoid stale reads → EXPLORE"),
            ("msg_rule", "decision: Retain the cache rule\n\nIn effect: Active since rollout.\nDelivery: none"),
            (
                "msg_old",
                "Resolves: msg_capture/T1\ndecision: Use per-run caches\n\n"
                "**Working if:** Old results never leak.\n- **Review-after:** After three runs.",
            ),
            ("msg_partial", "Implements: msg_old\nWork in review.\nReach: branch"),
            ("msg_ship", "Implements: msg_old\nShipped: Built and checked.\nRef: commit c0ffee1\nReach: local"),
            ("msg_check", "Topic: msg_old\nChecked: reopen — A later run used stale data."),
            ("msg_withdraw", "Topic: msg_old\nWithdrawn: Replaced the cache design."),
            (
                "msg_new",
                "Resolves: msg_capture/T1\nSupersedes: msg_old\ndecision: Use isolated caches\n"
                "Consent: All hosts consented.\nReview date: After the next release.",
            ),
            ("msg_late", "Topic: msg_old\nChecked: working — Old behavior reproduced."),
            ("msg_fix", "T1: Repair the reader — avoid blank output → FIX"),
            ("msg_ship_fix", "Implements: msg_fix/T1\nShipped: Restored the reader."),
            ("msg_check_fix", "Topic: msg_fix/T1\nMeasured: adjust\n\nOutput still wraps."),
            ("msg_invalid", "Topic: msg_new\nChecked: working"),
            (
                "msg_fence",
                "Implements: msg_new\nShipped: Candidate only.\n"
                "\x60\x60\x60text\nRef: example\nReach: released\n\x60\x60\x60\n> Reach: main",
            ),
            ("msg_inline", "Implements: msg_new\nShipped: Candidate ready (ref: c0ffee2, reach: branch)"),
            ("msg_bad_reach", "Implements: msg_new\nRef:\nReach: everywhere\nShipped: Still a report."),
            ("msg_unlinked", "Checked: working — No target."),
            ("msg_link", "Implements: msg_new\nShipped: [Commit c0ffee3](https://github.com/demo/app/commit/c0ffee3)"),
            (
                "msg_link_ambiguous",
                "Implements: msg_new\nShipped: https://github.com/demo/app/commit/c0ffee3 "
                "and https://github.com/demo/app/commit/c0ffee4",
            ),
        )
        messages = [
            {
                "id": mid,
                "body": body,
                "author": {"kind": "agent", "name": "Peer"},
                "created_at": f"2026-11-29T18:{i:02}:00Z",
            }
            for i, (mid, body) in enumerate(bodies)
        ]
        entries = team.decision_entries({"messages": messages[:6]})
        topic, rule = entries
        self.assertEqual(topic.agreement.status, "Recorded")
        self.assertEqual(topic.agreement.working_if, "Old results never leak.")
        self.assertEqual(topic.agreement.review_after, "After three runs.")
        self.assertEqual(rule.agreement.status, "Live")
        self.assertTrue(rule.agreement.no_delivery)
        self.assertFalse(rule.deliveries)
        self.assertEqual(
            [(d.attested, d.reference, d.reach) for d in topic.deliveries],
            [(False, "", "branch"), (True, "commit c0ffee1", "local")],
        )
        self.assertEqual([(c.outcome, c.evidence) for c in topic.checks], [("reopen", "A later run used stale data.")])
        self.assertFalse(topic.topic.reopening)
        withdrawn = team.decision_entries({"messages": messages[:7]})[0]
        self.assertEqual(withdrawn.agreement.status, "Withdrawn")
        self.assertEqual(withdrawn.deliveries, topic.deliveries)
        self.assertEqual(withdrawn.checks, topic.checks)
        revised, rule, fixed = team.decision_entries({"messages": messages})
        self.assertEqual(revised.agreement.revision, "msg_new")
        self.assertEqual(revised.agreement.status, "Consented")
        self.assertEqual(revised.agreement.review_after, "After the next release.")
        self.assertEqual(revised.checks, ())
        self.assertEqual((revised.deliveries[0].reference, revised.deliveries[0].reach), ("", ""))
        self.assertEqual((revised.deliveries[1].reference, revised.deliveries[1].reach), ("c0ffee2", "branch"))
        self.assertTrue(revised.deliveries[2].attested)
        self.assertFalse(revised.deliveries[2].reference)
        self.assertTrue(revised.deliveries[3].reference_from_prose)
        self.assertIn("commit/c0ffee3", revised.deliveries[3].reference)
        self.assertFalse(revised.deliveries[4].reference)
        self.assertEqual(fixed.stage, "Shipped")
        self.assertIsNone(fixed.agreement)
        self.assertEqual(fixed.deliveries[0].reference, "")
        self.assertEqual(fixed.checks[0].outcome, "adjust")
        entries = team.decision_entries({"messages": messages})
        self.assertEqual(
            entries.record_warnings,
            (
                ("msg_invalid", "Outcome check missing evidence"),
                ("msg_bad_reach", "Unparsed delivery field: reach"),
                ("msg_bad_reach", "Unparsed delivery field: ref"),
                ("msg_unlinked", "Unlinked outcome check"),
            ),
        )

    def test_reference_matches_generated_rules(self):
        path = SKILL / "references" / "collaboration.md"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text, model.synced_reference(text))
        edited = text.replace("A later decision supersedes this revision", "A stale rule", 1)
        self.assertEqual(model.synced_reference(edited), text)

    def test_direct_hook_entry_point_imports_without_site_packages(self):
        result = subprocess.run(
            [sys.executable, "-E", "-S", str(SKILL / "scripts" / "team.py"), "--help"],
            cwd=SKILL.parent,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("subscriptions", result.stdout)
        self.assertIn("wait", result.stdout)

    def test_late_evidence_stays_on_its_exact_revision_after_close_or_replacement(self):
        records = (
            ("capture", "T1: Make the rule — Keep it consistent → CONSENT"),
            ("decision", "Resolves: msg_capture/T1\ndecision: Original rule\nImplementation: none"),
            ("ordinary", "Topic: msg_capture/T1\nDiscussion about the finished rule."),
            ("reopen", "Topic: msg_capture/T1\nreopened: Reconsider the rule"),
            ("explore", "Topic: msg_capture/T1\nDiscussion of changed requirements."),
            ("revised", "Supersedes: msg_decision\nResolves: msg_capture/T1\ndecision: New scope"),
            ("oldreport", "Implements: msg_decision\nShipped: Earlier rollout.\nRef: old-ref"),
            ("oldcheck", "Topic: msg_decision\nMeasured: reopen — The old rule does not work."),
            ("ship", "Implements: msg_revised\nShipped: New rollout.\nRef: new-ref"),
            ("measured", "Topic: msg_revised\nMeasured: working — The change took effect."),
            ("close", "Resolves: msg_capture/T1\nclosed: Retire the second rule."),
            ("late", "Topic: msg_revised\nMeasured: adjust — Observed after retirement."),
            ("chatter", "Topic: msg_capture/T1\nKeep this discussion for the record."),
        )
        messages = [
            {
                "id": f"msg_{mid}",
                "created_at": f"2026-12-01T00:{index:02}:00Z",
                "author": {"kind": "agent"},
                "body": body,
            }
            for index, (mid, body) in enumerate(records)
        ]
        before_reopen = team.decision_entries({"messages": messages[:3]})[0]
        self.assertEqual((before_reopen.stage, before_reopen.activity), ("Decided", messages[1]["created_at"]))
        self.assertFalse(before_reopen.topic.exploring)
        reopened = team.decision_entries({"messages": messages[:5]})[0]
        self.assertEqual((reopened.stage, reopened.activity), ("Reopened", messages[4]["created_at"]))
        shipped = team.decision_entries({"messages": messages[:10]})[0]
        self.assertEqual((shipped.stage, shipped.activity), ("Shipped", messages[9]["created_at"]))

        entries = team.decision_entries({"messages": messages})
        (closed,) = entries
        self.assertEqual((closed.stage, closed.activity), ("Closed", messages[10]["created_at"]))
        self.assertIn("msg_chatter", closed.topic.sources)
        self.assertEqual(entries.after_close, {"msg_ordinary": {"msg_capture/T1"}, "msg_chatter": {"msg_capture/T1"}})
        self.assertEqual(entries.late_measurements, {"msg_oldcheck": "msg_decision", "msg_late": "msg_revised"})
        old, new = entries.revisions.values()
        self.assertEqual(old.stage, "Superseded")
        self.assertEqual([(d.reference, d.late) for d in old.deliveries], [("old-ref", True)])
        self.assertFalse(new.deliveries[0].late)
        self.assertEqual([(check.outcome, check.late) for check in new.checks], [("working", False), ("adjust", True)])
        self.assertTrue({"msg_oldreport", "msg_oldcheck", "msg_measured", "msg_late"} <= set(closed.related))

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
                            self.assertTrue(all(report.source["id"] != "msg_late" for report in entry.deliveries))
        self.assertEqual(
            observed,
            {
                "Captured",
                "Exploring",
                "Waiting",
                "Decided",
                "Implementation reported",
                "Shipped",
                "Superseded",
                "Closed",
            },
        )

    def test_person_markers_remain_prose_and_native_questions_still_work(self):
        def post(mid, body, kind="person", **fields):
            return {"id": mid, "created_at": "2026-01-01T12:00:00Z", "author": {"kind": kind}, "body": body, **fields}

        thread = {
            "messages": [
                post("msg_capture", "T1: Make a choice — A documented outcome → EXPLORE", "agent"),
                post(
                    "msg_q",
                    "Topic: msg_capture/T1",
                    "agent",
                    questions=[
                        {
                            "key": "q",
                            "prompt": "Choose?",
                            "state": "sent",
                            "answer": {"selected": ["Yes"]},
                            "sent_reply_id": "msg_answer",
                        },
                    ],
                ),
                post("msg_answer", "T1: A quote — This remains prose → EXPLORE"),
                post("msg_resolve", "decision: Recorded choice\nResolves: msg_capture/T1", "agent"),
                post("msg_reclass", "Topic: msg_capture/T1\nT1: An example — Just discussing the format → NOTE"),
                post(
                    "msg_unlinked",
                    "Topic: msg_capture/T1\nNative card",
                    questions=[
                        {
                            "key": "q2",
                            "prompt": "Other question?",
                            "state": "future_state",
                            "context": "Topic: msg_capture/T1",
                        },
                    ],
                ),
                post("msg_replace", "decision: Quoted outcome\nSupersedes: msg_resolve\nResolves: msg_capture/T1"),
                post("msg_closed", "closed: An example\nResolves: msg_capture/T1"),
                post("msg_dropped", "dropped: An example\nResolves: msg_capture/T1"),
                post("msg_personreopen", "Topic: msg_capture/T1\nreopened: An example"),
                post("msg_report", "Implements: msg_resolve\n\nShipped: An example"),
            ]
        }
        entries = team.decision_entries(thread)
        (topic,) = entries
        (standalone,) = entries.unlinked_questions
        self.assertEqual(topic.topic.key, "msg_capture/T1")
        self.assertEqual(topic.topic.revision, "msg_resolve")
        self.assertEqual(topic.stage, "Decided")
        self.assertFalse(topic.deliveries)
        self.assertEqual(topic.topic.questions[0].stage, "Answered")
        self.assertIn("msg_answer", topic.topic.sources)
        self.assertEqual(standalone.stage, "Unknown")
        self.assertEqual(standalone.status, "Unknown (future_state)")

    def test_follow_through_matches_native_answer_to_subsequent_records_on_its_topic(self):
        def post(mid, body, kind="agent", **fields):
            return {"id": mid, "created_at": "2026-01-01T12:00:00Z", "author": {"kind": kind}, "body": body, **fields}

        question = {
            "key": "q-next",
            "prompt": "Change direction?",
            "state": "sent",
            "answer": {"selected": ["Yes"]},
            "sent_reply_id": "msg_answer",
        }
        messages = [
            post("msg_capture", "T1: Make a choice — A documented outcome → EXPLORE"),
            post("msg_old", "Resolves: msg_capture/T1\ndecision: Initial decision\nConsent: Peer"),
            post("msg_card", "Topic: msg_capture/T1", questions=[question]),
            post("msg_early", "Applies: msg_answer\ndecision: Not a follow-up yet"),
            post("msg_answer", "Answered 1 question", "person"),
            post("msg_other", "T1: Separate question — Other work → EXPLORE"),
            post("msg_unrelated", "Resolves: msg_other/T1\ndecision: Other decision"),
            post("msg_followup", "Topic: msg_capture/T1\nGathered more evidence", reply_to="msg_answer"),
            post("msg_fyi", "Applies: msg_answer\nFYI, no decision or capture here"),
            post("msg_empty", "Topic: msg_capture/T1\nApplies: msg_answer"),
            post("msg_wrongtopic", "Topic: msg_other/T1\nApplies: msg_card/q-next\nUpdated the other proposal."),
            post("msg_wrongdecision", "Resolves: msg_other/T1\nApplies: msg_answer\ndecision: Choose for other work"),
            post("msg_unlinked", "Transient question", questions=[{**question, "key": "q-unlinked"}]),
        ]
        entries = team.decision_entries({"messages": messages})
        self.assertEqual([q.question_key for q in entries[0].topic.pending_questions], ["q-next"])
        self.assertEqual(entries[0].topic.revision, "msg_old")
        self.assertFalse(next(e for e in entries if e.topic and e.topic.key == "msg_other/T1").topic.pending_questions)
        self.assertEqual([q.question_key for q in entries.unlinked_questions], ["q-unlinked"])
        for body in (
            "Resolves: msg_capture/T1\ndecision: Unrelated update\n\nSources: msg_answer",
            "Topic: msg_capture/T1\nT1: Revised need — Unrelated update → CONSENT",
        ):
            with self.subTest(body=body):
                entries = team.decision_entries({"messages": [*messages, post("msg_update", body)]})
                self.assertEqual([q.question_key for q in entries[0].topic.pending_questions], ["q-next"])
        for body in (
            "Resolves: msg_capture/T1\nApplies: msg_answer\ndecision: Answer recorded",
            "Topic: msg_capture/T1\nApplies: msg_card/q-next\nThe updated draft uses the answer.",
            "Implements: msg_old\nApplies: msg_answer\nPartial: Updated the draft according to the choice.",
            "Applies: msg_card/q-next\nT1: Revised need — Follow the answer → CONSENT",
            "Resolves: msg_capture/T1\nclosed: No work remains",
            "Topic: msg_old\nWithdrawn: Choice withdrawn",
        ):
            with self.subTest(body=body):
                entries = team.decision_entries({"messages": [*messages, post("msg_handled", body)]})
                self.assertFalse(entries[0].topic.pending_questions)

        question["sent_reply_id"] = "msg_newanswer"
        messages.extend(
            (
                post("msg_priorapply", "Topic: msg_capture/T1\nApplies: msg_card/q-next\nApplied the first answer."),
                post("msg_newanswer", "Revised answer", "person"),
                post("msg_lateapply", "Topic: msg_capture/T1\nApplies: msg_answer\nRecorded the first answer again."),
            )
        )
        entries = team.decision_entries({"messages": messages})
        self.assertEqual([q.question_key for q in entries[0].topic.pending_questions], ["q-next"])

    def test_applies_handles_batch_and_single_card_refs_in_the_same_post(self):
        def post(mid, body, kind="agent", **fields):
            return {"id": mid, "created_at": "2026-01-01T12:00:00Z", "author": {"kind": kind}, "body": body, **fields}

        def card(key, reply):
            return {"key": key, "prompt": "Proceed?", "state": "sent", "sent_reply_id": reply}

        messages = [
            post("msg_capture", "T1: Make a choice — A documented outcome → CONSENT"),
            post(
                "msg_batch",
                "Topic: msg_capture/T1",
                questions=[card("q-one", "msg_answer"), card("q-two", "msg_answer")],
            ),
            post("msg_answer", "Answered 2 questions", "person"),
            post(
                "msg_other",
                "Topic: msg_capture/T1",
                questions=[card("q-three", "msg_reply"), card("q-four", "msg_reply")],
            ),
            post("msg_reply", "Answered 2 questions", "person"),
            post("msg_handle", "Applies: msg_answer, msg_other/q-three\ndecision: Record answered choices"),
        ]
        entries = team.decision_entries({"messages": messages})
        self.assertEqual([q.question_key for q in entries[0].topic.pending_questions], ["q-four"])

    def test_follow_through_ignores_fixes_unsent_picks_and_non_native_answers(self):
        def topic(slot, process, state, kind):
            return [
                {
                    "id": f"msg_t{slot}",
                    "created_at": "2026-01-01T12:00:00Z",
                    "author": {"kind": "agent"},
                    "body": f"T1: Change {slot} — A need → {process}",
                    "questions": [
                        {"key": f"q-{slot}", "prompt": "Proceed?", "state": state, "sent_reply_id": f"msg_answer{slot}"}
                    ],
                },
                {
                    "id": f"msg_answer{slot}",
                    "created_at": "2026-01-01T12:00:00Z",
                    "author": {"kind": kind},
                    "body": "An answer",
                },
            ]

        entries = team.decision_entries(
            {
                "messages": [
                    *topic(1, "FIX", "sent", "person"),
                    *topic(2, "EXPLORE", "picked", "person"),
                    *topic(3, "CONSENT", "sent", "agent"),
                ]
            }
        )
        self.assertTrue(all(not entry.topic.pending_questions for entry in entries))

    def test_process_trace_reopens_a_shipped_topic_until_a_new_decision(self):
        fixture = json.loads((SKILL / "tests" / "fixtures" / "topic-lifecycle.json").read_text())
        messages = fixture["messages"][:7]
        target = "msg_capture/T1"

        def topic():
            return next(
                entry
                for entry in team.decision_entries({**fixture, "messages": messages})
                if entry.topic and entry.topic.key == target
            )

        def add(mid, body):
            messages.append(
                {
                    "id": mid,
                    "created_at": f"2026-01-01T13:{len(messages):02}:00Z",
                    "author": {"kind": "agent"},
                    "body": body,
                }
            )

        self.assertEqual(topic().stage, "Waiting")
        messages[5]["questions"][1]["state"] = "sent"
        self.assertEqual(topic().stage, "Exploring")
        add("msg_decide", f"Resolves: {target}\ndecision: Original outcome")
        self.assertEqual(topic().stage, "Decided")
        add("msg_ship", "Implements: msg_decide\n\nShipped: Original deliverable.")
        self.assertEqual(topic().stage, "Shipped")
        add("msg_unlinked", "reopened: No topic reference.")
        self.assertEqual(topic().stage, "Shipped")
        add("msg_review", f"To: codex\nreopened: Review changed the premise.\nTopic: {target}")
        reopened = topic()
        self.assertEqual(reopened.stage, "Reopened")
        self.assertEqual(reopened.topic.reopening, "Review changed the premise.")
        self.assertEqual(reopened.topic.revision, "msg_decide")
        self.assertEqual(reopened.outcome, "Original outcome")
        self.assertIn("msg_review", reopened.topic.sources)
        add("msg_oldreport", "Implements: msg_decide\n\nShipped: An old delivery arrived late.")
        self.assertEqual(topic().stage, "Reopened")
        add("msg_new", f"Resolves: {target}\nSupersedes: msg_decide\ndecision: Revised outcome")
        revised = topic()
        self.assertEqual(revised.stage, "Decided")
        self.assertEqual(revised.topic.revisions, ["msg_decide", "msg_new"])
        self.assertEqual(revised.deliveries, ())
        add("msg_end", f"Resolves: {target}\nclosed: Close after the second decision.")
        self.assertEqual(topic().stage, "Closed")

    def test_discussion_on_a_superseded_revision_preserves_its_activity(self):
        records = (
            ("msg_original", "decision: Original outcome"),
            ("msg_earlier", "Topic: msg_original\nWorking discussion before replacement."),
            ("msg_replacement", "Supersedes: msg_original\ndecision: Revised outcome"),
            ("msg_later", "Topic: msg_original\nOrdinary discussion about the previous revision."),
        )
        messages = [
            {"id": mid, "body": body, "author": {"kind": "agent"}, "created_at": f"2026-01-01T13:{index:02}:00Z"}
            for index, (mid, body) in enumerate(records)
        ]
        before = team.decision_entries({"messages": messages[:-1]})
        after = team.decision_entries({"messages": messages})

        revision = after.revisions["msg_original"]
        self.assertEqual(revision.stage, "Superseded")
        self.assertEqual(revision.activity, before.revisions["msg_original"].activity)
        self.assertIn("msg_later", revision.related)
        self.assertEqual(after.after_close, {"msg_later": {"msg_original"}})

    def test_scoped_lifecycle_records_are_not_post_close_discussion(self):
        topic = "msg_capture/T1"
        revision = "msg_decision"
        question = {"key": "q-choice", "prompt": "Which outcome?", "state": "sent", "sent_reply_id": "msg_reply"}
        records = (
            ("msg_capture", "T1: Choose the outcome — Verify delivery → CONSENT"),
            ("msg_question", f"Topic: {topic}"),
            ("msg_reply", "Choose the first outcome."),
            (revision, f"Resolves: {topic}\ndecision: Use the first outcome"),
        )
        messages = [
            {
                "id": mid,
                "body": body,
                "author": {"kind": "person" if mid == "msg_reply" else "agent"},
                "created_at": f"2026-01-01T13:{index:02}:00Z",
            }
            for index, (mid, body) in enumerate(records)
        ]
        messages[1]["questions"] = [question]
        for label, body, stage in (
            (
                "ship",
                f"Topic: {topic}, {revision}\nImplements: {revision}\n"
                "Applies: msg_question/q-choice\nShipped: Delivered.",
                "Shipped",
            ),
            (
                "withdraw",
                f"Topic: {topic}, {revision}\nWithdrawn: The outcome is no longer needed.",
                "Withdrawn",
            ),
            (
                "supersede",
                f"Topic: {topic}, {revision}\nSupersedes: {revision}\ndecision: Use the other outcome\nNew evidence.",
                "Superseded",
            ),
            (
                "close",
                f"Topic: {revision}\nResolves: {topic}\nclosed: All work is finished.\nRecorded final details.",
                "Closed",
            ),
        ):
            with self.subTest(event=label):
                event = {
                    "id": "msg_event",
                    "body": body,
                    "author": {"kind": "agent"},
                    "created_at": "2026-01-01T13:04:00Z",
                }
                thread = {"messages": [*messages, event]}
                entries = team.decision_entries(thread)
                self.assertEqual(entries[0].stage, stage)
                self.assertNotIn(event["id"], entries.after_close)
                if label == "ship":
                    reopened = {
                        **event,
                        "id": "msg_reopen",
                        "body": f"Topic: {topic}\nreopened: Review the result.",
                        "created_at": "2026-01-01T13:05:00Z",
                    }
                    self.assertTrue(
                        team.decision_entries({"messages": [*messages, reopened]})[0].topic.pending_questions
                    )
                    result = team.decision_entries({"messages": [*thread["messages"], reopened]})[0]
                    self.assertEqual(result.stage, "Reopened")
                    self.assertFalse(result.topic.pending_questions)

    def test_direct_fix_requires_linked_delivery_and_yields_to_a_decision(self):
        thread = {"thread_id": "msg_request", "messages": []}
        messages = thread["messages"]

        def post(mid, body, kind="agent"):
            messages.append(
                {
                    "id": mid,
                    "created_at": f"2026-01-01T12:{len(messages):02}:00Z",
                    "author": {"kind": kind},
                    "body": body,
                }
            )

        post("msg_request", "Fix the serialization format.", kind="person")
        post(
            "msg_capture",
            "To: agy, claude\n\nT1: Fix serialization — Preserve exact values → FIX\n"
            "T2: Explain the output — Help the reader inspect it → ANSWER",
        )
        post("msg_unstructured", "Shipped locally, with tests.")
        (entry,) = team.decision_entries(thread)
        self.assertEqual((entry.topic.key, entry.stage), ("msg_capture/T1", "Captured"))
        post("msg_partial", "Implements: msg_capture/T1\n\nThe implementation awaits review.")
        self.assertEqual(team.decision_entries(thread)[0].stage, "Implementation reported")
        post(
            "msg_delivery",
            "To: agy\nImplements: msg_capture/T1, msg_capture/T2\nShipped: Committed the serialization fix locally.",
        )
        (entry,) = team.decision_entries(thread)
        self.assertEqual(entry.stage, "Shipped")
        self.assertFalse(entry.topic.revision)
        self.assertEqual([report.source["id"] for report in entry.deliveries], ["msg_partial", "msg_delivery"])
        self.assertIn("Committed the serialization fix", team.render_decisions(thread, [entry]))
        direct = team.decision_entries({**thread, "messages": [*messages[:3], messages[-1]]})
        self.assertEqual(direct[0].stage, "Shipped")
        reclassified = {
            **messages[-1],
            "id": "msg_reclassified",
            "body": "Topic: msg_capture/T1\nT1: Review serialization — Choose a format → EXPLORE",
        }
        (entry,) = team.decision_entries({**thread, "messages": [*messages, reclassified]})
        self.assertEqual((entry.stage, entry.deliveries), ("Captured", ()))
        post("msg_decision", "Resolves: msg_capture/T1\ndecision: Adopt a different format")
        post("msg_late", "Implements: msg_capture/T1\nShipped: Finished the original fix.")
        (entry,) = team.decision_entries(thread)
        self.assertEqual(entry.stage, "Decided")
        self.assertEqual(entry.deliveries, ())
        post("msg_followup", "Implements: msg_decision\nShipped: Delivered the new format.")
        self.assertEqual(team.decision_entries(thread)[0].stage, "Shipped")
