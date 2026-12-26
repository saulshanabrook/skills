import contextlib
import errno
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from markdown_it import MarkdownIt

from plannotator_workstreams import chat_markdown, native_usage, team, workstream_audit
from plannotator_workstreams.handoffs import Owner, enabled_owners, native_owner, registrations
from plannotator_workstreams.question_archive import archived_questions
from plannotator_workstreams.routing_compliance import TABLE_PIN
from plannotator_workstreams.workstream_health import runtime_and_usage

NATIVE_CHILD = "01234567-89ab-cdef-0123-456789abcdef"


class PostLintTest(unittest.TestCase):
    def test_valid_records_and_markdown_examples(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "topic-lifecycle.json").read_text())
        historical = {"msg_promote", "msg_pieces", "msg_joint", "msg_late", "msg_release"}
        for message in fixture["messages"]:
            if message["author"]["kind"] != "agent":
                continue
            with self.subTest(message=message["id"]):
                self.assertEqual(bool(team.post_lint(message["body"])), message["id"] in historical)

        for body in (
            "To: Codex, Claude Code, ANTIGRAVITY\n**agy:**\nFYI",
            "To: claude\n**agy:** Topic: msg_topic/T1\nHandoff: review accept Report\nAsks: claude (Confirm)",
            "To: codex\n**agy:** Topic: msg_topic/T1\nT1: Fix wakes — Preserve receipts → FIX\nAsks: codex (Check)",
            "Implements: msg_decision\nPartial: Reader is ready.",
            "Implements: msg_decision\nPartial: Reader is ready (reach: branch).",
            "Implements: msg_decision\nShipped: Reader and tests.\n- **Ref:** commit c0ffee1\nReach: MAIN",
            "To: agy\nImplements: msg_decision\nRef: c0ffee1\nReach: local\nShipped: Complete\nAsks: agy (Check)",
            "Topic: msg_topic/T1\n"
            f"Delegation: child={NATIVE_CHILD} leaf=Deep model=gpt-6.2-sol effort=high; "
            "reason=Check concurrent commits.",
            f"**Delegation:** leaf=Bounded child={NATIVE_CHILD} tier=flash; reason=Check the examples.",
            "Delegation: leaf=Deep model=gpt-6.2-sol; reason=Check the examples.",
            "Delegation: leaf=Bounded tier=inherit; reason=Check the examples.",
            "Delegation skipped: Matching independent evidence already covers the candidate.",
            "closed: No work remains.\nResolves: msg_capture/T1",
            "Aim: Keep shared work visible.\nSupersedes: msg_previous\nReview date: Tomorrow",
            "Implements: msg_decision\nHandoff: audit accept A result",
            "Topic: msg_root/T1\n\nHandoff: audit deliver\nThe result.\nRef: pin\nReach: local",
            "Handoff: audit accept A result\n\nPartial: Only mentioned as part of the assignment.",
            "Handoff: audit deliver\nThe result. These old records are examples:\n"
            "> dropped: Historical.\n```md\nChecked: working — Verified.\nHandoff: audit accept\n```",
            "Examples:\n> Handoff: audit complete\n    Handoff: audit complete\n"
            "```md\nHandoff: audit complete\n```\n:::question\nHandoff: audit complete\n:::",
            "Prose.\nPartial: A delivery example within the report.",
            "Intro\n:::question\nTopic: msg_capture/T1\nWhich branch?\n:::\n",
            "Examples:\n"
            "```md\nTo: elsewhere\nT9: Example → FIX\nAsks: codex (Explain)\nShipped: Demo\nReach: elsewhere\n```\n"
            "```md\nDelegation: Example\n```\n> Delegation: Another example\n    Delegation: Code block\n"
            "~~~\nReach: elsewhere\n~~~\n> Handoff: example deliver\n> Shipped: Demo\n> To: elsewhere\n"
            "\n    T9: Example — Show the format → FIX\n    To: elsewhere\n    Reach: nowhere\n"
            "- T9: Listed example — Show the format → FIX\n`Shipped: Example`\n"
            "T1: prose mentions → something else",
        ):
            with self.subTest(body=body):
                self.assertEqual(team.post_lint(body), [])

    def test_prefixed_recipient_lists_share_lint_audit_and_transcript_semantics(self):
        for raw, expected in (
            ("@codex, @Claude Code, agy, @person", ["agy", "claude code", "codex"]),
            ("@all", ["all"]),
            ("@antigravity", ["antigravity"]),
            ("@claude", ["claude"]),
            ("@agy", ["agy"]),
            ("@codex, @@agy", None),
            ("@codex, @", None),
            ("@codex,, @agy", None),
            ("@codex, @unregistered", None),
            ("@codex,", None),
            ("", None),
        ):
            with self.subTest(raw=raw):
                message = f"To: {raw}\n\nReview is ready."
                self.assertEqual(bool(team.post_lint(message)), expected is None)
                self.assertEqual(workstream_audit.addresses(message), expected or [])
                self.assertEqual(chat_markdown.agent_body(message), message if expected is None else "Review is ready.")
        self.assertEqual(chat_markdown.agent_body("**To:** @claude\r\n\r\nReview is ready."), "Review is ready.")
        self.assertTrue(team.post_lint("**To:** @claude\n\nReview is ready."))

    def test_asks_require_the_requested_hosts_on_the_first_line(self):
        asks = "Asks: person (Decide), agy (Coordinate), Claude (Review), external team (Check)"
        for address, missing in (
            ("", ["agy", "claude"]),
            ("To: Claude Code, person\r\n", ["agy"]),
            ("To: Antigravity, CLAUDE CODE\n", []),
            ("To: @antigravity, @CLAUDE CODE, person\n\n", []),
            ("To: @all\n", []),
            ("To: all\n", []),
        ):
            with self.subTest(address=address):
                self.assertEqual(
                    team.post_lint(address + asks, host="codex"),
                    [f"Add {host} to the first-line To header to notify the host named in Asks." for host in missing],
                )
        self.assertEqual(team.post_lint("Asks: codex (Follow up on my own work)", host="codex"), [])
        self.assertEqual(team.post_lint("Asks: person (Decide), external team (Check)"), [])
        self.assertEqual(team.post_lint(asks, delegation_only=True), [])
        long_ask = "Asks: claude (" + "x" * team.POST_LINT_LINE_LIMIT + ")"
        self.assertEqual(
            team.post_lint(long_ask),
            ["Add claude to the first-line To header to notify the host named in Asks."],
        )

    def test_diagnostics_for_explicit_record_mistakes(self):
        for body, warning in (
            ("To: nobody\nHello", "To must name"),
            ("To: \nHello", "To must name"),
            ("To: claude,\nHello", "To must name"),
            ("FYI\nTo: all", "Put To on the first line"),
            ("**agy:** To : claude\nHello", "Put To on the first line"),
            ("Topic: msg_root\n  T1: Title — Need → FIX", "Use an unindented Tn"),
            ("Topic: msg_root\nT1: Missing arrow — Need", "Use an unindented Tn"),
            ("T1: Missing separator → FIX", "Use an unindented Tn"),
            ("T0: Title — Need → FIX", "Use an unindented Tn"),
            ("T1: Title — Need → UNKNOWN", "Use an unindented Tn"),
            ("Preface\nT1: Title — Need → FIX", "Put Tn captures"),
            ("Topic: msg_root\nPreface\nHandoff: result deliver\nThe result.", "Put Handoff"),
            (
                "Topic: msg_root/T1\nRef: pin\nReach: local\nHandoff: audit deliver\nThe result.",
                "Put Handoff after link headers such as Topic and before Ref, Reach",
            ),
            ("Topic: msg_root\nHandoff: result complete\nThe result.", "Use one of these Handoff verbs"),
            ("Handoff: result accept The result\nImplements: msg_decision", "Put Implements"),
            ("Topic: msg_root/T1\nHandoff: result accept\nA summary on the next line.", "Name the promised result"),
            ("Resolves: msg_root/T1\ndropped: Historical spelling.", "Use closed"),
            ("Topic: msg_root/T1\nChecked: working — Verified.", "Checked is a historical marker."),
            ("Topic: msg_root/T1\nMeasured: working — Verified.", "Measured is a historical marker."),
            ("Topic: msg_root/T1\nWithdrawn: Retire it.", "Withdrawn is a historical marker."),
            ("Topic: msg_root/T1\nCorrects capture: msg_bad", "Corrects capture is a historical marker."),
            ("decision: Choice\nReview-after: Tomorrow", "Review-after is a historical decision field."),
            ("decision: Choice\nReview date: Tomorrow", "Review date is a historical decision field."),
            ("decision: Choice\nWorking if: It works.", "Working if is a historical decision field."),
            ("decision: Choice\nLive: Applied.", "Live is a historical decision field."),
            ("decision: Choice\nConsent: Hosts agreed.", "Consent is a historical decision field."),
            ("decision: Choice\nIn effect: Applied.", "In effect is a historical decision field."),
            ("decision: Choice\nDelivery: none", "Use Implementation"),
            ("Aim: Choose\nReview-after: Tomorrow", "Use Review date"),
            ("Handoff: result wait Test results", "Use one of these Handoff verbs: accept, deliver."),
            ("Handoff: result reopen", "Use one of these Handoff verbs: accept, deliver."),
            ("Handoff: result transfer claude-code/sid", "Use one of these Handoff verbs: accept, deliver."),
            ("Handoff: result take", "Use one of these Handoff verbs: accept, deliver."),
            ("Asks: antigravity (Reply), claude (Review)", "Use agy instead of antigravity"),
            ("Implements: msg_root\nShipped: Complete (ref: c0ffee1, reach: branch)", "Use separate Ref"),
            ("Implements: msg_root\nShipped: Local commit c0ffee1.", "Use Shipped with explicit"),
            ("Implements: msg_decision\nShipped: Ready\nHandoff: result deliver", "Put Handoff"),
            ("Topic: msg_root\nPreface\nAsks: agy (Reply)", "Put Asks"),
            ("Asks: agy (Reply)\nHandoff: result accept The result", "Put Asks"),
            ("Asks: agy (Reply)\nImplements: msg_root\nShipped: Ready\nRef: pin\nReach: main", "Put Asks"),
            ("Shipped: Ready\nRef: pin\nReach: main", "Add a valid leading Implements"),
            ("Implements: not-a-message\nShipped: Ready\nRef: pin\nReach: main", "Add a valid leading Implements"),
            ("Implements: msg_root\nShipped: Ready\nReach: main", "Add a Ref"),
            ("Implements: msg_root\nShipped: Ready\nRef: pin", "Add a Reach"),
            ("Implements: msg_root\nShipped: Ready\nRef: pin\nReach: nowhere", "Reach must be"),
            ("Implements: msg_root\nPartial: Ready (reach: nowhere)", "Reach must be"),
            ("Implements: msg_root\nShipped: Ready\nPartial: Draft\nRef: pin\nReach: main", "Use only one"),
            ("Topic: msg_capture/T1\nclosed: Finish the topic.", "Add a valid leading Resolves"),
            ("dropped: Defer the topic.", "Use closed"),
            ("Resolves: nowhere\nclosed: Finish the topic.", "Add a valid leading Resolves"),
            ("reopened: Reconsider the decision.", "reopened is a historical marker."),
            ("Topic: msg_root/T1\nreopened: Reconsider the decision.", "reopened is a historical marker."),
            ("Partial: Ready", "Add a valid leading Implements"),
            ("Ref: pin\nReach: local\nPartial: Ready", "Add a valid leading Implements"),
            ("Partial: Ready\nImplements: msg_root", "Put Implements"),
            ("Preface\nTopic: msg_root/T1", "Put Topic"),
            ("Preface\nResolves: msg_root/T1", "Put Resolves"),
            ("Intro\n:::question\nTopic: msg_capture/T1\nWhich branch?\n:::\nTopic: msg_other/T1", "Put Topic"),
        ):
            with self.subTest(body=body):
                self.assertTrue(any(line.startswith(warning) for line in team.post_lint(body)))

    def test_question_choice_lint(self):
        for card in ("question", "question-multi"):
            for content in ("- Option", "Recommended: Option"):
                with self.subTest(card=card, content=content):
                    self.assertTrue(team.post_lint(f":::{card}\nWhich?\n{content}\n:::"))
        for body in (
            ":::question\nWhat happened?\n:::",
            ":::question-text\nWhat happened?\n- Context\n:::",
            ":::question\nWhich?\n- [ ] Option\nRecommended: Option\n:::",
            ":::question-multi\nWhich?\n- [x] Settled\n:::",
            "```markdown\n:::question\nWhat happened?\n- Example\n:::\n```",
            ":::question\nWhat happened?\n```text\n- Example\n```\n:::",
        ):
            with self.subTest(body=body):
                self.assertEqual(team.post_lint(body), [])

    def test_malformed_leading_link_headers_are_diagnosed_individually(self):
        body = (
            "To: person\n\nTopic: msg_capture/T7-stage2\nTopic: msg_good/T1\n"
            "Resolves: msg_ok/T2, broken\nImplements: \nApplies: msg_card/T3"
        )
        self.assertEqual(
            [line.split()[4].rstrip(":") for line in team.post_lint(body)],
            ["Topic", "Resolves", "Implements", "Applies"],
        )
        self.assertEqual(team.post_lint("Topic: T7\nApplies: msg_card/q-choice\n\nExplanation."), [])
        self.assertEqual(team.post_lint("Explanation.\n> Topic: Stage 2\n```md\nTopic: Stage 3\n```"), [])
        self.assertEqual(team.post_lint("Topic: Stage 2", delegation_only=True), [])
        self.assertEqual(team.post_lint("Supersedes: historical prose"), [])

    def test_retired_marker_lint_stops_at_the_first_body_boundary(self):
        retired = "Checked: pytest passed.\ndropped: Old wording."
        self.assertEqual(
            team.post_lint(f"Topic: msg_capture/T1\n{retired}"),
            [
                "Checked is a historical marker. Record the context in prose.",
                "Use closed instead of the legacy dropped marker.",
            ],
        )
        for body in (
            f"Review complete.\n\n{retired}",
            "Cleanup notes.\ndropped: 3 unused helpers.",
            f"Topic: msg_capture/T1\n\n{retired}",
            f"Topic: msg_capture/T1\n```md\n{retired}\n```\n{retired}",
            f"T1: Review — Check coverage → FIX\n{retired}",
            "Implements: msg_capture/T1\nPartial: Work in progress.\n\nMeasured: 1154 passed.",
            "decision: Choice\n\nLive: The current examples cover this.",
            "decision: Choice\nDetails follow.\nConsent: Discussed in prose.",
            "Topic: msg_capture/T1\n    Checked: pytest passed.",
            "Checked:pytest passed.",
            "Measured:",
        ):
            with self.subTest(body=body):
                self.assertEqual(team.post_lint(body), [])

    def test_round_fields_open_only_when_structured_and_leading(self):
        summary = "Synthesis: The two proposals agree on the outcome.\nMore context."
        self.assertEqual(team.record_headers(summary)[-1], summary)
        self.assertEqual(team.post_lint(summary), [])

        identity = "codex/00000000-0000-0000-0000-000000000001"
        body = f"Driver: Choose an option.\nPiece round: {identity}\nSynthesis: {identity}\nAsks: agy (Read)"
        self.assertEqual(team.record_headers(body)[-1], body)
        self.assertEqual(
            team.post_lint(body),
            [
                "Put Piece round in the leading header block before the body.",
                "Put Synthesis in the leading header block before the body.",
                "Put Asks after leading structured fields and before prose.",
            ],
        )

    def test_capture_round_and_partial_hints_do_not_block_send(self):
        capture = "T1: Options — Choose one → EXPLORE"
        headers = f"Piece round: codex/{NATIVE_CHILD}\nSynthesis: codex/{NATIVE_CHILD}"
        driver = f"{headers}\nDriver: Choose one."
        partial = "Implements: msg_decision\nRef: pin\nPartial: First slice."
        for draft, hint in (
            (f"Topic: T2\n{headers}\n{capture}\nDriver: Choose one.", "Link a same-message Piece round Driver"),
            (partial, "Add a Reach"),
        ):
            with self.subTest(draft=draft):
                warnings = []
                self.assertEqual(team.post_lint(draft, advisories=warnings), [])
                self.assertEqual(team.post_lint(draft), warnings)
                self.assertEqual(len(warnings), 1)
                self.assertTrue(warnings[0].startswith(hint))
        self.assertTrue(
            any("same-message Piece round Driver" in line for line in team.post_lint(f"{capture}\n{driver}"))
        )
        for body in (
            capture,
            f"Topic: T1\n{headers}\n{capture}\nDriver: Choose one.",
            f"Topic: msg_capture/T1\n{driver}\n> {capture}\n```\n{capture}\n```",
            f"{partial}\nReach: branch",
            "Topic: msg_capture/T1\nRef: pin\nReview: process — read the record.",
        ):
            with self.subTest(body=body):
                self.assertEqual(team.post_lint(body), [])

    def test_process_audit_delegation_hint_requires_a_delivery_and_child_claim(self):
        handoff = "Handoff: process-audit deliver\n"
        shipped = "Implements: msg_decision\nRef: pin\nReach: local\nShipped: Done.\n"
        review = "Review: process — audited by a fresh read-only child."
        dispatch = f"Delegation: leaf=Deep child={NATIVE_CHILD} tier=pro; reason=Check process."
        for draft in (
            handoff + "A fresh audit child found no gaps.",
            handoff + "Process audit child found no issues.",
            handoff + "Audit child found no issues.",
            "Handoff: audit deliver\n" + review,
            shipped + review,
            shipped + review + f"\n> {dispatch}\n```\n{dispatch}\n```",
        ):
            with self.subTest(draft=draft):
                warnings = []
                self.assertEqual(team.post_lint(draft, advisories=warnings), [])
                self.assertEqual(team.post_lint(draft), warnings)
                self.assertEqual(len(warnings), 1)
                self.assertIn("Delegation:", warnings[0])
                self.assertEqual(team.post_lint(f"{draft}\n{dispatch}"), [])
        for body in (
            review,
            shipped + "Review: code — fresh child in msg_review",
            shipped + "Review: process — no fresh child used.",
            handoff + "No issues with child usage.",
            handoff + "Review skipped: a fresh child audited the prior revision.",
            handoff + "Findings\n> A fresh child audited.\n```\nA fresh child audited.\n```",
            handoff + "Delegation skipped: a fresh child audited the prior revision.",
            "Handoff: candidate deliver\nA fresh child audited the code.",
            "Handoff: process-audit accept A fresh child audit.",
        ):
            with self.subTest(body=body):
                self.assertEqual(team.post_lint(body), [])

    def test_delegation_warns_about_missing_canonical_fields_per_record(self):
        warnings = {
            "format": "Use Delegation:",
            "shape": "Use one set of valid key=value",
            "child path": "Put the native child ID without slashes",
            "leaf": "Name the routing leaf",
            "settings": "Give a usable model=",
            "effort": "Set the Delegation effort= to one of",
            "reason": "End the Delegation record",
        }
        valid = f"child={NATIVE_CHILD} leaf=Deep model=gpt-6.2-sol effort=high"
        for records, missing in (
            ("Delegation:", ("format",)),
            (f"Delegation: child={NATIVE_CHILD} leaf=Deep; reason=Check history.", ("settings",)),
            (
                f"Delegation: child={NATIVE_CHILD} leaf=Deep model=pending; reason=Check history.",
                ("settings",),
            ),
            (
                f"Delegation: child={NATIVE_CHILD} leaf=Deep tier=not-a-tier; reason=Check history.",
                ("settings",),
            ),
            (
                f"Delegation: child={NATIVE_CHILD} leaf=Deep model=opus effort=default; reason=Check history.",
                ("effort",),
            ),
            ("Delegation: child=run/agent leaf=Deep tier=pro; reason=Check history.", ("child path",)),
            (
                f"Delegation: child={NATIVE_CHILD} leaf=deep-learning tier=pro; reason=Check history.",
                ("leaf",),
            ),
            ("Delegation: Mechanical because I chose it.", ("format",)),
            (f"Delegation: {valid} leaf=Deep; reason=Check history.", ("shape",)),
            (f"Delegation: {valid}; reason=child=other", ("reason",)),
            (f"Delegation: {valid}\nDelegation: ; reason=Check history.", ("reason", "leaf", "settings")),
            (f"Delegation: {valid}\n> Delegation: ; reason=Check history.", ("reason",)),
        ):
            with self.subTest(records=records):
                actual = team.post_lint(records)
                self.assertEqual(len(actual), len(missing))
                for diagnostic, field in zip(actual, missing, strict=False):
                    self.assertTrue(diagnostic.startswith(warnings[field]), diagnostic)

    def test_proposal_decision_checks_for_a_visible_cut_list(self):
        proposal = "decision: Adopt the smaller interface.\nPieces: Two options."
        warning = "Add a Not included: cut list to a decision with Pieces."
        self.assertEqual(team.post_lint(proposal), [warning])
        self.assertEqual(team.post_lint(proposal + "\n- **Not included:** Extra mode duplicates the default."), [])
        self.assertEqual(team.post_lint(proposal + "\n```md\nNot included: Example.\n```"), [warning])
        self.assertEqual(team.post_lint("Pieces: Two options."), [])

    def test_substantive_closeout_checks_for_a_relay_source_or_skip(self):
        report = "All finished.\nReview: process — independent audit delivered."
        warning = "Cite the process relay under Sources: or record Relay skipped: before all finished."
        self.assertEqual(team.post_lint(report), [warning])
        self.assertEqual(team.post_lint(report + "\nSources: `msg_relay`"), [])
        self.assertEqual(team.post_lint(report + "\nRelay skipped: no reusable findings"), [])
        self.assertEqual(team.post_lint(report.replace("All finished.", "All finished for this package.")), [])
        self.assertEqual(team.post_lint("All finished."), [])

    def test_reviewed_shipment_checks_for_final_review_evidence_or_qualified_skip(self):
        fields = "Implements: msg_decision\nShipped: Parser. same-family review\nRef: commit c0ffee1\nReach: main"
        warning = "Cite the final candidate review in Review: code or qualify the review skip."
        self.assertEqual(team.post_lint(fields), [warning])
        self.assertEqual(team.post_lint(fields + "\nReview: code — verified in msg_review"), [])
        skip = "\nReview: code — runtime unverified\nDelegation skipped: reviewers unavailable."
        self.assertEqual(team.post_lint(fields + skip), [warning])
        self.assertEqual(team.post_lint(fields.replace("same-family review", "runtime unverified") + skip), [])

    def test_claude_delegation_nickname_warning_is_scoped(self):
        dispatch = "Delegation: leaf=Deep model=opus effort=high child=review-helper; reason=Check retries."
        warning = "Use the native Claude agent ID in Delegation child= instead of a task nickname."
        self.assertEqual(team.post_lint(dispatch), [warning])
        self.assertEqual(team.post_lint(dispatch, delegation_only=True), [warning])
        for native in ("a012345678", str(uuid4())):
            self.assertEqual(team.post_lint(dispatch.replace("review-helper", native)), [])
        for settings in ("model=gpt-6.2-sol effort=high", "tier=pro"):
            non_claude = dispatch.replace("model=opus effort=high", settings)
            self.assertIn("native child UUID", team.post_lint(non_claude)[0])
            self.assertEqual(team.post_lint(non_claude.replace("review-helper", str(uuid4()))), [])

    def test_invalid_delegation_leaf_names_the_choices_and_where_the_role_belongs(self):
        diagnostics = team.post_lint("Delegation: leaf=PrivateReviewer tier=pro; reason=Test routing.")
        self.assertEqual(len(diagnostics), 1)
        self.assertIn("Mechanical, Bounded, Deep, Frontier", diagnostics[0])
        self.assertIn("role in reason=", diagnostics[0])
        self.assertNotIn("PrivateReviewer", diagnostics[0])

    def test_post_lint_bounds_near_limit_patterns(self):
        line_limit = team.POST_LINT_LINE_LIMIT
        cases = (
            ("T1" + " " * (line_limit - 3) + "x", []),
            ("T1: " + "a - " * ((line_limit - 4) // 4), ["Use an unindented Tn"]),
            ("T1: " + " " * 230 + " - " + " " * 230 + "→ FIX", []),
            ("Shipped: Report (ref: " + " " * (line_limit - 23) + "x", ["Add a valid leading Implements"]),
            (
                f"Delegation: child={NATIVE_CHILD} leaf=Deep tier=pro; reason=" + "x" * (line_limit - 83),
                [],
            ),
        )
        for line, warnings in cases:
            with self.subTest(prefix=line[:24]):
                count = team.POST_LINT_BODY_LIMIT // (len(line) + 1)
                body = "\n".join([line] * count)
                self.assertLessEqual(len(line), line_limit)
                started = time.process_time()
                actual = team.post_lint(body)
                self.assertLess(time.process_time() - started, 0.25)
                for warning in warnings:
                    self.assertTrue(any(diagnostic.startswith(warning) for diagnostic in actual))
                if not warnings:
                    self.assertEqual(actual, [])

    def test_long_leading_headers_and_captures_are_linted(self):
        links = ", ".join(f"msg_capture{i}/T1" for i in range(40))
        title = "x" * 650
        capture = f"T1: {title} — Need → FIX"
        long_prose = "prose " * 500
        self.assertEqual(team.post_lint(f"To: person\nResolves: {links}\nclosed: Done"), [])
        self.assertEqual(team.post_lint(f"Topic: msg_capture/T1\n{capture}"), [])
        self.assertEqual(team.post_lint(f"Prose\n```md\n{capture}\n```"), [])
        for body, warning in (
            (f"T1: {title} → FIX", "Use an unindented Tn"),
            (f"T1: {title} — Need → BAD", "Use an unindented Tn"),
            (f"{long_prose}\n{capture}", "Put Tn captures"),
            (f"Preface\nTopic: {links}", "Put Topic"),
            (f"Resolves: {links}, invalid\nclosed: Done", "Add a valid leading Resolves"),
            ("T1: " + "a - " * 1900 + "→ BAD", "Use an unindented Tn"),
        ):
            with self.subTest(prefix=body[:20]):
                start = time.process_time()
                self.assertTrue(any(message.startswith(warning) for message in team.post_lint(body)))
                self.assertLess(time.process_time() - start, 0.25)
        self.assertEqual(team.post_lint("T1: missing\n" + "x" * team.POST_LINT_BODY_LIMIT), [])

    def test_long_delegation_skips_field_validation(self):
        prefix = "Delegation: "
        at_limit = prefix + "x" * (team.POST_LINT_LINE_LIMIT - len(prefix))
        self.assertTrue(team.post_lint(at_limit))
        self.assertEqual(team.post_lint(at_limit + "x"), [])

    def test_standalone_lint_uses_stdin_or_file_without_opening_thread_state(self):
        body = (
            "To: person\nT0: x — Need → FIX\n"
            "Delegation: child=run/agent leaf=Deep model=opus effort=default; reason=Review."
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.md"
            path.write_text(body, encoding="utf-8")
            for flags in ([], ["--body-file", str(path)]):
                with (
                    self.subTest(flags=flags),
                    patch.object(sys, "argv", ["workstream-thread", "lint", *flags]),
                    patch.object(sys, "stdin", io.StringIO(body if not flags else "")),
                    patch.object(team, "roster_dir") as roster,
                    patch.object(subprocess, "run") as send,
                    contextlib.redirect_stderr(io.StringIO()) as err,
                    self.assertRaises(SystemExit) as raised,
                ):
                    team.main()
                self.assertEqual(raised.exception.code, 1)
                self.assertEqual(
                    err.getvalue().splitlines(),
                    [f"workstream-thread lint: {warning}" for warning in team.post_lint(body)],
                )
                roster.assert_not_called()
                send.assert_not_called()
        with (
            patch.object(sys, "argv", ["workstream-thread", "lint"]),
            patch.object(sys, "stdin", io.StringIO("To: person\nHello")),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            team.main()
        self.assertEqual(err.getvalue(), "")

    def test_lint_rejects_project_without_thread(self):
        with (
            patch.object(sys, "argv", ["workstream-thread", "lint", "--project", str(Path.cwd())]),
            patch.object(sys, "stdin", io.StringIO("A draft.")),
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            team.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("Use --project with a thread ID", err.getvalue())


class ThreadCLIEntrypointTest(unittest.TestCase):
    def test_transport_broken_pipe_is_an_error_when_stdout_is_open(self):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                "from plannotator_workstreams import team\n"
                "def failed_transport():\n"
                "    raise BrokenPipeError('transport pipe failed')\n"
                "team.main = failed_transport\n"
                "team.cli()\n",
            ],
            env=os.environ | {"PYTHONPATH": str(Path(team.__file__).parent.parent)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", "transport pipe failed\n"))

    def test_wrapper_and_module_handle_closed_stdout_without_diagnostic(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = os.environ | {"PYTHONPATH": str(Path(team.__file__).parent.parent), "XDG_STATE_HOME": state.name}
        for launch in (
            ["-m", "plannotator_workstreams.team"],
            ["-c", "from plannotator_workstreams.team import cli; cli()"],
        ):
            for flags, args in (
                ([], ["--help"]),
                (["-u"], ["subscriptions", "--host", "codex", "--session", str(uuid4())]),
            ):
                with self.subTest(launch=launch, args=args):
                    reader, writer = os.pipe()
                    os.close(reader)
                    with os.fdopen(writer, "wb") as closed_pipe:
                        result = subprocess.run(
                            [sys.executable, "-B", *flags, *launch, *args],
                            stdout=closed_pipe,
                            stderr=subprocess.PIPE,
                            env=env,
                            timeout=10,
                        )
                    self.assertEqual((result.returncode, result.stderr), (0, b""))

    def test_catch_up_requires_host_before_opening_the_journal(self):
        result = subprocess.run(
            [sys.executable, "-m", "plannotator_workstreams.team", "catch-up", "msg_thread", "--mark-read", "1"],
            env=os.environ | {"PATH": "", "PYTHONPATH": str(Path(team.__file__).parent.parent)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("--host", result.stderr)
        self.assertIn("workstream-thread history", result.stderr)

    def test_threads_fails_cleanly_for_missing_project_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing"
            with (
                patch.object(sys, "argv", ["workstream-thread", "threads", "--project", str(path)]),
                patch.object(team, "journal_for") as journal,
                patch.object(os, "umask") as umask,
                self.assertRaises(SystemExit) as raised,
            ):
                team.cli()
        self.assertIn("Project directory does not exist", str(raised.exception))
        self.assertIn(str(path), str(raised.exception))
        journal.assert_not_called()
        umask.assert_called_once_with(0o077)


class SharedThreadTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = self.root / "messages.jsonl"
        self.thread = "msg_first"
        self.journal.touch()
        self.seq = 0
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.ids = {h: str(uuid4()) for h in team.HOSTS}
        env = patch.dict(
            os.environ,
            DSH_SESSION_ID=self.ids["dsh"],
            DSH_WORKSTREAM_ROOT=self.ids["dsh"],
            WORKSTREAM_DSH_THREAD=self.thread,
        )
        env.start()
        self.addCleanup(env.stop)
        self.logs = {}
        self.post(self.thread)
        for h, sid in self.ids.items():
            log = self.root / f"{sid}.jsonl"
            if h == "dsh":
                log = self.root / sid / "session.v4.jsonl.zstd"
                log.parent.mkdir()
            log.write_text(json.dumps({"test_host": h}))
            self.logs[h] = log
            self.join(h)

    def join(self, host, *args):
        with patch.object(team, "journal_for", return_value=self.journal):
            self.cli("join", "--host", host, "--session", self.ids[host], "--log", str(self.logs[host]), *args)

    def cli(self, action, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["team", action, self.thread, *args]), contextlib.redirect_stdout(output):
            team.main()
        return output.getvalue().strip()

    def post(self, mid, host=None, thread=None, *, body=None, author=None, **routing):
        if author is None:
            author = {"kind": "person"} if host is None else {"kind": "agent", "name": host, "session": self.ids[host]}
        routing.setdefault("created_at", "2026-12-01T00:00:00Z")
        routing.setdefault("project_id", "fixture")
        record = dict(
            id=mid, thread_id=thread or self.thread, body=mid if body is None else body, author=author, **routing
        )
        self.seq += 1
        with self.journal.open("a") as f:
            f.write(json.dumps({"seq": self.seq, "kind": "message", "record": record}) + "\n")

    def test_journal_lookup_accepts_a_symlinked_project(self):
        project = self.root / "project"
        project.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(project, target_is_directory=True)
        record = self.root / "inbox" / "projects" / "fixture" / "project.json"
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({"root": str(project.resolve())}, indent=2))
        self.assertEqual(team.journal_for(alias, data_dir=self.root), record.with_name("messages.jsonl"))

    def test_journal_lookup_uses_last_valid_project_snapshot(self):
        projects = self.root / "inbox" / "projects"
        renamed = projects / "first" / "project.json"
        other = projects / "second" / "project.json"
        renamed.parent.mkdir(parents=True)
        other.parent.mkdir()
        old, new = self.root / "old", self.root / "new"
        for seq, root in enumerate((old, new), 1):
            record = {"id": "prj_one", "root": str(root), "name": f"Name {seq}"}
            with renamed.open("a") as stream:
                stream.write(json.dumps({"seq": seq, "kind": "project", "id": "prj_one", "record": record}) + "\n")
        with renamed.open("ab") as stream:
            stream.write(b'{"record":"\xf0\x9f')
        other.write_text(json.dumps({"record": {"root": str(self.root)}}, indent=2))
        self.assertEqual(team.journal_for(new, data_dir=self.root), renamed.with_name("messages.jsonl"))
        with self.assertRaises(team.ProjectJournalMissing):
            team.journal_for(old, data_dir=self.root)
        self.assertEqual(team.journal_for(self.root, data_dir=self.root), other.with_name("messages.jsonl"))

    def test_project_filter_only_considers_registrations_for_the_requested_project(self):
        sid = self.ids["codex"]
        roster = team.roster_dir(self.thread)
        codex_file = roster / "codex" / sid / "registration.json"
        registration = json.loads(codex_file.read_text())
        project = Path(registration["project"])
        other_project = self.root / "other"
        other_project.mkdir()
        ambiguous = roster / "claude" / sid / "registration.json"
        ambiguous.parent.mkdir()
        team.save(ambiguous, registration | {"host": "claude", "project": str(other_project)})
        self.assertEqual(registrations(self.thread, self.journal, project=project)[sid], Owner("codex", sid))
        self.assertNotIn(sid, registrations(self.thread, self.journal))

    def test_delivery_and_peer_readback(self):
        self.post("elsewhere", thread="msg_other")
        for h in self.ids:
            self.post("hello-" + h, h, body=f"To: all\nhello-{h}")
        self.post("addressed-to-one-person-post")
        self.post("hello-agy", "agy")  # journal metadata update
        for h, sid in self.ids.items():
            member = team.roster_dir(self.thread) / h / sid
            batch = team.wait_batch(member)
            self.assertEqual(team.wait_batch(member), batch)  # disconnected before acknowledgement
            self.assertNotIn("elsewhere", batch["text"])
            self.assertNotIn("hello-" + h, batch["text"])
            self.assertIn("addressed-to-one-person-post", batch["text"])
            for peer in self.ids.keys() - {h}:
                self.assertEqual(batch["text"].count("hello-" + peer), 2)  # ID and body
                path = self.cli("peer-log", "--peer", peer)
                self.assertEqual(json.loads(Path(path).read_text()), {"test_host": peer})
            team.acknowledge(member, "stale-token")
            self.assertEqual(team.wait_batch(member), batch)
            team.acknowledge(member, batch["token"])
            state = json.loads((member / "cursor.json").read_text())
            self.assertNotIn("pending", state)
            self.assertEqual(team.scan(self.journal, state, self.thread), [])

    def test_dsh_delegation(self):
        line = f"Delegation: leaf=Bounded model=luminal/deepseek-slow child={uuid4()}; reason=check fixture"
        self.assertEqual(team.post_lint(line, host="dsh"), [])
        for invalid in (
            line.replace("slow", "fast"),
            line.replace("Bounded", "Deep"),
            line.replace(" child=", " effort=high child="),
        ):
            self.assertTrue(team.post_lint(invalid, host="dsh"))
        self.assertTrue(team.post_lint(line, host="codex"))

    def test_dsh_root_identity_and_opaque_log(self):
        sid = "session-" + self.ids["dsh"]
        home = self.root / "dsh"
        log = home / "sessions" / "--project--" / sid / "session.v4.jsonl.zstd"
        log.parent.mkdir(parents=True)
        log.write_bytes(b"\xff\x00")
        with patch.dict(os.environ, DSH_HOME=str(home), DSH_SESSION_ID=sid, DSH_WORKSTREAM_ROOT=sid):
            self.assertEqual(team.transcript("dsh", sid, None), log.resolve())
            self.assertEqual(native_owner("dsh", sid), Owner("dsh", sid))
            self.assertIsNone(native_owner("codex", sid))
            for invalid in ("../other", ".", "a/b", "a*", "a?", "--unsafe", "name\n", "a" * 129):
                self.assertIsNone(native_owner("dsh", invalid))
                with self.assertRaises(ValueError):
                    self.cli("stop", "--host", "dsh", f"--session={invalid}")
            with self.assertRaisesRegex(ValueError, "root DSH"):
                self.join("dsh")
            with self.assertRaisesRegex(ValueError, "root DSH"):
                self.cli("post", "--host", "dsh", "--session", self.ids["dsh"])
            with (
                patch.dict(os.environ, WORKSTREAM_DSH_THREAD="msg_other"),
                self.assertRaisesRegex(ValueError, "thread bound"),
            ):
                self.cli("join", "--host", "dsh", "--session", sid)
            with patch.dict(os.environ, DSH_WORKSTREAM_ROOT=""), self.assertRaisesRegex(ValueError, "root DSH"):
                self.cli("join", "--host", "dsh", "--session", sid)
            with patch.object(team, "journal_for", return_value=self.journal):
                self.cli("join", "--host", "dsh")
            self.assertEqual(self.cli("peer-log", "--peer", "dsh", "--session", sid), str(log.resolve()))
        thread = {"thread_id": self.thread}
        rows = runtime_and_usage(thread)
        row = next(item for item in rows if item["session"] == sid)
        self.assertEqual(row["watcher"], "session-managed")
        self.assertIsNone(row["native"])
        activity = team.roster_dir(self.thread) / "dsh" / sid / "activity.json"
        now = datetime.now(UTC)
        record = dict(pid=123, status="idle", at=now.isoformat(), seen=now.isoformat())
        with patch("plannotator_workstreams.workstream_health.dsh_mount_pid", return_value=123) as mount:
            for state, expected in (
                (record, "idle_completion"),
                (record | {"status": "working"}, "working"),
                (record | {"pid": 987}, None),
                (record | {"seen": "2001-01-01T00:00:00Z", "at": "2001-01-01T00:00:00Z"}, None),
            ):
                activity.write_text(json.dumps(state))
                native = next(x for x in runtime_and_usage(thread, now) if x["session"] == sid)["native"]
                if expected:
                    self.assertTrue(native[expected])
                else:
                    self.assertIsNone(native)
            activity.write_text(json.dumps(record))
            mount.return_value = None
            self.assertIsNone(next(x for x in runtime_and_usage(thread, now) if x["session"] == sid)["native"])
        usage = native_usage.usage_snapshot(thread, as_of=datetime.now(UTC))
        node = next(node for node in usage["nodes"] if node["session"] == sid)
        self.assertEqual(node["coverage"], "unknown")
        self.assertIsNone(usage["totals"]["tokens"]["dsh"])

    def test_dsh_wait_exits_when_tui_exits_without_disabling_delivery(self):
        member = team.roster_dir(self.thread) / "dsh" / self.ids["dsh"]
        cursor = (member / "cursor.json").read_bytes()
        with (
            subprocess.Popen(["/bin/sleep", "0.2"]) as tui,
            patch.dict(os.environ, WORKSTREAM_DSH_PID=str(tui.pid)),
        ):
            # A later append bounds the test if the exit event is missed.
            writer = threading.Timer(2, self.post, args=("unexpected",))
            writer.start()
            try:
                self.assertFalse(self.cli("wait", "--host", "dsh"))
            finally:
                writer.cancel()
                writer.join()
        self.assertTrue((member / "enabled").is_file())
        self.assertEqual((member / "cursor.json").read_bytes(), cursor)

    def test_dsh_reserved_replies_pause_and_rejoin(self):
        sid = self.ids["dsh"]
        flags = ["--host", "dsh", "--session", sid]
        roster = team.roster_dir(self.thread)
        self.assertIn(Owner("dsh", sid), enabled_owners(roster))
        self.post("msg_prior", "dsh")
        self.post("msg_person", reply_to="msg_prior")
        ask = "To: dsh\nAsks: dsh (Check)"
        self.assertEqual(team.post_lint(ask), [])
        self.assertEqual(list(team.body_asks(ask)), [("dsh", "Check")])
        self.post("msg_ask", "codex", body=ask)
        self.post("msg_all", "claude", body="To: all\nHello")
        batch = json.loads(self.cli("wait", *flags))
        self.assertIn("msg_ask", batch["text"])
        self.assertNotIn("msg_person", batch["text"])
        self.assertEqual(batch["token"], "msg_all")
        self.cli("stop", *flags)
        self.assertNotIn(Owner("dsh", sid), enabled_owners(roster))
        self.assertFalse(self.cli("wait", *flags))
        self.join("dsh")
        self.assertEqual(json.loads(self.cli("wait", *flags)), batch)
        self.cli("ack", *flags, "--token", batch["token"])
        self.assertNotIn("pending", json.loads((roster / "dsh" / sid / "cursor.json").read_text()))
        with self.assertRaisesRegex(ValueError, "adapter"):
            self.cli("start", *flags)
        post = Mock(stdout=json.dumps({"thread_id": self.thread, "message_id": "msg_sent"}))
        with patch.object(subprocess, "run", return_value=post) as run, patch.object(sys, "stdin", io.StringIO("Hi")):
            self.cli("post", *flags, "--key", "fixture")
        self.assertIn(f"dsh:{sid}", run.call_args.args[0])

    def test_idle_append_and_reconnect(self):
        member = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        writer = threading.Timer(0.1, self.post, args=("later",))
        writer.start()
        try:
            self.assertEqual(team.wait_batch(member)["token"], "later")
        finally:
            writer.join()
        self.cli("stop", "--host", "codex", "--session", self.ids["codex"])
        self.post("while-stopped")
        self.join("codex")
        team.acknowledge(member, "later")
        self.assertEqual(team.wait_batch(member)["token"], "while-stopped")

    def test_watcher_routes_quiet_ask_reply_to_exact_asking_session(self):
        alternate_session = str(uuid4())
        agy_root = team.roster_dir(self.thread) / "agy"
        alternate = agy_root / alternate_session
        alternate.mkdir()
        main = agy_root / self.ids["agy"]
        reg = json.loads((main / "registration.json").read_text())
        team.save(alternate / "registration.json", reg | {"session": alternate_session})
        team.save(alternate / "cursor.json", json.loads((main / "cursor.json").read_text()))
        (alternate / "enabled").touch()
        self.post("msg_ask", "agy", body="To: @Claude Code\nAsks: claude (Review)")
        self.post("msg_bad_ask", "agy", body="To: @claude, @@agy\nAsks: claude (Review)")
        self.post("msg_bad_answer", "claude", body="Quiet review", reply_to="msg_bad_ask")
        self.post("msg_bad_reply", "claude", body="To: agy, @\nClear", reply_to="msg_ask")
        self.post("msg_malformed_reply", "claude", body="To : @agy\nClear", reply_to="msg_ask")
        self.post("msg_bold_reply", "claude", body="**To:** @codex, @@agy\nClear", reply_to="msg_ask")
        self.post("msg_bold_valid", "claude", body="**To:** @codex\nClear", reply_to="msg_ask")
        self.post("msg_mixed", "claude", body="To: @agy, codex\nFor both")
        self.post("msg_reply", "claude", body="Clear", reply_to="msg_ask")
        self.post("msg_explicit", "claude", body="To: @codex\nClear", reply_to="msg_ask")
        self.post("msg_blind", "claude", body="Clear", reply_to="msg_ask", idempotency_key="workstream-piece/one/sid")
        self.post("msg_fence", "agy", body="To: claude\n```\nAsks: claude (Example)\n```")
        self.post("msg_example", "claude", body="Clear", reply_to="msg_fence")
        self.post("msg_unasked", "codex", body="Clear", reply_to="msg_ask")
        self.post("msg_dangling", "claude", body="Clear", reply_to="msg_absent")
        self.post("msg_final", "codex", body="To: @all\nDelivery sentinel")
        for host in ("agy", "claude", "codex"):
            member = team.roster_dir(self.thread) / host / self.ids[host]
            batch = team.wait_batch(member)
            self.assertEqual(team.wait_batch(member), batch)
            self.assertEqual("msg_reply " in batch["text"], host == "agy")
            self.assertEqual("msg_explicit " in batch["text"], host == "codex")
            self.assertEqual("msg_mixed " in batch["text"], host != "claude")
            self.assertEqual("msg_final " in batch["text"], host != "codex")
            self.assertTrue(
                all(
                    f"msg_{bad} " not in batch["text"]
                    for bad in ("bad_ask", "bad_answer", "bad_reply", "malformed_reply", "bold_reply", "bold_valid")
                )
            )
            self.assertNotIn("msg_blind ", batch["text"])
            self.assertNotIn("msg_example ", batch["text"])
            self.assertNotIn("msg_unasked ", batch["text"])
            self.assertNotIn("msg_dangling ", batch["text"])
        self.assertNotIn("msg_reply ", team.wait_batch(alternate)["text"])

    def test_quiet_ask_reply_with_same_registered_author_stays_quiet(self):
        self.post("msg_ask", "codex", body="To: codex\nAsks: codex (Check)")
        self.post("msg_self", "codex", body="Checking", reply_to="msg_ask")
        history = team.project_history(self.journal, self.thread)
        owners = registrations(self.thread, self.journal)
        # Health also uses this inference outside notices' raw self-message filter.
        self.assertEqual(team.quiet_ask_recipient(history["msg_self"][1], history, owners), (None, False))

    def test_nudge_envelope_cannot_wake_a_claude_watcher(self):
        sid = self.ids["claude"]
        self.assertEqual(
            team.notices(
                [
                    {
                        "id": "msg_nudge",
                        "thread_id": self.thread,
                        "reply_to": self.thread,
                        "author": {"kind": "agent"},
                        "body": team.stall_body("claude", "msg_source"),
                        "idempotency_key": f"{team.STALL_KEY_PREFIX}{self.thread}/msg_source/claude/{sid}",
                    }
                ],
                sid,
                "claude",
            ),
            ("", None),
        )

    def test_watcher_quiet_ask_reply_with_hostless_responder_and_ambiguous_parent(self):
        self.post("msg_ask", "codex", body="To: Antigravity\nAsks: agy (Check)")
        self.post("msg_other", "claude", body="To: agy\nAsks: agy (Check)")
        self.post("msg_reply", "agy", body="Clear", reply_to="msg_ask")
        self.post("msg_applies", "agy", body="Applies: msg_ask\nClear", reply_to=self.thread)
        claude_registration = team.roster_dir(self.thread) / "claude" / self.ids["claude"] / "registration.json"
        claude_registration.unlink()
        self.post("msg_ambiguous", "agy", body="Clear", reply_to="msg_other")
        member = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            batch = team.wait_batch(member)
        self.assertIn("msg_reply ", batch["text"])
        self.assertNotIn("msg_applies ", batch["text"])
        self.assertNotIn("msg_ambiguous ", batch["text"])
        self.assertIn("Could not verify one recipient for Ask reply msg_ambiguous", err.getvalue())

    def test_addressed_wake_matches_first_line_and_aliases(self):
        self.post("several", "agy", body="tO: CoDeX, CLAUDE CODE\r\nPlease review.")
        self.post("short-alias", "codex", body="To: Claude, AGY\nPlease review.")
        self.post("long-alias", "claude", body="To: Antigravity\nPlease review.")
        self.post("different", "agy", body="To: Codex user, Claude Code reviewer\nOther names.")
        self.post("later-line", "agy", body="FYI\nTo: Codex, Claude, agy")
        self.post("quoted", "claude", body="> To: Codex")
        self.post("self", "codex", body="To: Codex\nA note to myself.")
        self.post("broadcast", "codex", body="TO: @ALL\nPlease read this.")
        self.post("person", body="To: nobody\nPlease read this.")
        rows = team.project_history(self.journal, self.thread)
        posts = [record for _, record in list(rows.values())[1:]]
        for host, expected in {
            "codex": ["several", "person"],
            "claude": ["several", "short-alias", "broadcast", "person"],
            "agy": ["short-alias", "long-alias", "broadcast", "person"],
        }.items():
            with self.subTest(host=host):
                body, token = team.notices(posts, self.ids[host], host)
                self.assertEqual([part.split()[0] for part in body.split("\n\n")], expected)
                self.assertEqual(token, expected[-1])

    def test_addressed_wake_preserves_pending_cursor_and_catch_up(self):
        session = self.ids["codex"]
        member = team.roster_dir(self.thread) / "codex" / session
        for n in range(17):  # enough excluded posts to require advancing to another scan batch
            self.post(f"muted-{n}", "agy")
        self.post("actionable", "claude", body="To: Codex\nPlease review.")
        self.post("muted-after", "agy")
        batch = team.wait_batch(member)
        self.assertEqual(batch["token"], "actionable")
        self.assertNotIn("muted-", batch["text"])
        self.assertIn(
            "Already handled message IDs need no reply. Resume any unfinished in-flight work; if none remains, stop.",
            batch["text"],
        )
        self.join("codex")
        self.assertEqual(team.wait_batch(member), batch)
        team.acknowledge(member, batch["token"])
        self.post("broadcast", "agy", body="To: all\nA new update.")
        self.assertEqual(team.wait_batch(member)["token"], "broadcast")
        with patch.object(team, "journal_for", return_value=self.journal):
            output = self.cli("catch-up", "--host", "codex", "--session", session)
        self.assertEqual(
            [line.split()[3] for line in output.splitlines() if " / " in line],
            [self.thread, *(f"muted-{n}" for n in range(17)), "actionable", "muted-after", "broadcast"],
        )

    def test_notice_marks_truncated_previews_and_attachments(self):
        record = {"id": "long", "author": {"kind": "person"}, "body": "x" * 901, "attachments": [{"name": "report.md"}]}
        body, token = team.notices([record], self.ids["codex"], "codex")
        self.assertEqual(
            body, "long from person (person) to all subscribers: " + "x" * 900 + "\n[truncated]\n[attachments]"
        )
        self.assertEqual(token, "long")

    def test_native_replies_and_waking_tags_use_one_route_per_session(self):
        self.post("prior", "codex", body="A Codex post.")
        self.post("direct", reply_to="prior")
        self.post("native-tag", tags=[{"session": self.ids["codex"], "wakes": True}])
        self.post("quiet-tag", tags=[{"session": self.ids["codex"], "label": "Codex", "wakes": False}])
        self.post("broadcast")
        member = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        batch = team.wait_batch(member)
        self.assertEqual(batch["token"], "broadcast")
        self.assertNotIn("direct", batch["text"])
        self.assertNotIn("native-tag", batch["text"])
        self.assertIn("quiet-tag from person (person) to Codex", batch["text"])
        peer = team.roster_dir(self.thread) / "claude" / self.ids["claude"]
        peer_text = team.wait_batch(peer)["text"]
        self.assertNotIn("direct", peer_text)
        self.assertNotIn("native-tag", peer_text)
        self.assertNotIn("quiet-tag", peer_text)
        self.assertIn("broadcast from person (person) to all subscribers", peer_text)
        self.assertIn("direct", team.project_history(self.journal, self.thread))

    def test_person_reply_can_wake_its_author_and_additional_tags(self):
        self.post("prior", "agy", body="An Antigravity post.")
        self.post(
            "multi", reply_to="prior", tags=[{"session": self.ids["claude"], "label": "Claude Code", "wakes": False}]
        )
        self.post("broadcast")
        for host in team.HOSTS:
            member = team.roster_dir(self.thread) / host / self.ids[host]
            notice = team.wait_batch(member)["text"]
            if host not in ("claude", "agy"):
                self.assertNotIn("multi from", notice)
            else:
                self.assertIn("multi from person (person) to Claude Code, agy", notice)

    def test_orphaned_person_reply_wakes_subscribers_once_and_respects_native_targets(self):
        for mid, host in (("msg_hostless", None), ("msg_unregistered", "claude-code")):
            self.post(mid, author={"kind": "agent", "host": host, "session": str(uuid4())})
        self.post("msg_orphan", reply_to="msg_hostless")
        self.post("msg_orphan", reply_to="msg_hostless")
        self.post("msg_orphan2", reply_to="msg_unregistered")
        self.post("msg_tagged", reply_to="msg_hostless", tags=[{"session": self.ids["claude"], "label": "Claude Code"}])
        self.post("msg_native_tag", reply_to="msg_hostless", tags=[{"session": self.ids["claude"], "wakes": True}])
        self.post("msg_delivered", reply_to="msg_hostless")
        self.post(
            "msg_delivered",
            reply_to="msg_hostless",
            delivery={"state": "delivered", "session": self.ids["agy"], "host": "antigravity"},
        )
        self.post("msg_self", reply_to="msg_hostless", author={"kind": "person", "session": self.ids["agy"]})
        self.post("msg_registered", "agy")
        self.post("msg_exact", reply_to="msg_registered")
        paused_session = str(uuid4())
        roster = team.roster_dir(self.thread)
        paused = roster / "agy" / paused_session / "registration.json"
        paused.parent.mkdir()
        member = roster / "agy" / self.ids["agy"]
        team.save(paused, json.loads((member / "registration.json").read_text()) | {"session": paused_session})
        self.post("msg_paused", author={"kind": "agent", "session": paused_session})
        self.post("msg_still_targeted", reply_to="msg_paused")
        ambiguous_session = str(uuid4())
        for host in ("agy", "claude"):
            path = roster / host / ambiguous_session / "registration.json"
            path.parent.mkdir()
            team.save(path, json.loads(paused.read_text()) | {"host": host, "session": ambiguous_session})
        self.post("msg_ambiguous", author={"kind": "agent", "session": ambiguous_session})
        self.post("msg_ambiguous_reply", reply_to="msg_ambiguous")
        self.post("msg_broadcast")
        for host, session in self.ids.items():
            with self.subTest(host=host):
                member = team.roster_dir(self.thread) / host / session
                batch = team.wait_batch(member)
                notice = batch["text"]
                self.assertEqual(batch["token"], "msg_broadcast")
                self.assertEqual(notice.count("msg_orphan from person (person) to all subscribers"), 1)
                self.assertIn("msg_orphan2 from person (person) to all subscribers", notice)
                self.assertEqual("msg_tagged from" in notice, host == "claude")
                self.assertNotIn("msg_native_tag from", notice)
                self.assertNotIn("msg_delivered from", notice)
                self.assertEqual("msg_self from" in notice, host != "agy")
                self.assertEqual("msg_exact from" in notice, host == "agy")
                self.assertNotIn("msg_still_targeted from", notice)
                self.assertNotIn("msg_ambiguous_reply from", notice)
                team.acknowledge(member, batch["token"])
                cursor = json.loads((member / "cursor.json").read_text())
                self.assertEqual(team.scan(self.journal, cursor, self.thread), [])

    def test_person_reply_keeps_exact_target_across_registered_worktrees(self):
        roster = team.roster_dir(self.thread)
        other_session = str(uuid4())
        other_project = self.root / "other-worktree"
        other_project.mkdir()
        other = roster / "agy" / other_session
        other.mkdir()
        registration = json.loads((roster / "agy" / self.ids["agy"] / "registration.json").read_text())
        team.save(other / "registration.json", registration | {"project": str(other_project), "session": other_session})
        team.save(other / "cursor.json", {"offset": 0, "seen": []})
        (other / "enabled").touch()
        self.post("msg_other", author={"kind": "agent", "session": other_session})
        self.post("msg_other_reply", reply_to="msg_other")
        self.post("msg_broadcast")

        for host, session in self.ids.items():
            with self.subTest(host=host):
                batch = team.wait_batch(roster / host / session)
                self.assertEqual(batch["token"], "msg_broadcast")
                self.assertNotIn("msg_other_reply from", batch["text"])
        targeted = team.wait_batch(other)
        self.assertIn("msg_other_reply from", targeted["text"])

    def test_orphaned_person_reply_requires_an_earlier_same_thread_parent_and_registered_watcher(self):
        session = self.ids["agy"]
        parent = {"thread_id": self.thread, "author": {"kind": "agent", "session": str(uuid4())}}
        reply = {
            "id": "msg_answer",
            "thread_id": self.thread,
            "reply_to": "msg_old",
            "author": {"kind": "person"},
            "body": "Continue.",
        }
        owners = {session: Owner("agy", session)}
        for history, registered in (
            ({"msg_old": (3, parent), "msg_answer": (2, reply)}, owners),
            ({"msg_old": (1, parent | {"thread_id": "msg_foreign"}), "msg_answer": (2, reply)}, owners),
            ({"msg_old": (1, parent), "msg_answer": (2, reply)}, {}),
            ({"msg_old": (1, parent), "msg_answer": (2, reply)}, {session: Owner("codex", session)}),
        ):
            with self.subTest(history=history, registered=registered):
                self.assertEqual(team.notices([reply], session, "agy", history, registered=registered), ("", None))

    def test_reply_to_launcher_opener_wakes_subscribers_or_tagged_hosts(self):
        opener = "75b26f10-b586-5cb5-86af-b4980f28b913"
        record = {"author": {"kind": "agent", "session": opener}, "idempotency_key": f"workstream-start/{opener}"}
        history = {"msg_opener": (1, record)}
        reply = {"id": "msg_task", "author": {"kind": "person"}, "body": "Do the task.", "reply_to": "msg_opener"}
        for session in (opener, None):
            record["author"]["session"] = session
            for host in team.HOSTS:
                notice, token = team.notices([reply], self.ids[host], host, history)
                self.assertEqual(token, "msg_task")
                self.assertIn("to all subscribers", notice)
            tagged = {**reply, "tags": [{"session": self.ids["agy"], "label": "agy", "wakes": False}]}
            self.assertEqual(team.notices([tagged], self.ids["codex"], "codex", history), ("", None))
            self.assertEqual(team.notices([tagged], self.ids["agy"], "agy", history)[1], "msg_task")

    def test_busy_codex_queue_coalesces_backlog_without_advancing_cursor(self):
        session = self.ids["codex"]
        member = team.roster_dir(self.thread) / "codex" / session
        before = (member / "cursor.json").read_text()
        with contextlib.closing(sqlite3.connect(self.root / "queue_1.sqlite")) as db:
            db.execute("CREATE TABLE queued_items (thread_id TEXT)")
            db.executemany("INSERT INTO queued_items VALUES (?)", [(session,), (self.ids["claude"],)])
            db.commit()
            with patch.dict(os.environ, CODEX_HOME=str(self.root)), patch.object(team.select, "kqueue") as kqueue:
                watcher = kqueue.return_value
                watcher.control.return_value = []

                def drain(changes, max_events, timeout):
                    if changes is None:
                        self.assertEqual(timeout, 1)
                        self.assertEqual((member / "cursor.json").read_text(), before)
                        for i in range(20):
                            self.post(f"burst{i}", "agy", body="To: codex")
                        db.execute("DELETE FROM queued_items WHERE thread_id = ?", (session,))
                        db.commit()
                    return []

                watcher.control.side_effect = drain
                self.post("first", "agy", body="To: codex")
                batch = team.wait_batch(member, lambda: team.codex_queue_available(session))
                self.assertEqual(watcher.control.call_count, 2)
        self.assertEqual(batch["token"], "burst19")
        self.assertIn("[truncated] 5 more addressed posts", batch["text"])
        self.assertIn("burst19", json.loads((member / "cursor.json").read_text())["seen"])

    def test_serve_releases_lock_after_session_closes_without_consuming_pending_batch(self):
        self.post("msg_pending")
        for host in ("agy", "codex"):
            session = self.ids[host]
            member = team.roster_dir(self.thread) / host / session
            team.wait_batch(member)
            saved = {path: path.read_bytes() for path in member.glob("*.json")}
            with (
                self.subTest(host=host),
                patch.object(team, "is_session_live", side_effect=[True, False, False, False]),
                patch.object(team, "codex_queue_available", return_value=True),
                patch.object(team, "deliver") as deliver,
                patch.object(team.time, "sleep") as sleep,
            ):
                self.cli("serve", "--host", host, "--session", session)
                deliver.assert_not_called()
                sleep.assert_called_once()
                self.assertEqual(team.watcher_status(member), "stopped")
                self.assertTrue((member / "enabled").is_file())
                self.assertEqual({path: path.read_bytes() for path in member.glob("*.json")}, saved)

    def test_idle_serve_rechecks_presence_on_timeout_and_survives_transient_gap(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        with (
            patch.object(team, "is_session_live", side_effect=[False, PermissionError, False, True, False, False]),
            patch.object(team.time, "sleep") as sleep,
            patch.object(team.select, "kqueue") as queue,
        ):
            queue.return_value.control.return_value = []
            self.cli("serve", "--host", "agy", "--session", session)
            self.assertEqual(sleep.call_count, 4)
            queue.return_value.control.assert_called_with(None, 2, team.RELOAD_POLL_SECONDS)
            self.assertTrue((member / "enabled").is_file())

    def test_agy_catch_up_and_post_restart_only_enabled_live_conversation_without_leaking_secrets(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        env = {
            "ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:2222",
            "ANTIGRAVITY_CSRF_TOKEN": "fixture-only",
            "ANTIGRAVITY_CONVERSATION_ID": session,
        }
        self.post("msg_pending")
        team.wait_batch(member)
        cursor = (member / "cursor.json").read_bytes()
        args = "--host", "agy", "--session", session
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread})
        with (
            patch.dict(os.environ, env),
            patch.object(team, "journal_for", return_value=self.journal),
            patch.object(team, "is_session_live", return_value=True) as live,
            patch.object(team.socket, "create_connection") as connection,
            patch.object(team.subprocess, "Popen", return_value=Mock(pid=4242)) as spawn,
            patch.object(team.subprocess, "run", return_value=Mock(stdout=receipt)) as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            history = self.cli("catch-up", *args)
            self.assertIn("msg_pending", history)
            spawn.assert_called_once()
            self.assertEqual(
                team.agy_watcher_metadata(member), {"ls_address": env["ANTIGRAVITY_LS_ADDRESS"], "pid": 4242}
            )
            self.assertNotIn("fixture-only", str(spawn.call_args))
            self.assertNotIn("fixture-only", (member / "watcher.json").read_text())
            spawn.reset_mock()
            for overrides in (
                {"ANTIGRAVITY_CONVERSATION_ID": str(uuid4())},
                {"ANTIGRAVITY_CSRF_TOKEN": ""},
                {"ANTIGRAVITY_LS_ADDRESS": "bad-address"},
            ):
                with patch.dict(os.environ, overrides):
                    self.assertEqual(self.cli("catch-up", *args), history)
            live.return_value = False
            self.cli("catch-up", *args)
            live.return_value = True
            with team.lock(member / "watch.lock"), patch.object(team.os, "kill") as probe:
                self.cli("catch-up", *args)
                probe.assert_called_once_with(4242, 0)
            self.cli("stop", *args)
            self.cli("catch-up", *args)
            self.assertFalse((member / "enabled").exists())
            spawn.assert_not_called()
            (member / "enabled").touch()
            with patch.object(sys, "stdin", io.StringIO("To: codex\nReview.")):
                self.assertEqual(self.cli("post", *args, "--key", "posted"), receipt)
            spawn.assert_called_once()
            connection.side_effect = OSError("fixture-only")
            with patch.object(sys, "stdin", io.StringIO("To: codex\nReview.")):
                self.assertEqual(self.cli("post", *args, "--key", "second"), receipt)
            self.assertEqual(send.call_count, 2)
            self.assertIn("Could not restart", err.getvalue())
            self.assertNotIn("fixture-only", err.getvalue())
            self.assertEqual((member / "cursor.json").read_bytes(), cursor)

    def test_catch_up_replaces_verified_stale_watcher_with_current_address(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        team.save(member / "watcher.json", {"pid": 4242, "ls_address": "localhost:1111"})
        with (
            patch.dict(
                os.environ,
                ANTIGRAVITY_LS_ADDRESS="localhost:2222",
                ANTIGRAVITY_CSRF_TOKEN="fixture",
                ANTIGRAVITY_CONVERSATION_ID=session,
            ),
            patch.object(team, "journal_for", return_value=self.journal),
            patch.object(team, "is_session_live", return_value=True),
            patch.object(team.socket, "create_connection"),
            patch.object(team.subprocess, "Popen", return_value=Mock(pid=4343)) as spawn,
            team.lock(member / "watch.lock") as guard,
            patch.object(team, "stop_stale_agy_watcher", side_effect=lambda *_: guard.close()) as stop,
        ):
            self.cli("catch-up", "--host", "agy")
            stop.assert_called_once_with(member, self.thread, session)
            spawn.assert_called_once()
            self.assertEqual(team.agy_watcher_metadata(member), {"ls_address": "localhost:2222", "pid": 4343})

    def test_start_runs_the_installed_watcher_module(self):
        with (
            patch.dict(
                os.environ,
                {"ANTIGRAVITY_LS_ADDRESS": "localhost:1234", "ANTIGRAVITY_CSRF_TOKEN": "fixture"},
            ),
            patch.object(team.subprocess, "Popen") as spawn,
        ):
            spawn.return_value.pid = 4242
            self.cli("start", "--host", "agy", "--session", self.ids["agy"])

        spawn.assert_called_once()
        command = spawn.call_args.args[0]
        self.assertEqual(command[:6], [sys.executable, "-I", "-B", "-m", team.__name__, "serve"])
        self.assertEqual(spawn.call_args.kwargs["pass_fds"], (int(command[-1]),))
        member = team.roster_dir(self.thread) / "agy" / self.ids["agy"]
        self.assertEqual(
            json.loads((member / "watcher.json").read_text()), {"pid": 4242, "ls_address": "localhost:1234"}
        )

    def test_agy_start_without_native_environment_fails_before_detaching(self):
        with (
            patch.dict(os.environ, {"ANTIGRAVITY_LS_ADDRESS": "", "ANTIGRAVITY_CSRF_TOKEN": ""}),
            patch.object(team.subprocess, "Popen") as spawn,
            self.assertRaisesRegex(ValueError, "current Antigravity session"),
        ):
            self.cli("start", "--host", "agy", "--session", self.ids["agy"])
        spawn.assert_not_called()

    def test_agy_watcher_status_marks_rotated_or_unreachable_address_stale(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        old = "127.0.0.1:1234"
        team.save(member / "watcher.json", {"pid": os.getpid(), "ls_address": old})
        with (
            team.lock(member / "watch.lock"),
            patch.dict(os.environ, {"ANTIGRAVITY_LS_ADDRESS": old, "ANTIGRAVITY_CONVERSATION_ID": session}),
            patch.object(team.socket, "create_connection") as connect,
        ):
            self.assertEqual(team.watcher_status(member), "running")
            connect.assert_called_once_with(("127.0.0.1", 1234), timeout=0.2)
            (member / "enabled").unlink()
            status = next(row for row in json.loads(self.cli("status")) if row["host"] == "agy")
            self.assertFalse(status["registered_for_delivery"])
            self.assertEqual(status["watcher"], "running")
            connect.side_effect = ConnectionRefusedError
            self.assertEqual(team.watcher_status(member), "stale")
            connect.reset_mock()
            window = {"thread_id": self.thread, "messages": []}
            bounded = runtime_and_usage(window, include_native=False, bounded_native=True)
            self.assertEqual(next(row["watcher"] for row in bounded if row["host"] == "agy"), "running")
            connect.assert_not_called()
            full = runtime_and_usage(window)
            self.assertEqual(next(row["watcher"] for row in full if row["host"] == "agy"), "stale")
            with patch.dict(os.environ, ANTIGRAVITY_LS_ADDRESS="127.0.0.1:4321"):
                connect.reset_mock()
                self.assertEqual(team.watcher_status(member), "stale")
                connect.assert_not_called()
        self.assertEqual(team.watcher_status(member), "stopped")
        self.assertEqual(team.watcher_status(member, lock_only=True), "stopped")

    def test_stale_agy_replacement_does_not_signal_another_serve_process(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        team.save(member / "watcher.json", {"pid": 4242, "ls_address": "127.0.0.1:1234"})
        lock_file = member / "watch.lock"
        lock_file.touch()
        observed = lock_file.stat()
        prefix = f"python -I -B -m {team.__name__} serve {self.thread} --host agy"
        exact = Mock(returncode=0, stdout=f"{prefix} --session {session} --lock-fd 5\n")
        with patch.object(team.subprocess, "run") as process, patch.object(team.os, "kill") as kill:
            process.return_value = Mock(returncode=0, stdout=f"{prefix} --session {self.ids['codex']} --lock-fd 5\n")
            with self.assertRaisesRegex(ValueError, "Could not verify the stale Antigravity watcher PID"):
                team.stop_stale_agy_watcher(member, self.thread, session)
            kill.assert_not_called()
            devices = f"p4242\nf5\nD{observed.st_dev:#x}\n"
            process.side_effect = [exact, Mock(returncode=0, stdout=devices + f"i{observed.st_ino + 1}\n")]
            with self.assertRaisesRegex(ValueError, "Could not verify the stale Antigravity watcher lock"):
                team.stop_stale_agy_watcher(member, self.thread, session)
            kill.assert_not_called()
            process.side_effect = [exact, Mock(returncode=0, stdout=devices + f"i{observed.st_ino}\n")]
            team.stop_stale_agy_watcher(member, self.thread, session)
            kill.assert_called_once_with(4242, team.signal.SIGTERM)

    def test_idle_watcher_saves_cursor_for_unaddressed_posts(self):
        member = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        self.post("muted", "claude", body="To: agy")
        with contextlib.closing(team.select.kqueue()) as queue:
            watcher = Mock()

            def control(changes, max_events, timeout):
                if changes is not None:
                    return queue.control(changes, max_events, timeout)
                self.assertIn("muted", json.loads((member / "cursor.json").read_text())["seen"])
                self.assertEqual(watcher.control.call_count, 2)
                self.post("after-wait", "agy", body="To: all")
                events = queue.control(None, max_events, 1)
                self.assertTrue(events)
                return events

            watcher.control.side_effect = control
            with patch.object(team.select, "kqueue", return_value=watcher):
                self.assertEqual(team.wait_batch(member)["token"], "after-wait")

    def test_skill_refresh_is_bound_to_the_pending_token_for_each_host(self):
        root = self.root / "skill"
        root.mkdir()
        skill = root / "SKILL.md"
        for host in team.HOSTS:
            with self.subTest(host=host), patch.object(team, "skill_root", return_value=root):
                thread = f"msg_skill{host}"
                self.enterContext(patch.dict(os.environ, WORKSTREAM_DSH_THREAD=thread))
                member = team.roster_dir(thread) / host / self.ids[host]
                skill.write_text("initial")
                self.post(thread, thread=thread)
                argv = [
                    "team",
                    "join",
                    thread,
                    "--host",
                    host,
                    "--session",
                    self.ids[host],
                    "--log",
                    str(self.logs[host]),
                ]
                with (
                    patch.object(team, "journal_for", return_value=self.journal),
                    patch.object(sys, "argv", argv),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    team.main()
                    skill.write_text("second")
                    team.main()
                    skill.write_text("initial")
                self.post(f"msg_initial{host}", thread=thread)
                initial = team.wait_batch(member)
                self.assertNotIn("Re-read", initial["text"])
                team.acknowledge(member, initial["token"])

                skill.write_text("second")
                self.post(f"msg_change{host}", thread=thread)
                batch = team.wait_batch(member)
                self.assertIn(f"Re-read {skill}", batch["text"])
                skill.write_text("newer")
                team.acknowledge(member, "msg_wrong")
                self.assertEqual(team.wait_batch(member), batch)
                team.acknowledge(member, batch["token"])
                self.post(f"msg_newer{host}", thread=thread)
                newer = team.wait_batch(member)
                self.assertIn(f"Re-read {skill}", newer["text"])
                team.acknowledge(member, newer["token"])
                self.post(f"msg_unchanged{host}", thread=thread)
                unchanged = team.wait_batch(member)
                self.assertNotIn("Re-read", unchanged["text"])
                team.acknowledge(member, unchanged["token"])
                cursor = member / "cursor.json"
                legacy = json.loads(cursor.read_text())
                del legacy["skill_sha256"]
                team.save(cursor, legacy)
                self.post(f"msg_legacy{host}", thread=thread)
                migrated = team.wait_batch(member)
                self.assertIn(f"Re-read {skill}", migrated["text"])
                team.acknowledge(member, migrated["token"])
                self.post(f"msg_migrated{host}", thread=thread)
                self.assertNotIn("Re-read", team.wait_batch(member)["text"])

    def test_wait_does_not_read_a_batch_after_stop_during_preflight(self):
        member = team.roster_dir(self.thread) / "claude" / self.ids["claude"]
        cursor = member / "cursor.json"
        initial = cursor.read_bytes()
        self.post("msg_before_stop")
        self.assertIsNone(team.wait_batch(member, should_reload=(member / "enabled").unlink))
        self.assertEqual(cursor.read_bytes(), initial)

    def test_partial_append(self):
        state = {"offset": 0, "seen": []}
        team.scan(self.journal, state, self.thread, initial=True)
        with self.journal.open("ab") as f:
            f.write(b'{"kind":"other"}')
        offset = state["offset"]
        team.scan(self.journal, state, self.thread)
        self.assertEqual(state["offset"], offset)
        with self.journal.open("ab") as f:
            f.write(b"\n")
        team.scan(self.journal, state, self.thread)
        self.assertGreater(state["offset"], offset)

    def test_host_delivery_receipts(self):
        for host, stdout, stderr, expected in [
            ("codex", "", "resume failed", "queued; inspect resume warning"),
            ("agy", '{"response":{"sendMessage":{}}}', "", "accepted by host"),
        ]:
            result = subprocess.CompletedProcess([], 0, stdout, stderr)
            with patch.object(subprocess, "run", return_value=result) as run:
                self.assertEqual(team.deliver(host, self.ids[host], {"text": "event"}), expected)
                self.assertIn(self.ids[host], run.call_args.args[0])
        with (
            patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "{}", "")),
            self.assertRaises(RuntimeError),
        ):
            team.deliver("agy", self.ids["agy"], {"text": "event"})

    def test_failed_state_write_cleans_up_its_tempfile(self):
        path = self.root / "state.json"
        team.save(path, {"before": True})
        for target, method in ((team.json, "dump"), (team.os, "replace")):
            with (
                self.subTest(method=method),
                patch.object(target, method, side_effect=OSError(errno.ENOSPC, "full")),
                self.assertRaises(OSError),
            ):
                prior = set(self.root.iterdir())
                team.save(path, {"after": True})
            self.assertEqual(set(self.root.iterdir()), prior)
            self.assertEqual(json.loads(path.read_text()), {"before": True})

    def test_watcher_retries_enospc_before_and_after_delivery(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        cursor = member / "cursor.json"
        self.post("msg_deliver")
        replace = team.os.replace
        open_path = Path.open
        log = team.watcher_log
        attempts = []
        gate_failed = False

        def open_gate(path, *args, **kwargs):
            nonlocal gate_failed
            if path == member / "watch-delivery.lock" and not gate_failed:
                gate_failed = True
                raise OSError(errno.ENOSPC, "full")
            return open_path(path, *args, **kwargs)

        def replace_cursor(temp, target):
            if target == cursor:
                pending = json.loads(Path(temp).read_text()).get("pending")
                attempts.append(bool(pending))
                if len(attempts) in (1, 3):
                    raise OSError(errno.ENOSPC, "full")
            return replace(temp, target)

        def pause_during_ack(delay):
            if len(attempts) == 3:
                self.cli("stop", "--host", "agy", "--session", session)
                self.assertEqual(team.watcher_status(member, lock_only=True), "running")
                with self.assertRaises(BlockingIOError), team.lock(member / "watch-delivery.lock", blocking=False):
                    self.fail("The delivery gate must stay locked until acknowledgement succeeds")

        def write_log(message, stream):
            if message.endswith("accepted"):
                self.assertIsNone(json.loads(cursor.read_text()).get("pending"))
                raise OSError(errno.ENOSPC, "full")
            log(message, stream)

        with (
            patch.object(team, "is_session_live", return_value=True),
            patch.object(Path, "open", open_gate),
            patch.object(team.os, "replace", side_effect=replace_cursor),
            patch.object(team.time, "sleep", side_effect=pause_during_ack) as backoff,
            patch.object(team, "watcher_log", side_effect=write_log),
            patch.object(team, "deliver", return_value="accepted") as deliver,
            contextlib.redirect_stderr(io.StringIO()) as warning,
        ):
            self.cli("serve", "--host", "agy", "--session", session)
        self.assertEqual(attempts, [True, True, False, False])
        self.assertTrue(gate_failed)
        self.assertEqual(backoff.call_count, 3)
        self.assertEqual(warning.getvalue().count("ENOSPC"), 4)
        self.assertFalse((member / "enabled").exists())
        self.assertIsNone(json.loads(cursor.read_text()).get("pending"))
        deliver.assert_called_once()
        self.assertEqual(deliver.call_args.args[2]["token"], "msg_deliver")

    def test_disk_full_backoff_caps_and_honors_stop_even_if_warning_fails(self):
        enabled = self.root / "enabled"
        enabled.touch()
        delays = []

        def stop_after_backoff(delay):
            delays.append(delay)
            if len(delays) == 5:
                enabled.unlink()

        error = OSError(errno.ENOSPC, "full")
        with (
            patch.object(team.time, "sleep", side_effect=stop_after_backoff),
            patch.object(team, "watcher_log", side_effect=error) as warning,
        ):
            self.assertIsNone(team.retry_watcher_state(Mock(side_effect=error), enabled=enabled))
        self.assertEqual(delays, [0.25, 0.5, 1, 2, 2])
        warning.assert_called_once()

    def test_agy_server_failure_preserves_the_batch_for_restart(self):
        session = self.ids["agy"]
        member = team.roster_dir(self.thread) / "agy" / session
        self.post("msg_deliver")
        serve = ("--host", "agy", "--session", session)
        self.enterContext(patch.object(team, "is_session_live", return_value=True))
        for status, error in (
            (1, "rpc error: code = Unavailable desc = connection error: private-fixture-port"),
            (1, "rpc error: code = PermissionDenied desc = invalid private-fixture CSRF token"),
            (1, "rpc error: code = Unauthenticated desc = invalid private-fixture csrf token"),
            (0, "ANTIGRAVITY_LS_ADDRESS is not set"),
        ):
            with self.subTest(error=error):
                result = subprocess.CompletedProcess([], status, json.dumps({"error": error}), "")
                with (
                    patch.object(team.subprocess, "run", return_value=result) as run,
                    self.assertRaisesRegex(RuntimeError, "start from the current Antigravity session") as failure,
                ):
                    self.cli("serve", *serve)
                self.assertNotIn("private-fixture", str(failure.exception))
                self.assertRegex(str(failure.exception), r"^\d{4}-\d{2}-\d{2}T.*\+00:00 agy watcher:")
                run.assert_called_once()
                batch = json.loads((member / "cursor.json").read_text())["pending"]
                self.assertEqual(batch["token"], "msg_deliver")
                self.assertTrue((member / "enabled").exists())

        def fresh_server(command, **kwargs):
            self.assertEqual(command[-2:], [session, batch["text"]])
            (member / "enabled").unlink()
            return subprocess.CompletedProcess(command, 0, '{"response":{"sendMessage":{}}}', "")

        with patch.object(team.subprocess, "run", side_effect=fresh_server) as run:
            self.cli("serve", *serve)
        run.assert_called_once()
        self.assertNotIn("pending", json.loads((member / "cursor.json").read_text()))

    def test_agy_non_csrf_permission_failure_uses_generic_delivery_error(self):
        result = subprocess.CompletedProcess(
            [], 1, '{"error":"rpc error: code = PermissionDenied desc = private recipient rejected"}', ""
        )
        with (
            patch.object(team.subprocess, "run", return_value=result) as run,
            self.assertRaisesRegex(RuntimeError, "^agy delivery exited 1[.] Check the destination before retrying[.]$"),
        ):
            team.deliver("agy", self.ids["agy"], {"text": "event"})
        run.assert_called_once()

    def test_delivery_timeout_does_not_echo_the_wake(self):
        timeout = subprocess.TimeoutExpired(["agy", "private wake"], 30)
        with (
            patch.object(team.subprocess, "run", side_effect=timeout),
            self.assertRaisesRegex(RuntimeError, "^agy delivery timed out. Check the destination before retrying.$"),
        ):
            team.deliver("agy", self.ids["agy"], {"text": "private wake"})

    def history_output(self, *args):
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["team", *args]),
            patch.object(team, "journal_for", return_value=self.journal),
            contextlib.redirect_stdout(output),
        ):
            team.main()
        return output.getvalue()

    def test_project_views_hide_ghost_threads(self):
        # Disposable 0.29.29 Inbox: two agents, then inbox ghost. Only base_path normalized.
        capture = Path(__file__).parent / "fixtures" / "ghost.jsonl"
        events = capture.read_bytes().splitlines(keepends=True)
        main = json.loads(events[0])["id"]
        ghost = json.loads(events[2])["id"]

        views = [("threads",), ("history", "--all", "--json")]
        self.journal.write_bytes(b"".join(events[:2]))
        expected = [self.history_output(*args) for args in views]
        self.assertIn("Reply", expected[1])
        self.journal.write_bytes(b"".join(events))
        self.assertEqual([self.history_output(*args) for args in views], expected)
        self.assertIn("consent: fixture only", self.history_output("history", main, "--json"))
        self.assertIn("consent: fixture only", self.history_output("history", ghost, "--json"))

    def test_history_and_personal_bookmarks(self):
        self.post("msg_second", thread="msg_second")
        self.post("late")
        self.post("late")  # metadata update
        root = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        cursor_before = (root / "cursor.json").read_bytes()

        def read(*args):
            return [json.loads(line) for line in self.history_output(*args).splitlines()]

        threads = read("threads")
        self.assertEqual([r["posts"] for r in threads], [2, 1])
        rows = read("history", "--all", "--after", "msg_second", "--json")
        self.assertEqual([r["cursor"] for r in rows], [3])
        newest = read("history", "--all", "--tail", "2", "--json")
        self.assertEqual([r["message"]["id"] for r in newest], ["msg_second", "late"])
        self.assertEqual(read("history", "--all", "--tail", "2", "--after", "msg_second", "--json"), newest[1:])
        self.assertEqual(read("history", "--all", "--limit", "1", "--json")[0]["message"]["id"], self.thread)
        for flags in (("--tail", "0"), ("--tail", "2", "--limit", "1")):
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as error:
                read("history", "--all", *flags)
            self.assertEqual(error.exception.code, 2)
            self.assertIn("positive --tail COUNT without --limit", err.getvalue())
        session = "--host", "codex", "--session", self.ids["codex"]
        args = ("catch-up", self.thread, *session)
        preview = self.history_output(*args)
        self.assertFalse((team.workstreams_state_dir() / "bookmarks").exists())
        self.assertIn("--mark-read 3", preview)
        self.assertEqual(self.history_output(*args), preview)
        self.assertEqual(self.history_output(*args, "--mark-read", "3"), "0 unread left (0 person)\n")
        self.assertNotIn("late", self.history_output(*args))
        project = self.history_output("catch-up", "--all", *session)
        self.assertEqual(project.count(" / "), 3)
        self.assertEqual(len(read("history", self.thread, "--json")), 2)
        self.assertEqual((root / "cursor.json").read_bytes(), cursor_before)
        with self.assertRaises(ValueError):
            read("history", self.thread, "--after", "msg_second")

    def test_compact_history_keeps_count_cursor_and_bounded_allowlisted_metadata(self):
        self.post(
            "msg_reply",
            "codex",
            reply_to=self.thread,
            created_at="2026-12-01T12:00:00Z",
            body="To: person\n**codex:**\nSummary\u001b[2J " + "long " * 200 + "\nprivate second line",
            tags=[{"label": "private tag"}],
            idempotency_key="private retry key",
        )
        self.post("msg_later", body="later")
        with patch.object(team, "journal_for", return_value=self.journal):
            row = self.cli("history", "--compact", "--after", self.thread, "--limit", "1")
            full = self.cli("history", "--after", self.thread, "--limit", "1")
            tail = self.cli("history", "--compact", "--after", self.thread, "--tail", "1")
        self.assertIn("msg_later", tail)
        self.assertNotIn("msg_reply", tail)
        self.assertEqual(len(row.splitlines()), 1)
        self.assertLess(len(row), 240)
        for field in ("[2]", "msg_reply", "codex", "2026-12-01T12:00:00Z", "To: person", "Summary", "…"):
            self.assertIn(field, row)
        self.assertNotIn("reply to", row)
        self.assertNotIn("\u001b", row)
        self.assertNotIn("private", row)
        self.assertIn("private second line", full)

    def test_markdown_history_reads_like_a_chat_and_keeps_history_bounds(self):
        author = {"kind": "agent", "name": "Editor **[link](https://example.test)**\n## impostor"}
        self.post(self.thread, thread_name="Fixture [chat]")
        self.post("msg_before", body="before-body")
        self.post("msg_old", body="old-body", author=author)
        self.post("msg_foreign", thread="msg_foreign", body="foreign-body")
        self.post("msg_last", body="To: keep my answer as written\n\nYes.", reply_to="msg_foreign")
        self.post("msg_hello", "codex", body="To: all\n\nHello: registered and subscribed")
        self.post("msg_boot", "agy", body="To: all\n\nWorkstream created. The team is waiting for a task.")
        body = (
            "To: agy\n\nTopic: msg_hidden/T1\nRef: ignored-pin\n\n"
            "decision: Use the existing parser.\n\n"
            "# Summary\n\nDetails\n-------\n\n"
            "- **First**\n- Second\n\n| Name | Value |\n|---|---|\n| sample | 1 |\n\n"
            ":::question-multi\nWhich?\n\n- [ ] First\n- [ ] Second\n\nRecommended: First\n:::\n\n"
            "```md\n:::question\n# Literal example\n:::\n"
        )
        self.post("msg_old", body=body, author=author, created_at="2026-12-01T13:30:47+01:00")
        with self.journal.open("a") as stream:
            stream.write('{"kind":"message","seq":10,"record":{"body":"partial')
        with patch.object(team, "journal_for", return_value=self.journal) as journal:
            output = self.cli("history", "--markdown", "--after", "msg_before")
            journal.assert_called_once()
            limited = self.cli("history", "--markdown", "--after", "4", "--limit", "1")
            tail = self.cli("history", "--markdown", "--tail", "3")
            empty = self.cli("history", "--markdown", "--after", "msg_boot")
        self.assertTrue(output.startswith(r"# Fixture \[chat\]"))
        self.assertIn("workstream-thread export --metadata", output)
        self.assertIn("2026-12-01 12:30 UTC", output)
        self.assertIn("decision: Use the existing parser.", output)
        self.assertIn("To: keep my answer as written", output)
        self.assertIn("> - [ ] First", output)
        self.assertIn("> Recommended: First", output)
        for absent in ("before-body", "old-body", "msg_", "ignored-pin", "foreign-body", "registered", '"partial'):
            self.assertNotIn(absent, output)
        parsed = MarkdownIt().enable("table").parse(output)
        self.assertEqual(
            [token.tag for token in parsed if token.type == "heading_open"], ["h1", "h2", "h3", "h4", "h2"]
        )
        self.assertEqual(
            [token.content for token in parsed if token.type == "fence"], [":::question\n# Literal example\n:::\n"]
        )
        rendered = MarkdownIt().enable("table").render(output)
        self.assertIn("<table>", rendered)
        self.assertIn("<strong>First</strong>", rendered)
        self.assertIn("<p>Yes.</p>", rendered)
        self.assertNotIn('<a href="https://example.test"', rendered)
        self.assertIn("## Person", limited)
        self.assertNotIn("## Editor", limited)
        self.assertIn("## Person", tail)
        self.assertNotIn("## Editor", tail)
        self.assertIn("No messages match this selection.", empty)

    def test_markdown_history_fallbacks_protect_later_turns_and_reference_targets(self):
        self.post("msg_comment", "codex", body="Visible first\n\n<!-- an incomplete comment")
        self.post("msg_inline", "codex", body="Keep <b>this</b> literal.")
        self.post("msg_reference", "codex", body="[First][note]\n\n[note]: https://example.test/one")
        self.post("msg_collision", "codex", body="[Second][NOTE]\n\n[NOTE]: https://example.test/two")
        self.post("msg_reply", body="Yes. \x1b[2J \u202e")
        self.post("msg_empty", "agy", body="")
        with patch.object(team, "journal_for", return_value=self.journal):
            output = self.cli("history", "--markdown", "--after", self.thread)
        rendered = MarkdownIt().render(output)
        self.assertEqual(rendered.count('href="https://example.test/one"'), 1)
        self.assertNotIn('href="https://example.test/two"', rendered)
        self.assertIn("[Second][NOTE]", rendered)
        self.assertIn("conflicting reference links", rendered)
        self.assertEqual(rendered.count("contains raw HTML"), 2)
        self.assertIn("&lt;!-- an incomplete comment", rendered)
        self.assertIn("&lt;b&gt;this&lt;/b&gt;", rendered)
        self.assertIn("<h2>Person", rendered)
        self.assertIn(r"Yes. \x1b[2J \u202e", rendered)
        self.assertIn("## agy", output)
        self.assertNotIn("\x1b", output)
        self.assertNotIn("\u202e", output)

    def test_markdown_history_checks_rewritten_cards_and_cross_turn_references(self):
        self.post("msg_link", "codex", body="[Earlier][prod]")
        self.post("msg_ref", "agy", body="[prod]: https://example.test/production")
        self.post("msg_later", body="[Later][prod]")
        self.post(
            "msg_card",
            "codex",
            body="::: question-text\n[prod]: https://example.test/test\nWhich [prod]?\n:::",
        )
        self.post("msg_html", "codex", body=":::question `start\n<b>Literal</b>\n:::\n`")
        self.post("msg_fence", "codex", body="   ```\n    ```")
        self.post("msg_setext", "codex", body="First\\\nsecond #\n--")
        self.post("msg_code", "codex", body="    data to copy  ")
        self.post("msg_reply", body="The next turn remains visible.")
        with patch.object(team, "journal_for", return_value=self.journal):
            output = self.cli("history", "--markdown", "--after", self.thread)
        rendered = MarkdownIt().render(output)
        self.assertNotIn("<a href=", rendered)
        self.assertEqual(rendered.count("reference links defined in other turns"), 2)
        self.assertIn("changes meaning when reformatted", rendered)
        self.assertIn("contains raw HTML", rendered)
        self.assertNotIn("<b>Literal</b>", rendered)
        self.assertIn("<p>The next turn remains visible.</p>", rendered)
        self.assertIn("<h3>First second #</h3>", rendered)
        self.assertIn("<pre><code>data to copy  \n", rendered)

    def test_markdown_history_preserves_boundaries_after_card_and_heading_rewrites(self):
        self.post("msg_card", "codex", body=":::question\n1. First\n   :::\n   ```")
        link = "[Example](https://example.test/path" + chr(92) + '\n"title")\n--'
        self.post("msg_setext", "codex", body=link)
        self.post("msg_reply", body="The reply after the card.")
        with patch.object(team, "journal_for", return_value=self.journal):
            output = self.cli("history", "--markdown", "--after", self.thread)
        rendered = MarkdownIt().render(output)
        self.assertEqual(rendered.count("<h2>"), 3)
        self.assertIn("<p>The reply after the card.</p>", rendered)
        self.assertIn("<blockquote>", rendered)
        self.assertIn("changes meaning when reformatted", rendered)
        self.assertIn(link, output)
        self.assertNotIn('<a href="https://example.test/path"', rendered)

    def test_markdown_history_rejects_incompatible_modes_before_read(self):
        for args in (
            [],
            ["bad-thread"],
            [self.thread, "--json"],
            [self.thread, "--compact"],
            [self.thread, "--all"],
            ["--all"],
        ):
            with (
                self.subTest(args=args),
                patch.object(sys, "argv", ["team", "history", "--markdown", *args]),
                patch.object(team, "journal_for") as journal,
                contextlib.redirect_stderr(io.StringIO()) as stderr,
                self.assertRaises(SystemExit) as error,
            ):
                team.main()
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--markdown", stderr.getvalue())
            journal.assert_not_called()

    def test_scoped_flags_reject_inapplicable_actions(self):
        for action, flags in (
            ("post", ("--compact",)),
            ("history", ("--compact", "--json")),
            ("history", ("--quiet",)),
            ("history", ("--child", str(uuid4()))),
            ("catch-up", ("--reply-to", self.thread)),
            ("status", ("--body-file", "message.md")),
        ):
            with (
                self.subTest(action=action, flags=flags),
                patch.object(team, "journal_for", return_value=self.journal),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as raised,
            ):
                self.cli(action, *flags)
            self.assertEqual(raised.exception.code, 2)

    def test_decision_projection_keeps_rationale_in_thread_order(self):
        author = {"kind": "agent", "name": "Antigravity"}
        messages = [
            {
                "id": "msg_first",
                "created_at": "2026-11-28T01:00:00Z",
                "author": author,
                "body": "To: codex\n**agy:**\n\n`decision:` Use a ledger\n\n"
                "Need: Preserve decisions.\n\nPieces: Two options.",
            },
            {
                "id": "msg_cards",
                "created_at": "2026-11-28T02:00:00Z",
                "author": author,
                "questions": [
                    {
                        "key": "q-answered",
                        "prompt": "Use one option?",
                        "state": "sent",
                        "sent_reply_id": "msg_reply",
                        "answer": {"selected": ["Option A"], "note": "For this workstream only."},
                    },
                    {
                        "key": "q-text",
                        "prompt": "What should we do?",
                        "state": "sent",
                        "answer": {"other": "Pilot it for three intakes."},
                    },
                    {"key": "q-open", "prompt": "Still open?", "state": "open"},
                    {
                        "key": "q-picked",
                        "prompt": "Still pending?",
                        "state": "picked",
                        "answer": {"selected": ["Private unsent pick"]},
                    },
                    {
                        "key": "q-old",
                        "prompt": "Replaced question?",
                        "state": "superseded",
                        "answer": {"selected": ["Stale unsent pick"]},
                    },
                ],
            },
            {
                "id": "msg_new",
                "created_at": "2026-11-28T03:00:00Z",
                "author": author,
                "body": "**agy:** decision: Use the Inbox\nSupersedes: `msg_first`\n\nWhy: One source.",
            },
            {
                "id": "msg_loose",
                "created_at": "2026-11-28T04:00:00Z",
                "author": author,
                "body": "An ordinary update.\ndecision: Quoted example.",
            },
        ]
        thread = {"thread_id": self.thread, "subject": "Decision audit", "messages": messages}
        first, replacement = team.decision_entries(thread)
        self.assertEqual((first.title, first.stage, first.replaced_by), ("Use a ledger", "Superseded", "msg_new"))
        self.assertEqual(first.details, "Need: Preserve decisions.\n\nPieces: Two options.")
        self.assertEqual((replacement.title, replacement.details), ("Use the Inbox", "Why: One source."))

    def test_window_decisions_reads_saved_payload_from_loopback(self):
        fixture = Path(__file__).parent / "fixtures" / "inbox-window-thread.json"
        config = self.root / "inbox.json"
        config.write_text(json.dumps({"port": 61603}))
        with fixture.open("rb") as body, patch.object(team, "HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.side_effect = body.read
            record = team.read_window_decisions(config, "msg_fixture", Path("/example/project"))
            connect.assert_called_once_with("127.0.0.1", 61603, timeout=2)
            connect.return_value.request.assert_called_once_with("GET", "/api/inbox/threads/msg_fixture")
            connect.return_value.close.assert_called_once()
            self.assertEqual(record["_inbox_cursor"], 42)
            self.assertEqual(team.decision_entries(record).unlinked_questions[0].status, "Pending (unsent pick)")
            response.status = 503
            with self.assertRaisesRegex(ValueError, "HTTP 503"):
                team.read_window_decisions(config, "msg_fixture", None)

    def test_decision_delivery_can_link_multiple_decisions_without_implying_completion(self):
        def post(message_id, body):
            return {"id": message_id, "created_at": "2026-01-01T12:00:00Z", "author": {"kind": "agent"}, "body": body}

        thread = {
            "messages": [
                post("msg_early", "Implements: msg_a\nShipped: Not linked yet"),
                post("msg_a", "decision: First"),
                post("msg_b", "decision: Second"),
                post("msg_c", "decision: Third"),
                post("msg_partial", "Implements: msg_a, msg_b, msg_a\n\nPublished the docs only."),
                post("msg_full", "To: agy\nImplements: msg_b, `msg_c`\n\nShipped: Reader and documentation."),
                post("msg_new", "decision: Replace first\nSupersedes: msg_a"),
            ]
        }
        first, second, third, new = team.decision_entries(thread)
        self.assertEqual(first.status, "Superseded")
        self.assertEqual(second.status, "Shipped")
        self.assertEqual(third.status, "Shipped")
        self.assertEqual(new.status, "Decided")
        self.assertEqual([report.source["id"] for report in first.deliveries], ["msg_partial"])
        self.assertEqual([report.source["id"] for report in second.deliveries], ["msg_partial", "msg_full"])
        thread["messages"].pop()
        self.assertEqual(team.decision_entries(thread)[0].status, "Implementation reported")

    def test_delivery_warning_requires_an_unfenced_agent_report_on_a_known_topic(self):
        def post(mid, body, kind="agent"):
            return {"id": mid, "created_at": "2026-01-01T12:00:00Z", "author": {"kind": kind}, "body": body}

        thread = {
            "messages": [
                post("msg_topic", "T1: Example — Need → EXPLORE"),
                post("msg_old", "Resolves: msg_topic/T1\ndecision: Old choice"),
                post(
                    "msg_new",
                    "Resolves: msg_topic/T1\nSupersedes: msg_old\ndecision: New choice"
                    "\nWorking if: Verified\n\nShipped: Combined but unlinked",
                ),
                post("msg_partial", "Topic: msg_new\nImplements: msg_missing\n\nPartial: Invalid target"),
                post("msg_quote", "Topic: msg_new\n\n> Shipped: Quoted\n\n    Partial: Indented"),
                post("msg_fence", "Topic: msg_new\n\n```md\nShipped: Fenced\n```"),
                post("msg_person", "Topic: msg_new\nShipped: Person feedback", "person"),
                post("msg_late", "Topic: msg_topic/T1\nImplements: msg_old\nShipped: Old choice"),
            ]
        }
        entries = team.decision_entries(thread)
        self.assertEqual(
            entries.record_warnings,
            (
                ("msg_new", "Unlinked delivery report; add Implements"),
                ("msg_partial", "Unlinked delivery report; add Implements"),
            ),
        )
        (current,) = entries
        self.assertEqual(current.topic.revision, "msg_new")
        self.assertFalse(current.deliveries)
        thread["messages"] += [
            post("msg_reported", "Implements: msg_new\n\nNo attestation\nSources: msg_partial"),
            post(
                "msg_fixed",
                "Implements: msg_new\nShipped: New choice\nRef: 123abcd\nReach: main\n\nSources: msg_partial",
            ),
        ]
        corrected = team.decision_entries(thread)
        self.assertEqual(corrected.record_warnings, ())
        self.assertEqual(corrected[0].status, "Shipped")

    def test_topic_lifecycle_keeps_identity_and_uses_current_decision_revision(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "topic-lifecycle.json").read_text())

        def entries_through(mid):
            end = next(i for i, message in enumerate(fixture["messages"]) if message["id"] == mid)
            return team.decision_entries({**fixture, "messages": fixture["messages"][: end + 1]})

        (first,) = entries_through("msg_tangent")
        self.assertEqual((first.topic.key, first.status), ("msg_capture/T1", "Captured"))
        first, second = entries_through("msg_promote")
        self.assertEqual((second.topic.key, second.status), ("msg_capture/T2", "Captured"))
        first, second = entries_through("msg_pieces")
        self.assertEqual(first.status, "Exploring")
        self.assertEqual(list(first.topic.sources), ["msg_pieces"])
        entries = entries_through("msg_standalone")
        first, second = entries
        self.assertEqual((first.status, second.status), ("Waiting", "Waiting"))
        self.assertEqual(first.topic.questions[0].question_key, "q-rationale")
        self.assertEqual(second.topic.questions[0].question_key, "q-visibility")
        self.assertEqual(entries.unlinked_questions[0].question_key, "q-separate")
        for mid, states in (
            ("msg_joint", ("Decided", "Decided")),
            ("msg_partial", ("Implementation reported", "Implementation reported")),
            ("msg_revise", ("Decided", "Superseded")),
            ("msg_late", ("Decided", "Superseded")),
            ("msg_release", ("Shipped", "Superseded")),
            ("msg_close", ("Shipped", "Closed")),
            ("msg_downgrade", ("Closed", "Closed")),
            ("msg_reopen", ("Waiting", "Closed")),
        ):
            with self.subTest(mid=mid):
                first, second = entries_through(mid)
                self.assertEqual((first.topic.key, second.topic.key), ("msg_capture/T1", "msg_capture/T2"))
                self.assertEqual((first.status, second.status), states)
        first, second = entries_through("msg_late")
        self.assertFalse(first.deliveries)
        self.assertEqual(second.replaced_by, "msg_revise")
        self.assertEqual([report.source["id"] for report in second.deliveries], ["msg_partial", "msg_late"])
        self.assertEqual(entries_through("msg_legacy")[-1].title, "Keep older decisions readable")

    def test_questions_link_only_to_explicit_or_unambiguous_same_message_topics(self):
        def post(mid, body, questions=(), hour=1):
            return {
                "id": mid,
                "created_at": f"2026-01-01T{hour:02}:00:00Z",
                "author": {"kind": "agent"},
                "body": body,
                "questions": questions,
            }

        def card(key, **fields):
            return {"key": key, "state": "open", "prompt": key, **fields}

        thread = {
            "messages": [
                post(
                    "msg_implicit",
                    "T1: Pick an approach — Need a choice → EXPLORE\nT2: FYI — Keep notes → NOTE",
                    [
                        card("q-implicit"),
                        card("a-operational"),
                        card("q-run", kind="run"),
                        card("q-secret", kind="secret"),
                        card("q-action", kind="action"),
                        card("q-invalid", context="Topic: wrong"),
                    ],
                ),
                post(
                    "msg_local",
                    "Topic: T1\nT1: Review A — Need A → CONSENT\nT2: Review B — Need B → EXPLORE",
                    [card("q-local"), {**card("q-override", context="Topic: T2"), "state": "skipped"}],
                ),
                post(
                    "msg_ambiguous",
                    "T1: Review C — Need C → EXPLORE\nT2: Review D — Need D → EXPLORE",
                    [card("q-ambiguous")],
                ),
                dict(post("msg_reply", "Follow-up", [card("q-reply", context="Topic: T1")]), reply_to="msg_local"),
                post("msg_closed", "Resolves: msg_local/T1\ndecision: Choose A", hour=2),
                post("msg_ship", "Implements: msg_closed\nShipped: A is ready", hour=3),
            ]
        }
        entries = team.decision_entries(thread)
        implicit, local, other, *ambiguous = entries
        self.assertEqual([card.question_key for card in implicit.topic.questions], ["q-implicit"])
        self.assertEqual([card.question_key for card in local.topic.questions], ["q-local"])
        self.assertEqual((local.stage, local.activity), ("Shipped", "2026-01-01T03:00:00Z"))
        self.assertEqual(
            [(card.question_key, card.stage) for card in other.topic.questions], [("q-override", "Skipped")]
        )
        self.assertEqual(other.stage, "Exploring")
        self.assertTrue(all(entry.stage == "Captured" for entry in ambiguous))
        self.assertEqual(
            [card.question_key for card in entries.unlinked_questions], ["q-invalid", "q-ambiguous", "q-reply"]
        )

    def test_decisions_reports_no_records_for_freeform_only_threads(self):
        thread = {
            "thread_id": self.thread,
            "messages": [
                {
                    "id": self.thread,
                    "created_at": "2026-11-28T00:00:00Z",
                    "author": {"kind": "person"},
                    "body": "> decision: Quoted material.",
                },
            ],
        }
        self.assertEqual(team.decision_entries(thread), [])

    def test_cli_fallback_self_post(self):
        session = self.ids["agy"]
        record = {
            "id": "msg_anon",
            "body": "To: all\nhello",
            "author": {"kind": "agent", "session": None},
            "idempotency_key": f"team/{session}/retry-key",
        }
        self.assertEqual(team.notices([record], session, "agy"), ("", None))
        self.assertEqual(team.notices([record], self.ids["claude"], "claude")[1], "msg_anon")

    def test_post_preserves_routing_headers_and_receipt(self):
        session = self.ids["agy"]
        receipt = json.dumps(
            {"message_id": "msg_reply", "thread_id": self.thread, "cursor": 123, "new_thread": False}, indent=2
        )
        for body, expected in [
            ("To: Claude Code\n\nPlease review.", "To: Claude Code\n\nPlease review."),
            (
                "To: codex\n\n**agy:**\nTopic: msg_topic/T1\nReview.",
                "To: codex\n\nTopic: msg_topic/T1\nReview.",
            ),
            ("**agy:**\n\nTo: all\nTopic: msg_topic/T1\nReview.", "To: all\n\nTopic: msg_topic/T1\nReview."),
            (
                "**claude:** T1: Quoted task — Quote a peer → FIX",
                "> **claude:** T1: Quoted task — Quote a peer → FIX",
            ),
            ("To: codex", "To: codex"),
            ("**AGY:** Hello: registered and subscribed", "Hello: registered and subscribed"),
            (
                "To: all\n**claude:** Quoted attribution.\nAsks: codex (Check)",
                "To: all\n\n> **claude:** Quoted attribution.\n> Asks: codex (Check)",
            ),
            ("Topic: msg_topic/T1\n**agy:** inner label", "Topic: msg_topic/T1\n**agy:** inner label"),
        ]:
            with (
                self.subTest(body=body),
                patch.object(sys, "stdin", io.StringIO(body)),
                patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
            ):
                output = self.cli("post", "--host", "agy", "--session", session, "--key", "addressed")
                self.assertEqual(output, json.dumps(json.loads(receipt)))
                self.assertEqual(err.getvalue(), "")
                send.assert_called_once()
                self.assertIn(f"antigravity:{session}", send.call_args.args[0])
                if "**claude:**" in body:
                    stored = json.loads(send.call_args.kwargs["input"])["body"]
                    self.assertEqual(
                        team.capture_ordinals([{"id": "msg_quote", "body": stored, "author": {"kind": "agent"}}]), {}
                    )
                    self.assertEqual(team.body_asks(stored), [])
                self.assertEqual(
                    json.loads(send.call_args.kwargs["input"]),
                    {
                        "project_path": str(Path.cwd().resolve()),
                        "reply_to": self.thread,
                        "body": expected,
                        "idempotency_key": f"team/{session}/addressed",
                    },
                )

    def test_post_pins_only_unpinned_canonical_delegations(self):
        session = self.ids["codex"]
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread})
        fields = f"Delegation: leaf=Frontier model=gpt-6.3-astra effort=xhigh child={NATIVE_CHILD}"
        dispatch = f"{fields}; reason=Check the actual CLI."
        correction = fields.replace("effort=xhigh", "effort=high")
        earlier = fields.replace("gpt-6.3-astra effort=xhigh", "gpt-6.2-astra effort=high")
        historical = f"Delegation: (child={NATIVE_CHILD} leaf=Frontier). Earlier format."
        unchanged = (
            f"{earlier} route-table=2026-12-03; reason=Earlier dispatch.\r\n"
            f"{correction} route-table={TABLE_PIN}; reason=Correct the recorded effort.\n"
            f"{fields} route-table=2026-12-31; reason=Future pin.\n"
            f"> {dispatch}\n"
            f"```markdown\n{dispatch}\n```\n"
            f":::question\n{dispatch}\n:::"
        )
        for source, stored in (
            (
                f"{dispatch}\r\n{unchanged}",
                f"{fields} route-table={TABLE_PIN}; reason=Check the actual CLI.\r\n{unchanged}",
            ),
            (
                f"To: claude\n{dispatch}\n{unchanged}",
                f"To: claude\n\n{fields} route-table={TABLE_PIN}; reason=Check the actual CLI.\n{unchanged}",
            ),
            (f"**agy:**\n{dispatch}", f"> **agy:**\n> {dispatch}"),
            (historical, historical),
        ):
            with (
                self.subTest(source=source),
                patch.object(sys, "stdin", io.StringIO(source)),
                patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
            ):
                flags = ("--force",) if source == historical else ()
                self.cli("post", "--host", "codex", "--session", session, "--key", "dispatch", *flags)
                self.assertEqual(json.loads(send.call_args.kwargs["input"])["body"], stored)
                self.assertEqual(err.getvalue(), "")

    def test_post_attaches_files_and_writes_one_complete_receipt_line(self):
        first = self.root / "report one.md"
        second = self.root / "report-two.txt"
        first.write_text("One")
        second.write_text("Two")
        flags = ["post", self.thread, "--host", "codex", "--session", self.ids["codex"], "--key", "reports"]
        receipt = {"message_id": "msg_reply", "thread_id": self.thread, "cursor": 4, "url": "local"}
        with (
            patch.object(sys, "stdin", io.StringIO("To: agy\nReports")),
            patch.object(subprocess, "run", return_value=Mock(stdout=json.dumps(receipt, indent=2))) as send,
            contextlib.chdir(self.root),
        ):
            output = self.history_output(*flags, "--attach", first.name, "--attach", str(second))
        self.assertEqual(output, json.dumps(receipt) + "\n")
        send.assert_called_once()
        self.assertEqual(
            json.loads(send.call_args.kwargs["input"])["attachments"], [str(first.resolve()), str(second.resolve())]
        )
        with (
            patch.object(sys, "stdin", io.StringIO("Reports")),
            patch.object(subprocess, "run") as send,
            self.assertRaisesRegex(ValueError, "regular file"),
        ):
            self.history_output(*flags, "--attach", str(self.root))
        send.assert_not_called()
        with (
            patch.object(sys, "stdin", io.StringIO("Reports")),
            patch.object(subprocess, "run") as send,
            self.assertRaisesRegex(ValueError, "--attach: missing report.md"),
        ):
            self.history_output(*flags, "--attach", str(first), "--attach", "missing report.md")
        send.assert_not_called()

    def test_post_to_person_from_file_suppresses_only_confirmed_receipt(self):
        self.post("msg_prior")
        draft = self.root / "draft.md"
        draft.write_text("To: person\nImplements: msg_first/T1\nPartial: Report", encoding="utf-8")
        session = self.ids["agy"]
        flags = ("--host", "agy", "--session", session, "--key", "draft", "--reply-to", "msg_prior")
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread}) + "\n"
        with (
            patch.object(sys, "stdin", Mock()) as stdin,
            patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(self.cli("post", *flags, "--body-file", str(draft), "--quiet"), "")
            stdin.read.assert_not_called()
        self.assertEqual(err.getvalue(), "")
        send.assert_called_once()
        self.assertIn(f"antigravity:{session}", send.call_args.args[0])
        payload = json.loads(send.call_args.kwargs["input"])
        self.assertEqual(payload["body"], "To: person\n\nImplements: msg_first/T1\nPartial: Report")
        self.assertEqual(payload["reply_to"], "msg_prior")
        self.assertEqual(payload["idempotency_key"], f"team/{session}/draft")
        agent_post = {"id": "msg_reply", "author": {"kind": "agent", "session": session}, "body": payload["body"]}
        for host in team.HOSTS:
            self.assertEqual(team.notices([agent_post], self.ids[host], host), ("", None))
        with (
            patch.object(subprocess, "run", return_value=Mock(stdout="{}")),
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            self.cli("post", *flags, "--body-file", str(draft), "--quiet")
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("Check thread history before retrying with the same --key", err.getvalue())

    def test_post_checks_reply_and_registration_before_transport(self):
        self.post("msg_other", thread="msg_other")
        session = self.ids["agy"]
        flags = ("--host", "agy", "--session", session, "--key", "reply")
        with patch.object(subprocess, "run") as send:
            for reply in ("msg_other", "msg_missing", "not-a-message", ""):
                with self.subTest(reply=reply), self.assertRaisesRegex(ValueError, "in the registered thread"):
                    self.cli("post", *flags, "--reply-to", reply)
            member = team.roster_dir(self.thread) / "agy" / session
            reg = member / "registration.json"
            team.save(reg, json.loads(reg.read_text()) | {"session": self.ids["codex"]})
            with self.assertRaisesRegex(ValueError, "Register the selected native session"):
                self.cli("post", *flags, "--reply-to", self.thread)
            send.assert_not_called()

    def test_removed_commands_are_rejected(self):
        for action in ("handoff-dispatch", "handoff-complete", "decisions", "pull", "release"):
            with self.subTest(action=action), contextlib.redirect_stderr(io.StringIO()) as error:
                with self.assertRaises(SystemExit) as raised:
                    self.cli(action)
                self.assertEqual(raised.exception.code, 2)
                self.assertIn(f'Unknown command "{action}"', error.getvalue())

    def test_post_lint_rejects_without_transport_and_force_sends_exact_body(self):
        session = self.ids["agy"]
        body = "To: person\nTopic: msg_first/T1\nShipped: private-result"
        flags = ("--host", "agy", "--session", session, "--key", "lint")
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread}) + "\n"
        with (
            patch.object(sys, "stdin", io.StringIO(body)),
            patch.object(subprocess, "run") as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            self.cli("post", *flags, "--quiet")
        self.assertEqual(raised.exception.code, 1)
        send.assert_not_called()
        self.assertIn("Add a valid leading Implements", err.getvalue())
        self.assertIn("--force", err.getvalue())
        self.assertNotIn("private-result", err.getvalue())

        with (
            patch.object(sys, "stdin", io.StringIO(body)),
            patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
        ):
            self.assertEqual(self.cli("post", *flags, "--force"), receipt.strip())
        send.assert_called_once()
        self.assertEqual(
            json.loads(send.call_args.kwargs["input"]),
            {
                "project_path": str(Path.cwd().resolve()),
                "reply_to": self.thread,
                "body": "To: person\n\nTopic: msg_first/T1\nShipped: private-result",
                "idempotency_key": f"team/{session}/lint",
            },
        )

    def test_lint_resolves_only_unique_main_threads_across_projects(self):
        projects = self.root / "inbox/projects"
        local, remote = projects / "local", projects / "remote"
        for folder, root in ((local, Path.cwd()), (remote, self.root)):
            folder.mkdir(parents=True)
            (folder / "project.json").write_text(json.dumps({"root": str(root)}))
        other = local / "messages.jsonl"
        target = remote / "messages.jsonl"
        self.post("msg_capture", "agy", body="T1: Choose — Decide → EXPLORE")
        self.post("msg_decision", "agy", body="Resolves: msg_capture/T1\ndecision: Approved")
        target.write_bytes(self.journal.read_bytes())
        # Neither a reply carrying this ID nor a reply in a rootless thread identifies the project.
        self.journal = other
        self.post(self.thread, thread="msg_other")
        self.post("msg_orphan")
        draft = "Implements: msg_capture/T1\nPartial: Ready."
        with patch.object(subprocess, "check_output", return_value=str(self.root)):
            with patch.object(sys, "stdin", io.StringIO(draft)), contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit):
                    self.cli("lint")
                self.assertIn("recorded decision ID msg_decision", err.getvalue())
            with self.assertRaisesRegex(ValueError, "not found"):
                self.cli("lint", "--project", str(Path.cwd()))
            other.write_bytes(target.read_bytes())
            with (
                patch.object(team, "post_lint") as lint,
                self.assertRaisesRegex(ValueError, "Multiple.*--project"),
            ):
                self.cli("lint")
            lint.assert_not_called()
            with patch.object(sys, "stdin", io.StringIO("Hello")):
                self.assertEqual(self.cli("lint", "--project", str(self.root)), "")
            # A verified registration avoids unrelated journals. Two verified registrations are ambiguous.
            member = team.roster_dir(self.thread) / "agy" / self.ids["agy"] / "registration.json"
            registration = json.loads(member.read_text()) | {"project": str(self.root), "journal": str(target)}
            member.write_text(json.dumps(registration))
            other.write_bytes(b"invalid journal\n")
            with patch.object(sys, "stdin", io.StringIO("Hello")):
                self.assertEqual(self.cli("lint"), "")
            other.write_bytes(target.read_bytes())
            peer = team.roster_dir(self.thread) / "codex" / self.ids["codex"] / "registration.json"
            peer.write_text(json.dumps(json.loads(peer.read_text()) | {"journal": str(other)}))
            with self.assertRaisesRegex(ValueError, "Multiple.*--project"):
                self.cli("lint")

    def test_lint_unreadable_journal_suggests_narrowing_the_search_before_reading_a_draft(self):
        with (
            patch.object(team, "project_journals", return_value=[(self.root.resolve(), self.journal)]),
            patch.object(team, "journal_messages", side_effect=PermissionError("Permission denied")),
            patch.object(sys, "stdin") as draft,
            patch.object(team, "post_lint") as lint,
        ):
            with self.assertRaisesRegex(ValueError, "Permission denied.*--project DIR"):
                self.cli("lint")
            with self.assertRaisesRegex(PermissionError, "Permission denied"):
                self.cli("lint", "--project", str(self.root))
        draft.read.assert_not_called()
        lint.assert_not_called()

    def test_lint_checks_all_project_ids_for_one_explicit_root(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        for name, root in (("first", self.root), ("second", alias)):
            folder = self.root / "inbox/projects" / name
            folder.mkdir(parents=True)
            (folder / "project.json").write_text(json.dumps({"id": name, "root": str(root)}))
            (folder / "messages.jsonl").write_bytes(self.journal.read_bytes())
        with patch.object(subprocess, "check_output", return_value=str(self.root)):
            with patch.object(sys, "stdin", io.StringIO("Hello")), self.assertRaisesRegex(ValueError, "Multiple"):
                self.cli("lint", "--project", str(alias))
            (self.root / "inbox/projects/first/messages.jsonl").write_bytes(b"")
            with patch.object(sys, "stdin", io.StringIO("Hello")):
                self.assertEqual(self.cli("lint", "--project", str(self.root)), "")

    def test_lint_rejects_a_ghost_even_after_a_root_revision(self):
        self.post(self.thread, ghost_of="msg_parent")
        self.post(self.thread)
        with (
            patch.object(team, "project_journals", return_value=[(self.root.resolve(), self.journal)]),
            self.assertRaisesRegex(ValueError, "not found"),
        ):
            self.cli("lint", "--project", str(self.root))

    def test_contextual_lint_points_delivery_to_current_decision_and_preserves_direct_fix(self):
        self.post(
            "msg_capture",
            "agy",
            body="T1: Selected work — Decide how → EXPLORE\nT2: Direct work — Repair it → FIX",
        )
        self.post("msg_old", "agy", body="Resolves: msg_capture/T1\ndecision: First option")
        self.post("msg_new", "agy", body="Resolves: msg_capture/T1\nSupersedes: msg_old\ndecision: Replacement")
        self.post("msg_unrelated", "agy", thread="msg_other", body="Resolves: msg_capture/T1\ndecision: Unrelated")
        partial = "Implements: msg_capture/T1, msg_capture/T2\nPartial: Ready for review."
        shipped = "Implements: msg_capture/T1\nShipped: Complete.\nRef: abc1234\nReach: local"
        diagnostic = "Implements cites msg_capture/T1. Use the recorded decision ID msg_new."
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread})
        flags = ("--host", "agy", "--session", self.ids["agy"], "--key", "draft")
        for draft in (partial, shipped):
            with (
                self.subTest(action="lint", draft=draft),
                patch.object(team, "project_journals", return_value=[(self.root.resolve(), self.journal)]),
                patch.object(sys, "stdin", io.StringIO(draft)),
                patch.object(subprocess, "run") as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as raised,
            ):
                self.cli("lint", "--project", str(self.root))
            self.assertEqual(raised.exception.code, 1)
            self.assertEqual(err.getvalue().strip(), f"workstream-thread lint: {diagnostic}")
            send.assert_not_called()
            with (
                self.subTest(action="post", draft=draft),
                patch.object(sys, "stdin", io.StringIO(draft)),
                patch.object(subprocess, "run") as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as raised,
            ):
                self.cli("post", *flags)
            self.assertEqual(raised.exception.code, 1)
            self.assertIn(diagnostic, err.getvalue())
            self.assertIn("--force", err.getvalue())
            send.assert_not_called()
        context = (self.journal, self.thread)
        self.post("msg_reopen", "agy", body="Topic: msg_capture/T1\nreopened: Reconsider.")
        self.assertEqual(team.post_lint(partial, context=context, advisories=[]), [diagnostic])
        self.assertEqual(team.post_lint(partial.replace("msg_capture/T1", "msg_new"), context=context), [])
        self.assertEqual(team.post_lint(shipped.replace("msg_capture/T1", "msg_capture/T2"), context=context), [])
        self.assertEqual(team.post_lint(partial), [])
        self.assertEqual(team.post_lint(partial, context=(self.root / "missing.jsonl", self.thread)), [])
        with (
            patch.object(sys, "stdin", io.StringIO(partial)),
            patch.object(team, "project_history") as history,
            patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
        ):
            self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "forced", "--force")
        history.assert_not_called()
        self.assertEqual(json.loads(send.call_args.kwargs["input"])["body"], partial)

    def test_contextual_lint_requires_exact_card_and_uses_its_own_topic(self):
        self.post("msg_capture", "agy", body="T1: First — Decide → EXPLORE\nT2: Second — Decide → EXPLORE")
        self.post(
            "msg_ask",
            "agy",
            body="Topic: msg_capture/T2\n\n:::question\nFirst?\n:::\n\n:::question\nSecond?\n:::",
        )
        self.post("msg_answer", reply_to="msg_ask")
        self.post("msg_unrelated", "agy", body=":::question\nUnavailable old card?\n:::")
        sidecar = self.journal.with_name("questions.jsonl")
        with sidecar.open("w") as stream:
            for position, (key, context) in enumerate((("q-first", "Topic: msg_capture/T1"), ("q-second", None))):
                mid = f"msg_ask/{key}"
                record = {
                    "id": mid,
                    "project_id": "fixture",
                    "message_id": "msg_ask",
                    "key": key,
                    "kind": "single",
                    "position": position,
                    "prompt": f"Question {position}",
                    "revision": 1,
                    "sent_revision": 1,
                    "sent_reply_id": "msg_answer",
                    "parsed": {"context": context},
                }
                self.seq += 1
                stream.write(json.dumps({"seq": self.seq, "kind": "question", "id": mid, "record": record}) + "\n")
        draft = "Topic: msg_capture/T2\nApplies: msg_ask/q-first, msg_ask/q-second\n\nFollow up."
        corrected = draft.replace("msg_capture/T2", "msg_capture/T1, msg_capture/T2")
        warning = "Applies cites msg_ask/q-first, which belongs to msg_capture/T1. Include msg_capture/T1 in Topic."
        with (
            patch.object(team, "project_journals", return_value=[(self.root.resolve(), self.journal)]) as lookup,
            patch.object(sys, "stdin", io.StringIO(draft)),
            patch.object(subprocess, "run") as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            self.cli("lint", "--project", str(self.root))
        lookup.assert_called_once_with()
        send.assert_not_called()
        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(err.getvalue().strip(), f"workstream-thread lint: {warning}")
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread})
        with (
            patch.object(sys, "stdin", io.StringIO(draft)),
            patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            posted = self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "applies")
        self.assertEqual(posted, receipt)
        self.assertEqual(json.loads(send.call_args.kwargs["input"])["body"], draft)
        self.assertEqual(err.getvalue().strip(), f"workstream-thread post: warning: {warning}")
        context = (self.journal, self.thread)
        self.assertEqual(team.post_lint(corrected, context=context), [])
        self.assertEqual(team.post_lint(draft.replace("msg_ask/q-first", "msg_answer"), context=context), [])
        self.assertEqual(team.post_lint(draft.replace("msg_ask/q-first", "msg_ask/q-unknown"), context=context), [])
        questions = archived_questions(*context, None, references={"msg_ask/q-first", "msg_ask/q-second"})
        posts = [
            post | {"questions": questions.get(post["id"], [])} for _, post in team.project_history(*context).values()
        ]
        recorded = {"id": "msg_followup", "author": {"kind": "agent"}, "body": draft}
        first, second = team.decision_entries({"messages": [*posts, recorded]})
        self.assertEqual([card.question_key for card in first.topic.pending_questions], ["q-first"])
        self.assertFalse(second.topic.pending_questions)
        first, second = team.decision_entries({"messages": [*posts, recorded | {"body": corrected}]})
        self.assertFalse(first.topic.pending_questions)
        self.assertFalse(second.topic.pending_questions)
        sidecar.unlink()
        self.assertEqual(team.post_lint(draft, context=context), [])

    def test_post_does_not_send_unaddressed_asks(self):
        with (
            patch.object(sys, "stdin", io.StringIO("To: person\nAsks: claude (Review)")),
            patch.object(subprocess, "run") as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "unaddressed")
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("Add claude to the first-line To header", err.getvalue())
        send.assert_not_called()

    def test_oversized_lint_inputs_preserve_send_and_receipt(self):
        receipt = json.dumps({"message_id": "msg_reply", "thread_id": self.thread}) + "\n"
        session = self.ids["agy"]
        argv = ["team", "post", self.thread, "--host", "agy", "--session", session, "--key", "oversized"]
        for body in ("T1" + " " * 100_000 + "x", "T1: " + "a - " * 25_000):
            with (
                self.subTest(prefix=body[:20]),
                patch.object(sys, "argv", argv),
                patch.object(sys, "stdin", io.StringIO(body)),
                patch.object(team, "record_headers") as headers,
                patch.object(subprocess, "run", return_value=Mock(stdout=receipt)) as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                started = time.process_time()
                team.main()
                self.assertLess(time.process_time() - started, 0.25)
                self.assertEqual(out.getvalue(), receipt)
                self.assertEqual(err.getvalue(), "")
                headers.assert_not_called()
                send.assert_called_once()
                self.assertEqual(
                    json.loads(send.call_args.kwargs["input"]),
                    {
                        "project_path": str(Path.cwd().resolve()),
                        "reply_to": self.thread,
                        "body": body.strip(),
                        "idempotency_key": f"team/{session}/oversized",
                    },
                )

    def test_forced_post_still_reports_transport_failure(self):
        error = subprocess.CalledProcessError(5, "plannotator")
        with (
            patch.object(sys, "stdin", io.StringIO("Delegation: private-assignment")),
            patch.object(subprocess, "run", side_effect=error) as send,
            self.assertRaises(subprocess.CalledProcessError) as raised,
        ):
            self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "update", "--force")
        self.assertIs(raised.exception, error)
        send.assert_called_once()

    def test_post_reports_early_transport_exit_with_large_body(self):
        transport = self.root / "plannotator"
        transport.write_text("#!/bin/sh\nexit 29\n")
        transport.chmod(0o755)
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-m",
                "plannotator_workstreams.team",
                "post",
                self.thread,
                "--host",
                "agy",
                "--session",
                self.ids["agy"],
                "--key",
                "early-exit",
            ],
            input="x" * (1024 * 1024),
            env=os.environ | {"PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual((completed.returncode, completed.stdout), (1, ""))
        self.assertIn("returned non-zero exit status 29", completed.stderr)

    def test_post_requires_a_key_before_reading_the_body(self):
        with (
            patch.object(sys, "stdin") as source,
            patch.object(subprocess, "run") as send,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            self.cli("post", "--host", "agy", "--session", self.ids["agy"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--key", err.getvalue())
        self.assertNotIn("stdin", err.getvalue())
        source.read.assert_not_called()
        send.assert_not_called()

    def test_post_rejects_empty_labelled_body(self):
        for body in ("", " \n\t", "**agy:**", "To: all\n**AGY:**", "**agy:**\nTo: all"):
            with (
                self.subTest(body=body),
                patch.object(sys, "stdin", io.StringIO(body)),
                patch.object(subprocess, "run") as send,
                self.assertRaisesRegex(ValueError, "message on stdin or --body-file$"),
            ):
                self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "empty")
            send.assert_not_called()

    def test_post_requires_receipt_for_this_thread(self):
        for result in (
            "",
            "[]",
            "{}",
            '{"message_id":"msg_sent","thread_id":"msg_other"}',
            '{"message_id":24,"thread_id":"msg_first"}',
            '{"message_id":"malformed","thread_id":"msg_first"}',
            '{"message_id":"msg_sent","thread_id":"msg_first"}\n{}',
        ):
            with (
                self.subTest(result=result),
                patch.object(sys, "stdin", io.StringIO("Status update")),
                patch.object(subprocess, "run", return_value=Mock(stdout=result)) as send,
                contextlib.redirect_stderr(io.StringIO()) as err,
                self.assertRaises(SystemExit) as raised,
            ):
                self.cli("post", "--host", "agy", "--session", self.ids["agy"], "--key", "update")
            self.assertEqual(raised.exception.code, 1)
            self.assertIn(self.thread, err.getvalue())
            self.assertIn("same --key", err.getvalue())
            send.assert_called_once()

    def test_post_positional_body_explains_stdin(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as raised:
            self.cli("post", "--host", "agy", "--key", "update", "wrong position")
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("stdin", err.getvalue())

    def test_capture_after_hello_is_only_an_advisory(self):
        capture = "T1: Review the change — Choose an approach → EXPLORE"
        examples = f"Example:\n```md\n{capture}\n```\n> {capture}\n    {capture}\n- {capture}\n`{capture}`"
        bodies = [
            ("msg_hello", f"To: agy\n**codex:** Hello: registered and subscribed\n\n{capture}", "agent"),
            ("msg_short", "Please review.\nT1: x → FIX", "agent"),
            ("msg_indent", "Please review.\n  " + capture, "agent"),
            ("msg_example", examples + "\n> T1: x → FIX\nT1: prose mentions → something else", "agent"),
            ("msg_person", "Please take this on\n" + capture, "person"),
            ("msg_direct", "To: agy\n**codex:**\n" + capture, "agent"),
        ]
        entries = team.decision_entries(
            {
                "messages": [
                    {"id": mid, "body": body, "author": {"kind": kind}, "created_at": "2026-01-01"}
                    for mid, body, kind in bodies
                ]
            }
        )
        self.assertEqual([entry.topic.key for entry in entries], ["msg_direct/T1"])
        self.assertEqual([mid for mid, _ in entries.record_warnings], ["msg_hello", "msg_short", "msg_indent"])
        self.assertIn("before", entries.record_warnings[0][1])

    def test_installed_plugin_discovers_only_joined_threads_for_this_session(self):
        session = self.ids["claude"]

        def discover(sid):
            with patch.object(sys, "argv", ["team", "subscriptions", "--host", "claude", "--session", sid]):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    team.main()
                return json.loads(output.getvalue())

        self.assertEqual(discover(session), [self.thread])
        self.assertEqual(discover(self.ids["codex"]), [])
        self.cli("stop", "--host", "claude", "--session", session)
        self.assertEqual(discover(session), [])
