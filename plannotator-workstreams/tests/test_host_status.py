import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from host_status import host_status
from team import decision_entries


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


    def test_last_topic_uses_exact_session_and_does_not_fall_back_after_settlement(self):
        def post(mid, session, body, minute):
            return {"id": mid, "author": {"kind": "agent", "session": session},
                    "created_at": f"2026-11-30T07:{minute:02}:00Z", "body": body}

        now = datetime(2026, 11, 30, 7, 30, tzinfo=timezone.utc)
        thread = {"thread_id": "scratch", "messages": [
            post("msg_one", "claude", "T1: One — Need → FIX", 21),
            post("msg_two", "claude", "T1: Two — Need → FIX", 22),
            post("msg_current", "codex", "Topic: msg_two/T1\n\nInvestigating", 23),
            post("msg_other", "old-codex", "Topic: msg_one/T1\n\nInvestigating", 24),
            post("msg_fyi", "codex", "Unlinked FYI", 25),
        ]}
        with tempfile.TemporaryDirectory() as root:
            roster = Path(root)
            member = roster / "codex" / "codex"
            member.mkdir(parents=True)
            (member / "registration.json").write_text(json.dumps({"host": "codex", "session": "codex"}))
            (member / "enabled").touch()
            with patch("host_status.team.roster_dir", return_value=roster), \
                 patch("host_status.is_session_live", return_value=True):
                self.assertIn("codex live, 5m ago · last topic #1",
                              host_status(thread, now, entries=list(reversed(decision_entries(thread)))))
                thread["messages"].append(post("msg_dangling", "codex", "Topic: msg_missing/T1\n\nNew work", 26))
                self.assertNotIn("last topic", host_status(thread, now, entries=decision_entries(thread)))
                thread["messages"].pop()
                thread["messages"].append(post("msg_ship", "claude", "Implements: msg_two/T1\nShipped: Done", 26))
                self.assertNotIn("last topic", host_status(thread, now, entries=decision_entries(thread)))
