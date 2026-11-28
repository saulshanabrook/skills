import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "claude-plugin/scripts"))
import team


class SharedThreadTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = self.root / "messages.jsonl"
        self.thread = "msg_first"
        self.journal.touch()
        self.seq = 0
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.ids = {h: str(uuid4()) for h in team.HOSTS}
        self.logs = {}
        self.post(self.thread)
        for h, sid in self.ids.items():
            log = self.root / f"{sid}.jsonl"
            log.write_text(json.dumps({"test_host": h}))
            self.logs[h] = log
            with patch.object(team, "journal_for", return_value=self.journal):
                self.cli("join", "--host", h, "--session", sid, "--log", str(log))

    def cli(self, action, *args):
        output = io.StringIO()
        with patch.object(sys, "argv", ["team", action, self.thread, *args]), contextlib.redirect_stdout(output):
            team.main()
        return output.getvalue().strip()

    def post(self, mid, host=None, thread=None):
        author = {"kind": "person"} if host is None else {"kind": "agent", "name": host, "session": self.ids[host]}
        record = dict(id=mid, thread_id=thread or self.thread, body=mid, author=author)
        self.seq += 1
        with self.journal.open("a") as f:
            f.write(json.dumps({"seq": self.seq, "kind": "message", "record": record}) + "\n")

    def test_delivery_and_peer_readback(self):
        self.post("elsewhere", thread="msg_other")
        for h in self.ids:
            self.post("hello-" + h, h)
        self.post("addressed-to-one-person-post")
        self.post("hello-agy", "agy")  # journal metadata update
        for h, sid in self.ids.items():
            member = team.roster_dir(self.thread) / h / sid
            batch = team.wait_batch(member)
            self.assertEqual(team.wait_batch(member), batch)  # disconnected before acknowledgement
            self.assertNotIn("elsewhere", batch["text"])
            self.assertNotIn("hello-" + h, batch["text"])
            self.assertIn("addressed-to-one-person-post", batch["text"])
            for peer in self.ids.keys() - {h}:
                self.assertEqual(batch["text"].count("hello-" + peer), 2)  # ID and body
                path = self.cli("peer-log", "--peer", peer)
                self.assertEqual(json.loads(Path(path).read_text()), {"test_host": peer})
            team.acknowledge(member, "stale-token")
            self.assertEqual(team.wait_batch(member), batch)
            team.acknowledge(member, batch["token"])
            state = json.loads((member / "cursor.json").read_text())
            self.assertNotIn("pending", state)
            self.assertEqual(team.scan(self.journal, state, self.thread), [])

    def test_idle_append_and_reconnect(self):
        member = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        writer = threading.Timer(0.1, self.post, args=("later",))
        writer.start()
        try:
            self.assertEqual(team.wait_batch(member)["token"], "later")
        finally:
            writer.join()
        self.cli("stop", "--host", "codex", "--session", self.ids["codex"])
        self.post("while-stopped")
        with patch.object(team, "journal_for", return_value=self.journal):
            self.cli("join", "--host", "codex", "--session", self.ids["codex"], "--log", str(self.logs["codex"]))
        team.acknowledge(member, "later")
        self.assertEqual(team.wait_batch(member)["token"], "while-stopped")

    def test_partial_append(self):
        state = {"offset": 0, "seen": []}
        team.scan(self.journal, state, self.thread, initial=True)
        with self.journal.open("ab") as f:
            f.write(b'{"kind":"other"}')
        offset = state["offset"]
        team.scan(self.journal, state, self.thread)
        self.assertEqual(state["offset"], offset)
        with self.journal.open("ab") as f:
            f.write(b"\n")
        team.scan(self.journal, state, self.thread)
        self.assertGreater(state["offset"], offset)

    def test_host_delivery_receipts(self):
        for host, stdout, stderr, expected in [
            ("codex", "", "resume failed", "queued; inspect resume warning"),
            ("agy", '{"response":{"sendMessage":{}}}', "", "accepted by host"),
        ]:
            result = subprocess.CompletedProcess([], 0, stdout, stderr)
            with patch.object(subprocess, "run", return_value=result) as run:
                self.assertEqual(team.deliver(host, self.ids[host], {"text": "event"}), expected)
                self.assertIn(self.ids[host], run.call_args.args[0])
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "{}", "")):
            with self.assertRaises(RuntimeError):
                team.deliver("agy", self.ids["agy"], {"text": "event"})

    def test_history_and_personal_bookmarks(self):
        self.post("msg_second", thread="msg_second")
        self.post("late")
        self.post("late")  # metadata update
        root = team.roster_dir(self.thread) / "codex" / self.ids["codex"]
        cursor_before = (root / "cursor.json").read_bytes()
        def read(*args):
            with patch.object(sys, "argv", ["team", *args]), patch.object(team, "journal_for", return_value=self.journal):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    team.main()
                return [json.loads(line) for line in output.getvalue().splitlines()]
        threads = read("threads")
        self.assertEqual([r["posts"] for r in threads], [2, 1])
        rows = read("history", "--all", "--after", "msg_second", "--json")
        self.assertEqual([r["cursor"] for r in rows], [3])
        args = ("catch-up", self.thread, "--host", "codex", "--session", self.ids["codex"], "--json", "--limit", "1")
        preview = read(*args)
        self.assertEqual(read(*args, "--mark-read"), preview)
        self.assertEqual(read(*args, "--mark-read")[0]["message"]["id"], "late")
        self.assertEqual(read(*args), [])
        self.assertEqual(len(read("catch-up", "--all", "--host", "codex", "--session", self.ids["codex"], "--json")), 3)
        self.assertEqual(len(read("history", self.thread, "--json")), 2)
        self.assertEqual((root / "cursor.json").read_bytes(), cursor_before)
        with self.assertRaises(ValueError):
            read("history", self.thread, "--after", "msg_second")

    def test_cli_fallback_self_post(self):
        session = self.ids["agy"]
        record = {"id": "msg_anon", "body": "hello", "author": {"kind": "agent", "session": None},
                  "idempotency_key": f"team/{session}/retry-key"}
        self.assertEqual(team.notices([record], session), "")
        self.assertIn("msg_anon", team.notices([record], self.ids["claude"]))

    def test_installed_plugin_discovers_only_joined_threads_for_this_session(self):
        session = self.ids["claude"]
        def discover(sid):
            with patch.object(sys, "argv", ["team", "subscriptions", "--host", "claude", "--session", sid]):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    team.main()
                return json.loads(output.getvalue())
        self.assertEqual(discover(session), [self.thread])
        self.assertEqual(discover(self.ids["codex"]), [])
        self.cli("stop", "--host", "claude", "--session", session)
        self.assertEqual(discover(session), [])
