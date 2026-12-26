import io
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from plannotator_workstreams import native_usage, team, workspace
from plannotator_workstreams import workstream_audit as audit
from plannotator_workstreams import workstream_health as health
from plannotator_workstreams.handoffs import Owner
from plannotator_workstreams.question_archive import archived_questions
from plannotator_workstreams.routing_compliance import TABLE_PIN

SKILL = Path(__file__).resolve().parents[1]
ROOT = "53d1df66-19b0-4bb7-bb41-923d26fbaf83"
CHILD = "acb60f78-91d6-4b55-ab63-ba94035a637f"
LATER = "97bd2295-5323-4159-b8fa-84047025dc37"
OBSERVED = datetime(2026, 12, 1, 5, tzinfo=UTC)
THREAD = "msg_thread"


def post(mid, hour, body, *, person=False, **extra):
    return {
        "id": mid,
        "thread_id": THREAD,
        "created_at": f"2026-12-01T0{hour}:00:00Z",
        "body": body,
        "author": {"kind": "person", "name": "private person"}
        if person
        else {"kind": "agent", "name": "private agent", "session": ROOT},
        **extra,
    }


def node(session, *, child=False, host="codex"):
    return {
        "id": f"{host}:{session}",
        "host": host,
        "session": session,
        "root_id": f"{host}:{ROOT}",
        "parent_id": f"{host}:{ROOT}" if child else None,
        "tokens": {"input_tokens": 0},
        "coverage": "observed",
        "source_lines": [1, 1],
        "settings": {"model": "gpt-6.2-sol", "effort": "high"},
    }


