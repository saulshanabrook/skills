import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from plannotator_workstreams.workstream_health import native_observations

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
        self.assertEqual(result["idle_completion"], {"kind": "CASCADE_RUN_STATUS_IDLE", "at": AT, "progress_at": LATER})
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
            {"kind": "CASCADE_RUN_STATUS_IDLE", "at": "2026-11-30T12:00:00.431030+00:00", "progress_at": LATER},
        )

    def test_agy_refuses_a_stale_summary_or_wrong_registration(self):
        self.agy_tree()
        self.assertIsNone(native_observations(self.log, "agy", "other", NOW)["idle_completion"])
        self.log.write_text(json.dumps({"type": "USER_INPUT", "created_at": LATER}) + "\n")
        self.assertIsNone(native_observations(self.log, "agy", "root", NOW)["idle_completion"])

    def test_full_agy_scan_checks_every_linked_descendant_in_a_large_tree(self):
        db = self.agy_tree()
        db.executemany(
            "INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_IDLE', 0, 0, ?, ?, 'root')",
            [(f"child-{index}", LATER, AT) for index in range(82)],
        )
        observed = native_observations(self.log, "agy", "root", NOW)
        self.assertEqual(
            observed["idle_completion"], {"kind": "CASCADE_RUN_STATUS_IDLE", "at": AT, "progress_at": LATER}
        )
        bounded = native_observations(self.log, "agy", "root", NOW, deadline=monotonic() + 2)
        self.assertIsNone(bounded.get("idle_completion"))

        db.execute(
            "UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_RUNNING', not_fully_idle=1 "
            "WHERE conversation_id='child-0'"
        )
        self.assertIsNone(native_observations(self.log, "agy", "root", NOW)["idle_completion"])

    def test_agy_root_activity_can_lag_same_turn_records_but_not_new_input(self):
        db = self.agy_tree()
        db.executemany(
            "INSERT INTO conversation_summaries VALUES (?, 'CASCADE_RUN_STATUS_IDLE', 0, 0, ?, ?, 'root')",
            [(f"child-{index}", LATER, AT) for index in range(82)],
        )
        for status in ("CASCADE_RUN_STATUS_RUNNING", "CASCADE_RUN_STATUS_IDLE"):
            with self.subTest(status=status):
                db.execute(
                    "UPDATE conversation_summaries SET status=?, not_fully_idle=1 WHERE conversation_id='root'",
                    (status,),
                )
                rows = [
                    {"type": "USER_INPUT", "created_at": AT},
                    {"type": "PLANNER_RESPONSE", "created_at": "2026-11-30T12:01:00Z"},
                    {"type": "GENERIC", "status": "DONE", "created_at": LATER},
                ]
                self.log.write_text("".join(json.dumps(row) + "\n" for row in rows))
                for options in ({}, {"deadline": monotonic() + 1}):
                    observed = native_observations(self.log, "agy", "root", NOW, **options)
                    self.assertTrue(observed["working"])
                    self.assertIsNone(observed["idle_completion"])
                    self.assertEqual(observed["progress_at"], LATER)
                # A fresh modification time does not tie the active row to the new input.
                db.execute(
                    "UPDATE conversation_summaries SET last_modified_time=? WHERE conversation_id='root'", (LATER,)
                )
                rows.append({"type": "USER_INPUT", "created_at": LATER})
                self.log.write_text("".join(json.dumps(row) + "\n" for row in rows))
                observed = native_observations(self.log, "agy", "root", NOW)
                self.assertFalse(observed.get("working"))
                self.assertIsNone(observed["idle_completion"])
                self.assertEqual(observed["progress_at"], LATER)

    def rollout(self, sid, parent=None, *, event="task_complete", when=AT, **payload):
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
                    **payload,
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
                self.assertEqual(obs["idle_completion"], stop | {"progress_at": LATER} if sid == "unrelated" else None)
                queue.execute("DELETE FROM queued_items")
        self.rollout("root", event="turn_aborted")
        obs = native_observations(self.log, "codex", "root", NOW)
        self.assertIsNone(obs["completion"])
        self.assertEqual(obs["idle_completion"], {"kind": "turn_aborted", "at": AT, "progress_at": LATER})
        state.execute("DELETE FROM threads WHERE id='grandchild'")
        self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])

    def test_codex_ignores_late_child_completion_on_an_observed_older_turn(self):
        state, _ = self.codex_tree()
        child = "019acdfd-67c0-7dd0-b101-43eff438fcec"
        state.execute("INSERT INTO threads VALUES (?, ?)", (child, str(self.rollout(child, "root", when=LATER))))
        state.execute("INSERT INTO thread_spawn_edges VALUES ('root', ?, 'open')", (child,))
        end = {
            "type": "event_msg",
            "timestamp": LATER,
            "payload": {"type": "task_complete", "thread_id": "root", "turn_id": "newer-turn"},
        }
        base = self.log.read_text() + json.dumps(end) + "\n"
        late = {
            "type": "event_msg",
            "timestamp": "2026-11-30T12:08:00+00:00",
            "payload": {
                "type": "item_completed",
                "thread_id": "root",
                "turn_id": "root-turn",
                "item": {
                    "type": "SubAgentActivity",
                    "kind": "completed",
                    "id": "child-activity",
                    "agent_thread_id": child,
                    "agent_path": "/root/child",
                    "model": None,
                    "reasoning_effort": None,
                },
                "started_at_ms": 1796040000000,
                "completed_at_ms": 1796040480000,
            },
        }
        self.log.write_text(base + json.dumps(late) + "\n")
        observed = native_observations(self.log, "codex", "root", NOW)
        boundary = {"kind": "task_complete", "at": LATER}
        self.assertEqual(observed["idle_completion"], boundary | {"progress_at": late["timestamp"]})
        self.assertEqual(observed["completion"], boundary)

        state.execute("DELETE FROM thread_spawn_edges WHERE child_thread_id=?", (child,))
        observed = native_observations(self.log, "codex", "root", NOW)
        self.assertIsNone(observed["idle_completion"])
        self.assertIsNone(observed["completion"])
        state.execute("INSERT INTO thread_spawn_edges VALUES ('root', ?, 'open')", (child,))

        started = {
            "type": "event_msg",
            "timestamp": "2026-11-30T12:10:00+00:00",
            "payload": {"type": "task_started", "thread_id": "root", "turn_id": "next-turn"},
        }
        with self.log.open("a") as stream:
            stream.write(json.dumps(started) + "\n")
        self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])

        for changed in ({"turn_id": "unobserved-turn"}, {"completed_at_ms": True}):
            with self.subTest(changed=changed):
                self.log.write_text(base + json.dumps(late | {"payload": late["payload"] | changed}) + "\n")
                self.assertIsNone(native_observations(self.log, "codex", "root", NOW)["idle_completion"])

    def test_full_codex_scan_checks_every_open_edge_in_a_large_tree(self):
        state, _ = self.codex_tree()
        for index in range(100):
            sid = f"child-{index}"
            state.execute("INSERT INTO threads VALUES (?, ?)", (sid, str(self.rollout(sid, "root", when=LATER))))
            state.execute("INSERT INTO thread_spawn_edges VALUES ('root', ?, 'open')", (sid,))
        observed = native_observations(self.log, "codex", "root", NOW)
        self.assertEqual(observed["idle_completion"], {"kind": "task_complete", "at": AT, "progress_at": LATER})
        bounded = native_observations(self.log, "codex", "root", NOW, deadline=monotonic() + 2)
        self.assertIsNone(bounded["idle_completion"])

        # The traversal's stack reaches this child after the other 99.
        self.rollout("child-0", "root", event="task_started", when=LATER)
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
            good.replace(AT, "2026-11-30Z12:00:00Z"),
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

    def test_codex_root_authorization_failure_is_independent_of_idle_coverage(self):
        state, queue = self.codex_tree()
        self.rollout("root", when=LATER, error={"codex_error_info": "unauthorized", "message": "Private detail"})
        for database in (None, state, queue):
            with self.subTest(database=database):
                if database is not None:
                    database.execute("BEGIN EXCLUSIVE")
                observed = native_observations(self.log, "codex", "root", NOW)
                self.assertEqual(observed["auth_failure"], {"kind": "unauthorized", "at": LATER})
                self.assertEqual(observed["progress_at"], LATER)
                self.assertIsNone(observed["completion"])
                self.assertIsNone(observed["idle_completion"])
                if database is not None:
                    database.rollback()

    def test_codex_authorization_failure_clears_on_a_new_successful_root_turn(self):
        self.log = self.rollout("root", error={"codex_error_info": "unauthorized"})
        initial = self.log.read_text()
        base = {"type": "event_msg", "timestamp": LATER}
        for payload in (
            {"type": "task_started", "turn_id": "retry"},
            {"type": "task_complete", "turn_id": "retry", "error": {}},
            {"type": "task_complete", "turn_id": "root-turn"},
            {"type": "turn_aborted", "turn_id": "retry"},
            {"type": "token_count"},
        ):
            with self.subTest(payload=payload):
                self.log.write_text(initial + json.dumps(base | {"payload": payload}) + "\n")
                observed = native_observations(self.log, "codex", "root", NOW)
                self.assertEqual(observed["auth_failure"]["at"], AT)
                self.assertNotIn("successful_turn_at", observed)
                self.assertIsNone(observed["idle_completion"])
                self.assertEqual(observed["progress_at"], AT if payload["type"] == "token_count" else LATER)
        success = base | {"payload": {"type": "task_complete", "turn_id": "retry", "error": None}}
        self.log.write_text(initial + json.dumps(success) + "\n")
        observed = native_observations(self.log, "codex", "root", NOW)
        self.assertNotIn("auth_failure", observed)
        self.assertEqual(observed["successful_turn_at"], LATER)
        self.assertIsNone(observed["idle_completion"])

    def test_codex_requires_the_exact_error_on_the_registered_root_turn(self):
        state, _ = self.codex_tree()
        self.rollout("child", "root", when=LATER, error={"codex_error_info": "unauthorized"})
        observed = native_observations(self.log, "codex", "root", NOW)
        self.assertNotIn("auth_failure", observed)
        self.assertEqual(observed["idle_completion"]["progress_at"], LATER)
        self.assertEqual(observed["progress_at"], LATER)
        state.execute("DELETE FROM threads WHERE id='child'")
        error = {"codex_error_info": "unauthorized"}
        for message in (
            {"error": {"message": "401 unauthorized"}},
            {"error": {"codex_error_info": ""}},
            {"error": {"codex_error_info": "transport"}},
            {"error": error, "thread_id": "foreign"},
            {"error": error, "root_turn_id": "different-root"},
            {"error": error, "turn_id": ""},
            {"error": error, "type": "item_completed"},
        ):
            with self.subTest(message=message):
                self.rollout("root", **message)
                self.assertNotIn("auth_failure", native_observations(self.log, "codex", "root", NOW))
        impostor = self.rollout("foreign", error=error, root_turn_id="foreign-turn")
        self.assertNotIn("auth_failure", native_observations(impostor, "codex", "root", NOW))
