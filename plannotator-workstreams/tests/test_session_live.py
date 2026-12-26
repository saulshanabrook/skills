import fcntl
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from plannotator_workstreams.session_live import is_session_live


class SessionLiveTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.session = str(uuid4())
        environment = patch.dict(
            os.environ,
            {
                "CODEX_HOME": str(self.root / "env-codex"),
                "CLAUDE_CONFIG_DIR": str(self.root / "env-claude"),
                "ANTIGRAVITY_APP_DATA_DIR": str(self.root / "env-agy"),
            },
        )
        environment.start()
        self.addCleanup(environment.stop)

    def registration(self, host, log):
        return {"host": host, "session": self.session, "log": str(log)}

    def test_held_native_lock_and_unlocked_marker_for_both_hosts(self):
        for host, directory, relative_log, lock_directory in (
            ("codex", "custom-codex", f"sessions/2026/11/28/rollout-{self.session}.jsonl", "thread-writer-locks"),
            ("agy", "custom-agy", f"brain/{self.session}/.system_generated/logs/transcript.jsonl", "presence"),
        ):
            with self.subTest(host=host):
                root = self.root / directory
                registration = self.registration(host, root / relative_log)
                marker = root / lock_directory / f"{self.session}.lock"
                self.assertFalse(is_session_live(registration))
                marker.parent.mkdir(parents=True)
                with marker.open("wb") as stream:
                    fcntl.flock(stream, fcntl.LOCK_EX)
                    self.assertTrue(is_session_live(registration))
                    self.assertFalse(is_session_live(registration | {"session": str(uuid4())}))
                self.assertFalse(is_session_live(registration))

    def test_uses_host_home_for_nonstandard_log(self):
        root = Path(os.environ["ANTIGRAVITY_APP_DATA_DIR"])
        marker = root / "presence" / f"{self.session}.lock"
        marker.parent.mkdir(parents=True)
        with marker.open("wb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            registration = self.registration("agy", self.root / "custom.jsonl")
            self.assertTrue(is_session_live(registration))

    def test_dsh_uses_current_mounted_sessions_and_ignores_exited_owners(self):
        with patch.dict(os.environ, HOME=str(self.root)):
            registration = self.registration("dsh", self.root / "session.v4.jsonl.zstd")
            self.assertFalse(is_session_live(registration))
            ledger = self.root / ".dsh-tui/session-mounts.json"
            ledger.parent.mkdir()
            owner = {"pid": os.getpid(), "startedAt": 1234, "sessionIds": ["other", self.session]}
            ledger.write_text(json.dumps({"version": 1, "owners": [owner]}))
            self.assertTrue(is_session_live(registration))
            self.assertFalse(is_session_live(registration | {"session": "stale"}))
            with patch.object(os, "kill", side_effect=ProcessLookupError):
                self.assertFalse(is_session_live(registration))

    def test_claude_needs_matching_native_session_and_process_start(self):
        root = self.root / "custom-claude"
        registration = self.registration("claude", root / "projects" / "checkout" / f"{self.session}.jsonl")
        marker = root / "sessions" / "123.json"
        marker.parent.mkdir(parents=True)
        start = "Sat Nov 28 23:50:00 2026"
        contents = {
            "pid": 123,
            "sessionId": self.session,
            "kind": "interactive",
            "pidDomain": "darwin",
            "procStart": start,
        }
        marker.write_text(json.dumps(contents), encoding="utf-8")
        command = ["/bin/ps", "-ww", "-p", "123", "-o", "lstart=", "-o", "comm="]
        with patch(
            "plannotator_workstreams.session_live.subprocess.run",
            return_value=subprocess.CompletedProcess(
                command, 0, stdout=f"{start}    /Custom Root/bin/claude\n", stderr=""
            ),
        ) as ps:
            self.assertTrue(is_session_live(registration))
            self.assertEqual(ps.call_args.args[0], command)
            self.assertEqual(ps.call_args.kwargs["env"]["TZ"], "UTC")
            ps.return_value.stdout = "Sat Nov 28 23:51:00 2026    /Custom Root/bin/claude\n"
            self.assertFalse(is_session_live(registration))
            ps.return_value.stdout = f"{start}    /Custom Root/bin/other\n"
            self.assertFalse(is_session_live(registration))
            ps.return_value = subprocess.CompletedProcess(command, 1, stdout="", stderr="")
            self.assertFalse(is_session_live(registration))
            ps.reset_mock()
            marker.write_text(json.dumps(contents | {"sessionId": str(uuid4())}), encoding="utf-8")
            self.assertFalse(is_session_live(registration))
            ps.assert_not_called()
