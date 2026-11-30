import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from host_status import host_status


class HostStatusTests(unittest.TestCase):
    def test_live_paused_offline_and_exact_session_last_post(self):
        now = datetime(2026, 11, 30, 7, 30, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as root:
            roster = Path(root)
            for host, session, enabled in [("codex", "current", True), ("claude", "other", False),
                                           ("agy", "inactive", True)]:
                member = roster / host / session
                member.mkdir(parents=True)
                (member / "registration.json").write_text(json.dumps({"host": host, "session": session}))
                if enabled:
                    (member / "enabled").touch()
            messages = [
                {"author": {"kind": "agent", "session": "current"}, "created_at": "2026-11-30T07:20:00Z"},
                {"author": {"kind": "agent", "session": "old", "host": "codex"}, "created_at": "2026-11-30T07:29:00Z"},
                {"author": {"kind": "agent", "session": "other"}, "created_at": "2026-11-30T07:27:00+00:00"},
                {"author": {"kind": "person", "session": "inactive"}, "created_at": "2026-11-30T07:26:00Z"},
            ]
            with patch("host_status.team.roster_dir", return_value=roster), \
                 patch("host_status.is_session_live", side_effect=lambda reg: reg["session"] != "inactive"):
                status = host_status({"thread_id": "scratch", "messages": messages}, now)
            self.assertIn("codex live, 10m ago", status)
            self.assertIn("claude live, delivery paused, 3m ago", status)
            self.assertIn("agy offline, no post", status)
