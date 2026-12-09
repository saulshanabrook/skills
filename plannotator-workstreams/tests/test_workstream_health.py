import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from uuid import UUID

from plannotator_workstreams import team
from plannotator_workstreams.workstream_health import (
    flow_and_follow_through,
    health_snapshot,
    native_observations,
    stall_evidence,
)

THREAD = "msg_health"
NOW = datetime(2026, 11, 30, 16, tzinfo=UTC)


def record(mid, hour, body, **extra):
    return {
        "id": f"msg_{mid}",
        "created_at": f"2026-11-30T{hour}:00Z",
        "author": {"kind": "agent", "host": "codex"},
        "body": body,
        **extra,
    }


class HealthReplayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        state = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        state.start()
        self.addCleanup(state.stop)
        self.root = Path(temp.name)

    def test_revised_decision_long_open_topic_and_direct_fix_remain_distinct(self):
        thread = {
            "thread_id": THREAD,
            "messages": [
                record("longopen", "08:00", "T1: Open task — Need → EXPLORE"),
                record("change", "10:00", "T1: Change scope — Need → CONSENT"),
                record("initial", "10:15", "Resolves: msg_change/T1\ndecision: First choice"),
                record(
                    "revised", "10:30", "Resolves: msg_change/T1\nSupersedes: msg_initial\ndecision: Revised choice"
                ),
                record("fix", "11:00", "T1: Direct repair — Need → FIX"),
                record("done", "11:10", "Implements: msg_fix/T1\nShipped: Repair"),
                record("delivery", "11:50", "Implements: msg_revised\nShipped: Revised change"),
            ],
        }
        flow = health_snapshot(thread, NOW)["flow"]
        old, revised, fix = flow["topics"]
        self.assertEqual((old["state"], old["open_age_seconds"]), ("Captured", 8 * 3600))
        self.assertEqual((revised["current_decision"], revised["revisions"]), ("msg_revised", 2))
        self.assertTrue(fix["direct_fix"])
        self.assertEqual(flow["counts"], {"Captured": 1, "Shipped": 2})
        self.assertNotIn("clocks", flow)

    def test_historical_measurements_keep_their_original_target_through_closeout(self):
        messages = [
            record("capture", "10:00", "T1: Policy — Need → CONSENT\nT2: Repair — Need → FIX"),
            record("first", "10:05", "Resolves: msg_capture/T1\ndecision: Try first design"),
            record("undatedship", "10:06", "Implements: msg_first\nShipped: First rollout", created_at=None),
            record("checkbefore", "10:15", "Topic: msg_first\nMeasured: adjust — Before dated delivery."),
            record("shipfirst", "10:20", "Implements: msg_first\nShipped: First rollout with date"),
            record("checkbackward", "10:19", "Topic: msg_first\nMeasured: adjust — Earlier timestamp."),
            record("checksamedate", "10:20", "Topic: msg_first\nMeasured: working — Same date in later append."),
            record("checkagain", "10:25", "Topic: msg_first\nMeasured: working — Follow-up."),
            record("new", "10:30", "Resolves: msg_capture/T1\nSupersedes: msg_first\ndecision: Try second design"),
            record("lateold", "10:32", "Topic: msg_first\nMeasured: reopen — Old design."),
            record("shipnew", "10:40", "Implements: msg_new\nShipped: Second rollout"),
            record("checknew", "10:43", "Topic: msg_new\nMeasured: working — New design."),
            record("withdrawal", "10:45", "Topic: msg_new\nWithdrawn: Retire new design"),
            record("latenew", "10:46", "Topic: msg_new\nMeasured: adjust — Retired design."),
            record("shipfix", "10:50", "Implements: msg_capture/T2\nShipped: Repair"),
            record("checkfix", "10:56", "Topic: msg_capture/T2\nMeasured: working — Repair verified."),
            record("closefix", "10:57", "Resolves: msg_capture/T2\nclosed: Retire repair"),
            record("latefix", "10:59", "Topic: msg_capture/T2\nMeasured: reopen — Repair already retired."),
        ]
        thread = {"messages": messages}
        entries = team.decision_entries(thread)
        flow, follow_through = flow_and_follow_through(thread, entries, NOW)
        self.assertNotIn("clocks", flow)
        self.assertEqual(follow_through, [])
        self.assertEqual(
            entries.late_measurements,
            {
                "msg_lateold": "msg_first",
                "msg_latenew": "msg_new",
                "msg_latefix": "msg_capture/T2",
            },
        )

    def test_historical_outcome_does_not_create_a_remeasurement_obligation(self):
        thread = {
            "thread_id": THREAD,
            "messages": [
                record("capture", "10:00", "T1: Policy — Need → CONSENT"),
                record(
                    "choice", "10:30", "Resolves: msg_capture/T1\ndecision: Policy\nWorking if: Fewer missed replies"
                ),
                record(
                    "review", "10:40", "Topic: msg_capture/T1\nReview: code — verified old head", reply_to="msg_choice"
                ),
                record("delivered", "11:00", "Implements: msg_choice\nRef: commit old\nShipped: Policy"),
                record("checked", "12:00", "Topic: msg_choice\nMeasured: adjust — Increase support"),
                record("adjusted", "13:00", "Implements: msg_choice\nRef: commit new\nShipped: Adjustment"),
            ],
        }
        snapshot = health_snapshot(thread, NOW)
        self.assertFalse(snapshot["follow_through"])
        self.assertNotIn("shipped_head_review", snapshot)
        thread["messages"].append(
            record("rechecked", "14:00", "Topic: msg_choice\nMeasured: working — Replies recovered")
        )
        self.assertFalse(health_snapshot(thread, NOW)["follow_through"])

    def test_open_handoffs_replay_exact_owner_without_writes(self):
        codex, claude = str(UUID(int=1)), str(UUID(int=2))
        root = self.root / "plannotator-workstreams" / THREAD
        for host, sid in [("codex", codex), ("claude", claude)]:
            member = root / host / sid
            member.mkdir(parents=True)
            log = member / f"{sid}.jsonl"
            (member / "registration.json").write_text(json.dumps({"host": host, "session": sid, "log": str(log)}))
            (member / "enabled").touch()
            if host == "codex":
                rows = [
                    {"type": "session_meta", "payload": {"id": codex, "source": "cli"}},
                    {"type": "event_msg", "payload": {"type": "task_complete"}, "timestamp": "2026-11-30T14:00:00Z"},
                ]
            else:
                rows = [
                    {
                        "type": "system",
                        "subtype": "turn_duration",
                        "sessionId": sid,
                        "isSidechain": False,
                        "timestamp": "2026-11-30T14:30:00Z",
                    }
                ]
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        receipts = root / "codex" / codex / "handoffs"
        receipts.mkdir()
        (receipts / "undated.json").write_text('{"child_id":"child","summary":"Post result"}')
        (receipts / "undated.child.done").touch()

        def post(mid, when, text, sid=codex):
            author = {"kind": "agent", "session": sid, "host": "claude" if sid == claude else "codex"}
            return record(mid, when, text, author=author)

        thread = {
            "thread_id": THREAD,
            "messages": [
                post("accept", "13:00", "Handoff: review accept Return the verdict"),
                post("quote", "13:15", "> Handoff: review deliver\nA quote"),
                post("peer", "13:16", "Handoff: review deliver\nA peer result", claude),
                post("restart", "13:17", "Handoff: review deliver\nRestarted", str(UUID(int=3))),
                post("late", "14:00", "Handoff: late accept Another verdict"),
                post("done", "13:10", "Handoff: done accept Report"),
                post("delivered", "13:20", "Handoff: done deliver\nComplete"),
                post("unknown", "13:30", "Handoff: unknown accept Undated", codex) | {"created_at": None},
                post("request", "13:01", "Asks: claude (Report findings)"),
            ],
        }

        def disk_state():
            return {
                path: (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                for path in self.root.rglob("*")
            }

        with patch("plannotator_workstreams.workstream_health.is_session_live", return_value=True) as presence:
            before = disk_state()
            snapshot = health_snapshot(thread, NOW)
            self.assertEqual(disk_state(), before)
            self.assertEqual(
                snapshot["handoff_coverage"],
                {
                    "recorded_acceptances": 4,
                    "open_recorded_acceptances": 3,
                    "comparable_open_acceptances": 2,
                    "observed_stopped_owing": 1,
                },
            )
            (owed,) = snapshot["coordination"]
            self.assertEqual(
                owed,
                {
                    "type": "stopped_owing",
                    "handoff": "review",
                    "source": "msg_accept",
                    "host": "codex",
                    "session": codex,
                    "obligation_at": "2026-11-30T13:00:00+00:00",
                    "completion": {"kind": "task_complete", "at": "2026-11-30T14:00:00+00:00"},
                },
            )
            presence.return_value = False
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])
            (root / "codex" / codex / "enabled").unlink()
            before = disk_state()
            paused = health_snapshot(thread, NOW)
            self.assertEqual(disk_state(), before)
            self.assertEqual(
                paused["coordination"],
                [
                    {
                        "type": "paused_owner",
                        "handoff": handoff,
                        "host": "codex",
                        "session": codex,
                        "source": source,
                    }
                    for handoff, source in (("review", "msg_accept"), ("late", "msg_late"), ("unknown", "msg_unknown"))
                ],
            )
            self.assertEqual(paused["handoff_coverage"]["observed_stopped_owing"], 0)
            (root / "codex" / codex / "registration.json").unlink()
            self.assertEqual(health_snapshot(thread, NOW)["coordination"], [])

    def test_pending_native_question_waits_only_on_the_owner_and_matching_scope(self):
        session = str(UUID(int=1))
        author = {"kind": "agent", "host": "codex", "session": session}
        ask = {"key": "q-choice", "prompt": "Which version?", "state": "open"}
        accept = record("accept", "13:00", "Handoff: report accept Post result", author=author)
        question = record("ask", "13:30", "", author=author, questions=[ask])
        thread = {"thread_id": THREAD, "messages": [accept, question]}
        sessions = [
            {
                "host": "codex",
                "session": session,
                "presence": "live",
                "delivery_enabled": True,
                "native": {"completion": {"kind": "task_complete", "at": "2026-11-30T14:00:00+00:00"}},
            }
        ]
        sessions.append(sessions[0] | {"session": str(UUID(int=2))})
        with patch("plannotator_workstreams.workstream_health.runtime_and_usage", return_value=sessions):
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
        stop = {
            "type": "event_msg",
            "payload": {"type": "task_complete", "turn_id": "a", "root_turn_id": "a"},
            "timestamp": at,
        }
        metadata = {"type": "event_msg", "payload": {"type": "token_count"}, "timestamp": "2026-11-30T15:00:00Z"}
        claude = {"type": "system", "subtype": "turn_duration", "timestamp": at, "sessionId": sid, "isSidechain": False}

        def observe(host, rows):
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            return native_observations(log, host, sid)

        with patch("plannotator_workstreams.workstream_health.NATIVE_LOG_BYTES", 450):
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
            ("claude", [claude | {"isSidechain": True}]),
            ("claude", [claude | {"sessionId": foreign}]),
            ("claude", [claude, {"type": "assistant", "isSidechain": False, "sessionId": sid}]),
            ("claude", [claude, {"type": "api-request", "sessionId": sid, "querySource": "repl_main_thread"}]),
            ("agy", [{"type": "PLANNER_RESPONSE", "status": "DONE", "timestamp": at}]),
        ]:
            with self.subTest(host=host, rows=rows):
                self.assertIsNone(observe(host, rows)["completion"])
        self.assertEqual(
            observe("claude", [claude, claude | {"type": "assistant", "isSidechain": True}])["completion"],
            {"kind": "turn_duration", "at": "2026-11-30T12:00:00+00:00"},
        )

    def test_claude_turn_duration_with_pending_background_agents_is_not_a_stop(self):
        session, foreign = str(UUID(int=1)), str(UUID(int=2))
        member = self.root / "plannotator-workstreams" / THREAD / "claude" / session
        member.mkdir(parents=True)
        log = member / f"{session}.jsonl"
        (member / "registration.json").write_text(json.dumps({"host": "claude", "session": session, "log": str(log)}))
        (member / "enabled").touch()
        author = {"kind": "agent", "host": "claude", "session": session}
        thread = {
            "thread_id": THREAD,
            "messages": [
                record("accept", "22:59", "Handoff: review accept Post verdict", author=author),
            ],
        }
        boundary = {
            "type": "system",
            "subtype": "turn_duration",
            "sessionId": session,
            "isSidechain": False,
            "timestamp": "2026-11-30T22:59:57.412Z",
        }
        pending = boundary | {"pendingBackgroundAgentCount": 1}
        metadata = boundary | {"subtype": "informational", "timestamp": "2026-11-30T23:07:43.199Z"}
        later = boundary | {"timestamp": "2026-11-30T23:13:36.529Z"}
        now = datetime(2026, 11, 30, 23, 14, tzinfo=UTC)

        def replay(*rows):
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            with patch("plannotator_workstreams.workstream_health.is_session_live", return_value=True):
                return health_snapshot(thread, now)["coordination"]

        for value in (1, 2, "1", False, -1, None):
            with self.subTest(pending=value):
                self.assertEqual(replay(boundary, pending | {"pendingBackgroundAgentCount": value}, metadata), [])
        self.assertEqual(replay(pending, metadata, boundary | {"timestamp": "2026-11-30T22:59:55Z"}), [])
        # The next idle parent boundary stands on its own. Child/foreign records cannot supersede it.
        for idle in (later, later | {"pendingBackgroundAgentCount": 0}):
            (owed,) = replay(pending, metadata, idle, pending | {"isSidechain": True}, pending | {"sessionId": foreign})
            self.assertEqual(owed["completion"], {"kind": "turn_duration", "at": "2026-11-30T23:13:36.529000+00:00"})

    def test_startup_observations_in_json(self):
        rows = [
            {
                "type": kind,
                "attempt_id": f"attempt-{host}",
                "host": host,
                "elapsed_seconds": 60,
                "evidence": {"receipt": f"/{host}.json", "registrations": []},
            }
            for host, kind in (("codex", "not_started"), ("claude", "silent_joiner"))
        ]
        rows.append(
            {
                "type": "launch_failed",
                "attempt_id": "attempt-agy",
                "host": "agy",
                "elapsed_seconds": 60,
                "evidence": {"dispatch_failure": {"returncode": 3}},
            }
        )
        with patch("plannotator_workstreams.workstream_health.startup_findings", return_value=rows):
            snapshot = health_snapshot({"thread_id": THREAD, "messages": []}, NOW)
        self.assertEqual(json.loads(json.dumps(snapshot))["coordination"], rows)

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

        claude_assistant = {
            "type": "assistant",
            "timestamp": "2026-11-30T15:05:00Z",
            "message": {"id": "assistant1", "usage": {"input_tokens": 12, "output_tokens": 7}},
        }
        register(
            "claude",
            1,
            [
                claude_assistant,
                claude_assistant | {"uuid": "mirrored-local-row"},
                {
                    "type": "assistant",
                    "isSidechain": True,
                    "message": {"id": "child", "usage": {"output_tokens": 9999}},
                },
            ],
        )
        register(
            "codex",
            2,
            [
                {
                    "type": "event_msg",
                    "timestamp": "2026-11-30T15:05:00Z",
                    "payload": {"type": "token_count", "info": {"total_token_usage": {"output_tokens": 23}}},
                },
                {
                    "type": "token_usage_record",
                    "timestamp": "2026-11-30T15:10:00Z",
                    "payload": {"thread_id": str(UUID(int=2)), "thread_token_usage": {"output_tokens": 37}},
                },
            ],
        )
        register("agy", 3)
        with patch("plannotator_workstreams.workstream_health.is_session_live", return_value=True):
            snapshot = health_snapshot({"thread_id": THREAD, "messages": []}, NOW)
        sessions = {row["host"]: row["native"] for row in snapshot["sessions"]}
        self.assertEqual(sessions["claude"]["tokens"], {"input_tokens": 12, "output_tokens": 7})
        self.assertEqual(sessions["codex"]["tokens"], {"output_tokens": 37})
        self.assertIsNone(sessions["agy"])


class ActiveIdleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        state = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        state.start()
        self.addCleanup(state.stop)
        self.roster = Path(temp.name) / "plannotator-workstreams" / THREAD
        launch = self.roster / "startup" / "first.json"
        launch.parent.mkdir(parents=True)
        self.launch = launch
        self.members = {}
        self.sessions = []
        self.boundary = {"kind": "injected idle witness", "at": "2026-11-30T12:15:00Z"}
        for number, host in enumerate(("agy", "claude", "codex"), 1):
            self.members[host] = {
                "cwd": temp.name,
                "resumed_session": None,
                "prior_sessions": [],
                "expects_hello": True,
            }
            self.sessions.append(
                {
                    "host": host,
                    "session": str(UUID(int=number)),
                    "project": temp.name,
                    "presence": "live",
                    "delivery_enabled": True,
                    "delivery_batch_pending": False,
                    "project_cursor_bytes_behind": 0,
                    "pending_children": [],
                    "native": {"idle_completion": self.boundary},
                }
            )
        self.receipt = {
            "attempt_id": launch.stem,
            "project": temp.name,
            "started_at": "2026-11-30T10:00:00Z",
            "hosts": self.members,
        }
        launch.write_text(json.dumps(self.receipt))
        self.codex = {"kind": "agent", "host": "codex", "session": self.sessions[2]["session"]}
        self.topic = record("topic", "12:00", "T1: Display policy — Need → EXPLORE", author=self.codex)
        self.messages = [self.topic]

    def snapshot(self):
        thread = {"thread_id": THREAD, "messages": self.messages}
        with (
            patch("plannotator_workstreams.workstream_health.runtime_and_usage", return_value=self.sessions),
            patch("plannotator_workstreams.workstream_health.startup_findings", return_value=[]),
        ):
            return health_snapshot(thread, NOW)

    def test_unanimous_idle_after_relevant_input_with_injected_witnesses(self):
        self.messages.append(record("quiet", "12:12", "Topic: msg_topic/T1\nIndependent piece", author=self.codex))
        result = self.snapshot()
        self.assertEqual(result["coordination"], [{"type": "all_idle", "source": "msg_topic"}])
        self.assertEqual(
            [(row["state"], row["source"]) for row in result["activity"]["hosts"]],
            [("idle", "msg_topic"), ("idle", "msg_topic"), ("idle", "msg_quiet")],
        )
        self.messages.append(
            record("wakeup", "12:35", "To: agy\nTopic: msg_topic/T1\nReview that piece", author=self.codex)
        )
        self.sessions[2]["native"] = {"idle_completion": self.boundary | {"at": "2026-11-30T12:36:00Z"}}
        result = self.snapshot()
        self.assertEqual(result["coordination"], [])
        agy, claude, codex = result["activity"]["hosts"]
        self.assertEqual(
            (agy["source"], agy["state"], claude["state"], codex["state"]), ("msg_wakeup", "unknown", "idle", "idle")
        )
        self.assertIn("no idle boundary after input", agy["reasons"])

    def test_only_witnessed_disabled_prior_roots_leave_current_coverage(self):
        current = self.sessions[2]
        previous = str(UUID(int=9))
        self.messages.insert(
            0,
            record("history", "11:00", "Earlier work.", author={"kind": "agent", "host": "codex", "session": previous}),
        )
        older = current | {"session": previous, "delivery_enabled": False}
        self.sessions.append(older)
        self.assertIn("ambiguous registration", self.snapshot()["activity"]["hosts"][2]["reasons"])
        self.members["codex"]["prior_sessions"] = [previous]
        self.launch.write_text(json.dumps(self.receipt))
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["idle"], "all_idle")
        self.assertEqual(activity["retired_sessions"], [("codex", previous)])
        self.sessions.pop()
        self.assertEqual(self.snapshot()["activity"]["idle"], "all_idle")
        self.sessions.append(older)
        self.receipt["dispatch_failure"] = {"returncode": 1}
        self.launch.write_text(json.dumps(self.receipt))
        self.assertIn("ambiguous registration", self.snapshot()["activity"]["hosts"][2]["reasons"])

    def test_pending_delivery_child_or_unconfirmed_host_never_shrinks_quorum(self):
        first = self.sessions[0]
        for replacement in (
            {"delivery_batch_pending": True},
            {"project_cursor_bytes_behind": 7},
            {"delivery_batch_pending": None},
            {"pending_children": ["designer"]},
            {"pending_children": None},
            {"presence": "offline"},
            {"presence": "unknown"},
            {"delivery_enabled": False},
            {"native": {"completion": self.boundary}},
            {"project": "/different"},
        ):
            with self.subTest(replacement=replacement):
                self.sessions[0] = first | replacement
                self.assertEqual(self.snapshot()["activity"]["idle"], "unknown")
        self.sessions[0] = first
        self.sessions.append(first | {"session": str(UUID(int=4))})
        self.assertEqual(self.snapshot()["activity"]["hosts"][0]["reasons"], ["ambiguous registration"])
        self.sessions.pop()
        self.sessions.remove(first)
        self.assertEqual(self.snapshot()["activity"]["hosts"][0]["reasons"], ["missing registration"])
        self.sessions.insert(0, first)
        self.members["agy"]["prior_sessions"].append(first["session"])
        self.launch.write_text(json.dumps(self.receipt))
        self.assertIn("launch registration unconfirmed", self.snapshot()["activity"]["hosts"][0]["reasons"])
        self.launch.unlink()
        result = self.snapshot()
        self.assertFalse(result["activity"]["roster_known"])
        self.assertEqual(result["coordination"], [])

    def test_only_enabled_push_watcher_faults_block_verified_idle(self):
        self.sessions[0].update(watcher="stale")
        self.sessions[1].update(watcher="session-managed")
        self.sessions[2].update(watcher="stopped")
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["idle"], "unknown")
        self.assertEqual(activity["hosts"][0]["reasons"], ["watcher stale"])
        self.assertNotIn("reasons", activity["hosts"][1])
        self.assertEqual(activity["hosts"][2]["reasons"], ["watcher stopped"])
        self.sessions[0].update(delivery_enabled=False)
        self.sessions[2].update(delivery_enabled=False)
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["hosts"][0]["reasons"], ["delivery paused"])
        self.assertEqual(activity["hosts"][2]["reasons"], ["delivery paused"])

    def test_codex_authorization_evidence_survives_unconfirmed_roster_and_delivery(self):
        self.launch.unlink()
        at = "2026-11-30T12:15:00+00:00"
        failure = {"kind": "unauthorized", "at": at}
        self.sessions[2].update(
            presence="offline",
            delivery_batch_pending=None,
            pending_children=None,
            native={"auth_failure": failure, "idle_completion": self.boundary, "progress_at": at},
        )
        activity = self.snapshot()["activity"]
        codex = activity["hosts"][2]
        self.assertFalse(activity["roster_known"])
        self.assertEqual(activity["idle"], "unknown")
        self.assertEqual(codex["auth_failures"], [failure | {"session": self.sessions[2]["session"]}])
        self.assertEqual(codex["progress_at"], at)
        self.assertEqual(codex["state"], "unknown")
        self.assertIn("native authorization failure", codex["reasons"])
        self.assertNotIn("completion", codex)

        self.sessions.append(self.sessions[2] | {"session": str(UUID(int=4)), "native": None})
        self.assertEqual(
            self.snapshot()["activity"]["hosts"][2]["auth_failures"],
            [failure | {"session": self.sessions[2]["session"]}],
        )
        self.sessions[-1]["native"] = {"auth_failure": failure}
        self.assertEqual(
            self.snapshot()["activity"]["hosts"][2]["auth_failures"],
            [failure | {"session": row["session"]} for row in self.sessions[2:]],
        )
        self.sessions.pop()

        self.sessions[2]["native"] = {"successful_turn_at": at}
        codex = self.snapshot()["activity"]["hosts"][2]
        self.assertEqual(codex["successful_turns"], {self.sessions[2]["session"]: at})
        self.assertNotIn("auth_failures", codex)
        self.assertEqual(codex["state"], "unknown")

    def test_stall_projection_exposes_person_wait_without_changing_agent_idle_gate(self):
        card = {"key": "q-test", "state": "open", "prompt": "Which option?"}
        post = record("ask", "12:05", "Topic: msg_topic/T1", author=self.codex)
        self.messages.append(post)
        thread = {"thread_id": THREAD, "messages": self.messages}
        for questions, waiting in (
            ([], False),
            ([card], True),
            ([card | {"state": "picked"}], True),
            ([card | {"state": "closed"}], False),
            ([card | {"state": "unknown"}], True),
            ([{"key": "a-action", "state": "open"}], False),
            ("malformed", True),
        ):
            with (
                self.subTest(questions=questions),
                patch("plannotator_workstreams.workstream_health.runtime_and_usage", return_value=self.sessions),
            ):
                post["questions"] = questions
                activity = stall_evidence(thread, NOW)
                self.assertEqual(activity["state"], "active")
                self.assertEqual(activity["idle"], "all_idle")
                self.assertIs(activity["person_wait"], waiting)

    def test_explicit_ask_reply_counts_as_input_for_its_addressed_watcher(self):
        claude = {"kind": "agent", "host": "claude", "session": self.sessions[1]["session"]}
        self.messages += [
            record("ask", "12:04", "To: claude\nAsks: claude (Review)", author=self.codex, thread_id=THREAD),
            record("response", "12:16", "To: agy\nClear.", author=claude, thread_id=THREAD, reply_to="msg_ask"),
        ]
        for host in self.sessions[:2]:
            host["native"] = {"idle_completion": self.boundary | {"at": "2026-11-30T12:17:00Z"}}
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["idle"], "all_idle")
        codex = next(row for row in activity["hosts"] if row["host"] == "codex")
        self.assertEqual(codex["source"], "msg_ask")

    def test_done_new_person_steering_and_wait_are_ordered(self):
        self.messages.append(record("done", "12:04", "**All finished**", author=self.codex))
        self.assertEqual(self.snapshot()["activity"]["state"], "settled")
        self.messages.append(record("person", "12:06", "Add a keyboard control.", author={"kind": "person"}))
        result = self.snapshot()
        self.assertEqual((result["activity"]["state"], result["activity"]["source"]), ("active", "msg_person"))
        self.assertEqual(result["coordination"], [])
        self.messages.append(
            record("ack", "12:10", "I’ll check the shortcut.", author=self.codex, reply_to="msg_person")
        )
        self.assertEqual(self.snapshot()["activity"]["idle"], "all_idle")
        self.messages.append(
            record(
                "ask",
                "12:11",
                "Which shortcut?",
                author=self.codex,
                questions=[{"key": "q-shortcut", "prompt": "Which shortcut?", "state": "picked"}],
            )
        )
        self.assertEqual(self.snapshot()["activity"]["state"], "waiting")
        self.assertEqual(self.snapshot()["coordination"], [])
        self.messages[-1]["questions"][0]["state"] = "sent"
        self.messages.append(record("accept", "12:12", "Handoff: review accept Test it", author=self.codex))
        self.assertEqual(self.snapshot()["activity"]["state"], "active")

    def test_documented_closeouts_exclude_examples_and_reopen_on_new_work(self):
        for body in ("> All finished.", "- All finished.", "    All finished.", "```text\nAll finished.\n```"):
            self.messages = [self.topic, record("example", "12:04", body, author=self.codex)]
            self.assertEqual(self.snapshot()["activity"]["state"], "active")
        self.messages += [
            record("decision", "12:04", "Resolves: msg_topic/T1\ndecision: Use a file", author=self.codex),
            record("close", "12:05", "Review complete.\n\n**All finished.**", author=self.codex),
        ]
        self.assertEqual(self.snapshot()["activity"]["state"], "settled")
        self.messages.append(
            record("reopen", "12:06", "Topic: msg_topic/T1\nreopened: assess keyboard usage", author=self.codex)
        )
        self.assertEqual(self.snapshot()["activity"]["source"], "msg_reopen")

    def test_person_steering_requires_later_exact_attributable_evidence(self):
        self.messages += [
            record("early", "12:01", "Applies: msg_person\nPrewritten", author=self.codex, reply_to="msg_person"),
            record("person", "12:02", "Use a different config.", author={"kind": "person"}),
            record("unknown", "12:03", "Applies: msg_person\nClaim", author={"kind": "agent"}, reply_to="msg_person"),
            record("unrelated", "12:04", "Applies: msg_person/q-policy\nDifferent scope", author=self.codex),
            record("closed", "12:05", "All finished.", author=self.codex),
        ]
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["source"], "msg_person")
        self.assertEqual(
            activity["blockers"], [{"reason": "person steering without a linked response", "source": "msg_person"}]
        )
        self.messages.append(record("applied", "12:06", "Applies: msg_person\nGoing ahead.", author=self.codex))
        for finish in (
            None,
            record(
                "unregistered",
                "12:07",
                "All finished.",
                author={"kind": "agent", "host": "codex", "session": str(UUID(int=99))},
            ),
        ):
            if finish is not None:
                self.messages.append(finish)
            activity = self.snapshot()["activity"]
            self.assertEqual(
                (activity["state"], activity["source"], activity["blockers"]), ("active", "msg_person", [])
            )
        self.messages.append(record("verified", "12:08", "All finished.", author=self.codex))
        activity = self.snapshot()["activity"]
        self.assertEqual((activity["state"], activity["source"], activity["blockers"]), ("settled", "msg_verified", []))
        self.messages.insert(2, record("other", "12:02", "Check the logs too.", author={"kind": "person"}))
        activity = self.snapshot()["activity"]
        self.assertEqual((activity["state"], activity["source"]), ("active", "msg_other"))
        self.assertEqual(
            activity["blockers"], [{"reason": "person steering without a linked response", "source": "msg_other"}]
        )

    def test_registered_exact_applies_can_settle_steering_in_its_closeout(self):
        self.messages = [
            record("person", "12:02", "Use a different config.", author={"kind": "person"}),
            record("verified", "12:03", "Applies: msg_person\nAll finished.", author=self.codex),
        ]
        activity = self.snapshot()["activity"]
        self.assertEqual((activity["state"], activity["source"], activity["blockers"]), ("settled", "msg_verified", []))

    def test_person_root_default_replies_do_not_clear_steering(self):
        self.messages.insert(0, record("health", "11:59", "Investigate the file.", author={"kind": "person"}))
        self.messages.append(record("general", "12:01", "General conversation", author=self.codex, reply_to=THREAD))
        self.assertEqual(self.snapshot()["activity"]["blockers"][0]["source"], THREAD)
        self.messages.append(record("applied", "12:02", f"Applies: {THREAD}\nWill do.", author=self.codex))
        self.assertEqual(self.snapshot()["activity"]["blockers"], [])

    def test_reserved_stall_envelope_cannot_become_person_steering(self):
        self.messages.append(
            record(
                "nudge",
                "12:06",
                team.stall_body("codex", "msg_topic"),
                author={"kind": "person"},
                idempotency_key=f"{team.STALL_KEY_PREFIX}{THREAD}/msg_topic/codex/{self.codex['session']}",
                reply_to=THREAD,
            )
        )
        activity = self.snapshot()["activity"]
        self.assertEqual(activity["source"], "msg_topic")
        self.assertEqual(activity["blockers"], [])

    def test_older_shipment_does_not_settle_a_new_answer_attached_to_the_same_topic(self):
        self.messages = [
            record("topic", "12:01", "T1: Fix menu — Need → FIX", author=self.codex),
            record("ship", "12:02", "Implements: msg_topic/T1\nShipped: Menu fixed.", author=self.codex),
            record(
                "ask",
                "12:03",
                "Topic: msg_topic/T1\nImprove the shortcut?",
                author=self.codex,
                questions=[
                    {
                        "key": "q-choice",
                        "state": "sent",
                        "prompt": "Improve the shortcut?",
                        "sent_reply_id": "msg_person",
                    }
                ],
            ),
            record("person", "12:04", "Yes, please.", author={"kind": "person"}, reply_to="msg_ask"),
        ]
        result = self.snapshot()
        self.assertEqual((result["activity"]["state"], result["activity"]["source"]), ("active", "msg_person"))
        self.assertEqual(result["coordination"], [])

    def test_latest_ask_and_work_after_done(self):
        self.messages.append(record("done", "12:03", "All finished.", author=self.codex))
        self.messages.append(record("new", "12:04", "T1: New fix — Need → FIX", author=self.codex))
        self.messages.append(record("ask", "12:05", "Asks: claude (Inspect logs)", author=self.codex))
        result = self.snapshot()
        self.assertEqual((result["activity"]["state"], result["activity"]["source"]), ("active", "msg_new"))
        self.assertEqual(result["coordination"], [])
        self.messages.append(
            record(
                "reply",
                "12:06",
                "Inspected.",
                author={"kind": "agent", "host": "claude", "session": self.sessions[1]["session"]},
                reply_to="msg_ask",
            )
        )
        self.assertEqual(self.snapshot()["activity"]["idle"], "all_idle")
        self.messages.append(record("ship", "12:07", "Implements: msg_new/T1\nShipped: Fix.", author=self.codex))
        self.assertEqual(self.snapshot()["activity"]["state"], "settled")
        self.assertEqual(self.snapshot()["coordination"], [])

    def test_ask_requires_exact_later_evidence_from_requested_host(self):
        agy = {"kind": "agent", "session": self.sessions[0]["session"]}
        claude = {"kind": "agent", "host": "claude", "session": self.sessions[1]["session"]}
        self.messages.extend(
            [
                record("early", "12:04", "Applies: msg_ask\nEarly response.", author=agy, reply_to="msg_ask"),
                record("ask", "12:05", "Topic: msg_topic/T1\nAsks: agy (Review plans), claude (Review code)"),
                record("wrong", "12:06", "Applies: msg_ask\nWrong host.", author=self.codex, reply_to="msg_ask"),
                record("person", "12:06", "", author=agy | {"kind": "person"}, reply_to="msg_ask"),
                record("unresolved", "12:06", "Applies: msg_ask", author={"kind": "agent"}),
                record("topicReply", "12:06", "Topic: msg_topic/T1\nReview plans.", author=agy),
                record("sources", "12:06", "Sources: msg_ask\nReview plans.", author=agy),
                record("card", "12:06", "Applies: msg_ask/q-plan\nReviewed the question.", author=agy),
                record("lateMarker", "12:06", "Review plans.\nApplies: msg_ask", author=agy),
                record("quote", "12:06", "> Applies: msg_ask\nA quote.", author=agy),
                record("fence", "12:06", "```text\nApplies: msg_ask\n```", author=agy),
                record("partial", "12:06", "Applies: msg_askOther", author=agy),
            ]
        )
        result = self.snapshot()
        blockers = result["activity"]["blockers"]
        self.assertEqual([ask["host"] for ask in blockers if ask["source"] == "msg_ask"], ["agy", "claude"])
        self.assertEqual([ask["host"] for ask in result["follow_through"]], ["agy", "claude"])

        self.messages.append(
            record(
                "applied",
                "12:00",
                "To: codex\n**agy:** Topic: msg_topic/T1\nApplies: `msg_ask`, msg_other\nReviewed the plans.",
                author=agy,
                reply_to=THREAD,
            )
        )
        result = self.snapshot()
        blockers = result["activity"]["blockers"]
        self.assertEqual([ask["host"] for ask in blockers if ask["source"] == "msg_ask"], ["claude"])
        self.assertEqual([ask["host"] for ask in result["follow_through"]], ["claude"])
        self.messages.append(record("claude", "12:07", "Reviewed the code.", author=claude, reply_to="msg_ask"))
        self.assertEqual(self.snapshot()["follow_through"], [])

    def test_blank_and_unrecognized_asks_do_not_block_idle(self):
        for body in ("Asks: ", "Asks: ,  ", "Asks: unknown (Review plans)"):
            with self.subTest(body=body):
                self.messages.append(record("malformed", "12:05", body, author=self.codex))
                result = self.snapshot()
                self.assertEqual(result["follow_through"], [])
                self.assertEqual(result["activity"]["blockers"], [])
                self.assertEqual(result["activity"]["idle"], "all_idle")
                self.messages.pop()

    def test_thread_root_default_reply_does_not_answer_ask(self):
        agy = {"kind": "agent", "session": self.sessions[0]["session"]}
        self.messages.insert(0, record("health", "11:59", "Asks: agy (Review the plan)", thread_id=THREAD))
        self.messages.append(record("generic", "12:06", "General progress.", author=agy, reply_to=THREAD))
        self.assertEqual([ask["source"] for ask in self.snapshot()["follow_through"]], [THREAD])
        self.messages.append(
            record("applied", "12:07", f"Applies: {THREAD}\nReviewed the plan.", author=agy, reply_to=THREAD)
        )
        self.assertEqual(self.snapshot()["follow_through"], [])

    def test_real_claude_idle_requires_no_pending_children_and_complete_native_record(self):
        row = self.sessions[1]
        session = row["session"]
        member = self.roster / "claude" / session
        member.mkdir(parents=True)
        log, journal = member / "log.jsonl", member / "test-journal"
        journal.touch()
        (member / "registration.json").write_text(json.dumps(row | {"log": str(log), "journal": str(journal)}))
        (member / "enabled").touch()
        (member / "cursor.json").write_text(json.dumps({"offset": 0, "inode": journal.stat().st_ino}))
        self.receipt["hosts"] = {"claude": self.members["claude"]}
        self.launch.write_text(json.dumps(self.receipt))
        boundary = {
            "type": "system",
            "subtype": "turn_duration",
            "sessionId": session,
            "timestamp": self.boundary["at"],
            "isSidechain": False,
        }
        thread = {
            "thread_id": THREAD,
            "messages": [self.topic | {"author": {"kind": "agent", "host": "claude", "session": session}}],
        }
        with (
            patch("plannotator_workstreams.workstream_health.is_session_live", return_value=True),
            patch("plannotator_workstreams.workstream_health.startup_findings", return_value=[]),
        ):
            for pending, expected in ((1, "unknown"), (0, "all_idle")):
                log.write_text(json.dumps(boundary | {"pendingBackgroundAgentCount": pending}) + "\n")
                self.assertEqual(health_snapshot(thread, NOW)["activity"]["idle"], expected)
            (member / "handoffs").mkdir()
            (member / "handoffs" / "design.json").write_text(json.dumps({"child_id": "child"}))
            self.assertEqual(health_snapshot(thread, NOW)["activity"]["idle"], "unknown")
            (member / "handoffs" / "design.child.done").touch()
            self.assertEqual(health_snapshot(thread, NOW)["activity"]["idle"], "all_idle")
            with log.open("a") as stream:
                stream.write('{"type": "user"')
            self.assertEqual(health_snapshot(thread, NOW)["activity"]["idle"], "unknown")

    def test_only_unscoped_closeout_can_end_other_work(self):
        self.messages.extend(
            [
                record("fix", "12:01", "T1: Fix menu — Need → FIX", author=self.codex),
                record("ship", "12:02", "Implements: msg_fix/T1\nShipped: Menu.", author=self.codex),
            ]
        )
        for line in ("All finished for the menu.", "**All finished (menu).**"):
            with self.subTest(line=line):
                self.messages.append(record("close", "12:03", f"Topic: msg_fix/T1\n{line}", author=self.codex))
                activity = self.snapshot()["activity"]
                self.assertEqual((activity["state"], activity["source"]), ("active", "msg_topic"))
                self.messages.pop()
        self.messages.pop(0)
        self.messages.append(record("audit", "12:04", "Handoff: audit accept Verify the shipment", author=self.codex))
        self.messages.append(
            record("close", "12:05", "Topic: msg_fix/T1\n**All finished** for the menu.", author=self.codex)
        )
        self.assertEqual(self.snapshot()["activity"]["source"], "msg_audit")
        self.messages.append(record("done", "12:06", "Handoff: audit deliver\nVerified.", author=self.codex))
        self.assertEqual(self.snapshot()["activity"]["state"], "settled")

    def test_new_partial_and_adopted_replacement_after_shipment(self):
        self.messages.extend(
            [
                record("choose", "12:01", "Resolves: msg_topic/T1\ndecision: Use a file", author=self.codex),
                record("ship", "12:02", "Implements: msg_choose\nShipped: File.", author=self.codex),
                record("done", "12:03", "All finished.", author=self.codex),
            ]
        )
        for link in ("Implements: msg_choose", "Topic: msg_topic/T1"):
            self.messages.append(record("partial", "12:04", f"{link}\nPartial: Prepare the audit.", author=self.codex))
            activity = self.snapshot()["activity"]
            self.assertEqual((activity["state"], activity["source"]), ("active", "msg_partial"))
            self.messages.pop()
        self.messages.extend(
            [
                record("reopen", "12:04", "Topic: msg_topic/T1\nreopened: Need controls", author=self.codex),
                record(
                    "replace",
                    "12:05",
                    "Resolves: msg_topic/T1\nSupersedes: msg_choose\ndecision: Add a keyboard control",
                    author=self.codex,
                ),
            ]
        )
        activity = self.snapshot()["activity"]
        self.assertEqual((activity["state"], activity["source"]), ("active", "msg_replace"))
        self.messages.append(
            record("shipped", "12:06", "Implements: msg_replace\nShipped: Added controls.", author=self.codex)
        )
        self.assertEqual(self.snapshot()["activity"]["state"], "settled")

    def test_bad_question_records_leave_other_cards_and_the_health_report_available(self):
        real = {"key": "q-real", "state": "open", "prompt": "Which option?"}
        for bad in (
            {"key": "q-test"},
            {"state": "open"},
            None,
            "invalid",
            {"key": [], "state": "open"},
            real | {"kind": []},
            real | {"answered_in_reply": []},
            real | {"context": 3},
        ):
            with self.subTest(card=bad):
                self.messages = [
                    self.topic,
                    record("ask", "12:05", "Topic: msg_topic/T1", author=self.codex, questions=[real, bad]),
                ]
                result = self.snapshot()
                self.assertEqual(result["activity"]["state"], "waiting")
                self.assertIsNone(result["activity"].get("idle"))
                self.assertEqual(result["coordination"], [])
        self.messages[-1]["questions"] = {"key": "q-unknown"}
        activity = self.snapshot()["activity"]
        self.assertIn({"reason": "malformed native question", "source": "msg_ask"}, activity["blockers"])
        self.assertEqual(activity["idle"], "unknown")
        for unrecognized in (
            {"state": "open", "prompt": "Missing key"},
            {"key": "q-new", "state": "future", "prompt": "Unknown state"},
        ):
            with self.subTest(card=unrecognized):
                self.messages[-1]["questions"] = [unrecognized]
                result = self.snapshot()
                self.assertIn(
                    {"reason": "malformed native question", "source": "msg_ask"}, result["activity"]["blockers"]
                )
                self.assertEqual(result["activity"]["idle"], "unknown")
                self.assertFalse(result["coordination"])

    def test_all_reported_claude_pending_counts_gate_idle_only(self):
        sid = self.sessions[1]["session"]
        log = self.roster / "test.jsonl"
        boundary = {
            "type": "system",
            "subtype": "turn_duration",
            "sessionId": sid,
            "timestamp": self.boundary["at"],
            "isSidechain": False,
        }
        for value in (1, -1, None, False, "0", 0.0):
            log.write_text(json.dumps(boundary | {"pendingWorkflowCount": value}) + "\n")
            observation = native_observations(log, "claude", sid)
            self.assertEqual(observation["completion"]["kind"], "turn_duration")
            self.assertIsNone(observation["idle_completion"])
        good = boundary | {"pendingBackgroundAgentCount": 0, "pendingWorkflowCount": 0, "pendingOtherCount": 0}
        log.write_text(json.dumps(good) + "\n")
        observation = native_observations(log, "claude", sid)
        self.assertEqual(observation["idle_completion"], observation["completion"])
        with log.open("a") as stream:
            stream.write(json.dumps(good | {"type": "user"}) + "\n")
        self.assertIsNone(native_observations(log, "claude", sid)["idle_completion"])

    def test_bounded_native_observation_uses_agy_state_and_respects_deadline(self):
        sid = self.codex["session"]
        home = self.roster
        log = home / "brain" / sid / ".system_generated/logs/transcript.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({"type": "USER_INPUT", "created_at": self.boundary["at"]}) + "\n")
        db_path = home / "conversation_summaries.db"
        with closing(sqlite3.connect(db_path)) as db, db:
            db.executescript(
                """
                CREATE TABLE conversation_summaries(
                    conversation_id PRIMARY KEY, status, not_fully_idle, killed,
                    last_modified_time, last_user_input_time, parent_conversation_id
                );
                CREATE TABLE conversation_parents(conversation_id, parent_id);
                """
            )
            db.execute(
                "INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_RUNNING', 1, 0, ?, ?, '')",
                (sid, self.boundary["at"], self.boundary["at"]),
            )

        def observe():
            return native_observations(log, "agy", sid, NOW, deadline=monotonic() + 1)

        self.assertTrue(observe()["working"])
        self.assertEqual(observe()["progress_at"], "2026-11-30T12:15:00+00:00")
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_IDLE'")
        self.assertTrue(observe()["working"])
        self.assertIsNone(observe()["idle_completion"])
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("UPDATE conversation_summaries SET not_fully_idle=0")
        self.assertEqual(observe()["idle_completion"]["kind"], "CASCADE_RUN_STATUS_IDLE")
        self.assertEqual(native_observations(log, "agy", sid, NOW, deadline=monotonic() - 1), {})

    def test_step_done_and_root_completion_alone_never_witness_idle(self):
        log = self.roster / "test.jsonl"
        sid = self.codex["session"]
        cases = {
            "agy": [{"type": "PLANNER_RESPONSE", "status": "DONE", "timestamp": self.boundary["at"]}] * 43,
            "codex": [
                {"type": "session_meta", "payload": {"id": sid, "source": "cli"}},
                {"type": "event_msg", "timestamp": self.boundary["at"], "payload": {"type": "task_complete"}},
            ],
        }
        for host, rows in cases.items():
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            observation = native_observations(log, host, sid)
            self.assertIsNone(observation["idle_completion"])
            if host == "codex":
                self.assertEqual(observation["completion"]["kind"], "task_complete")
