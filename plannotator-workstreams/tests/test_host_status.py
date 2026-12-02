import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workspace import status_header
from workstream_projection import AppendBoundary, CardSnapshot, project


class HostStatusTests(unittest.TestCase):
    def test_live_paused_offline_and_native_idle_have_distinct_labels(self):
        observation = {
            "as_of": datetime(2026, 11, 30, 7, 30, 0, 123456, tzinfo=UTC).isoformat(),
            "state": "active",
            "idle": "unknown",
            "findings": [],
            "sessions": [
                {
                    "host": "codex",
                    "presence": "live",
                    "delivery_enabled": True,
                    "idle": "unknown",
                    "state_reason": "native turn unchecked",
                    "last_post": {"at": "2026-11-30T07:20:00Z"},
                },
                {
                    "host": "claude",
                    "presence": "live",
                    "delivery_enabled": False,
                    "idle": "unknown",
                    "state_reason": "native turn unchecked",
                    "last_post": {"at": "2026-11-30T07:29:59Z"},
                },
                {"host": "agy", "presence": "offline", "delivery_enabled": True, "idle": "unknown", "last_post": None},
            ],
        }
        projection = project([], CardSnapshot(AppendBoundary(0, None), {}), None)
        lines = status_header(projection, observation)
        self.assertEqual(
            lines[1:],
            (
                "codex · live · Inbox quiet 10m",
                "claude live/paused, quiet 1s · agy offline, no post",
            ),
        )
        observation["sessions"][0]["idle"] = "idle"
        observation["idle"] = "all_idle"
        lines = status_header(projection, observation)
        self.assertIn("all expected hosts idle", lines[1])
        self.assertEqual(lines[2], "codex · live · idle · Inbox quiet 10m")

        observation["sessions"].append(
            observation["sessions"][1] | {"presence": "offline", "delivery_enabled": True, "last_post": None}
        )
        compact = status_header(projection, observation)[-1]
        self.assertIn("claude (2) mixed presence/1 paused, quiet 1s", compact)
        self.assertIn("agy offline, no post", compact)
