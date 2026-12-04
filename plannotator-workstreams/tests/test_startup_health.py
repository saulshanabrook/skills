import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from plannotator_workstreams import team
from plannotator_workstreams.startup_health import HELLO, startup_findings
from plannotator_workstreams.team import roster_dir

STARTED = datetime(2026, 11, 30, 16, tzinfo=UTC)
NOW = STARTED + timedelta(seconds=53)


class StartupHealthTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, XDG_STATE_HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.thread = {"thread_id": "msg_health", "messages": []}
        self.roster = roster_dir(self.thread["thread_id"])

    def attempt(self, at=STARTED, *, resumed=None, expects=True, prior=(), **metadata):
        key = str(uuid4())
        path = self.roster / "startup" / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "attempt_id": key,
                    "started_at": at.isoformat(),
                    "project": str(self.root),
                    "hosts": {
                        "claude": {
                            "cwd": str(self.root),
                            "resumed_session": resumed,
                            "expects_hello": expects,
                            "prior_sessions": list(prior),
                        }
                    },
                    **metadata,
                }
            )
        )
        return path

    def register(self, sid, at, **metadata):
        path = self.roster / "claude" / sid / "registration.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "host": "claude",
                    "session": sid,
                    "thread": self.thread["thread_id"],
                    "project": str(self.root),
                    **metadata,
                }
            )
        )
        os.utime(path, (at.timestamp(), at.timestamp()))
        return path

    def post(self, sid, *, body=HELLO, at=NOW, kind="agent", **author):
        self.thread["messages"].append(
            {"body": body, "created_at": at.isoformat(), "author": {"kind": kind, "session": sid, **author}}
        )

    def test_latest_attempt_ignores_prior_registration_and_hello(self):
        self.assertEqual(startup_findings(self.thread, NOW), [])
        old_session = str(uuid4())
        self.attempt(at=STARTED - timedelta(hours=1))
        old_stamp = STARTED - timedelta(minutes=15)
        self.register(old_session, old_stamp)
        self.post(old_session, at=old_stamp)
        self.assertEqual(startup_findings(self.thread, NOW), [])

        receipt = self.attempt(prior=[old_session])
        self.register(old_session, NOW)
        self.post(old_session)
        self.assertEqual(
            startup_findings(self.thread, NOW),
            [
                {
                    "type": "not_started",
                    "host": "claude",
                    "attempt_id": receipt.stem,
                    "started_at": STARTED.isoformat(),
                    "cwd": str(self.root),
                    "resumed_session": None,
                    "elapsed_seconds": 53,
                    "evidence": {"receipt": str(receipt), "registrations": []},
                }
            ],
        )

    def test_hello_requires_a_current_native_agent_and_a_separate_message(self):
        self.attempt()
        sid, other = str(uuid4()), str(uuid4())
        registration = self.register(sid, STARTED + timedelta(seconds=1))
        self.post(sid, at=STARTED - timedelta(seconds=1))
        self.post(sid, kind="person")
        self.post(sid, host="codex")
        self.post(other, host="claude")
        self.post(sid, body=f"{HELLO}\nI triaged the task.")
        self.post(sid, body=f"> {HELLO}")
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual((pending["type"], pending["elapsed_seconds"]), ("silent_joiner", 53))
        self.assertEqual(pending["evidence"]["registrations"], [{"session": sid, "path": str(registration)}])

        self.post(sid, body=f"To: all\n**claude:**\n\n{HELLO}", host="claude-code")
        self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_cli_hello_and_mixed_case_display_label_require_native_identity(self):
        self.attempt()
        sid = str(uuid4())
        self.register(sid, NOW)
        thread = self.thread["thread_id"]
        argv = ["workstream-thread", "post", thread, "--host", "claude", "--session", sid, "--key", "hello"]
        receipt = json.dumps({"thread_id": thread, "message_id": "msg_hello"})
        with (
            patch.object(sys, "argv", argv),
            patch.object(sys, "stdin", io.StringIO(f"To: all\n**Claude:** {HELLO}")),
            patch("plannotator_workstreams.team.subprocess.run", return_value=Mock(stdout=receipt)) as send,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            team.main()
        self.assertIn(f"claude-code:{sid}", send.call_args.args[0])
        posted = json.loads(send.call_args.kwargs["input"])["body"]
        self.assertEqual(posted, f"To: all\n\n{HELLO}")
        for body in (posted, f"To: all\n**Claude:** {HELLO}"):
            with self.subTest(body=body):
                self.thread["messages"].clear()
                self.post(sid, host="codex", body=body)
                self.post(str(uuid4()), host="claude", body=body)
                self.assertEqual(startup_findings(self.thread, NOW)[0]["type"], "silent_joiner")
                self.post(sid, host="claude", body=body)
                self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_known_session_matches_only_its_registration_in_the_expected_project(self):
        sid, other = str(uuid4()), str(uuid4())
        self.attempt(resumed=sid)
        self.register(other, NOW)
        self.post(other)
        self.register(sid, NOW, project="/different/project")
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual((pending["type"], pending["resumed_session"]), ("not_started", sid))

        self.register(sid, NOW)
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual(pending["type"], "silent_joiner")
        self.post(sid, body=f"**claude:** {HELLO}")
        self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_hello_without_host_metadata_requires_an_unambiguous_registered_session(self):
        self.attempt()
        sid = str(uuid4())
        self.register(sid, NOW)
        duplicate = self.roster / "codex" / sid / "registration.json"
        duplicate.parent.mkdir(parents=True)
        duplicate.write_text(
            json.dumps({"host": "codex", "session": sid, "thread": self.thread["thread_id"], "project": str(self.root)})
        )
        self.post(sid)
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual(pending["type"], "silent_joiner")
        self.post(sid, host="claude")
        self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_direct_resume_reports_no_missing_registration_or_hello(self):
        self.attempt(at=STARTED - timedelta(hours=1))
        self.attempt(resumed=str(uuid4()), expects=False)
        self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_failed_dispatch_remains_visible_until_a_current_hello(self):
        receipt = self.attempt(dispatch_failure={"returncode": 1})
        sid = str(uuid4())
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual(pending["type"], "launch_failed")
        self.assertEqual(
            pending["evidence"], {"dispatch_failure": {"returncode": 1}, "receipt": str(receipt), "registrations": []}
        )

        registration = self.register(sid, NOW)
        (pending,) = startup_findings(self.thread, NOW)
        self.assertEqual(pending["type"], "launch_failed")
        self.assertEqual(pending["evidence"]["registrations"], [{"session": sid, "path": str(registration)}])

        self.post(sid)
        self.assertEqual(startup_findings(self.thread, NOW), [])

    def test_failed_direct_resume_reports_the_dispatch(self):
        sid = str(uuid4())
        self.register(sid, STARTED - timedelta(minutes=1))
        self.attempt(resumed=sid, expects=False, prior=[sid], dispatch_failure={"errno": 13})
        (failed,) = startup_findings(self.thread, NOW)
        self.assertEqual((failed["type"], failed["resumed_session"]), ("launch_failed", sid))
        self.assertEqual(failed["evidence"]["dispatch_failure"], {"errno": 13})


if __name__ == "__main__":
    unittest.main()