class WorkstreamAuditTest(unittest.TestCase):
    def setUp(self):
        self.thread = {
            "thread_id": THREAD,
            "subject": "private subject",
            "messages": [
                post(THREAD, 1, "private opening", person=True),
                post("msg_first", 2, "T1: A tracked title — A need → FIX\n\nprivate internal note"),
                post(
                    "msg_dispatch",
                    3,
                    f"To: claude\nTopic: msg_first/T1\n\n"
                    f"Delegation: (child={CHILD} leaf=Deep route-table=2026-11-30 tokens=42). private scope\n"
                    "Delegation: child=privateUnmatchedIdentifier. private unresolved\n"
                    "Delegation: the child: PRIVATE_FILE is discussed.\n"
                    f"```\nDelegation: child={CHILD}\n```",
                ),
                post("msg_later", 4, "private subsequent message", person=True),
            ],
        }
        self.usage = {"nodes": [node(ROOT), node(CHILD, child=True), node(CHILD, child=True, host="agy")], "totals": {}}

    def test_claude_redacted_declarations_remain_distinct_without_guessing_native_children(self):
        line = "Delegation: child=host-redacted leaf=Deep model=opus effort=high route-table=2026-12-03; reason=Review."
        self.assertEqual(team.post_lint(f"**claude:** {line}"), [])
        self.assertIn("Only a Claude Code dispatch", team.post_lint(line, host="codex")[0])
        self.assertIn("Set the Delegation effort=", team.post_lint(line.replace(" effort=high", ""))[0])
        posts = [post("msg_one", 2, line), post("msg_two", 3, line)]
        native = [node(ROOT, host="claude"), node("a123456", child=True, host="claude")]
        native[-1]["settings"] = {"model": "claude-opus-5-5", "effort": "high"}
        result = audit.delegation_records(posts, {ROOT: Owner("claude", ROOT)}, native)
        self.assertEqual([row["source"] for row in result["records"]], ["msg_one", "msg_two"])
        for row in result["records"]:
            self.assertEqual(row["evidence"], "host-redacted")
            self.assertIsNone(row["native_id"])
            self.assertFalse(row["explicit_child"])
            self.assertEqual(row["routing"]["reason"], "host_redacted")
        self.assertEqual(result["unmatched_native_children"], ["claude:a123456"])

    def test_audit_rejects_child_selection_before_collecting_usage(self):
        with (
            patch.object(audit, "usage_snapshot") as collect,
            self.assertRaisesRegex(ValueError, "--child applies only to usage"),
        ):
            audit.report(self.thread, audit=True, child=CHILD)
        collect.assert_not_called()

    def test_topic_audit_keeps_post_close_chatter_and_late_revision_measurement(self):
        thread = self.thread | {
            "messages": [
                post("msg_cap", 0, "T1: Topic — Need → EXPLORE"),
                post("msg_before", 1, "Topic: msg_cap/T1\nDiscussing the options."),
                post("msg_choice", 2, "Resolves: msg_cap/T1\ndecision: Use first choice"),
                post("msg_ship", 3, "Implements: msg_choice\nShipped: First choice"),
                post("msg_check", 4, "Topic: msg_choice\nMeasured: working — Verified after shipping."),
                post("msg_closed", 5, "Resolves: msg_cap/T1\nclosed: End the experiment"),
                post("msg_chatter", 6, "Topic: msg_cap/T1\nSave this note."),
                post("msg_later", 7, "Topic: msg_choice\nMeasured: reopen — Late observation."),
            ]
        }
        with patch.object(audit, "usage_snapshot", return_value=self.usage):
            result = audit.report(thread, topic="msg_cap/T1", as_of=OBSERVED, audit=True, offline=True)
        timeline = {row["id"]: row for row in result["timeline"]}
        self.assertEqual(timeline["msg_chatter"]["after_close"], ["msg_cap/T1"])
        self.assertEqual(timeline["msg_later"]["late"], "msg_choice")
        self.assertNotIn("after_close", timeline["msg_before"])
        self.assertNotIn("late", timeline["msg_check"])
        self.assertNotIn("after_close", timeline["msg_later"])

    def test_historical_audit_is_deterministic_and_excludes_future_or_private_fields(self):
        with (
            patch.object(audit, "usage_snapshot", return_value=self.usage) as collect,
            patch.object(audit, "health_snapshot") as live,
        ):
            result = audit.report(self.thread, after="msg_first", until="msg_dispatch", as_of=OBSERVED, audit=True)
            self.assertEqual(
                result, audit.report(self.thread, after="msg_first", until="msg_dispatch", as_of=OBSERVED, audit=True)
            )
        (collected,) = collect.call_args.args
        self.assertEqual([p["id"] for p in collected["messages"]], [THREAD, "msg_first", "msg_dispatch"])
        self.assertEqual(collect.call_args.kwargs["until"].hour, 3)
        self.assertEqual(collect.call_args.kwargs["after"].hour, 2)
        live.assert_not_called()
        self.assertIsNone(result["observation"])
        self.assertEqual([p["id"] for p in result["timeline"]], ["msg_dispatch"])
        self.assertEqual(result["timeline"][0]["author"], {"kind": "agent", "host": "codex", "session": ROOT})
        self.assertEqual(result["timeline"][0]["to"], ["claude"])
        self.assertEqual(result["topics"][0]["id"], "msg_first/T1")
        links = result["delegation"]
        self.assertEqual([r["native_id"] for r in links["records"]], [f"codex:{CHILD}", None, None])
        self.assertEqual([r["evidence"] for r in links["records"]], ["legacy"] * 3)
        self.assertEqual(links["records"][0]["claimed_tokens"], 42)
        self.assertEqual(links["records"][0]["routing"]["verdict"], "primary")
        self.assertEqual(links["records"][1]["routing"]["verdict"], "unknown")
        self.assertEqual(links["unmatched_native_children"], [f"agy:{CHILD}"])
        for private in ("private", "PRIVATE_FILE", "tracked title", "msg_later"):
            self.assertNotIn(private, json.dumps(result))

    def test_audit_scopes_topics_and_handoffs_by_activity_with_prefix_state(self):
        self.thread["messages"] = [
            post("msg_cap", 1, "T1: First — Need → FIX\nT2: Second — Need → FIX"),
            post("msg_old", 2, "Handoff: old accept a stale obligation"),
            post("msg_start", 2, "Handoff: active accept a delivery"),
            post("msg_update", 3, "Topic: msg_cap/T2\nHandoff: active deliver\nDone."),
            post("msg_future", 4, "Topic: msg_cap/T1\nA later update."),
        ]
        with patch.object(audit, "usage_snapshot", return_value=self.usage):
            result = audit.report(self.thread, after="msg_start", until="msg_update", as_of=OBSERVED, audit=True)
            empty = audit.report(self.thread, after="msg_update", until="msg_update", as_of=OBSERVED, audit=True)
        self.assertEqual([row["id"] for row in result["topics"]], ["msg_cap/T2"])
        self.assertEqual(
            [(row["id"], row["state"], row["source"]) for row in result["handoffs"]],
            [("active", "delivered", "msg_start")],
        )
        self.assertEqual(empty["topics"], [])
        self.assertEqual(empty["handoffs"], [])

    def test_window_unmatched_excludes_inactive_ancestors_but_keeps_completion_only_children(self):
        ancestor = node(CHILD, child=True) | {"source_lines": None}
        child = node(LATER, child=True) | {"parent_id": ancestor["id"]}
        completion = node("a123456", host="claude", child=True) | {
            "source_lines": None,
            "subagent_tokens_source": {"at": "2026-12-01T04:00:00Z"},
        }
        usage = self.usage | {"nodes": [node(ROOT), ancestor, child, completion]}
        with patch.object(audit, "usage_snapshot", return_value=usage):
            result = audit.report(self.thread, after="msg_dispatch", until="msg_later", as_of=OBSERVED, audit=True)
            full = audit.report(self.thread, until="msg_first", as_of=OBSERVED, audit=True)
        self.assertEqual(result["delegation"]["unmatched_native_children"], [completion["id"], child["id"]])
        self.assertIn(ancestor["id"], full["delegation"]["unmatched_native_children"])

    def test_audit_reports_metered_claude_children_despite_incomplete_root(self):
        with tempfile.TemporaryDirectory() as path:
            home = Path(path)
            roster = home / "roster"
            root = home / "projects/proj" / f"{ROOT}.jsonl"
            entry = roster / "claude" / ROOT / "registration.json"
            entry.parent.mkdir(parents=True)
            entry.write_text(json.dumps({"host": "claude", "session": ROOT, "thread": THREAD, "log": str(root)}))
            children = root.parent / ROOT / "subagents"
            children.mkdir(parents=True)
            row = {"type": "assistant", "sessionId": ROOT, "timestamp": "2026-12-01T03:00:00Z"}
            root.write_text(json.dumps(row) + "\n")
            for agent in ("a000000", "a000001", "a000002"):
                message = {"id": agent, "usage": {"input_tokens": 1, "output_tokens": 12}}
                record = dict(row, isSidechain=True, agentId=agent, message=message)
                if agent == "a000000":
                    record["timestamp"] = "2026-12-01T02:00:00Z"
                (children / f"agent-{agent}.jsonl").write_text(json.dumps(record) + "\n")
            with patch.object(team, "roster_dir", return_value=roster):
                result = audit.report(self.thread, after="msg_first", until="msg_dispatch", as_of=OBSERVED, audit=True)
        self.assertEqual(
            result["delegation"]["unmatched_native_children"], [f"claude:{ROOT}:a000001", f"claude:{ROOT}:a000002"]
        )
        self.assertIn("incomplete_transcript", result["usage"]["nodes"][0]["reasons"])
        self.assertIn("| claude | unknown | 24 known (2 children) | unknown |", audit.report_markdown(result))

    def test_audit_and_lint_share_the_structured_delegation_format(self):
        body = (
            f"Delegation: child={CHILD} leaf=Deep model=gpt-6.2-sol "
            "effort=high route-table=2026-11-30; reason=private RAW_REASON.\n"
            "Delegation: leaf=Bounded tier=inherit; reason=ongoing RAW_REASON.\n"
            ":::question\nDelegation: leaf=Deep tier=pro; reason=Example in card.\n:::"
        )
        self.assertEqual(team.post_lint(body), [])
        self.thread["messages"][2]["body"] = body
        with patch.object(audit, "usage_snapshot", return_value=self.usage):
            result = audit.report(self.thread, until="msg_dispatch", as_of=OBSERVED, audit=True)
        linked, pending = result["delegation"]["records"]
        self.assertEqual(linked["evidence"], "canonical")
        self.assertEqual(linked["native_id"], f"codex:{CHILD}")
        self.assertEqual(linked["routing"]["verdict"], "primary")
        self.assertEqual(pending["evidence"], "canonical")
        self.assertFalse(pending["explicit_child"])
        self.assertIsNone(pending["native_id"])
        self.assertEqual(pending["routing"]["verdict"], "unknown")
        self.assertEqual(pending["routing"]["reason"], "unverified_table_pin")
        self.assertNotIn("RAW_REASON", json.dumps(result))

    def test_usage_and_audit_follow_the_declared_route_pin_for_linked_children(self):
        for model, effort, pin, verdict, reason in (
            ("gpt-6.2-astra", "high", "2026-12-03", "primary", "matches_primary"),
            ("gpt-6.3-astra", "xhigh", TABLE_PIN, "primary", "matches_primary"),
            ("gpt-6.2-astra", "high", TABLE_PIN, "fallback", "matches_fallback"),
            ("gpt-6.2-sol", "xhigh", TABLE_PIN, "fallback", "matches_fallback"),
            ("gpt-6.3-astra", "persistent", TABLE_PIN, "incomparable", "persistent_is_adaptive"),
            ("gpt-6.3-astra", "xhigh", None, "unknown", "unverified_table_pin"),
        ):
            pin_field = f" route-table={pin}" if pin else ""
            self.thread["messages"][2]["body"] = (
                f"Delegation: child={CHILD} leaf=Frontier model={model} effort={effort}{pin_field}; "
                "reason=Check the diff."
            )
            child = node(CHILD, child=True) | {"settings": {"model": model, "effort": effort}}
            observed = self.usage | {"nodes": [node(ROOT), child]}
            for audit_mode in (False, True):
                with (
                    self.subTest(model=model, effort=effort, pin=pin, audit=audit_mode),
                    patch.object(audit, "usage_snapshot", return_value=observed),
                ):
                    result = audit.report(self.thread, until="msg_dispatch", as_of=OBSERVED, audit=audit_mode)
                    (record,) = result["delegation"]["records"]
                    self.assertEqual(record["native_id"], f"codex:{CHILD}")
                    self.assertEqual(record["routing"], {"verdict": verdict, "reason": reason, "table_pin": pin})

    def test_below_table_route_requires_witnessed_dispatch_timing(self):
        self.thread["messages"][2]["body"] = (
            f"Delegation: child={CHILD} leaf=Frontier model=gpt-6.2-sol effort=high "
            "route-table=2026-12-02; reason=Check the diff."
        )
        before, same, after = (f"2026-12-01T0{h}:00:00+00:00" for h in (2, 3, 4))
        for timing, verdict, reason in (
            ({"started_at": after}, "below", "other_leaf_primary"),
            (
                {"started_at": before, "completed_at": before},
                "label_mismatch",
                "below_table_label_posted_after_return",
            ),
            ({"started_at": before, "completed_at": after}, "unknown", "unverified_dispatch_timing"),
            ({"started_at": same}, "unknown", "unverified_dispatch_timing"),
            ({"completed_at": same}, "unknown", "unverified_dispatch_timing"),
            ({"started_at": after, "completed_at": before}, "unknown", "unverified_dispatch_timing"),
            ({"meter_bounds": {"from": before, "through": before}}, "unknown", "unverified_dispatch_timing"),
            ({}, "unknown", "unverified_dispatch_timing"),
        ):
            observed = self.usage | {"nodes": [node(ROOT), node(CHILD, child=True) | timing]}
            with self.subTest(timing=timing), patch.object(audit, "usage_snapshot", return_value=observed):
                result = audit.report(self.thread, as_of=OBSERVED)
                route = result["delegation"]["records"][0]["routing"]
                self.assertEqual((route["verdict"], route["reason"]), (verdict, reason))
                self.assertEqual(route["timing"]["posted_at"], same)

    def test_claude_parent_notification_is_an_upper_bound_for_return(self):
        claude_child = "a012345678"
        self.thread["messages"][2]["body"] = (
            f"Delegation: child={claude_child} leaf=Frontier model=opus effort=high "
            "route-table=2026-12-02; reason=Check the diff."
        )
        self.thread["messages"][2]["author"]["host"] = "claude"
        for hour, verdict in ((2, "label_mismatch"), (3, "unknown"), (4, "unknown")):
            returned = f"2026-12-01T0{hour}:30:00+00:00"
            child = node(claude_child, child=True, host="claude") | {
                "settings": {"model": "claude-opus-5-5", "effort": "high"},
                "subagent_tokens_source": {"node_id": f"claude:{ROOT}", "line": 12, "at": returned},
            }
            observed = self.usage | {"nodes": [node(ROOT, host="claude"), child]}
            with self.subTest(hour=hour), patch.object(audit, "usage_snapshot", return_value=observed):
                result = audit.report(self.thread, as_of=OBSERVED)
                route = result["delegation"]["records"][0]["routing"]
                self.assertEqual(route["verdict"], verdict)
                self.assertEqual(route["timing"]["returned_by"], returned)
                self.assertNotIn("line", route["timing"])

    def test_delegation_prefers_latest_canonical_record_inside_each_report_window(self):
        def dispatch(tokens, child=CHILD):
            return f"Delegation: leaf=Deep model=gpt-6.2-sol child={child} tokens={tokens}; reason=Inspect settings."

        thread = self.thread | {
            "messages": [
                post(THREAD, 1, "Opening", person=True),
                post("msg_early", 2, dispatch(10)),
                post("msg_first", 3, dispatch(20) + "\n" + dispatch(30)),
                post("msg_latest", 4, dispatch(40)),
                post("msg_legacy", 5, f"Delegation: (child={CHILD} tokens=50). Earlier format."),
                post("msg_otherChild", 6, dispatch(60, LATER)),
                post(
                    "msg_otherHost",
                    7,
                    dispatch(70),
                    author={"kind": "agent", "host": "agy", "session": LATER},
                ),
                post("msg_person", 8, dispatch(80), person=True),
            ]
        }
        agy_root_id = f"agy:{LATER}"
        observed = self.usage | {
            "nodes": [
                node(ROOT),
                node(CHILD, child=True),
                node(LATER, child=True),
                node(LATER, host="agy"),
                node(CHILD, child=True, host="agy") | {"root_id": agy_root_id, "parent_id": agy_root_id},
            ]
        }
        with patch.object(audit, "usage_snapshot", return_value=observed):
            for after, until, sources in (
                (None, "msg_early", [("msg_early", 10)]),
                (None, "msg_first", [("msg_first", 30)]),
                ("msg_early", "msg_legacy", [("msg_latest", 40)]),
                ("msg_latest", "msg_legacy", [("msg_legacy", 50)]),
                (None, "msg_person", [("msg_latest", 40), ("msg_otherChild", 60), ("msg_otherHost", 70)]),
            ):
                with self.subTest(after=after, until=until):
                    result = audit.report(thread, after=after, until=until, as_of=OBSERVED)
                    records = result["delegation"]["records"]
                    self.assertEqual([(record["source"], record["claimed_tokens"]) for record in records], sources)
        self.assertEqual(
            [record["native_id"] for record in records], [f"codex:{CHILD}", f"codex:{LATER}", f"agy:{CHILD}"]
        )

    def test_delegation_retains_records_without_a_validated_owner_and_child(self):
        canonical = f"Delegation: child={CHILD} leaf=Deep tier=pro; reason=Inspect settings."
        body = (
            f"Delegation: (child={CHILD} tokens=10). Early record.\n"
            f"Delegation: (child={CHILD} tokens=20). Latest record.\n"
            "Delegation: leaf=Deep tier=pro; reason=Inspect settings.\n"
            "Delegation: leaf=Deep tier=pro; reason=Inspect settings.\n"
            f"Delegation skipped: child={CHILD} Prior evidence covers the task.\n"
            "Delegation: Older assignment without a child ID.\n"
            f"Delegation: child={CHILD} child=otherId"
        )
        invalid = {"kind": "agent", "host": "codex", "session": LATER}
        thread = self.thread | {
            "messages": [
                post(THREAD, 1, "Opening", person=True),
                post("msg_valid", 2, body),
                post("msg_invalid", 3, canonical + "\n" + canonical, author=invalid),
            ]
        }
        broken = node(LATER) | {"reasons": ["invalid_registration"]}
        with patch.object(audit, "usage_snapshot", return_value=self.usage | {"nodes": [*self.usage["nodes"], broken]}):
            records = audit.report(thread, until="msg_invalid", as_of=OBSERVED)["delegation"]["records"]
        self.assertEqual([record["source"] for record in records], ["msg_valid"] * 6 + ["msg_invalid"] * 2)
        self.assertEqual([record["explicit_child"] for record in records], [True, *([False] * 5), True, True])
        self.assertEqual([record["skipped"] for record in records], [False, False, False, True, *([False] * 4)])
        self.assertEqual(records[0]["claimed_tokens"], 20)
        self.assertEqual(records[0]["native_id"], f"codex:{CHILD}")
        self.assertTrue(all(record["native_id"] is None for record in records[1:]))

    def test_interval_rejects_unknown_or_reversed_bounds_and_accepts_empty_slice(self):
        with self.assertRaisesRegex(ValueError, "outside this thread"):
            audit.inbox_interval(self.thread, None, "msg_unknown")
        with self.assertRaisesRegex(ValueError, "must not come after"):
            audit.inbox_interval(self.thread, "msg_later", "msg_first")
        self.assertEqual(audit.inbox_interval(self.thread, "msg_first", "msg_first")[1], [])

    def test_cli_saved_journal_excludes_later_records_and_edits(self):
        messages = self.thread["messages"]
        cutoff = "msg_dispatch"
        future_edit = messages[2] | {"body": "future edit"}
        with tempfile.TemporaryDirectory() as path:
            journal = Path(path) / "messages.jsonl"
            journal.write_text(
                "".join(
                    json.dumps({"seq": i + 1, "kind": "message", "record": item}) + "\n"
                    for i, item in enumerate([*messages, future_edit])
                )
            )
            for action in ("usage", "audit"):
                out = io.StringIO()
                with (
                    self.subTest(action=action),
                    patch.object(
                        sys,
                        "argv",
                        ["workstream-thread", action, THREAD, "--journal", str(journal), "--until", cutoff, "--json"],
                    ),
                    patch.object(team.subprocess, "check_output") as live_cli,
                    patch.object(audit, "usage_snapshot", return_value=self.usage),
                    redirect_stdout(out),
                ):
                    team.main()
                    live_cli.assert_not_called()
                    payload = json.loads(out.getvalue())
                    self.assertEqual(payload["delegation"]["records"][0]["native_id"], f"codex:{CHILD}")
                    if action == "audit":
                        self.assertEqual(payload["timeline"][-1]["id"], cutoff)
                        self.assertIsNone(payload["observation"])
                        self.assertEqual(payload["interval"]["question_state"], "unknown (mutable cards)")
                        self.assertIsNone(payload["interval"]["question_count"])

    def test_cli_saved_questions_use_the_same_append_bound_and_keep_content_private(self):
        question = "msg_ask/q-question"
        messages = [
            (1, post(THREAD, 1, "private opening", person=True)),
            (2, post("msg_ask", 2, ":::question\nPRIVATE_PROMPT\n:::")),
            (6, post("msg_answer", 3, "PRIVATE_REPLY", person=True, reply_to="msg_ask")),
            (7, post("msg_later", 4, "private replacement")),
        ]
        opening = {
            "id": question,
            "message_id": "msg_ask",
            "project_id": "project",
            "key": "q-question",
            "kind": "single",
            "position": 0,
            "prompt": "PRIVATE_PROMPT",
            "revision": 0,
            "sent_revision": 0,
        }
        picking = opening | {
            "revision": 1,
            "picked_at": "2026-12-01T02:30:00Z",
            "answer": {"text": "PRIVATE_PICK"},
        }
        sending = picking | {"sent_revision": 1, "sent_reply_id": "msg_answer", "stopped": "PRIVATE_REASON"}
        superseded = sending | {"superseded_by": {"message_id": "msg_later", "key": None}}
        cards = [(3, opening), (4, picking), (5, sending), (8, superseded)]

        def append_stream(path, entries, kind):
            path.write_text(
                "".join(
                    json.dumps(
                        {"seq": seq, "kind": kind, "id": record["id"], "record": record | {"project_id": "project"}}
                    )
                    + "\n"
                    for seq, record in entries
                )
            )

        with tempfile.TemporaryDirectory() as path:
            journal = Path(path) / "saved-messages.jsonl"
            sidecar = Path(path) / "saved-questions.jsonl"
            append_stream(journal, messages, "message")
            append_stream(sidecar, cards, "question")
            for bound, expected in (
                (2, None),
                (3, "open"),
                (4, "picked"),
                (5, None),
                (6, "sent"),
                (None, "superseded"),
            ):
                with self.subTest(bound=bound):
                    snapshot = archived_questions(journal, THREAD, bound)
                    if expected is None:
                        self.assertIsNone(snapshot)
                    else:
                        self.assertEqual(snapshot["msg_ask"][0]["state"], expected)

            for cutoff, expected, state in (
                ("msg_ask", None, None),
                ("msg_answer", 0, "sent"),
                (None, 0, "superseded"),
            ):
                with self.subTest(cutoff=cutoff):
                    out = io.StringIO()
                    args = ["workstream-thread", "audit", THREAD, "--journal", str(journal), "--json"]
                    if cutoff:
                        args += ["--until", cutoff]
                    with (
                        patch.object(sys, "argv", args),
                        patch.object(audit, "usage_snapshot", return_value=self.usage),
                        redirect_stdout(out),
                    ):
                        team.main()
                    result = json.loads(out.getvalue())
                    self.assertEqual(result["interval"]["question_count"], expected)
                    self.assertNotIn("PRIVATE_", out.getvalue())
                    if state:
                        self.assertEqual(
                            result["questions"], [{"source": "msg_ask", "key": "q-question", "state": state}]
                        )
                    else:
                        self.assertNotIn("questions", result)

    def test_saved_question_coverage_rejects_bad_witnesses_and_ambiguous_prose(self):
        root = post(THREAD, 1, "private opening", person=True) | {"project_id": "project"}
        ask = post("msg_ask", 2, ":::question\nPRIVATE\n:::") | {"project_id": "project"}
        person = post("msg_answer", 3, "Maybe", person=True, reply_to="msg_ask") | {"project_id": "project"}
        opening = {
            "id": "msg_ask/q-ask",
            "message_id": "msg_ask",
            "project_id": "project",
            "key": "q-ask",
            "kind": "single",
            "position": 0,
            "revision": 0,
            "sent_revision": 0,
            "prompt": "PRIVATE",
        }

        def event(seq, kind, record):
            return json.dumps({"seq": seq, "kind": kind, "id": record["id"], "record": record}) + "\n"

        with tempfile.TemporaryDirectory() as path:
            journal = Path(path) / "messages.jsonl"
            sidecar = Path(path) / "questions.jsonl"
            journal.write_text(event(1, "message", root) + event(2, "message", ask) + event(5, "message", person))
            for label, source in (
                ("missing card", ""),
                ("foreign project", event(3, "question", opening | {"project_id": "other"})),
                ("overlapping cursor", event(2, "question", opening)),
                ("ambiguous prose", event(3, "question", opening)),
                ("partial append", event(3, "question", opening) + '{"seq":4'),
                (
                    "duplicate active position",
                    event(3, "question", opening)
                    + event(4, "question", opening | {"id": "msg_ask/q-copy", "key": "q-copy"}),
                ),
            ):
                with self.subTest(label=label):
                    sidecar.write_text(source)
                    self.assertIsNone(archived_questions(journal, THREAD, 5))

    def test_observation_never_opens_native_transcripts_or_databases(self):
        with tempfile.TemporaryDirectory() as directory:
            roster = Path(directory)
            member = roster / "codex" / ROOT
            member.mkdir(parents=True)
            log = roster / "native.jsonl"
            log.write_text(
                json.dumps(
                    {
                        "type": "session_meta",
                        "timestamp": OBSERVED.isoformat(),
                        "payload": {"id": ROOT, "source": "cli"},
                    }
                )
                + "\n"
            )
            (member / "registration.json").write_text(
                json.dumps(
                    {
                        "host": "codex",
                        "session": ROOT,
                        "thread": THREAD,
                        "project": directory,
                        "log": str(log),
                    }
                )
            )
            (member / "enabled").touch()
            seen = []
            original_open = Path.open

            def guarded_open(path, *args, **kwargs):
                seen.append(path.name)
                self.assertNotIn(path.suffix, {".jsonl", ".db", ".sqlite"})
                return original_open(path, *args, **kwargs)

            with (
                patch.object(audit.team, "roster_dir", return_value=roster),
                patch.object(health, "is_session_live", return_value=True),
                patch.object(Path, "open", guarded_open),
                patch.object(sqlite3, "connect", side_effect=AssertionError("native database opened")),
            ):
                result = audit.observe(self.thread, OBSERVED)
        self.assertIn("registration.json", seen)
        self.assertEqual(
            result["sessions"],
            [
                {
                    "host": "codex",
                    "session": ROOT,
                    "presence": "live",
                    "delivery_enabled": True,
                    "watcher": "stopped",
                    "idle": "unknown",
                    "state_reason": "native turn unchecked",
                    "last_post": {"at": "2026-12-01T03:00:00+00:00", "source": "msg_dispatch"},
                }
            ],
        )
        self.assertFalse(result["native_checked"])
        self.assertNotIn("blockers", result)
        self.assertNotIn(directory, json.dumps(result))

    def test_live_audit_does_not_export_subject_cards_or_invalid_reply_values(self):
        self.thread["messages"][1]["reply_to"] = "/private/path"
        self.thread["messages"][1]["questions"] = [
            {
                "key": "q-123",
                "state": "open",
                "prompt": "private card prompt",
                "context": "private card context",
                "options": ["private card option"],
            }
        ]
        with (
            patch.object(audit, "usage_snapshot", return_value=self.usage),
            patch.object(audit, "observe", return_value=None),
        ):
            result = audit.report(self.thread, as_of=OBSERVED, audit=True)
        self.assertNotIn("private", json.dumps(result))

    def test_audit_digest_ignores_only_observation_clock(self):
        def meter(thread, *, as_of, after, until):
            through = (until or as_of).isoformat()
            return self.usage | {
                "as_of": as_of.isoformat(),
                "observed_through": through,
                "interval": {"until": through},
            }

        with (
            patch.object(audit, "usage_snapshot", side_effect=meter),
            patch.object(audit, "observe", side_effect=lambda thread, now: {"as_of": now.isoformat()}),
        ):
            first = audit.report(self.thread, as_of=OBSERVED, audit=True)
            later = audit.report(self.thread, as_of=OBSERVED + timedelta(seconds=1), audit=True)
            bounded = audit.report(self.thread, until="msg_dispatch", as_of=OBSERVED, audit=True)
        self.assertNotEqual(first["as_of"], later["as_of"])
        self.assertEqual(first["evidence_digest"], later["evidence_digest"])
        self.assertNotEqual(first["evidence_digest"], bounded["evidence_digest"])

    def test_cli_rejects_malformed_journal_without_traceback(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / "input.jsonl"
            for invalid in ({"author": None}, {"body": ["private input"]}):
                journal.write_text(
                    json.dumps(
                        {
                            "kind": "message",
                            "seq": 1,
                            "record": self.thread["messages"][0] | invalid,
                        }
                    )
                    + "\n"
                )
                err = io.StringIO()
                with (
                    patch.object(
                        sys,
                        "argv",
                        [
                            "workstream-thread",
                            "audit",
                            THREAD,
                            "--journal",
                            str(journal),
                            "--json",
                        ],
                    ),
                    redirect_stderr(err),
                    self.assertRaises(SystemExit) as raised,
                ):
                    team.main()
                self.assertEqual(raised.exception.code, 1)
                self.assertEqual(err.getvalue(), "Invalid Inbox message metadata in journal\n")

    def test_topic_filters_inbox_but_labels_shared_native_session_evidence(self):
        self.thread["messages"].extend(
            [
                post("msg_second", 4, "T1: Another topic — A separate need → FIX"),
                post("msg_seconddispatch", 5, f"Topic: msg_second/T1\n\nDelegation: child={LATER} leaf=Deep."),
            ]
        )
        usage = self.usage | {
            "as_of": OBSERVED.isoformat(),
            "scope": "native_session",
            "coverage": "observed",
            "reasons": [],
            "totals": {
                "output_delegation": {
                    "codex": {"root_output_tokens": 100, "child_output_tokens": 50, "child_output_share": 1 / 3}
                }
            },
            "nodes": [
                witness | {"observed_span_seconds": None, "reasons": []}
                for witness in [*self.usage["nodes"], node(LATER, child=True)]
            ],
        }
        for topic, timeline, joined, other in (
            ("msg_first/T1", ["msg_first", "msg_dispatch"], CHILD, LATER),
            ("msg_second/T1", ["msg_second", "msg_seconddispatch"], LATER, CHILD),
        ):
            with (
                self.subTest(topic=topic),
                patch.object(audit, "usage_snapshot", return_value=usage) as collect,
                patch.object(audit, "observe", return_value=None),
            ):
                result = audit.report(self.thread, topic=topic, as_of=OBSERVED, audit=True)
                self.assertEqual([row["id"] for row in result["timeline"]], timeline)
                self.assertIsNone(collect.call_args.kwargs["after"])
                self.assertIsNone(collect.call_args.kwargs["until"])
                self.assertEqual(result["usage"]["totals"], usage["totals"])
                self.assertIn("session-level evidence", result["interval"]["native_attribution"])
                delegation = result["delegation"]
                self.assertEqual(
                    [row["child"] for row in delegation["records"] if row["native_id"] is not None], [joined]
                )
                self.assertEqual(delegation["unmatched_native_children_scope"], "native_session")
                self.assertIn(f"codex:{other}", delegation["unmatched_native_children"])
                markdown = audit.report_markdown(result)
                self.assertIn("Native totals are session-level evidence.", markdown)
                self.assertIn("exact topic-linked delegation joins", markdown)
                self.assertIn("unmatched native session children", markdown)
                self.assertIn("| codex | 100 | 50 |", markdown)

    def test_topic_audit_recovers_exact_codex_children_beyond_the_usage_cap(self):
        root = f"codex:{ROOT}"
        unrelated = "290f282e-2446-4f92-8cbf-78c0273151d8"
        wrong_parent = "905092c8-658b-491b-8ae1-f1b9875173dd"
        wrong_header = "eb842a1e-9945-4c19-9404-5ab02702d065"
        earlier = [f"00000000-0000-4000-8000-{index:012d}" for index in range(4)]
        children = [CHILD, LATER, wrong_parent, wrong_header]
        self.thread["messages"][2]["body"] = "Topic: msg_first/T1\n\n" + "\n".join(
            f"Delegation: child={child} leaf=Deep model=gpt-6.2-sol effort=high; reason=Review." for child in children
        )
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            roster = home / "roster"
            entry = roster / "codex" / ROOT / "registration.json"
            entry.parent.mkdir(parents=True)
            sessions = home / "sessions/2026/12/01"
            sessions.mkdir(parents=True)
            with closing(sqlite3.connect(home / "state_5.sqlite")) as db, db:
                db.executescript(
                    "CREATE TABLE threads(id, rollout_path);"
                    "CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);"
                )
                for sid in [ROOT, *earlier, *children]:
                    path = sessions / f"rollout-{sid}.jsonl"
                    if sid == ROOT:
                        entry.write_text(
                            json.dumps({"host": "codex", "session": ROOT, "thread": THREAD, "log": str(path)})
                        )
                        source = "cli"
                    else:
                        edge = unrelated if sid == wrong_parent else ROOT
                        parent = unrelated if sid in (wrong_parent, wrong_header) else ROOT
                        db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (edge, sid))
                        source = {"subagent": {"thread_spawn": {"parent_thread_id": parent}}}
                    db.execute("INSERT INTO threads VALUES (?,?)", (sid, str(path)))
                    header = {
                        "type": "session_meta",
                        "timestamp": "2026-12-01T04:30:00Z" if sid == LATER else "2026-12-01T02:00:00Z",
                        "payload": {"id": sid, "source": source},
                    }
                    path.write_text(json.dumps(header) + "\n")

            with (
                patch.object(team, "roster_dir", return_value=roster),
                patch.object(native_usage, "NODE_LIMIT", 4),
            ):
                result = audit.report(self.thread, topic="msg_first/T1", as_of=OBSERVED, audit=True, offline=True)
                usage = native_usage.usage_snapshot(
                    self.thread, as_of=OBSERVED, until=datetime(2026, 12, 1, 4, tzinfo=UTC)
                )
        self.assertEqual(result["usage"], usage)
        self.assertEqual([row["session"] for row in usage["nodes"]], [ROOT, *earlier[:3]])
        native_links = result["delegation"]
        self.assertFalse(native_links["native_inventory_complete"])
        self.assertEqual(native_links["unmatched_native_children"], [f"codex:{sid}" for sid in earlier[:3]])
        self.assertEqual([row["native_id"] for row in native_links["records"]], [f"codex:{CHILD}", None, None, None])
        self.assertEqual(native_links["records"][0]["native_evidence"], "codex_spawn_edge_and_rollout")
        self.assertEqual(native_links["records"][0]["owner"], root)
        self.assertIn("Unmatched counts cover the displayed native inventory", audit.report_markdown(result))

    def test_ready_labels_provider_fields_cutoff_and_coverage(self):
        example = {
            "as_of": "2026-12-01T05:00:00+00:00",
            "observed_through": "2026-12-01T04:00:00+00:00",
            "interval": {"after": "2026-12-01T03:00:00+00:00"},
            "scope": "native_session_window",
            "coverage": "incomplete",
            "node_limit_per_root": 64,
            "reasons": ["node_limit"],
            "totals": {
                "nodes": 1,
                "nodes_with_tokens": 1,
                "tokens": {
                    "codex": {"input_tokens": 55, "cached_input_tokens": 25, "output_tokens": 3},
                    "agy": None,
                },
            },
        }
        out = io.StringIO()
        with (
            patch.object(sys, "argv", ["workstream-thread", "usage", THREAD, "--journal", "saved", "--ready"]),
            patch.object(team, "project_history", return_value={THREAD: (1, self.thread["messages"][0])}),
            patch.object(audit, "report", return_value=example),
            redirect_stdout(out),
        ):
            team.main()
        line = out.getvalue()
        for part in (
            "cached_input_tokens=25",
            "provider token fields",
            "agy unknown",
            "cap 64 nodes per root",
            "03:00:00",
            "04:00:00",
            "05:00:00",
        ):
            self.assertIn(part, line)
        self.assertEqual(len(line.splitlines()), 1)

    def test_native_metric_labels_keep_counters_and_planner_calls_separate(self):
        nodes = [
            node(CHILD, child=True, host="claude") | {"subagent_tokens": 267318, "compactions": 3},
            node(ROOT, host="agy") | {"planner_tool_calls": 0},
            node(CHILD, child=True, host="agy"),
        ]
        for row in nodes:
            row.update(observed_span_seconds=None, reasons=[])
        partial = {
            "root_output_tokens": 2,
            "child_output_tokens": None,
            "child_output_share": None,
            "known_child_output_tokens": 1,
            "child_output_share_min": 1 / 3,
        }
        table = audit.report_markdown(
            {
                "as_of": "now",
                "scope": "window",
                "coverage": "complete",
                "nodes": nodes,
                "reasons": [],
                "totals": {
                    "output_delegation": {
                        "agy": {"root_output_tokens": 15, "child_output_tokens": 0, "child_output_share": 0.0},
                        "claude": {"root_output_tokens": 3, "child_output_tokens": 2, "child_output_share": 0.4},
                        "codex": {"root_output_tokens": None, "child_output_tokens": None, "child_output_share": None},
                        "gap": partial | {"unmetered_children": 0, "total_children": 1},
                        "partial": partial | {"unmetered_children": 1, "total_children": 2},
                    }
                },
            }
        )
        self.assertIn("Native token counters | Other native metrics", table)
        self.assertIn("input_tokens 0 | Parent-recorded completion tokens (Claude harness): 267318", table)
        self.assertIn("Child share of witnessed root + child output tokens", table)
        self.assertIn("| agy | 15 | 0 | 0.0% |", table)
        self.assertIn("| claude | 3 | 2 | 40.0% |", table)
        self.assertIn("| codex | unknown | unknown | unknown |", table)
        self.assertIn("| gap | 2 | 1 known (1 child) | >= 33.3% |", table)
        self.assertIn("| partial | 2 | 1 known | >= 33.3% (1/2 children unmetered) |", table)
        self.assertIn("Observed compactions: 3", table)
        self.assertIn("Observed compactions: unknown", table)
        self.assertIn("Planner-emitted tool calls: 0", table)
        self.assertIn("Planner-emitted tool calls: unknown", table)

    def test_documented_subcommands_exist(self):
        docs = (
            SKILL / "SKILL.md",
            SKILL / "README.md",
            *sorted((SKILL / "src/plannotator_workstreams/references").glob("*.md")),
        )
        for program, main in (("workstream", workspace.main), ("workstream-thread", team.main)):
            output = io.StringIO()
            with (
                patch.object(sys, "argv", [program, "--help"]),
                redirect_stdout(output),
                self.assertRaises(SystemExit) as exit_status,
            ):
                main()
            self.assertEqual(exit_status.exception.code, 0)
            actions = set(re.findall(r"^│ +([a-z-]+) +", output.getvalue(), re.MULTILINE))
            self.assertTrue(actions, f"Cannot find {program} subcommands in --help")
            for source in docs:
                text = source.read_text()
                commands = set(re.findall(rf"`{program}[ \t]+([a-z][a-z-]*)(?=[ \t`])", text))
                with self.subTest(program=program, source=str(source.relative_to(SKILL))):
                    self.assertEqual(sorted(commands - actions), [])
