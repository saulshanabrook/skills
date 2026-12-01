import json
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workstream_health import health_snapshot, health_sections, native_observations


THREAD = "msg_health"
NOW = datetime(2026, 11, 30, 16, tzinfo=timezone.utc)


def record(mid, hour, body, **extra):
    return {"id": f"msg_{mid}", "created_at": f"2026-11-30T{hour}:00Z",
            "author": {"kind": "agent", "host": "codex"}, "body": body, **extra}


class HealthReplayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        state = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        state.start()
        self.addCleanup(state.stop)
        self.root = Path(temp.name)

    def test_revised_decision_long_open_topic_and_direct_fix_remain_distinct(self):
        thread = {"thread_id": THREAD, "messages": [
            record("longopen", "08:00", "T1: Open task — Need → EXPLORE"),
            record("change", "10:00", "T1: Change scope — Need → CONSENT"),
            record("initial", "10:15", "Resolves: msg_change/T1\ndecision: First choice"),
            record("revised", "10:30", "Resolves: msg_change/T1\nSupersedes: msg_initial\ndecision: Revised choice"),
            record("fix", "11:00", "T1: Direct repair — Need → FIX"),
            record("done", "11:10", "Implements: msg_fix/T1\nShipped: Repair"),
            record("delivery", "11:50", "Implements: msg_revised\nShipped: Revised change"),
        ]}
        flow = health_snapshot(thread, NOW)["flow"]
        old, revised, fix = flow["topics"]
        self.assertEqual((old["state"], old["open_age_seconds"]), ("Captured", 8 * 3600))
        self.assertEqual((revised["current_decision"], revised["revisions"]), ("msg_revised", 2))
        self.assertTrue(fix["direct_fix"])
        self.assertEqual(flow["counts"], {"Captured": 1, "Shipped": 2})
        self.assertEqual(flow["clocks"]["capture_to_first_decision"], {"samples": 1, "median_seconds": 900})
        self.assertEqual(flow["clocks"]["current_decision_to_delivery"], {"samples": 1, "median_seconds": 4800})

    def test_shipping_adjustment_needs_remeasurement_despite_review_of_old_head(self):
        thread = {"thread_id": THREAD, "messages": [
            record("capture", "10:00", "T1: Policy — Need → CONSENT"),
            record("choice", "10:30", "Resolves: msg_capture/T1\ndecision: Policy\nWorking if: Fewer missed replies"),
            record("review", "10:40", "Topic: msg_capture/T1\nReview: code — verified old head",
                   reply_to="msg_choice"),
            record("delivered", "11:00", "Implements: msg_choice\nRef: commit old\nShipped: Policy"),
            record("checked", "12:00", "Topic: msg_choice\nMeasured: adjust — Increase support"),
            record("adjusted", "13:00", "Implements: msg_choice\nRef: commit new\nShipped: Adjustment"),
        ]}
        snapshot = health_snapshot(thread, NOW)
        self.assertIn({"type": "remeasure", "topic": "msg_capture/T1", "source": "msg_checked",
                       "deliveries": ["msg_adjusted"], "outcome": "adjust"}, snapshot["follow_through"])
        self.assertNotIn("shipped_head_review", snapshot)
        thread["messages"].append(
            record("rechecked", "14:00", "Topic: msg_choice\nMeasured: working — Replies recovered"))
        self.assertFalse(health_snapshot(thread, NOW)["follow_through"])

    def test_open_handoffs_replay_exact_owner_and_latest_obligation_without_writes(self):
        codex, claude = str(UUID(int=1)), str(UUID(int=2))
        root = self.root / "plannotator-workstreams" / THREAD
        for host, sid in [("codex", codex), ("claude", claude)]:
            member = root / host / sid
            member.mkdir(parents=True)
            log = member / f"{sid}.jsonl"
            (member / "registration.json").write_text(json.dumps({"host": host, "session": sid, "log": str(log)}))
            (member / "enabled").touch()
            if host == "codex":
                rows = [{"type": "session_meta", "payload": {"id": codex, "source": "cli"}},
                        {"type": "event_msg", "payload": {"type": "task_complete"}, "timestamp": "2026-11-30T14:00:00Z"}]
            else:
                rows = [{"type": "system", "subtype": "turn_duration", "sessionId": sid, "isSidechain": False,
                         "timestamp": "2026-11-30T14:30:00Z"}]
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        receipts = root / "codex" / codex / "handoffs"
        receipts.mkdir()
        (receipts / "undated.json").write_text('{"child_id":"child","summary":"Post result"}')
        (receipts / "undated.child.done").touch()

        def post(mid, when, text, sid=codex):
            author = {"kind": "agent", "session": sid, "host": "claude" if sid == claude else "codex"}
            return record(mid, when, text, author=author)

        thread = {"thread_id": THREAD, "messages": [
            post("accept", "13:00", "Handoff: review accept Return the verdict"),
            post("quote", "13:15", "> Handoff: review deliver\nA quote"),
            post("peer", "13:16", "Handoff: review deliver\nA peer result", claude),
            post("restart", "13:17", "Handoff: review deliver\nRestarted", str(UUID(int=3))),
            post("late", "14:00", "Handoff: late accept Another verdict"),
            post("done", "13:10", "Handoff: done accept Report"),
            post("delivered", "13:20", "Handoff: done deliver\nComplete"),
            post("unknown", "13:30", "Handoff: unknown accept Undated", codex) | {"created_at": None},
            post("request", "13:01", "Asks: claude (Report findings)"),
        ]}

        def disk_state():
            return {path: (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                    for path in self.root.rglob("*")}

        with patch("workstream_health.is_session_live", return_value=True) as presence:
            before = disk_state()
            snapshot = health_snapshot(thread, NOW)
            self.assertEqual(disk_state(), before)
            self.assertEqual(snapshot["handoff_coverage"], {
                "recorded_acceptances": 4, "open_recorded_acceptances": 3, "comparable_open_acceptances": 2,
                "observed_stopped_owing": 1,
            })
            owed, = snapshot["coordination"]
            self.assertEqual(owed, {
                "type": "stopped_owing", "handoff": "review", "source": "msg_accept", "host": "codex",
                "session": codex, "obligation_at": "2026-11-30T13:00:00+00:00",
                "completion": {"kind": "task_complete", "at": "2026-11-30T14:00:00+00:00"},
            })
            self.assertIn("task_complete at 2026-11-30T14:00:00+00:00 · source msg_accept",
                          "\n".join(dict(health_sections(snapshot))["Runtime"]))
            thread["messages"].append(post("wait", "13:31", "Handoff: review wait Owner signoff"))
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            thread["messages"].append(post("firstreopen", "13:50", "Handoff: review reopen"))
            reopened, = health_snapshot(thread, NOW)["coordination"]
            self.assertEqual(reopened["source"], "msg_firstreopen")
            thread["messages"].append(post("nextwait", "14:05", "Handoff: review wait Second signoff"))
            thread["messages"].append(post("reopen", "14:10", "Handoff: review reopen"))
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            thread["messages"].append(post("transfer", "14:11", f"Handoff: review transfer claude/{claude}"))
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            thread["messages"].append(post("take", "14:12", "Handoff: review take", claude))
            taken, = health_snapshot(thread, NOW)["coordination"]
            self.assertEqual((taken["host"], taken["session"], taken["source"]), ("claude", claude, "msg_take"))
            presence.return_value = False
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            presence.return_value = True
            (root / "claude" / claude / "enabled").unlink()
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            (root / "claude" / claude / "registration.json").unlink()
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])

    def test_pending_native_question_waits_only_on_the_owner_and_matching_scope(self):
        session = str(UUID(int=1))
        author = {"kind": "agent", "host": "codex", "session": session}
        ask = {"key": "q-choice", "prompt": "Which version?", "state": "open"}
        accept = record("accept", "13:00", "Handoff: report accept Post result", author=author)
        question = record("ask", "13:30", "", author=author, questions=[ask])
        thread = {"thread_id": THREAD, "messages": [accept, question]}
        sessions = [{"host": "codex", "session": session, "presence": "live", "delivery_enabled": True,
                     "native": {"completion": {"kind": "task_complete", "at": "2026-11-30T14:00:00+00:00"}}}]
        sessions.append(sessions[0] | {"session": str(UUID(int=2))})
        with patch("workstream_health.runtime_and_usage", return_value=sessions):
            for state in ("open", "picked"):
                ask["state"] = state
                self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            ask["state"] = "sent"
            self.assertEqual(len(health_snapshot(thread, NOW)["coordination"]), 1)
            ask["state"] = "open"
            question["author"] = author | {"session": str(UUID(int=2))}
            self.assertEqual(len(health_snapshot(thread, NOW)["coordination"]), 1)
            question["author"] = author
            thread["messages"] = [question, accept]
            self.assertEqual(len(health_snapshot(thread, NOW)["coordination"]), 1)
            accept["body"] = "Topic: msg_topic/T1\n" + accept["body"]
            ask["context"] = "Topic: msg_topic/T1"
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            thread["messages"] = [accept, question]
            ask["context"] = "Topic: msg_topic/T2"
            self.assertEqual(len(health_snapshot(thread, NOW)["coordination"]), 1)

    def test_completion_uses_its_own_record_and_is_superseded_by_native_work(self):
        sid, foreign = str(UUID(int=1)), str(UUID(int=2))
        log = self.root / f"{sid}.jsonl"
        at = "2026-11-30T12:00:00Z"
        header = {"type": "session_meta", "payload": {"id": sid, "source": "cli"}}
        stop = {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "a", "root_turn_id": "a"},
                "timestamp": at}
        metadata = {"type": "event_msg", "payload": {"type": "token_count"}, "timestamp": "2026-11-30T15:00:00Z"}
        claude = {"type": "system", "subtype": "turn_duration", "timestamp": at, "sessionId": sid, "isSidechain": False}

        def observe(host, rows):
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            return native_observations(log, host, sid)

        with patch("workstream_health.NATIVE_LOG_BYTES", 450):
            obs = observe("codex", [header, {"padding": "x" * 800}, stop, metadata])
            self.assertTrue(obs["log_tail_only"])
            self.assertEqual(obs["completion"], {"kind": "task_complete", "at": "2026-11-30T12:00:00+00:00"})
            self.assertEqual(obs["latest_record"], "2026-11-30T15:00:00+00:00")
        for host, rows in [
            ("codex", [header, stop | {"timestamp": None, "created_at": at}, metadata]),
            ("codex", [header, stop, {"type": "response_item", "payload": {"type": "function_call"}}]),
            ("codex", [header, stop, {"type": "event_msg", "payload": {"type": "task_started"}}]),
            ("codex", [header, stop, {"type": "event_msg", "payload": {"type": "turn_aborted"}}]),
            ("codex", [header, {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "b"}}, stop]),
            ("codex", [header, stop | {"payload": {"type": "task_complete", "root_turn_id": "a", "turn_id": "b"}}]),
            ("codex", [header | {"payload": {"id": foreign, "source": "cli"}}, stop]),
            ("codex", [header | {"payload": {"id": sid, "source": {"subagent": "child"}}}, stop]),
            ("claude", [claude | {"isSidechain": True}]), ("claude", [claude | {"sessionId": foreign}]),
            ("claude", [claude, {"type": "assistant", "isSidechain": False, "sessionId": sid}]),
            ("claude", [claude, {"type": "api-request", "sessionId": sid, "querySource": "repl_main_thread"}]),
            ("agy", [{"type": "PLANNER_RESPONSE", "status": "DONE", "timestamp": at}]),
        ]:
            with self.subTest(host=host, rows=rows):
                self.assertIsNone(observe(host, rows)["completion"])
        self.assertEqual(observe("claude", [claude, claude | {"type": "assistant", "isSidechain": True}])["completion"],
                         {"kind": "turn_duration", "at": "2026-11-30T12:00:00+00:00"})

    def test_claude_turn_duration_with_pending_background_agents_is_not_a_stop(self):
        session, foreign = str(UUID(int=1)), str(UUID(int=2))
        member = self.root / "plannotator-workstreams" / THREAD / "claude" / session
        member.mkdir(parents=True)
        log = member / f"{session}.jsonl"
        (member / "registration.json").write_text(json.dumps({"host": "claude", "session": session, "log": str(log)}))
        (member / "enabled").touch()
        author = {"kind": "agent", "host": "claude", "session": session}
        thread = {"thread_id": THREAD, "messages": [
            record("accept", "22:59", "Handoff: review accept Post verdict", author=author),
        ]}
        boundary = {"type": "system", "subtype": "turn_duration", "sessionId": session,
                    "isSidechain": False, "timestamp": "2026-11-30T22:59:57.412Z"}
        pending = boundary | {"pendingBackgroundAgentCount": 1}
        metadata = boundary | {"subtype": "informational", "timestamp": "2026-11-30T23:07:43.199Z"}
        later = boundary | {"timestamp": "2026-11-30T23:13:36.529Z"}
        now = datetime(2026, 11, 30, 23, 14, tzinfo=timezone.utc)

        def replay(*rows):
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with patch("workstream_health.is_session_live", return_value=True):
                return health_snapshot(thread, now)["coordination"]

        for value in (1, 2, "1", False, -1, None):
            with self.subTest(pending=value):
                self.assertEqual(replay(boundary, pending | {"pendingBackgroundAgentCount": value}, metadata), [])
        self.assertEqual(replay(pending, metadata, boundary | {"timestamp": "2026-11-30T22:59:55Z"}), [])
        # The next idle parent boundary stands on its own. Child/foreign records cannot supersede it.
        for idle in (later, later | {"pendingBackgroundAgentCount": 0}):
            owed, = replay(pending, metadata, idle, pending | {"isSidechain": True}, pending | {"sessionId": foreign})
            self.assertEqual(owed["completion"], {"kind": "turn_duration", "at": "2026-11-30T23:13:36.529000+00:00"})

    def test_startup_observations_in_json_and_runtime(self):
        rows = [{"type": kind, "attempt_id": f"attempt-{host}", "host": host, "elapsed_seconds": 60,
                 "evidence": {"receipt": f"/{host}.json", "registrations": []}}
                for host, kind in (("codex", "not_started"), ("claude", "silent_joiner"))]
        rows.append({"type": "launch_failed", "attempt_id": "attempt-agy", "host": "agy", "elapsed_seconds": 60,
                     "evidence": {"dispatch_failure": {"returncode": 3}}})
        with patch("workstream_health.startup_findings", return_value=rows):
            snapshot = health_snapshot({"thread_id": THREAD, "messages": []}, NOW)
        self.assertEqual(json.loads(json.dumps(snapshot))["coordination"], rows)
        runtime = "\n".join(dict(health_sections(snapshot))["Runtime"])
        self.assertIn("codex · not yet registered · 1m since launch", runtime)
        self.assertIn("claude · registered, no hello · 1m since launch", runtime)
        self.assertIn("agy · launcher reported a failure", runtime)
        self.assertIn("Attempt attempt-agy · osascript exit 3", runtime)

    def test_overlapping_sessions_count_mirrored_claude_usage_once_and_leave_missing_unknown(self):
        def register(host, number, contents=None):
            session = str(UUID(int=number))
            member = self.root / "plannotator-workstreams" / THREAD / host / session
            member.mkdir(parents=True)
            log = member / f"{session}.jsonl"
            if contents is not None:
                log.write_text("".join(json.dumps(row | {"sessionId": session}) + "\n" for row in contents))
            (member / "registration.json").write_text(json.dumps({"host": host, "session": session, "log": str(log)}))
            (member / "enabled").touch()

        claude_assistant = {"type": "assistant", "timestamp": "2026-11-30T15:05:00Z",
                            "message": {"id": "assistant1", "usage": {"input_tokens": 12, "output_tokens": 7}}}
        register("claude", 1, [
            claude_assistant,
            claude_assistant | {"uuid": "mirrored-local-row"},
            {"type": "assistant", "isSidechain": True,
             "message": {"id": "child", "usage": {"output_tokens": 9999}}},
        ])
        register("codex", 2, [
            {"type": "event_msg", "timestamp": "2026-11-30T15:05:00Z",
             "payload": {"type": "token_count", "info": {"total_token_usage": {"output_tokens": 23}}}},
            {"type": "token_usage_record", "timestamp": "2026-11-30T15:10:00Z",
             "payload": {"thread_id": str(UUID(int=2)), "thread_token_usage": {"output_tokens": 37}}},
        ])
        register("agy", 3)
        with patch("workstream_health.is_session_live", return_value=True):
            snapshot = health_snapshot({"thread_id": THREAD, "messages": []}, NOW)
        sessions = {row["host"]: row["native"] for row in snapshot["sessions"]}
        self.assertEqual(sessions["claude"]["tokens"], {"input_tokens": 12, "output_tokens": 7})
        self.assertEqual(sessions["codex"]["tokens"], {"output_tokens": 37})
        self.assertIsNone(sessions["agy"])
        usage = dict(health_sections(snapshot))["Usage"]
        self.assertIn("Token data for 2 of 3 registered sessions.", usage)
        self.assertIn("See --json for session counters and which logs are partial.", usage)
