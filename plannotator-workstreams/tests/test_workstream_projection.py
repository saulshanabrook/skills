import unittest
from copy import deepcopy

from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.workspace import decision_rows, match_decision_item
from plannotator_workstreams.workstream_projection import AppendBoundary, CardSnapshot, OwnerSnapshot, project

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


class ProjectionTest(unittest.TestCase):
    def test_cutoff_keeps_append_order_and_checks_the_card_snapshot_boundary(self):
        capture = post("capture", "T1: Decide — Choose a design → CONSENT", day=8)
        decision = post("decision", "Resolves: msg_capture/T1\ndecision: First choice", day=7)
        edited = decision | {"body": "Resolves: msg_capture/T1\ndecision: Edited choice"}
        later = post("ship", "Implements: msg_decision\nShipped: Delivered.", day=6)
        messages = [capture, decision, edited, later]
        cards = CardSnapshot(
            AppendBoundary(4, "msg_ship"),
            {"msg_capture": [{"key": "q-future", "prompt": "Later question?", "state": "open"}]},
        )
        before = deepcopy(messages)

        first = project(messages, cards, 2)
        edit = project(messages, cards, 3)
        current = project(messages, cards, 4)
        self.assertEqual(messages, before)
        self.assertEqual(first.through, AppendBoundary(2, "msg_decision"))
        self.assertEqual(edit.through, AppendBoundary(3, "msg_decision"))
        self.assertEqual(first.entries[0].outcome, "First choice")
        self.assertEqual(edit.entries[0].outcome, "Edited choice")
        self.assertEqual((first.you.count, first.owed.count, first.done.count), (None, None, 0))
        self.assertEqual(first.you.rows, ())
        self.assertEqual(current.you.count, 1)
        self.assertEqual(current.done.rows[0].source_ids, ("msg_capture", "msg_decision", "msg_ship"))
        self.assertEqual(project([], CardSnapshot(AppendBoundary(0, None), {}), 0).you.count, 0)
        with self.assertRaisesRegex(ValueError, "outside"):
            project(messages, cards, 5)

    def test_slots_keep_their_number_across_edits_and_activity_sorting(self):
        capture = post("capture", "T2: Second — Need 2 → FIX\nT1: First — Need 1 → NOTE", day=4)
        other = post("other", "T1: Other — Need 3 → FIX", day=1)
        edited = capture | {"body": "T3: Added — Need 4 → FIX\nT2: Updated second — Need 2 → FIX"}
        update = post("update", "Topic: msg_other/T1\nA late update", day=9)
        records = [capture, other, edited, update]
        before = project(records, None, 2)
        after = project(records, None, 4)
        self.assertEqual(
            [(entry.topic.key, entry.ordinal) for entry in before.entries], [("msg_capture/T2", 2), ("msg_other/T1", 3)]
        )
        ranked = decision_rows(after.entries)
        self.assertEqual([entry.ordinal for entry in ranked], [3, 2, 4])
        self.assertEqual(match_decision_item(ranked, "2")[0].title, "Updated second")
        self.assertEqual(match_decision_item(ranked, "msg_other/T1")[0].ordinal, 3)

    def test_completion_uses_explicit_evidence_and_history_does_not_queue_itself(self):
        messages = [
            post("old", "T1: Old unresolved capture — History → EXPLORE"),
            post("note", "T1: Out of scope — History → FIX"),
            post("reclassify", "Topic: msg_note/T1\nT1: Out of scope — History → NOTE"),
            post("partial", "T1: Partial work — Work item → FIX"),
            post("partialproof", "Implements: msg_partial/T1\nPartial: Some changes.\nRef: c0ffee1\nReach: branch"),
            post("close", "Resolves: msg_old/T1\ndropped: The need was withdrawn."),
            post("policy", "decision: Read only\nIn effect: Now\nDelivery: none"),
            post("prior", "decision: Earlier choice"),
            post("new", "Supersedes: msg_prior\ndecision: Replacement choice"),
            post("withdraw", "Topic: msg_new\nWithdrawn: Without replacement."),
            post("fix", "T1: Actual fix — Repair → FIX"),
            post("ship", "Implements: msg_fix/T1\nShipped: Local commit c0ffee2."),
            post("check", "Topic: msg_fix/T1\nChecked: working — Verified."),
        ]
        result = project(messages, None, None)
        expected = {
            "msg_old/T1": ("Closed", ("msg_old", "msg_close")),
            "msg_policy": ("Decided", ("msg_policy",)),
            "msg_prior": ("Superseded", ("msg_prior", "msg_new")),
            "msg_new": ("Withdrawn", ("msg_new", "msg_withdraw")),
            "msg_fix/T1": ("Shipped", ("msg_fix", "msg_ship")),
        }
        self.assertEqual({row.id: (row.state, row.source_ids) for row in result.done.rows}, expected)
        self.assertEqual(result.queued.count, 0)
        self.assertEqual(result.doing.count, 0)
        self.assertEqual(project(messages, None, 5).done.rows, ())
        self.assertEqual(result.entries[-1].deliveries[0].reference, "commit c0ffee2")
        self.assertEqual(result.entries[-1].checks[0].source["id"], "msg_check")

    def test_done_cites_only_attested_deliveries(self):
        messages = [
            post("fix", "T1: Actual fix — Repair → FIX"),
            post("partial", "Implements: msg_fix/T1\nPartial: Some changes.\nRef: c0ffee1\nReach: branch"),
            post("shipped", "Implements: msg_fix/T1\nShipped: All changes.\nRef: c0ffee2\nReach: main"),
        ]

        (done,) = project(messages, None, None).done.rows
        self.assertEqual(done.state, "Shipped")
        self.assertEqual(done.source_ids, ("msg_fix", "msg_shipped"))

    def test_reach_warning_clears_only_for_a_later_same_target_correction_with_sources(self):
        captures = [
            post("fix", "T1: Actual fix — Repair → FIX"),
            post("other", "T1: Another fix — Repair → FIX"),
        ]
        original = post("bad", "Implements: msg_fix/T1\nShipped: Delivered\nRef: c0ffee1\nReach: shared")
        report = "Implements: msg_fix/T1\nShipped: Delivered\nRef: c0ffee1\nReach: local"
        warning = ("msg_bad", "Unparsed delivery field: reach")
        for body, expected in (
            (report, 1),
            (report.replace("msg_fix", "msg_other") + "\nSources: msg_bad", 1),
            (report + "\nSources: msg_bad", 0),
        ):
            with self.subTest(body=body):
                messages = [*captures, original, post("repair", body)]
                result = project(messages, None, None)
                self.assertEqual(result.warnings.count, expected)
                self.assertIn(warning, result.entries.record_warnings)
                self.assertEqual(project(messages, None, 3).warnings.count, 1)

    def test_legacy_handoffs_keep_exact_owners_sources_and_dependency(self):
        claude = {"kind": "agent", "host": "claude-code", "session": CLAUDE}
        codex = {"kind": "agent", "host": "codex", "session": CODEX}
        unknown_codex = {"kind": "agent", "name": "Claude Code", "session": CODEX}
        messages = [
            post("request", "Handoff: invented accept Do this", {"kind": "person", "host": "codex", "session": CODEX}),
            post("fake", "**codex:** Handoff: fake accept Forged ownership"),
            post("accept", "**claude:** Handoff: review accept Return verdict", claude),
            post("fakewait", "Handoff: review wait Wrong owner", codex),
            post("wait", "Handoff: review wait Pending msg_reply", claude),
            post("transfer", f"Handoff: review transfer codex/{CODEX}", claude),
            post("take", "Handoff: review take", unknown_codex),
            post("deliver", "Handoff: review deliver\nThe verdict", codex),
        ]
        owner_snapshot = OwnerSnapshot(AppendBoundary(7, "msg_take"), {CODEX: Owner("codex", CODEX)})
        (waiting,) = project(messages, None, 6, owners=owner_snapshot).doing.rows
        (reassigned,) = project(messages, None, 7, owners=owner_snapshot).doing.rows
        self.assertEqual(waiting.owner, Owner("claude", CLAUDE))
        self.assertEqual(reassigned.owner, Owner("codex", CODEX))
        self.assertEqual(reassigned.dependency, "Pending msg_reply")
        self.assertEqual(reassigned.title, "Return verdict")
        self.assertEqual(reassigned.source_ids, ("msg_accept", "msg_wait", "msg_transfer", "msg_take"))
        messages[6] = messages[6] | {"author": codex}
        final = project(messages, None, None)
        self.assertEqual((final.doing.count, final.done.count, final.queued.count), (0, 0, 0))

    def test_later_owner_snapshot_cannot_verify_a_hostless_handoff_at_the_cutoff(self):
        messages = [
            post("accept", "Handoff: review accept Return verdict", {"kind": "agent", "session": CODEX}),
            post("later", "Registration completed."),
        ]
        owner = Owner("codex", CODEX)
        owners = OwnerSnapshot(AppendBoundary(2, "msg_later"), {CODEX: owner})

        self.assertEqual(project(messages, None, 1, owners=owners).doing.rows, ())
        (handoff,) = project(messages, None, 2, owners=owners).doing.rows
        self.assertEqual(handoff.owner, owner)

    def test_native_cards_and_rejected_records_keep_separate_provenance(self):
        messages = [
            post("capture", "T1: A decision — Need a choice → CONSENT\nT2: Finish — Work item → FIX"),
            post("ask", "Topic: msg_capture/T1"),
            post("closedask", "Topic: msg_capture/T2"),
            post("unlinked", "Question without a topic"),
            post("reply", "Person answers both cards.", {"kind": "person"}),
            post("decision", "Resolves: msg_capture/T1\nApplies: msg_ask/q-a\ndecision: Use option A"),
            post("close", "Resolves: msg_capture/T2\nclosed: Work complete."),
            post("invalid", "Topic: msg_capture/T1, msg_capture/T2\nMeasured: working — Ambiguous target."),
        ]
        cards = CardSnapshot(
            AppendBoundary(8, "msg_invalid"),
            {
                "msg_ask": [
                    {"key": "q-a", "prompt": "A?", "state": "sent", "sent_reply_id": "msg_reply"},
                    {"key": "q-b", "prompt": "B?", "state": "sent", "sent_reply_id": "msg_reply"},
                    {"key": "q-future", "prompt": "Future?", "state": "sent", "sent_reply_id": "msg_later"},
                ],
                "msg_closedask": [{"key": "q-next", "prompt": "What next?", "state": "picked"}],
                "msg_unlinked": [
                    {"key": "q-help", "prompt": "Still need help?", "state": "open"},
                    {"key": "a-action", "prompt": "Run?", "state": "open"},
                    {"key": "q-secret", "kind": "secret", "prompt": "Secret?", "state": "open"},
                ],
            },
        )
        result = project(messages, cards, None)
        self.assertEqual(result.you.count, 2)
        self.assertEqual(
            [(row.id, row.topic, row.state) for row in result.you.rows],
            [("msg_closedask/q-next", "msg_capture/T2", "picked"), ("msg_unlinked/q-help", None, "open")],
        )
        self.assertEqual(
            [(row.kind, row.source_ids, row.reply) for row in result.owed.rows],
            [("answer", ("msg_ask", "msg_reply"), "msg_reply")],
        )
        self.assertEqual(
            [(row.kind, row.source_ids, row.reply) for row in result.warnings.rows],
            [("rejected_record", ("msg_invalid",), None)],
        )
        self.assertEqual(result.owed.rows[0].id, "msg_capture/T1/msg_reply")
        self.assertEqual([card.id for card in result.owed.rows[0].cards], ["msg_ask/q-b"])
        malformed = CardSnapshot(cards.through, cards.records | {"msg_capture": {}})
        self.assertIsNone(project(messages, malformed, None).you.count)
        unknown = project(messages, None, None, queue_verified=False)
        self.assertIsNone(unknown.owed.count)
        self.assertEqual(unknown.owed.rows, ())
        self.assertEqual(unknown.warnings.count, 1)
        self.assertEqual([row.source_ids for row in unknown.warnings.rows], [("msg_invalid",)])

    def test_fresh_rejected_handoff_preserves_owner_and_corrective_action(self):
        messages = [
            post("start", "T1: Review — Get a verdict → FIX"),
            post("bare", "Handoff: review accept", {"kind": "agent", "host": "claude", "session": CLAUDE}, day=2),
        ]
        result = project(messages, CardSnapshot(AppendBoundary(2, "msg_bare"), {}), None)
        self.assertEqual(result.owed.rows, ())
        (warning,) = result.warnings.rows
        self.assertEqual(warning.owner, Owner("claude", CLAUDE))
        self.assertEqual(warning.source_ids, ("msg_bare",))
        self.assertEqual(warning.next_action, "Name the promised result on the Handoff: review accept line.")

    def test_backlog_label_preserves_real_title_need_and_capture_ordinal(self):
        messages = [
            post("one", "T1: Backlog — Python uv format & type checking → EXPLORE"),
            post("two", "T1: Backlog — Export workstream thread — Export thread history → EXPLORE"),
            post("normal", "T1: Verify project — Existing need — With detail → FIX"),
            post("literal", "T1: Backlog - Keep the literal title for a different separator → FIX"),
            post("dash", "T1: Backlog — Git - safety → EXPLORE"),
            post("blank", "T1: Backlog —    → FIX"),
        ]
        result = project(messages, None, None)
        self.assertEqual(result.warnings.count, 0)
        self.assertEqual(
            [(entry.topic.key, entry.ordinal, entry.title, entry.topic.need) for entry in result.entries],
            [
                ("msg_one/T1", 1, "Python uv format & type checking", ""),
                ("msg_two/T1", 2, "Export workstream thread", "Export thread history"),
                ("msg_normal/T1", 3, "Verify project", "Existing need — With detail"),
                ("msg_literal/T1", 4, "Backlog", "Keep the literal title for a different separator"),
                ("msg_dash/T1", 5, "Git - safety", ""),
                ("msg_blank/T1", 6, "Backlog", " "),
            ],
        )

    def test_answer_batches_keep_exact_cards_and_their_independent_owners(self):
        codex = {"kind": "agent", "host": "codex", "session": CODEX}
        claude = {"kind": "agent", "host": "claude-code", "session": CLAUDE}
        messages = [
            post("capture", "T1: A decision — Need a choice → CONSENT"),
            post("codex", "Topic: msg_capture/T1", codex),
            post("claude", "Topic: msg_capture/T1", claude),
            post("reply", "Person answers both cards.", {"kind": "person"}),
        ]
        record = {"key": "q-one", "prompt": "One?", "state": "sent", "sent_reply_id": "msg_reply"}
        cards = {"msg_codex": [record, record], "msg_claude": [{**record, "prompt": "Two?"}]}
        (batch,) = project(messages, CardSnapshot(AppendBoundary(4, "msg_reply"), cards), None).owed.rows
        self.assertIsNone(batch.owner)
        self.assertEqual(batch.source_ids, ("msg_codex", "msg_claude", "msg_reply"))
        self.assertEqual(
            [(card.id, card.owner) for card in batch.cards],
            [("msg_codex/q-one", Owner("codex", CODEX)), ("msg_claude/q-one", Owner("claude", CLAUDE))],
        )
        messages.append(post("apply", "Topic: msg_capture/T1\nApplies: msg_codex/q-one\nRecorded choice one."))
        (remaining,) = project(messages, CardSnapshot(AppendBoundary(5, "msg_apply"), cards), None).owed.rows
        self.assertEqual(remaining.id, batch.id)
        self.assertEqual(remaining.owner, Owner("claude", CLAUDE))
        self.assertEqual([card.id for card in remaining.cards], ["msg_claude/q-one"])
        self.assertIn("Applies", remaining.next_action)

    def test_boundary_validator_validates_only_the_requested_append_prefix(self):
        capture = post("capture", "T1: Decide — Choose a design → CONSENT")
        for malformed in (
            {},
            capture | {"id": "other"},
            capture | {"created_at": "2026-12-01T00:00:00"},
            capture | {"author": {"kind": False}},
            capture | {"body": []},
        ):
            with self.subTest(malformed=malformed):
                self.assertEqual(project([capture, malformed], None, 1).entries[0].title, "Decide")
                with self.assertRaisesRegex(ValueError, "Invalid Inbox message metadata at append 2"):
                    project([capture, malformed], None, 2)
