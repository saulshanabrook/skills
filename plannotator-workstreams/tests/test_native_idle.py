import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workstream_health import native_observations

AT = "2026-11-30T12:00:00+00:00"
LATER = "2026-11-30T12:05:00+00:00"
NOW = datetime(2026, 11, 30, 13, tzinfo=UTC)


class NativeIdleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def database(self, name, schema):
        db = sqlite3.connect(self.home / name, isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(schema)
        return db

    def agy_tree(self):
        self.log = self.home / "brain/root/.system_generated/logs/transcript.jsonl"
        self.log.parent.mkdir(parents=True)
        self.log.write_text(json.dumps({"type": "USER_INPUT", "created_at": AT}) + "\n")
        db = self.database(
            "conversation_summaries.db",
            """
            CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, status, not_fully_idle,
                killed, last_modified_time, last_user_input_time, parent_conversation_id);
            CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id);
            INSERT INTO conversation_parents VALUES ('child','root');
        """,
        )
        db.executemany(
            "INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_IDLE', 0, 0, ?, ?, ?)",
            [
                (sid, when, AT, parent)
                for sid, parent, when in [("root", "", AT), ("child", "", LATER), ("grandchild", "child", LATER)]
            ],
        )
        return db

    def test_agy_checks_both_link_sources_and_keeps_the_roots_own_time(self):
        db = self.agy_tree()
        result = native_observations(self.log, "agy", "root", NOW)
        self.assertEqual(result["idle_completion"], {"kind": "CASCADE_RUN_STATUS_IDLE", "at": AT})
        self.assertIsNone(result["completion"])
        original = sqlite3.connect(":memory:")
        self.addCleanup(original.close)
        db.backup(original)
        for mutation in [
            "UPDATE conversation_summaries SET status='RUNNING' WHERE conversation_id='grandchild'",
            "UPDATE conversation_summaries SET not_fully_idle=1 WHERE conversation_id='child'",
            "UPDATE conversation_summaries SET killed=1 WHERE conversation_id='grandchild'",
            "UPDATE conversation_summaries SET last_modified_time=NULL WHERE conversation_id='root'",
            "UPDATE conversation_summaries SET last_modified_time='2999-01-01T00:00:00Z' WHERE conversation_id='child'",
            "UPDATE conversation_summaries SET last_user_input_time='2026-11-30T12:01:00Z' "
            "WHERE conversation_id='root'",
            "UPDATE conversation_summaries SET parent_conversation_id='other' WHERE conversation_id='child'",
            "DELETE FROM conversation_summaries WHERE conversation_id='child'",
            "INSERT INTO conversation_parents VALUES ('root','grandchild')",
            "DROP TABLE conversation_parents",
        ]:
            with self.subTest(mutation=mutation):
                db.execute(mutation)
                self.assertIsNone(native_observations(self.log, "agy", "root", NOW)["idle_completion"])
                original.backup(db)

    def test_agy_refuses_duplicate_summary_rows(self):
        db = self.agy_tree()
        db.executescript("""
            ALTER TABLE conversation_summaries RENAME TO original;
            CREATE TABLE conversation_summaries AS SELECT * FROM original;
            UPDATE original SET status='CASCADE_RUN_STATUS_RUNNING' WHERE conversation_id='root';
            INSERT INTO conversation_summaries SELECT * FROM original WHERE conversation_id='root';
        """)
        self.assertIsNone(native_observations(self.log, "agy", "root", NOW)["idle_completion"])

    def test_agy_accepts_native_five_digit_fractions(self):
        db = self.agy_tree()
        db.execute(
            "UPDATE conversation_summaries SET last_modified_time=? WHERE conversation_id='root'",
            ("2026-11-30 12:00:00.43103+00:00",),
        )
        self.assertEqual(
            native_observations(self.log, "agy", "root", NOW)["idle_completion"],
            {"kind": "CASCADE_RUN_STATUS_IDLE", "at": "2026-11-30T12:00:00.431030+00:00"},
        )

    def test_agy_refuses_a_stale_summary_or_wrong_registration(self):
        self.agy_tree()
        self.assertIsNone(native_observations(self.log, "agy", "other", NOW)["idle_completion"])
        self.log.write_text(json.dumps({"type": "USER_INPUT", "created_at": LATER}) + "\n")
        self.assertIsNone(native_observations(self.log, "agy", "root", NOW)["idle_completion"])

    def rollout(self, sid, parent=None, *, event="task_complete", when=AT):
        path = self.home / "sessions/2026/11/30" / f"rollout-test-{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {"id": sid, "source": "cli", "thread_source": "user"}
        if parent:
            meta.update(
                source={"subagent": {"thread_spawn": {"parent_thread_id": parent}}},
                thread_source="subagent",
                parent_thread_id=parent,
            )
        rows = [
            {"type": "session_meta", "payload": meta},
            {
                "type": "event_msg",
                "timestamp": when,
                "payload": {
                    "type": event,
                    "turn_id": sid + "-turn",
                    "root_turn_id": "root-turn",
                },
            },
        ]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path

    def codex_tree(self):
        state = self.database(
            "state_5.sqlite",
            """
            CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT);
            CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT PRIMARY KEY, status TEXT);
            INSERT INTO thread_spawn_edges VALUES ('root', 'child', 'open'), ('child', 'grandchild', 'closed');
        """,
        )
        queue = self.database("queue_1.sqlite", "CREATE TABLE queued_items (thread_id TEXT)")
        self.log = self.rollout("root")
        for sid, path in [
            ("root", self.log),
            ("child", self.rollout("child", "root", when=LATER)),
            ("grandchild", self.rollout("grandchild", "child", event="turn_aborted", when=LATER)),
        ]:
            state.execute("INSERT INTO threads VALUES (?, ?)", (sid, str(path)))
        return state, queue

    def test_codex_verifies_open_and_closed_descendants_and_each_queue(self):
        state, queue = self.codex_tree()
        for sid in ("unrelated", "root", "child", "grandchild"):
            with self.subTest(sid=sid):
                queue.execute("INSERT INTO queued_items VALUES (?)", (sid,))
                obs = native_observations(self.log, "codex", "root", NOW)
                stop = {"kind": "task_complete", "at": AT}
                self.assertEqual(obs["completion"], stop)
                self.assertEqual(obs["idle_completion"], stop if sid == "unrelated" else None)
                queue.execute("DELETE FROM queued_items")
        self.rollout("root", event="turn_aborted")
        obs = native_observations(self.log, "codex", "root", NOW)
        self.assertIsNone(obs["completion"])
        self.assertEqual(obs["idle_completion"], {"kind": "turn_aborted", "at": AT})
        state.execute("DELETE FROM threads WHERE id='grandchild'")
        self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])

    def test_codex_rejects_mismatched_or_inconclusive_rollouts(self):
        state, _ = self.codex_tree()
        child = self.rollout("grandchild", "child")
        good = child.read_text()
        for bad in [
            good.replace('"id": "grandchild"', '"id": "foreign"'),
            good.replace('"parent_thread_id": "child"', '"parent_thread_id": "root"'),
            good.replace("task_complete", "task_started"),
            good.replace(AT, "2999-01-01T00:00:00Z"),
            good.replace("grandchild-turn", ""),
            good + "{",
            good + json.dumps({"type": "response_item", "timestamp": LATER, "payload": {}}) + "\n",
            good
            + json.dumps({"type": "event_msg", "timestamp": LATER, "payload": {"type": "future_native_event"}})
            + "\n",
        ]:
            with self.subTest(bad=bad):
                child.write_text(bad)
                self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])
        child.write_text(good)
        state.execute("UPDATE threads SET rollout_path=? WHERE id='root'", (str(child),))
        self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])

    def test_codex_locked_or_absent_databases_preserve_root_completion(self):
        state, queue = self.codex_tree()
        for db in (state, queue):
            db.execute("BEGIN EXCLUSIVE")
            obs = native_observations(self.log, "codex", "root", NOW)
            self.assertIsNone(obs["idle_completion"])
            self.assertEqual(obs["completion"]["at"], AT)
            db.rollback()
        for name in ("queue_1.sqlite", "state_5.sqlite"):
            path = self.home / name
            saved = path.rename(self.home / (name + ".saved"))
            self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])
            self.assertFalse(path.exists())
            saved.rename(path)
