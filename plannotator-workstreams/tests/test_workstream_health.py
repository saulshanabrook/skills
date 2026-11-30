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
from workstream_health import health_snapshot, health_sections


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
