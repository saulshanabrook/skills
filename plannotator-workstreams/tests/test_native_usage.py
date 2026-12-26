import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from plannotator_workstreams import native_usage as usage
from plannotator_workstreams.routing_compliance import TABLE_PIN, classify_route

NOW = datetime(2026, 12, 1, 15, tzinfo=UTC)
AT = "2026-12-01T12:00:00Z"
LATER = "2026-12-01T13:00:00Z"
CUTOFF = datetime.fromisoformat("2026-12-01T12:30:00+00:00")
ROOT, CHILD, GRANDCHILD = (str(UUID(int=n)) for n in (1, 2, 3))


class NativeUsageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.thread = {"thread_id": "msg_Test", "messages": []}
        self.roster = self.home / "plannotator-workstreams" / self.thread["thread_id"]
        p = patch.object(usage.team, "roster_dir", return_value=self.roster)
        p.start()
        self.addCleanup(p.stop)

    def register(self, host, path, sid=ROOT):
        dest = self.roster / host / sid / "registration.json"
        dest.parent.mkdir(parents=True)
        dest.write_text(
            json.dumps({"host": host, "session": sid, "log": str(path), "thread": self.thread["thread_id"]})
        )
        os.utime(dest, (0, 0))
        return dest

    def log(self, path, *rows):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path

    def snapshot(self, **opts):
        result = usage.usage_snapshot(self.thread, as_of=NOW, **opts)
        self.assertNotIn("PRIVATE", json.dumps(result))
        return result

    def test_claude_dedup_tree_cost_and_historical_nodes(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        agent = "a012345678"
        self.register("claude", root)
        msg = {
            "type": "assistant",
            "sessionId": ROOT,
            "timestamp": AT,
            "isSidechain": False,
            "effort": "high",
            "message": {
                "id": "m",
                "model": "claude-fable-5-2",
                "usage": {"input_tokens": 10, "output_tokens": 2},
                "content": "PRIVATE",
            },
        }
        child = dict(
            msg,
            agentId=agent,
            isSidechain=True,
            timestamp=LATER,
            message=dict(msg["message"], id="child", usage={"input_tokens": 8, "output_tokens": 1}),
        )
        self.log(
            root,
            msg,
            dict(msg, message=dict(msg["message"], usage={"output_tokens": 3})),
            child,
            {
                "type": "system",
                "subtype": "api_error",
                "sessionId": ROOT,
                "timestamp": AT,
                "error": {"message": "PRIVATE"},
            },
            {"type": "cost-state", "sessionId": ROOT, "totalCostUSD": 2.25, "hasUnknownModelCost": False},
        )
        self.log(root.parent / ROOT / "subagents" / ("agent-" + agent + ".jsonl"), child, child)
        result = self.snapshot()
        self.assertEqual(result["totals"]["tokens"]["claude"], {"input_tokens": 18, "output_tokens": 4})
        self.assertEqual(result["totals"]["cost_usd"], 2.25)
        parent, kid = result["nodes"]
        self.assertEqual(kid["parent_id"], parent["id"])
        self.assertEqual(parent["errors"], {"api_error": 1})
        self.assertEqual(kid["metered_records"], 1)
        self.assertEqual(parent["settings"], {"model": "claude-fable-5-2", "effort": "high"})
        old = self.snapshot(until=CUTOFF)
        self.assertEqual(len(old["nodes"]), 1)
        self.assertEqual(old["totals"]["tokens"]["claude"], parent["tokens"])
        self.assertIsNone(old["totals"]["reported_cost_usd"])

    def test_claude_same_family_alias_and_version_report_the_explicit_request(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", root)
        self.log(root, {"type": "system", "sessionId": ROOT, "timestamp": AT})
        agent = "a012345678"
        path = root.parent / ROOT / "subagents" / f"agent-{agent}.jsonl"
        version = "claude-opus-5-5"
        request = {
            "type": "assistant",
            "sessionId": ROOT,
            "agentId": agent,
            "isSidechain": True,
            "timestamp": AT,
            "requestedModel": version,
            "requestedEffort": "high",
            "effort": "high",
            "message": {"id": "child", "model": version, "usage": {"input_tokens": 5, "output_tokens": 2}},
        }
        self.log(path, request)
        path.with_suffix(".meta.json").write_text(json.dumps({"model": "opus", "effort": "high"}))
        child = self.snapshot()["nodes"][1]
        self.assertEqual(child["requested_settings"], {"model": version, "effort": "high"})
        self.assertEqual(child["settings"], {"model": version, "effort": "high"})
        self.assertEqual(classify_route("claude", "Deep", child, table_pin=TABLE_PIN)["verdict"], "primary")

        for observed in ("claude-opus-5-6", "claude-opus-5-6-20261221", "claude-opus-5-6 PRIVATE"):
            with self.subTest(observed=observed):
                self.log(
                    path, request | {"requestedModel": "opus", "message": dict(request["message"], model=observed)}
                )
                child = self.snapshot()["nodes"][1]
                if "PRIVATE" in observed:
                    self.assertNotIn("model", child["settings"])
                    self.assertNotIn("PRIVATE", json.dumps(child))
                else:
                    self.assertEqual(child["settings"]["model"], observed)
                    self.assertEqual(classify_route("claude", "Deep", child, table_pin=TABLE_PIN)["verdict"], "primary")

        for other_model, effort, model, ambiguous in (
            ("opus", "high", version, False),
            ("sonnet", "high", None, True),
            ("claude-opus-4-8", "high", None, True),
            ("opus", "medium", version, True),
        ):
            with self.subTest(other_model=other_model, effort=effort):
                self.log(path, request, request | {"requestedModel": other_model, "requestedEffort": effort})
                child = self.snapshot(until=CUTOFF)["nodes"][1]
                self.assertEqual(child["requested_settings"]["model"], model)
                self.assertEqual(child["requested_settings"].get("ambiguous", False), ambiguous)
                self.assertEqual(child["settings"]["model"], version)
                verdict = "unknown" if ambiguous else "primary"
                self.assertEqual(classify_route("claude", "Deep", child, table_pin=TABLE_PIN)["verdict"], verdict)

        self.log(path, request | {"message": {"id": "child", "usage": {"input_tokens": 5, "output_tokens": 2}}})
        child = self.snapshot()["nodes"][1]
        self.assertEqual(child["requested_settings"]["model"], version)
        self.assertNotIn("model", child["settings"])
        self.assertEqual(classify_route("claude", "Deep", child, table_pin=TABLE_PIN)["verdict"], "unknown")

    def test_claude_completion_is_parent_scoped_and_independent_of_request_totals(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", root)
        agent = "a012345678"
        msg = {
            "type": "assistant",
            "sessionId": ROOT,
            "timestamp": AT,
            "message": {"id": "root-request", "usage": {"input_tokens": 3, "output_tokens": 1}},
        }
        child = dict(msg, agentId=agent, isSidechain=True, message=dict(msg["message"], id="child-request"))
        self.log(root.parent / ROOT / "subagents" / ("agent-" + agent + ".jsonl"), child)

        def notification(count, when=LATER, **changes):
            text = (
                f"<task-notification><task-id>{agent}</task-id><status>completed</status>"
                "<result>PRIVATE <usage><subagent_tokens>9999</subagent_tokens></usage></result>"
                f"<usage><subagent_tokens>{count}</subagent_tokens><tool_uses>5</tool_uses>"
                "<duration_ms>1200</duration_ms></usage></task-notification>"
            )
            return {
                "type": "user",
                "sessionId": ROOT,
                "timestamp": when,
                "isSidechain": False,
                "origin": {"kind": "task-notification", "producer": "session-task"},
                "message": {"role": "user", "content": text},
            } | changes

        notice = notification(42)
        self.log(
            root,
            msg,
            notification(99, AT, origin=None),
            notice,
            notice,
            notification(500, NOW.isoformat()),
            notification(100, AT, sessionId=CHILD),
        )
        self.assertIsNone(self.snapshot(until=CUTOFF)["nodes"][1]["subagent_tokens"])
        snapshot = self.snapshot(after=CUTOFF, until=datetime.fromisoformat(LATER))
        kid = snapshot["nodes"][1]
        self.assertEqual(kid["subagent_tokens"], 42)
        self.assertEqual(
            kid["subagent_tokens_source"],
            {"node_id": f"claude:{ROOT}", "line": 3, "at": datetime.fromisoformat(LATER).isoformat()},
        )
        self.assertIsNone(self.snapshot()["nodes"][1]["subagent_tokens"])
        self.log(root, msg, notice)
        totals = self.snapshot()["totals"]
        self.assertEqual(totals["tokens"]["claude"], {"input_tokens": 6, "output_tokens": 2})
        self.assertEqual(
            totals["output_delegation"]["claude"],
            {
                "scope": "witnessed_native_inventory",
                "root_output_tokens": 1,
                "child_output_tokens": 1,
                "child_output_share": 0.5,
                "known_child_output_tokens": 1,
                "unmetered_children": 0,
                "total_children": 1,
                "child_output_share_min": 0.5,
            },
        )
        content = notice["message"]["content"]
        for invalid in (content + content, content.replace("<result>", "", 1)):
            with self.subTest(envelope="multiple" if invalid == content + content else "missing result opener"):
                self.log(root, msg, dict(notice, message=dict(notice["message"], content=invalid)))
                kid = self.snapshot()["nodes"][1]
                self.assertIsNone(kid["subagent_tokens"])
                self.assertIsNone(kid["subagent_tokens_source"])

    def test_agy_counts_dated_planner_lists_without_disclosing_tool_data(self):
        path = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", path)
        call = {"name": "PRIVATE_TOOL", "args": "PRIVATE_ARGUMENT"}
        row = {"type": "PLANNER_RESPONSE", "created_at": AT, "input_tokens": 2, "output_tokens": 1}
        first = dict(row, step_index=1, tool_calls=[call])
        revised = dict(first, tool_calls=[call, call])
        absent = dict(row, step_index=2)
        late = dict(row, step_index=3, created_at=LATER, tool_calls=[call])
        zero = dict(row, step_index=3, created_at=LATER, tool_calls=[])
        self.log(path, first, revised, absent, late)
        node = self.snapshot(until=CUTOFF)["nodes"][0]
        self.assertEqual(node["planner_tool_calls"], 2)
        self.assertEqual(node["planner_tool_calls_source"]["lines"], [2, 2])
        self.assertIsNone(node["errors"])
        self.log(path, first, revised, absent, zero)
        self.assertEqual(self.snapshot(after=CUTOFF)["nodes"][0]["planner_tool_calls"], 0)
        self.log(path, first, dict(revised, created_at=LATER))
        self.assertIsNone(self.snapshot(after=CUTOFF)["nodes"][0]["planner_tool_calls"])
        self.log(path, first, dict(revised, tool_calls={}))
        self.assertIsNone(self.snapshot()["nodes"][0]["planner_tool_calls"])
        for update in ({"tool_calls": [call, call]}, {}):
            with self.subTest(has_tool_calls="tool_calls" in update):
                undated = dict(row, step_index=1, created_at=None, **update)
                self.log(path, first, undated)
                node = self.snapshot()["nodes"][0]
                self.assertIsNone(node["planner_tool_calls"])
                self.assertIsNone(node["planner_tool_calls_source"])
        self.log(path, first, undated, dict(revised, created_at=LATER))
        self.assertEqual(self.snapshot()["nodes"][0]["planner_tool_calls"], 2)
        self.log(path, absent)
        self.assertIsNone(self.snapshot()["nodes"][0]["planner_tool_calls"])
        self.assertIsNone(self.snapshot()["nodes"][0]["compactions"])

    def test_agy_catalog_and_native_planner_models(self):
        path = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", path)
        row = dict(type="PLANNER_RESPONSE", created_at=AT, step_index=0, input_tokens=4, output_tokens=1)
        for model in (
            # agy 1.6.1 models
            "gemini-4-neon-high",
            "gemini-4-neon-xhigh",
            "gemini-4-neon-medium",
            "gemini-4-neon-low",
            "gemini-4-carbon-medium",
            "gemini-4-carbon-high",
            "gemini-4-carbon-low",
            "gemini-helium-high",
            "gemini-helium-xhigh",
            "gemini-helium-medium",
            "gemini-helium-low",
            "gemini-4-hydrogen-high",
            "gemini-4-hydrogen-xhigh",
            "gemini-4-hydrogen-medium",
            "gemini-4-hydrogen-low",
            "gemini-pro-orchestrator-neon",
            "gemini-pro-orchestrator",
            "claude-opus-5-5-low",
            "claude-opus-5-5-medium",
            "claude-opus-5-5-high",
            "claude-sonnet-5-5-low",
            "claude-sonnet-5-5-medium",
            "claude-sonnet-5-5-high",
            # Native tier resolutions
            "gemini-3.5-flash-lite",
            "gemini-4-hydrogen-tiered-high",
            "gemini-4-hydrogen-tiered-xhigh",
            "gemini-helium-tiered-xhigh",
        ):
            with self.subTest(model=model):
                self.log(path, dict(row, model=model))
                self.assertEqual(self.snapshot()["nodes"][0]["settings"], {"model": model})

    def test_agy_redacts_near_misses_and_mixed_models(self):
        path = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", path)
        row = dict(type="PLANNER_RESPONSE", created_at=AT, step_index=0, input_tokens=4, output_tokens=1)
        for model in (
            "gemini-4-carbon-xhigh",
            "gemini-4-helium-high",
            "gemini-5-hydrogen-low",
            "gemini-helium-tiered-high",
            "gemini-pro-orchestrator-carbon",
            "claude-opus-5-5-xhigh",
            "claude-sonnet-5-4-high",
            "PRIVATE gemini-helium-high",
            "gemini-helium-tiered-xhigh-PRIVATE",
            "gemini-helium-medium gemini-4-neon-high",
            "claude-sonnet-5-5-high\nPRIVATE",
        ):
            with self.subTest(model=model):
                self.log(path, dict(row, model=model))
                self.assertEqual(self.snapshot()["nodes"][0]["settings"], {})
        first = dict(row, model="gemini-helium-high")
        for second in ("gemini-helium-tiered-xhigh", "gemini-helium-PRIVATE"):
            self.log(path, first, dict(row, step_index=1, model=second))
            self.assertEqual(self.snapshot()["nodes"][0]["settings"], {})

    def test_agy_requested_tier_requires_dated_native_launch_with_exact_child_identity(self):
        root = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", root)
        row = {
            "type": "PLANNER_RESPONSE",
            "created_at": AT,
            "step_index": 0,
            "model": "gemini-4-neon-high",
            "input_tokens": 4,
            "output_tokens": 1,
        }
        self.log(root, row, dict(row, step_index=1, created_at=NOW.isoformat()))
        child = self.home / "brain" / CHILD / ".system_generated/logs/transcript.jsonl"
        self.log(child, row, dict(row, step_index=1, created_at=NOW.isoformat()))
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
            db.execute("INSERT INTO conversation_parents VALUES (?,?)", (CHILD, ROOT))
        observed = self.snapshot(after=CUTOFF)["nodes"][1]
        self.assertEqual(observed["settings"], {"model": "gemini-4-neon-high"})
        self.assertNotIn("tier", observed["requested_settings"])

        def varint(number):
            data = bytearray()
            while number >= 128:
                data.append((number & 127) | 128)
                number >>= 7
            data.append(number)
            return data

        def field(tag, value):
            if isinstance(value, int):
                return varint(tag * 8) + varint(value)
            return varint(tag * 8 + 2) + varint(len(value)) + value

        def launch(child_id, model, typed_model, *, args=None):
            if args is None:
                args = json.dumps({"Model": model, "Prompt": "PRIVATE"}).encode()
            request = field(2, b"invoke_subagent") + field(3, args)
            identity = field(2, field(1, child_id.encode()))
            detail = field(1, field(12, typed_model.encode())) + identity
            result = field(6, field(1, b"type.googleapis.com/exa.cortex.core.tools.InvokeSubagent") + field(2, detail))
            return field(5, field(4, request)) + field(140, field(2, result))

        db_path = self.home / "conversations" / f"{ROOT}.db"
        db_path.parent.mkdir()
        with closing(sqlite3.connect(db_path)) as db:
            db.executescript(
                "CREATE TABLE trajectory_meta(cascade_id);"
                "CREATE TABLE steps(step_type, step_format, metadata, step_payload, idx INTEGER);"
            )
            db.execute("INSERT INTO trajectory_meta VALUES (?)", (ROOT,))
            invoked = datetime.fromisoformat(LATER)
            seconds = field(1, int(invoked.timestamp()))
            metadata = field(1, seconds)
            entries = [(132, 0, metadata, launch(CHILD, "inherit", "inherit"))]
            # A response for a different child, in this correctly identified native
            # parent, supplies no setting for the child in the usage tree.
            entries.append((132, 0, metadata, launch(GRANDCHILD, "flash", "flash")))
            db.executemany("INSERT INTO steps VALUES (?,?,?,?,NULL)", entries)
            db.commit()
            parent, node = self.snapshot(after=CUTOFF)["nodes"]
            self.assertEqual(node["requested_settings"], {"model": None, "effort": None, "tier": "inherit"})
            self.assertEqual(
                classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings=parent["settings"])[
                    "verdict"
                ],
                "primary",
            )
            self.assertNotIn("tier", self.snapshot(until=CUTOFF)["nodes"][1]["requested_settings"])
            self.assertNotIn("tier", self.snapshot(after=invoked)["nodes"][1]["requested_settings"])
            db.execute("UPDATE steps SET metadata=?", (field(1, seconds + field(2, 1)),))
            db.commit()
            self.assertNotIn("tier", self.snapshot(until=invoked)["nodes"][1]["requested_settings"])
            self.assertEqual(self.snapshot(after=invoked)["nodes"][1]["requested_settings"]["tier"], "inherit")
            db.execute("UPDATE trajectory_meta SET cascade_id=?", (GRANDCHILD,))
            db.commit()
            self.assertNotIn("tier", self.snapshot(after=CUTOFF)["nodes"][1]["requested_settings"])
            db.execute("UPDATE trajectory_meta SET cascade_id=?", (ROOT,))
            db.execute("UPDATE steps SET step_payload=?", (launch(CHILD, "inherit", "pro"),))
            db.commit()
            self.assertNotIn("tier", self.snapshot(after=CUTOFF)["nodes"][1]["requested_settings"])
            db.executemany("INSERT INTO steps VALUES (?,?,?,?,NULL)", entries)
            db.commit()
            self.assertTrue(self.snapshot(after=CUTOFF)["nodes"][1]["requested_settings"]["ambiguous"])
            db.execute(
                "UPDATE steps SET step_payload=? WHERE step_payload=?",
                (launch(CHILD, "inherit", "inherit", args=b"PRIVATE malformed"), launch(CHILD, "inherit", "pro")),
            )
            db.commit()
            self.assertTrue(self.snapshot(after=CUTOFF)["nodes"][1]["requested_settings"]["ambiguous"])

            # A session changes models. The typed launch belongs to a single
            # planner generation, even when several tool steps follow it.
            def native_metadata(index, generation, cascade=ROOT):
                origin = field(1, b"trajectory") + field(2, index) + field(3, generation) + field(4, cascade.encode())
                return metadata + field(20, origin)

            db.execute("DELETE FROM steps")
            db.execute("INSERT INTO steps VALUES (15,0,?,?,10)", (native_metadata(10, 3), b""))
            db.execute("INSERT INTO steps VALUES (15,0,?,?,20)", (native_metadata(20, 4), b""))
            db.execute("INSERT INTO steps VALUES (132,0,?,?,13)", (native_metadata(13, 3), entries[0][3]))
            db.commit()
            planner = dict(row, created_at=LATER, step_index=10, tool_calls=[{"name": "invoke_subagent"}])
            later = dict(planner, step_index=20, model="gemini-4-neon-xhigh")
            self.log(root, planner, later)
            parent, node = self.snapshot(after=CUTOFF)["nodes"]
            self.assertEqual(parent["settings"], {})
            self.assertEqual(node["launch_parent_model"], "gemini-4-neon-high")
            self.assertEqual(
                classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings={})["verdict"], "primary"
            )
            for index, origin, model in (
                (13, native_metadata(13, 4), None),  # points to a later planner
                (13, native_metadata(13, 3, CHILD), None),  # foreign cascade
                (13, native_metadata(13, 7), None),  # no matching generation
                (21, native_metadata(21, 4), "gemini-4-neon-xhigh"),
                (5, native_metadata(23, 3), None),  # contradictory SQL and native launch indices
            ):
                db.execute("UPDATE steps SET idx=?, metadata=? WHERE step_type=132", (index, origin))
                db.commit()
                node = self.snapshot(after=CUTOFF)["nodes"][1]
                with self.subTest(index=index):
                    self.assertEqual(node.get("launch_parent_model"), model)
                    self.assertEqual(
                        classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings={})["verdict"],
                        "unknown",
                    )
            db.execute("UPDATE steps SET idx=23, metadata=? WHERE step_type=132", (native_metadata(23, 3),))
            db.execute("UPDATE steps SET metadata=? WHERE idx=20", (native_metadata(20, 3),))
            db.commit()
            for model in (later["model"], None):
                with self.subTest(second_model=model):
                    self.log(root, planner, dict(later, model=model))
                    parent, node = self.snapshot(after=CUTOFF)["nodes"]
                    self.assertEqual(parent["settings"], {})
                    self.assertNotIn("launch_parent_model", node)
                    self.assertEqual(
                        classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings={})["verdict"],
                        "unknown",
                    )

    def test_stale_report_and_overlapping_claude_request(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", root)
        agent = "a1111111"
        message = {
            "type": "assistant",
            "timestamp": AT,
            "sessionId": ROOT,
            "message": {"id": "mirrored", "usage": {"input_tokens": 7, "output_tokens": 2}},
        }
        self.log(
            root, {"type": "cost-state", "sessionId": ROOT, "totalCostUSD": 0, "hasUnknownModelCost": False}, message
        )
        self.log(
            root.parent / ROOT / "subagents" / ("agent-" + agent + ".jsonl"),
            dict(message, agentId=agent, isSidechain=True),
        )
        result = self.snapshot()
        self.assertEqual(result["totals"]["reported_cost_usd"], 0)
        self.assertIsNone(result["totals"]["cost_usd"])
        self.assertIsNone(result["totals"]["tokens"]["claude"])
        breakdown = result["totals"]["output_delegation"]["claude"]
        self.assertTrue(all(value is None for key, value in breakdown.items() if key != "scope"))
        for node in result["nodes"]:
            self.assertIn("overlapping_request_ids", node["reasons"])
            self.assertIsNone(node["tokens"])

    def test_codex_thread_identity_and_snapshot_only_counters(self):
        root = self.home / "sessions/2026/12/01" / ("rollout-" + ROOT + ".jsonl")
        child = root.with_name("rollout-" + CHILD + ".jsonl")
        self.register("codex", root)
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.executescript(
                "CREATE TABLE threads(id, rollout_path, tokens_used);"
                "CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);"
            )
            db.executemany("INSERT INTO threads VALUES (?,?,9999)", [(ROOT, str(root)), (CHILD, str(child))])
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, CHILD))

        def record(sid, number, at=AT):
            return {
                "type": "token_usage_record",
                "timestamp": at,
                "payload": {"thread_id": sid, "thread_token_usage": {"input_tokens": number, "output_tokens": 0}},
            }

        self.log(
            root,
            {"type": "session_meta", "timestamp": AT, "payload": {"id": ROOT, "source": "cli"}},
            record(ROOT, 9),
            record(CHILD, 1000),
            record(ROOT, 12, LATER),
        )
        child_started = "2026-12-01T12:45:00Z"
        self.log(
            child,
            {
                "type": "session_meta",
                "timestamp": child_started,
                "payload": {
                    "id": CHILD,
                    "source": {
                        "subagent": {
                            "thread_spawn": {
                                "parent_thread_id": ROOT,
                                "private_hint": {"body": "PRIVATE_SOURCE_SENTINEL"},
                            }
                        }
                    },
                },
            },
            record(CHILD, 0, child_started),
            record(CHILD, 4, LATER),
        )
        self.assertEqual(self.snapshot()["totals"]["tokens"]["codex"], {"input_tokens": 16, "output_tokens": 0})
        old = self.snapshot(until=CUTOFF)
        self.assertEqual(len(old["nodes"]), 1)
        self.assertEqual(old["nodes"][0]["tokens"], {"input_tokens": 9, "output_tokens": 0})
        journal = self.home / "messages.jsonl"
        with journal.open("w") as handle:
            thread = self.thread["thread_id"]
            for seq, (mid, when) in enumerate(
                ((thread, AT), ("msg_cutoff", CUTOFF.isoformat()), ("msg_later", LATER)), 1
            ):
                post = {"id": mid, "thread_id": thread, "created_at": when, "author": {"kind": "person"}}
                print(json.dumps({"seq": seq, "kind": "message", "record": post}), file=handle)
        argv = ["workstream-thread", "usage", thread, "--journal", str(journal), "--child", CHILD]
        for mode in ("--json", "--ready"):
            with (
                self.subTest(mode=mode),
                patch.object(sys, "argv", [*argv, "--after", "msg_cutoff", "--until", "msg_later", mode]),
                redirect_stdout(io.StringIO()) as out,
            ):
                usage.team.main()
            if mode == "--json":
                selected = json.loads(out.getvalue())
                self.assertEqual(selected["selection"]["scope"], "selected_native_child")
                self.assertEqual(selected["selection"]["native_id"], f"codex:{CHILD}")
                self.assertNotIn("totals", selected)
                self.assertEqual(selected["inventory_scope"], "dated_evidence_from_current_inventory")
                self.assertEqual(selected["interval"]["after"], CUTOFF.isoformat())
                self.assertEqual(selected["observed_through"], datetime.fromisoformat(LATER).isoformat())
                (row,) = selected["nodes"]
                self.assertEqual(row["tokens"], {"input_tokens": 4, "output_tokens": 0})
            else:
                self.assertIn(f"1/1 selected child metered · codex:{CHILD} input_tokens=4", out.getvalue())
        with (
            patch.object(sys, "argv", [*argv, "--until", "msg_cutoff", "--json"]),
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            usage.team.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertIn("outside the selected thread or observation bounds", err.getvalue())
        self.log(
            child,
            {"type": "session_meta", "timestamp": LATER, "payload": {"id": CHILD, "source": "cli"}},
            record(CHILD, 4, LATER),
        )
        damaged = self.snapshot()
        self.assertIsNone(damaged["totals"]["tokens"]["codex"])
        self.assertEqual(damaged["nodes"][1]["reasons"], ["unreadable_native_log"])

    def test_claude_child_cli_uses_dated_usage_bounds(self):
        root = self.home / "projects/proj" / f"{ROOT}.jsonl"
        agent = "a012345678"
        self.register("claude", root)
        row = {
            "type": "assistant",
            "sessionId": ROOT,
            "timestamp": AT,
            "message": {"id": "root", "usage": {"input_tokens": 10, "output_tokens": 2}},
        }
        self.log(root, row)
        child = dict(row, agentId=agent, isSidechain=True, timestamp=LATER)
        self.log(
            root.parent / ROOT / "subagents" / f"agent-{agent}.jsonl",
            dict(child, message={"id": "child", "usage": {"input_tokens": 8, "output_tokens": 1}}),
            dict(child, timestamp="2026-12-01T14:00:00Z", message={"id": "future", "usage": {"output_tokens": 9}}),
        )
        journal = self.home / "messages.jsonl"
        thread = self.thread["thread_id"]
        with journal.open("w") as handle:
            for seq, (mid, when) in enumerate(
                ((thread, AT), ("msg_cutoff", CUTOFF.isoformat()), ("msg_later", LATER)), 1
            ):
                post = {"id": mid, "thread_id": thread, "created_at": when, "author": {"kind": "person"}}
                print(json.dumps({"seq": seq, "kind": "message", "record": post}), file=handle)
        argv = [
            sys.executable,
            "-B",
            "-m",
            "plannotator_workstreams.team",
            "usage",
            thread,
            "--journal",
            str(journal),
            "--child",
            agent,
            "--json",
        ]
        env = os.environ | {"XDG_STATE_HOME": str(self.home)}
        selected = subprocess.run(
            [*argv, "--after", "msg_cutoff", "--until", "msg_later"],
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual((selected.returncode, selected.stderr), (0, ""))
        evidence = json.loads(selected.stdout)
        self.assertEqual(evidence["selection"]["native_id"], f"claude:{ROOT}:{agent}")
        self.assertEqual(evidence["selection"]["child_id"], agent)
        self.assertNotIn("totals", evidence)
        self.assertEqual(evidence["interval"]["after"], CUTOFF.isoformat())
        self.assertEqual(evidence["observed_through"], datetime.fromisoformat(LATER).isoformat())
        (node,) = evidence["nodes"]
        self.assertEqual(node["tokens"], {"input_tokens": 8, "output_tokens": 1})
        omitted = subprocess.run([*argv, "--until", "msg_cutoff"], env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual((omitted.returncode, omitted.stdout), (1, ""))
        self.assertIn("outside the selected thread or observation bounds", omitted.stderr)

    def test_child_selection_rejects_roots_ambiguous_children_and_friendly_names(self):
        root = usage.new_node("codex", ROOT, f"codex:{ROOT}", None)
        one = usage.new_node("codex", CHILD, root["id"], root["id"])
        two = usage.new_node("agy", CHILD, f"agy:{ROOT}", f"agy:{ROOT}")
        claude_agent = "a012345678"
        claude_roots = (f"claude:{ROOT}", f"claude:{CHILD}")
        claude = [usage.new_node("claude", claude_agent, parent, parent) for parent in claude_roots]
        data = {"nodes": [root, one, two, *claude]}
        for child, message in (
            (ROOT, "outside the selected thread"),
            (GRANDCHILD, "outside the selected thread"),
            ("a123456", "outside the selected thread"),
            (CHILD, "multiple attributions"),
            (claude_agent, "multiple attributions"),
            ("/root/task", "native child UUID"),
            ("a12345", "native child UUID"),
        ):
            with self.subTest(child=child), self.assertRaisesRegex(ValueError, message):
                usage.select_child_usage(data, child)

    def test_child_selection_preserves_compact_uuids_and_detects_matching_claude_ids(self):
        compact = "a" + "f" * 31
        canonical = str(UUID(compact))
        root = f"agy:{ROOT}"
        agy = usage.new_node("agy", canonical, root, root)
        root = f"claude:{ROOT}"
        claude = usage.new_node("claude", compact, root, root)
        selected = usage.select_child_usage({"nodes": [agy]}, compact)
        self.assertEqual(selected["selection"]["child_id"], canonical)
        selected = usage.select_child_usage({"nodes": [claude]}, compact)
        self.assertEqual(selected["selection"]["child_id"], compact)
        with self.assertRaisesRegex(ValueError, "outside the selected thread"):
            usage.select_child_usage({"nodes": [claude]}, canonical)
        with self.assertRaisesRegex(ValueError, "multiple attributions"):
            usage.select_child_usage({"nodes": [agy, claude]}, compact)

    def test_agy_parent_sources_unknown_vs_zero_and_node_cap(self):
        def transcript(sid, value):
            r = {"created_at": AT, "type": "PLANNER_RESPONSE", "step_index": 4, "content": "PRIVATE"}
            if value is not None:
                r.update(input_tokens=value, output_tokens=0)
            return self.log(self.home / "brain" / sid / ".system_generated/logs/transcript.jsonl", r, r)

        self.register("agy", transcript(ROOT, 0))
        transcript(CHILD, 4)
        transcript(GRANDCHILD, None)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
            db.execute("INSERT INTO conversation_summaries VALUES (?,?)", (CHILD, ROOT))
            db.execute("INSERT INTO conversation_parents VALUES (?,?)", (GRANDCHILD, CHILD))
        result = self.snapshot()
        parent, child, grandchild = result["nodes"]
        self.assertEqual(parent["tokens"]["input_tokens"], 0)
        self.assertEqual(child["tokens"]["input_tokens"], 4)
        self.assertEqual(grandchild["parent_id"], child["id"])
        self.assertIn("missing_request_counters", grandchild["reasons"])
        self.assertIsNone(result["totals"]["tokens"]["agy"])
        with patch.object(usage, "NODE_LIMIT", 2):
            cap = self.snapshot()
        self.assertEqual(len(cap["nodes"]), 2)
        self.assertIn("node_limit", cap["reasons"])
        self.assertEqual(cap["coverage"], "incomplete")

    def test_output_delegation_handles_a_metered_root_without_children(self):
        root = self.home / "projects/proj" / f"{ROOT}.jsonl"
        self.register("claude", root)
        for output, share in ((10, 0.0), (0, None)):
            with self.subTest(output=output):
                self.log(
                    root,
                    {
                        "type": "assistant",
                        "sessionId": ROOT,
                        "timestamp": AT,
                        "isSidechain": False,
                        "message": {"id": "root-request", "usage": {"input_tokens": 3, "output_tokens": output}},
                    },
                )
                result = self.snapshot()
                self.assertEqual(len(result["nodes"]), 1)
                self.assertEqual(
                    result["totals"]["output_delegation"]["claude"],
                    {
                        "scope": "witnessed_native_inventory",
                        "root_output_tokens": output,
                        "child_output_tokens": 0,
                        "child_output_share": share,
                        "known_child_output_tokens": 0,
                        "unmetered_children": 0,
                        "total_children": 0,
                        "child_output_share_min": share,
                    },
                )

    def test_agy_output_delegation_counts_each_nested_session_once(self):
        for sid, output in ((ROOT, 12), (CHILD, 3), (GRANDCHILD, 5)):
            path = self.log(
                self.home / "brain" / sid / ".system_generated/logs/transcript.jsonl",
                {
                    "created_at": AT,
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "input_tokens": 100,
                    "output_tokens": 12,
                    "subtree_token_usage": {"output_tokens": 1000},
                },
                {
                    "created_at": LATER,
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "input_tokens": 1,
                    "output_tokens": output,
                },
            )
            if sid == ROOT:
                self.register("agy", path)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
            db.executemany("INSERT INTO conversation_parents VALUES (?,?)", [(CHILD, ROOT), (GRANDCHILD, CHILD)])
        totals = self.snapshot(after=CUTOFF)["totals"]
        self.assertEqual(
            totals["output_delegation"]["agy"],
            {
                "scope": "witnessed_native_inventory",
                "root_output_tokens": 12,
                "child_output_tokens": 8,
                "child_output_share": 0.4,
                "known_child_output_tokens": 8,
                "unmetered_children": 0,
                "total_children": 2,
                "child_output_share_min": 0.4,
            },
        )
        with patch.object(usage, "NODE_LIMIT", 2):
            totals = self.snapshot(after=CUTOFF)["totals"]
        breakdown = totals["output_delegation"]["agy"]
        self.assertTrue(all(value is None for key, value in breakdown.items() if key != "scope"))

    def test_output_delegation_preserves_lower_bound_with_unmetered_child(self):
        root = self.home / "projects/proj" / f"{ROOT}.jsonl"
        self.register("claude", root)
        children = root.parent / ROOT / "subagents"
        for path, output in ((root, 6), (children / "agent-a123456.jsonl", 4)):
            self.log(
                path,
                {
                    "type": "assistant",
                    "sessionId": ROOT,
                    "timestamp": AT,
                    "isSidechain": path != root,
                    **({"agentId": "a123456"} if path != root else {}),
                    "message": {"id": path.stem, "usage": {"input_tokens": 3, "output_tokens": output}},
                },
            )
        self.log(children / "agent-a765432.jsonl")
        totals = self.snapshot()["totals"]
        self.assertIsNone(totals["tokens"]["claude"])
        self.assertEqual(
            totals["output_delegation"]["claude"],
            {
                "scope": "witnessed_native_inventory",
                "root_output_tokens": 6,
                "child_output_tokens": None,
                "child_output_share": None,
                "known_child_output_tokens": 4,
                "unmetered_children": 1,
                "total_children": 2,
                "child_output_share_min": 0.4,
            },
        )

    def test_output_delegation_excludes_old_children_but_checks_request_ownership(self):
        root = self.home / "projects/proj" / f"{ROOT}.jsonl"
        self.register("claude", root)
        children = root.parent / ROOT / "subagents"
        for agent, at, request_id in (
            (None, LATER, "root"),
            ("a000001", AT, "overlap"),
            ("a000002", LATER, "overlap"),
            ("a000003", LATER, "known"),
        ):
            self.log(
                children / f"agent-{agent}.jsonl" if agent else root,
                {
                    "type": "assistant",
                    "sessionId": ROOT,
                    "timestamp": at,
                    "isSidechain": agent is not None,
                    "agentId": agent,
                    "message": {"id": request_id, "usage": {"input_tokens": 3, "output_tokens": 2}},
                },
            )
        full = self.snapshot(after=CUTOFF)
        with patch.object(usage, "NODE_LIMIT", 3):
            capped = self.snapshot(after=CUTOFF)
        self.assertEqual(len(capped["nodes"]), 3)
        self.assertEqual(capped["totals"]["output_delegation"], full["totals"]["output_delegation"])
        breakdown = capped["totals"]["output_delegation"]["claude"]
        self.assertEqual((breakdown["unmetered_children"], breakdown["total_children"]), (1, 2))
        self.assertIn("overlapping_request_ids", capped["nodes"][1]["reasons"])

    def test_incomplete_root_reports_known_children_without_a_share(self):
        root = self.home / "projects/proj" / f"{ROOT}.jsonl"
        self.register("claude", root)
        self.log(root, {"type": "assistant", "timestamp": AT, "sessionId": ROOT})
        request = {
            "type": "assistant",
            "timestamp": LATER,
            "sessionId": ROOT,
            "agentId": "a000001",
            "isSidechain": True,
            "message": {"id": "child", "usage": {"input_tokens": 3, "output_tokens": 7}},
        }
        self.log(root.parent / ROOT / "subagents/agent-a000001.jsonl", request)
        report = self.snapshot(after=CUTOFF)
        self.assertIn("incomplete_transcript", report["nodes"][0]["reasons"])
        breakdown = report["totals"]["output_delegation"]["claude"]
        self.assertEqual(breakdown["known_child_output_tokens"], 7)
        self.assertEqual((breakdown["total_children"], breakdown["unmetered_children"]), (1, 0))
        for field in ("root_output_tokens", "child_output_tokens", "child_output_share", "child_output_share_min"):
            self.assertIsNone(breakdown[field])

    def test_codex_compactions_are_witnessed_per_selected_session(self):
        marker = {"type": "compacted", "timestamp": LATER, "payload": {"message": "PRIVATE"}}
        root = self.codex_log(
            dict(marker, timestamp=AT),
            marker,
            {"type": "event_msg", "timestamp": LATER, "payload": {"type": "context_compacted"}},
            dict(marker, timestamp=NOW.isoformat()),
        )
        child = root.with_name("rollout-" + CHILD + ".jsonl")
        self.log(
            child,
            {
                "type": "session_meta",
                "timestamp": AT,
                "payload": {"id": CHILD, "source": {"subagent": {"thread_spawn": {"parent_thread_id": ROOT}}}},
            },
            dict(marker, timestamp=AT),
        )
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("INSERT INTO threads VALUES (?,?)", (CHILD, str(child)))
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, CHILD))
        start, end = datetime.fromisoformat(AT), datetime.fromisoformat(LATER)
        (parent,) = self.snapshot(after=start, until=end)["nodes"]
        self.assertEqual(parent["compactions"], 1)
        self.assertEqual(
            parent["compactions_source"],
            {
                "node_id": parent["id"],
                "lines": [3, 3],
                "from": end.isoformat(),
                "through": end.isoformat(),
                "event": "compacted",
                "basis": "native_markers",
            },
        )
        empty_window = self.snapshot(after=end, until=end)["nodes"][0]
        self.assertIsNone(empty_window["compactions"])
        self.assertEqual([node["compactions"] for node in self.snapshot()["nodes"]], [3, 1])
        header = json.loads(root.read_text().splitlines()[0])
        self.log(root, header, self.counter(LATER, 2, 1))
        node = self.snapshot(after=start, until=end)["nodes"][0]
        self.assertEqual(node["compactions"], 0)
        self.assertEqual(node["compactions_source"]["basis"], "decoded_native_rows")
        self.log(root, header, self.counter(LATER, 2, 1), dict(marker, payload=None))
        node = self.snapshot(after=start, until=end)["nodes"][0]
        self.assertIsNone(node["compactions"])

    def test_claude_compactions_deduplicate_and_undated_markers_stay_unknown(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", root)
        marker = {
            "type": "system",
            "subtype": "compact_boundary",
            "sessionId": ROOT,
            "timestamp": LATER,
            "uuid": "PRIVATE",
        }
        self.log(root, marker, marker, dict(marker, sessionId=CHILD), dict(marker, isSidechain=True))
        node = self.snapshot()["nodes"][0]
        self.assertEqual(node["compactions"], 1)
        self.assertEqual(node["compactions_source"]["lines"], [1, 1])
        self.log(root, dict(marker, subtype="api_error"))
        node = self.snapshot()["nodes"][0]
        self.assertEqual(node["compactions"], 0)
        self.assertEqual(node["compactions_source"]["lines"], [1, 1])
        self.log(root, marker, dict(marker, timestamp=None))
        node = self.snapshot()["nodes"][0]
        self.assertIsNone(node["compactions"])
        self.assertIsNone(node["compactions_source"])

    def test_bad_registration_isolated_and_future_registration_omitted(self):
        root = self.home / (ROOT + ".jsonl")
        self.register("claude", root)
        self.log(
            root,
            {
                "type": "assistant",
                "timestamp": AT,
                "sessionId": ROOT,
                "message": {"id": "one", "usage": {"input_tokens": 0, "output_tokens": 0}},
            },
        )
        bad = self.register("codex", root)
        bad.write_text("PRIVATE")
        os.utime(bad, (0, 0))
        result = self.snapshot()
        self.assertEqual(result["totals"]["tokens"]["claude"]["input_tokens"], 0)
        self.assertIsNone(result["totals"]["tokens"]["codex"])
        os.utime(bad, (NOW.timestamp(), NOW.timestamp()))
        self.assertEqual(len(self.snapshot(until=CUTOFF)["nodes"]), 1)

    def codex_log(self, *records):
        path = self.home / "sessions/2026/12/01" / ("rollout-" + ROOT + ".jsonl")
        self.register("codex", path)
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.executescript(
                "CREATE TABLE threads(id, rollout_path);"
                "CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);"
            )
        return self.log(
            path, {"type": "session_meta", "timestamp": AT, "payload": {"id": ROOT, "source": "cli"}}, *records
        )

    @staticmethod
    def counter(at, inputs, outputs):
        return {
            "type": "token_usage_record",
            "timestamp": at,
            "payload": {
                "thread_id": ROOT,
                "thread_token_usage": {"input_tokens": inputs, "output_tokens": outputs},
                "subtree_token_usage": {"input_tokens": 999, "output_tokens": 999},
            },
        }

    def test_codex_child_timing_requires_native_lifecycle_records(self):
        root = self.codex_log()
        child = root.with_name(f"rollout-{CHILD}.jsonl")
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("INSERT INTO threads VALUES (?,?)", (CHILD, str(child)))
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, CHILD))
        header = {
            "type": "session_meta",
            "timestamp": AT,
            "payload": {"id": CHILD, "source": {"subagent": {"thread_spawn": {"parent_thread_id": ROOT}}}},
        }
        context = {
            "type": "turn_context",
            "timestamp": AT,
            "payload": {"thread_id": CHILD, "turn_id": "one", "model": "gpt-6.2-sol", "effort": "high"},
        }
        completed = {
            "type": "event_msg",
            "timestamp": LATER,
            "payload": {"type": "task_complete", "thread_id": CHILD, "turn_id": "one"},
        }
        foreign_turn = {
            "type": "event_msg",
            "timestamp": AT,
            "payload": {"type": "agent_message", "thread_id": CHILD, "turn_id": "foreign"},
        }
        meter = self.counter(NOW.isoformat(), 7, 3)
        meter["payload"]["thread_id"] = CHILD
        for rows, expected in (
            ((context, completed, meter), datetime.fromisoformat(LATER).isoformat()),
            ((context, foreign_turn, completed, meter), None),
            ((context, meter), None),
            ((context, completed | {"payload": completed["payload"] | {"turn_id": "wrong"}}, meter), None),
            ((context, completed, context | {"timestamp": NOW.isoformat()}), None),
        ):
            with self.subTest(rows=[row["type"] for row in rows], expected=expected):
                self.log(child, header, *rows)
                node = self.snapshot()["nodes"][1]
                self.assertEqual(node["started_at"], datetime.fromisoformat(AT).isoformat())
                self.assertEqual(node.get("completed_at"), expected)
                self.assertNotIn("completed_at", self.snapshot(until=CUTOFF)["nodes"][1])

    def test_disjoint_windows_add_for_all_sources(self):
        start = datetime.fromisoformat(AT)
        mid = datetime.fromisoformat(LATER)
        self.codex_log(self.counter(AT, 4, 3), self.counter(LATER, 9, 5), self.counter(NOW.isoformat(), 17, 8))
        claude = self.home / "projects/proj" / (ROOT + ".jsonl")
        agy = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("claude", claude)
        self.register("agy", agy)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
        steps, messages = [], []
        for n, (when, inputs, outputs) in enumerate(((AT, 100, 100), (LATER, 5, 2), (NOW.isoformat(), 8, 3))):
            fields = {"input_tokens": inputs, "output_tokens": outputs}
            steps.append(dict(type="PLANNER_RESPONSE", step_index=n, created_at=when, **fields))
            messages.append(
                {"type": "assistant", "sessionId": ROOT, "timestamp": when, "message": {"id": str(n), "usage": fields}}
            )
        self.log(agy, steps[0], steps[1], steps[1], steps[2])
        self.log(claude, messages[0], messages[1], messages[1], messages[2])
        left = self.snapshot(after=start, until=mid)
        right = self.snapshot(after=mid, until=NOW)
        whole = self.snapshot(after=start, until=NOW)
        for host in ("codex", "claude", "agy"):
            self.assertEqual(left["totals"]["tokens"][host], {"input_tokens": 5, "output_tokens": 2})
            self.assertEqual(right["totals"]["tokens"][host], {"input_tokens": 8, "output_tokens": 3})
            self.assertEqual(whole["totals"]["tokens"][host], {"input_tokens": 13, "output_tokens": 5})
        self.assertEqual(whole["scope"], "native_session_window")
        node = next(n for n in whole["nodes"] if n["host"] == "codex")
        self.assertEqual(node["meter_bounds"], {"from": start.isoformat(), "through": NOW.isoformat()})
        self.assertEqual(node["meter_scope"], "observed_counter_delta")

    def test_codex_missing_reset_and_ambiguous_endpoints(self):
        start, mid = datetime.fromisoformat(AT), datetime.fromisoformat(LATER)
        path = self.codex_log(self.counter(LATER, 10, 2))
        header = json.loads(path.read_text().splitlines()[0])
        for records, reason in (
            ([self.counter(AT, 9, 2)], "missing_counter_endpoint"),
            ([self.counter(LATER, 10, 2)], "missing_counter_endpoint"),
            ([self.counter(AT, 9, 2), self.counter(LATER, 8, 3)], "counter_discontinuity"),
            (
                [self.counter(AT, 9, 2), self.counter(AT, 10, 3), self.counter(LATER, 12, 4)],
                "ambiguous_counter_boundary",
            ),
            (
                [self.counter(AT, 9, 2), self.counter(LATER, 10, 3), self.counter(LATER, 12, 4)],
                "ambiguous_counter_boundary",
            ),
        ):
            with self.subTest(reason=reason):
                self.log(path, header, *records)
                report = self.snapshot(after=start, until=mid)
                self.assertIsNone(report["totals"]["tokens"]["codex"])
                self.assertIn(reason, report["nodes"][0]["reasons"])

    def test_cross_boundary_request_settings_tools_and_history_gap(self):
        path = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", path)
        msg = {
            "type": "assistant",
            "sessionId": ROOT,
            "timestamp": AT,
            "message": {"id": "PRIVATE", "model": "claude-opus-4", "usage": {"input_tokens": 10, "output_tokens": 2}},
        }
        observed = dict(
            msg,
            timestamp=LATER,
            effort="high",
            message=dict(
                msg["message"],
                model="claude-sonnet-4",
                content=[{"type": "tool_use", "name": "PRIVATE", "input": "PRIVATE", "id": "PRIVATE"}],
            ),
        )
        last = dict(observed, effort="low", message=dict(observed["message"], id="unique", model="claude-haiku-4"))
        self.log(path, msg, observed, last)
        result = self.snapshot(after=CUTOFF)
        node = result["nodes"][0]
        self.assertIn("request_crosses_boundary", node["reasons"])
        self.assertIsNone(node["tokens"])
        self.assertEqual(node["tool_calls"], 1)
        self.assertEqual(node["settings"], {})
        self.log(path, msg, dict(last, timestamp=None))
        self.assertIsNone(self.snapshot(after=CUTOFF)["nodes"][0]["tokens"])

    def test_frozen_window_ignores_future_changes(self):
        mid = datetime.fromisoformat(LATER)
        path = self.codex_log(self.counter(AT, 4, 3), self.counter(LATER, 9, 5))
        frozen = self.snapshot(after=CUTOFF, until=mid)
        with path.open("a") as f:
            for r in (self.counter(NOW.isoformat(), 0, 0), {"type": "session_meta", "timestamp": NOW.isoformat()}):
                f.write(json.dumps(r) + "\n")
        child = path.with_name("rollout-" + CHILD + ".jsonl")
        self.log(child, {"type": "session_meta", "timestamp": NOW.isoformat(), "payload": {"source": "PRIVATE"}})
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            db.execute("INSERT INTO threads VALUES (?,?)", (CHILD, str(child)))
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, CHILD))
        registration = self.register("claude", child)
        os.utime(registration, (NOW.timestamp(), NOW.timestamp()))
        self.thread["messages"].append(
            {"created_at": NOW.isoformat(), "author": {"kind": "agent", "host": "claude", "session": ROOT}}
        )
        self.assertEqual(frozen, self.snapshot(after=CUTOFF, until=mid))

    def test_rejoin_does_not_erase_historical_root(self):
        path = self.home / "projects/PRIVATE" / (ROOT + ".jsonl")
        entry = self.register("claude", path)
        self.log(
            path,
            {
                "type": "assistant",
                "sessionId": ROOT,
                "timestamp": AT,
                "message": {"id": "one", "usage": {"input_tokens": 4, "output_tokens": 2}},
            },
        )
        frozen = self.snapshot(until=CUTOFF)
        entry.write_text(entry.read_text())
        os.utime(entry, (NOW.timestamp(), NOW.timestamp()))
        self.assertEqual(frozen, self.snapshot(until=CUTOFF))
        self.assertEqual(frozen["coverage"], "complete")
        self.assertEqual(frozen["inventory_scope"], "dated_evidence_from_current_inventory")
        path.unlink()
        self.thread["messages"].append(
            {"created_at": AT, "author": {"kind": "agent", "host": "claude-code", "session": ROOT}}
        )
        missing = self.snapshot(until=CUTOFF)
        self.assertEqual(missing["nodes"][0]["reasons"], ["unreadable_native_log"])
        self.assertIsNone(missing["totals"]["tokens"]["claude"])
        entry.write_text("PRIVATE")
        self.assertEqual(self.snapshot(until=CUTOFF)["nodes"][0]["reasons"], ["invalid_registration"])

    def test_hostless_author_witnesses_only_a_unique_registered_root(self):
        path = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        entry = self.register("agy", path)
        author = {"kind": "agent", "host": None, "session": ROOT, "name": None}
        self.thread["messages"] = [{"created_at": AT, "author": author}]
        snapshot = self.snapshot(until=CUTOFF)
        self.assertEqual([node["id"] for node in snapshot["nodes"]], [f"agy:{ROOT}"])
        self.assertEqual(snapshot["nodes"][0]["reasons"], ["unreadable_native_log"])
        self.assertIsNone(snapshot["totals"]["tokens"]["agy"])

        entry.write_text("PRIVATE invalid registration")
        self.assertEqual(self.snapshot(until=CUTOFF)["nodes"][0]["reasons"], ["invalid_registration"])
        self.register("codex", path)
        self.assertEqual(self.snapshot(until=CUTOFF)["nodes"], [])

    def test_frozen_window_ignores_undated_current_topology(self):
        self.codex_log(self.counter(AT, 3, 1))
        agy = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", agy)
        self.log(agy, dict(type="PLANNER_RESPONSE", created_at=AT, step_index=1, input_tokens=4, output_tokens=1))
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
        claude = self.home / "projects/PRIVATE" / (ROOT + ".jsonl")
        self.register("claude", claude)
        self.log(
            claude,
            {
                "type": "assistant",
                "timestamp": AT,
                "sessionId": ROOT,
                "message": {"id": "one", "usage": {"input_tokens": 1, "output_tokens": 1}},
            },
        )
        frozen = self.snapshot(until=CUTOFF)
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            for child, path in (
                (CHILD, None),
                (GRANDCHILD, str(self.home / "PRIVATE")),
                ("PRIVATE-malformed-id", None),
            ):
                db.execute("INSERT INTO threads VALUES (?,?)", (child, path))
                db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, child))
                db.commit()
                self.assertEqual(self.snapshot(until=CUTOFF), frozen)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.execute("INSERT INTO conversation_parents VALUES (?,?)", (CHILD, ROOT))
        self.assertEqual(self.snapshot(until=CUTOFF), frozen)
        self.log(claude.parent / ROOT / "subagents/agent-PRIVATE.jsonl", {"timestamp": LATER})
        self.assertEqual(self.snapshot(until=CUTOFF), frozen)

    def test_cap_preserves_included_request_ownership_and_requested_ambiguity(self):
        path = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", path)
        msg = {
            "type": "assistant",
            "timestamp": AT,
            "sessionId": ROOT,
            "requestedModel": "opus",
            "requestedEffort": "high",
            "message": {"id": "root", "usage": {"input_tokens": 3, "output_tokens": 0}},
        }
        self.log(path, msg, dict(msg, requestedModel="haiku", requestedEffort="medium"))
        for index in range(1, usage.NODE_LIMIT + 1):
            agent = f"a{index:06x}"
            key = "root" if index == usage.NODE_LIMIT else agent
            self.log(
                path.parent / ROOT / "subagents" / ("agent-" + agent + ".jsonl"),
                dict(msg, agentId=agent, isSidechain=True, message=dict(msg["message"], id=key)),
            )
        report = self.snapshot()
        self.assertEqual(len(report["nodes"]), usage.NODE_LIMIT)
        root, child = report["nodes"][:2]
        self.assertEqual(report["reasons"], ["node_limit"])
        self.assertEqual(root["tokens"]["input_tokens"], 3)
        self.assertEqual(root["requested_settings"], {"model": None, "effort": None, "ambiguous": True})
        self.assertEqual(child["requested_settings"], {"model": "opus", "effort": "high"})

    def test_codex_nested_private_metadata_and_model_shape(self):
        path = self.codex_log(self.counter(AT, 2, 1))
        header, counter = map(json.loads, path.read_text().splitlines())
        header["payload"].update(cwd="/PRIVATE", originator="PRIVATE", instructions={"raw": "PRIVATE"})
        context = {
            "type": "turn_context",
            "timestamp": AT,
            "payload": {
                "model": "gpt-PRIVATE",
                "effort": "PRIVATE",
                "cwd": "/PRIVATE",
                "source": {"raw_response": ["PRIVATE"]},
            },
        }
        err = {
            "type": "event_msg",
            "timestamp": AT,
            "payload": {"type": "error", "message": "PRIVATE", "details": {"path": "/PRIVATE"}},
        }
        self.log(path, header, context, counter, err)
        node = self.snapshot()["nodes"][0]
        self.assertEqual(node["settings"], {})
        self.assertEqual(node["errors"], {"error": 1})
        self.assertEqual(node["tokens"]["input_tokens"], 2)

    def test_codex_persistent_effort_is_preserved_in_native_settings(self):
        context = {
            "type": "turn_context",
            "timestamp": AT,
            "payload": {"model": "gpt-6.3-astra", "effort": "persistent"},
        }
        self.codex_log(context, self.counter(AT, 2, 1))
        self.assertEqual(self.snapshot()["nodes"][0]["settings"], {"model": "gpt-6.3-astra", "effort": "persistent"})

    def test_agy_straddling_revised_request_has_no_known_delta(self):
        path = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        self.register("agy", path)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
        r = dict(type="PLANNER_RESPONSE", created_at=AT, step_index=7, input_tokens=3, output_tokens=1)
        for rows in ((r, dict(r, created_at=LATER, output_tokens=4)), (dict(r, created_at=LATER, output_tokens=4), r)):
            self.log(path, *rows)
            node = self.snapshot(after=CUTOFF)["nodes"][0]
            self.assertEqual(node["reasons"], ["request_crosses_boundary"])
            self.assertIsNone(node["tokens"])

    def test_codex_all_node_window_addition_and_missing_evidence(self):
        start, mid = datetime.fromisoformat(AT), datetime.fromisoformat(LATER)
        root = self.codex_log(self.counter(AT, 4, 1), self.counter(LATER, 9, 3), self.counter(NOW.isoformat(), 17, 6))

        def child_rows(sid, at, first_input, end_input):
            header = {
                "type": "session_meta",
                "timestamp": at,
                "payload": {"id": sid, "source": {"subagent": {"thread_spawn": {"parent_thread_id": ROOT}}}},
            }
            first = self.counter(at, first_input, 0)
            last = self.counter(LATER if sid == GRANDCHILD else at, end_input, 0)
            for row in (first, last):
                row["payload"]["thread_id"] = sid
            stop = {
                "type": "event_msg",
                "timestamp": last["timestamp"],
                "payload": {"type": "task_complete", "turn_id": "child-turn", "thread_id": sid},
            }
            return header, first, last, stop

        old_time = "2026-12-01T10:00:00Z"
        born = CUTOFF.isoformat()
        children = {CHILD: child_rows(CHILD, old_time, 2, 2), GRANDCHILD: child_rows(GRANDCHILD, born, 0, 6)}
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            for sid, rows in children.items():
                path = root.with_name("rollout-" + sid + ".jsonl")
                self.log(path, *rows)
                db.execute("INSERT INTO threads VALUES (?,?)", (sid, str(path)))
                db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, sid))
        left = self.snapshot(after=start, until=mid)
        right = self.snapshot(after=mid, until=NOW)
        whole = self.snapshot(after=start, until=NOW)
        for report, expected in ((left, [5, 6]), (right, [8]), (whole, [13, 6])):
            self.assertEqual([node["tokens"]["input_tokens"] for node in report["nodes"]], expected)
            self.assertEqual(report["totals"]["tokens"]["codex"]["input_tokens"], sum(expected))
            self.assertEqual(report["coverage"], "complete")
        path = root.with_name("rollout-" + GRANDCHILD + ".jsonl")
        header, first, last, stop = child_rows(GRANDCHILD, born, 2, 6)
        for records in ((last,), (first, last)):
            self.log(path, header, *records)
            report = self.snapshot(after=start)
            self.assertEqual(report["nodes"][1]["meter_bounds"], {"from": born, "through": mid.isoformat()})
            self.assertEqual(report["totals"]["tokens"]["codex"]["input_tokens"], 19)
        for records, reason in (
            ((header,), "missing_counter_endpoint"),
            ((dict(header, timestamp=AT), last), "missing_counter_endpoint"),
            ((header, dict(first, timestamp=old_time), last), "counter_discontinuity"),
            ((header, dict(first, timestamp=AT), last), "counter_discontinuity"),
        ):
            self.log(path, *records)
            report = self.snapshot(after=start)
            self.assertIn(reason, report["nodes"][1]["reasons"])
            self.assertIsNone(report["totals"]["tokens"]["codex"])
        self.log(path, *children[GRANDCHILD])
        path = root.with_name("rollout-" + CHILD + ".jsonl")
        header, first, last, stop = children[CHILD]
        for rows in (
            (header,),
            (header, first, last),
            (header, first, last, stop, last),
            (
                header,
                first,
                last,
                stop,
                {"type": "turn_context", "timestamp": born, "payload": {"thread_id": CHILD, "turn_id": "resumed"}},
            ),
        ):
            self.log(path, *rows)
            report = self.snapshot(after=start)
            self.assertIsNone(report["totals"]["tokens"]["codex"])
            self.assertEqual(report["coverage"], "incomplete")

    def test_after_cap_prioritizes_active_children_and_their_ancestors(self):
        root = self.codex_log(self.counter(AT, 4, 1), self.counter(LATER, 9, 3))
        active = str(UUID(int=4))
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db, db:
            for sid, parent in ((CHILD, ROOT), (GRANDCHILD, ROOT), (active, GRANDCHILD)):
                path = root.with_name(f"rollout-{sid}.jsonl")
                counter = self.counter(AT, 2, 1)
                counter["payload"]["thread_id"] = sid
                stop = {
                    "type": "event_msg",
                    "timestamp": AT,
                    "payload": {"type": "task_complete", "turn_id": "child-turn", "thread_id": sid},
                }
                rows = [counter, stop]
                if sid == active:
                    end = self.counter(LATER, 6, 3)
                    end["payload"]["thread_id"] = sid
                    rows.append(end)
                self.log(
                    path,
                    {
                        "type": "session_meta",
                        "timestamp": AT,
                        "payload": {"id": sid, "source": {"subagent": {"thread_spawn": {"parent_thread_id": parent}}}},
                    },
                    *rows,
                )
                db.execute("INSERT INTO threads VALUES (?,?)", (sid, str(path)))
                db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (parent, sid))
        with patch.object(usage, "NODE_LIMIT", 3):
            report = self.snapshot(after=CUTOFF)
            capped_lifetime = self.snapshot()
        self.assertEqual([row["session"] for row in report["nodes"]], [ROOT, GRANDCHILD, active])
        self.assertEqual(report["nodes"][2]["parent_id"], report["nodes"][1]["id"])
        self.assertEqual(report["nodes"][1]["metered_records"], 0)
        self.assertEqual(report["reasons"], [])
        self.assertEqual(report["coverage"], "complete")
        self.assertEqual(report["totals"]["tokens"]["codex"], {"input_tokens": 9, "output_tokens": 4})
        self.assertEqual(capped_lifetime["reasons"], ["node_limit"])
        with patch.object(usage, "NODE_LIMIT", 2):
            missing = self.snapshot(after=CUTOFF)
        self.assertEqual(missing["reasons"], ["node_limit"])
        self.assertIsNone(missing["totals"]["tokens"]["codex"])

    def test_after_cap_skips_old_counterless_children_and_detects_omitted_overlap(self):
        root = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", root)
        row = {
            "type": "assistant",
            "timestamp": LATER,
            "sessionId": ROOT,
            "message": {"id": "root", "usage": {"input_tokens": 7, "output_tokens": 2}},
        }
        self.log(root, row)
        old, uncertain = "a000001", "a000002"
        subagents = root.parent / ROOT / "subagents"
        self.log(
            subagents / f"agent-{old}.jsonl",
            dict(row, timestamp=AT, agentId=old, isSidechain=True),
        )
        self.log(
            subagents / f"agent-{uncertain}.jsonl",
            dict(row, timestamp=AT, agentId=uncertain, isSidechain=True, message={"id": "child"}),
        )
        self.log(
            subagents / "agent-a000003.jsonl",
            dict(row, agentId="a000003", isSidechain=True, message=dict(row["message"], id="active")),
        )
        with patch.object(usage, "NODE_LIMIT", 2):
            report = self.snapshot(after=CUTOFF)
        self.assertEqual([node["session"] for node in report["nodes"]], [ROOT, "a000003"])
        self.assertEqual(report["nodes"][0]["reasons"], ["overlapping_request_ids"])
        self.assertEqual(report["nodes"][1]["tokens"]["output_tokens"], 2)
        self.assertNotIn("node_limit", report["reasons"])
        self.assertEqual(report["coverage"], "incomplete")
        self.assertIsNone(report["totals"]["tokens"]["claude"])

    def test_preexisting_claude_and_agy_children_need_full_dated_request_counters(self):
        claude = self.home / "projects/proj" / (ROOT + ".jsonl")
        self.register("claude", claude)
        msg = {
            "type": "assistant",
            "sessionId": ROOT,
            "timestamp": LATER,
            "message": {"id": "root", "usage": {"input_tokens": 3, "output_tokens": 2}},
        }
        self.log(claude, msg)
        agent = "a1111111"
        child = dict(msg, timestamp=AT, isSidechain=True, agentId=agent, message=dict(msg["message"], id="child"))
        claude_path = claude.parent / ROOT / "subagents" / ("agent-" + agent + ".jsonl")
        self.log(claude_path, child)
        agy = self.home / "brain" / ROOT / ".system_generated/logs/transcript.jsonl"
        agy_path = self.home / "brain" / CHILD / ".system_generated/logs/transcript.jsonl"
        self.register("agy", agy)
        step = dict(type="PLANNER_RESPONSE", created_at=AT, step_index=1, input_tokens=4, output_tokens=1)
        self.log(agy, dict(step, created_at=LATER, model="gemini-4-neon-medium"))
        self.log(agy_path, step)
        with closing(sqlite3.connect(self.home / "conversation_summaries.db")) as db, db:
            db.executescript(
                "CREATE TABLE conversation_summaries(conversation_id,parent_conversation_id);"
                "CREATE TABLE conversation_parents(conversation_id,parent_id);"
            )
            db.execute("INSERT INTO conversation_parents VALUES (?,?)", (CHILD, ROOT))
        nodes = self.snapshot(after=CUTOFF)["nodes"]
        self.assertEqual(nodes[0]["settings"], {"model": "gemini-4-neon-medium"})
        self.assertEqual([node["host"] for node in nodes], ["agy", "claude"])
        self.assertEqual(self.snapshot(after=CUTOFF)["coverage"], "complete")
        del step["output_tokens"]
        self.log(agy_path, step)
        self.log(claude_path, child, dict(child, timestamp=None))
        report = self.snapshot(after=CUTOFF)
        self.assertEqual([node["host"] for node in report["nodes"]], ["agy", "claude"])
        self.assertEqual(report["totals"]["tokens"], {"agy": None, "claude": None})

    def test_bound_validation(self):
        for kwargs in ({"after": NOW.replace(tzinfo=None)}, {"until": "bad"}, {"after": NOW, "until": CUTOFF}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.snapshot(**kwargs)
        with self.assertRaises(ValueError):
            usage.usage_snapshot(self.thread, as_of=datetime(2026, 1, 1))
