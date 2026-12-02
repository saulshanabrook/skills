from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from native_session import launch_directory


class NativeSessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cwd = self.root / "checkout"
        self.cwd.mkdir()
        self.session = str(uuid4())
        self.other = str(uuid4())

    def log_registration(self, host, rows):
        log = self.root / f"{self.session}.jsonl"
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return {"host": host, "session": self.session, "log": str(log)}

    def test_codex_uses_the_registered_sessions_header(self):
        registration = self.log_registration(
            "codex",
            [
                {"type": "session_meta", "payload": {"id": self.other, "cwd": "/other"}},
                {"type": "session_meta", "payload": {"id": self.session, "cwd": str(self.cwd)}},
                {"type": "turn_context", "payload": {"cwd": "/later"}},
            ],
        )
        self.assertEqual(launch_directory(registration), self.cwd)
        self.assertIsNone(launch_directory(registration | {"session": str(uuid4())}))

    def test_claude_uses_the_first_main_record_with_a_matching_session(self):
        registration = self.log_registration(
            "claude",
            [
                {"sessionId": self.session, "type": "mode"},
                {"sessionId": self.other, "isSidechain": False, "cwd": "/other"},
                {"sessionId": self.session, "isSidechain": True, "cwd": "/sidechain"},
                {"sessionId": self.session, "isSidechain": False, "cwd": str(self.cwd)},
                {"sessionId": self.session, "isSidechain": False, "cwd": "/later"},
            ],
        )
        self.assertEqual(launch_directory(registration), self.cwd)

    def test_transcript_search_stops_at_the_prefix_budget(self):
        registration = self.log_registration("claude", [])
        row = {"sessionId": self.session, "isSidechain": False, "cwd": str(self.cwd)}
        log = Path(registration["log"])
        log.write_text(json.dumps({"message": "x" * (1024 * 1024)}) + "\n" + json.dumps(row) + "\n")
        self.assertIsNone(launch_directory(registration))
        log.write_text(json.dumps(row))
        self.assertIsNone(launch_directory(registration))

    def test_antigravity_reads_the_exact_native_database_and_preserves_symlinks(self):
        data = self.root / "Antigravity # data"
        data.mkdir()
        log = data / "brain" / self.session / ".system_generated/logs/transcript.jsonl"
        alias = self.root / "logical # checkout"
        alias.symlink_to(self.cwd)
        registration = {"host": "agy", "session": self.session, "log": str(log)}
        with closing(sqlite3.connect(data / "conversation_summaries.db")) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, workspace_uris TEXT)")
            conn.executemany(
                "INSERT INTO conversation_summaries VALUES (?, ?)",
                [
                    (self.other, json.dumps(["file:///other"])),
                    (self.session, json.dumps([alias.as_uri()])),
                ],
            )
            conn.commit()
            self.assertEqual(launch_directory(registration), alias)
            for uris in ([alias.as_uri(), self.cwd.as_uri()], ["file://elsewhere/checkout"]):
                conn.execute(
                    "UPDATE conversation_summaries SET workspace_uris=? WHERE conversation_id=?",
                    (json.dumps(uris), self.session),
                )
                conn.commit()
                self.assertIsNone(launch_directory(registration))
