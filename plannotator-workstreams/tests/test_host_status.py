from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workspace import status_header
from team import DecisionEntries


class HostStatusTests(unittest.TestCase):
    def test_live_paused_offline_and_native_idle_have_distinct_labels(self):
        observation = {
            "as_of": datetime(2026, 11, 30, 7, 30, 0, 123456, tzinfo=timezone.utc).isoformat(),
            "state": "active",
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
        entries = DecisionEntries([], [])
        lines = status_header(entries, observation)
        self.assertEqual(
            lines[1:],
            (
                "codex · live · unknown (native turn unchecked) · Inbox quiet 10m",
                "claude · live · unknown (native turn unchecked) · delivery paused · Inbox quiet 1s",
                "agy · offline · no matched Inbox post",
            ),
        )
        observation["sessions"][0]["idle"] = "idle"
        self.assertEqual(status_header(entries, observation)[1], "codex · live · idle · Inbox quiet 10m")
