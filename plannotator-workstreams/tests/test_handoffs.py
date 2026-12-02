import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import team
from handoffs import ChildReceipt, Owner, delegated_receipt, project_handoffs, session_handoffs


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.codex = Owner("codex", str(uuid4()))
        self.claude = Owner("claude", str(uuid4()))

    def message(self, owner, text):
        return {
            "body": text,
            "created_at": "2026-11-30T00:00:00Z",
            "author": {"kind": "agent", "host": owner.host, "session": owner.session},
        }

    def test_only_named_owner_delivery_closes(self):
        posts = [
            self.message(
                self.codex, "To: claude\n**codex:** Topic: msg_topic/T1\nHandoff: review accept Report the review"
            ),
            self.message(self.claude, "Handoff: review deliver\nUnrelated opinion"),
            self.message(self.codex, "Something else shipped"),
            self.message(self.codex, "> Handoff: review deliver\nA quote"),
            self.message(self.codex, "Handoff: review deliver"),
        ]
        self.assertEqual(project_handoffs(posts)["review"].state, "open")
        posts.append(self.message(self.codex, "Handoff: review deliver\nThe promised result"))
        self.assertEqual(project_handoffs(posts)["review"].state, "delivered")

    def test_wait_and_transfer_need_the_actual_owners(self):
        claude_target = f"claude-code/{self.claude.session}"
        posts = [
            self.message(self.codex, "Handoff: review accept Report the review"),
            self.message(self.codex, "Handoff: review wait Awaiting msg_question"),
            self.message(self.claude, "Handoff: review reopen"),
            self.message(self.claude, "Handoff: review take"),
            self.message(self.codex, f"Handoff: review transfer {claude_target}"),
        ]
        waiting = project_handoffs(posts)["review"]
        self.assertEqual(waiting.owner, self.codex)
        self.assertEqual(waiting.dependency, "Awaiting msg_question")
        self.assertEqual(waiting.waited_since, "2026-11-30T00:00:00Z")
        posts.append(self.message(self.claude, "Handoff: review take"))
        posts.append(self.message(self.codex, "Handoff: review reopen"))
        self.assertEqual(project_handoffs(posts)["review"].state, "waiting")
        posts.append(self.message(self.claude, "Handoff: review reopen"))
        opened = project_handoffs(posts)["review"]
        self.assertEqual((opened.owner, opened.state, opened.dependency), (self.claude, "open", ""))

    def test_only_completed_tracked_children_open_parent_handoffs(self):
        pending = ChildReceipt("review", "child", self.codex, "Post verdict", False)
        complete = ChildReceipt("review", "child", self.codex, "Post verdict", True)
        self.assertEqual(project_handoffs([], [pending]), {})
        result = project_handoffs([], [pending, complete, complete])
        self.assertEqual(len(result), 1)
        self.assertEqual((result["review"].owner, result["review"].state), (self.codex, "open"))
        posts = [self.message(self.codex, "Handoff: review deliver\nVerdict")]
        self.assertEqual(project_handoffs(posts, [complete])["review"].state, "delivered")

    def test_completion_racing_dispatch_replays_from_the_registered_journal(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, XDG_STATE_HOME=root):
            thread = "msg_testing"
            member = team.roster_dir(thread) / self.codex.host / self.codex.session
            member.mkdir(parents=True)
            journal = Path(root) / "messages.jsonl"
            team.save(member / "registration.json", {"journal": str(journal)})
            with journal.open("w") as stream:
                print(
                    json.dumps(
                        {
                            "kind": "message",
                            "seq": 1,
                            "record": {
                                "id": thread,
                                "thread_id": thread,
                            },
                        }
                    ),
                    file=stream,
                )
            delegated_receipt(member, "complete", "review", "child")
            self.assertEqual(session_handoffs(thread, self.codex), {})
            delegated_receipt(member, "dispatch", "review", "child", "Post result")
            self.assertEqual(session_handoffs(thread, self.codex)["review"].state, "open")
            with journal.open("a") as stream:
                delivery = self.message(self.codex, "Handoff: review deliver\nA real result")
                print(
                    json.dumps(
                        {
                            "kind": "message",
                            "seq": 2,
                            "record": {
                                "id": "msg_result",
                                "thread_id": thread,
                                **delivery,
                            },
                        }
                    ),
                    file=stream,
                )
            self.assertEqual(session_handoffs(thread, self.codex)["review"].state, "delivered")


class NativeStopTest(unittest.TestCase):
    def test_turn_end_for_each_host_projects_acknowledged_messages(self):
        from handoff_hook import evaluate_stop

        for host in team.HOSTS:
            with (
                self.subTest(host=host),
                tempfile.TemporaryDirectory() as root,
                patch.dict(os.environ, XDG_STATE_HOME=root),
            ):
                thread = "msg_testing"
                session = str(uuid4())
                member = team.roster_dir(thread) / host / session
                member.mkdir(parents=True)
                enabled = member / "enabled"
                enabled.touch()
                journal = Path(root) / "messages.jsonl"
                team.save(member / "registration.json", {"journal": str(journal)})
                journal.write_text(
                    json.dumps({"kind": "message", "seq": 1, "record": {"thread_id": thread, "id": thread}}) + "\n"
                )
                seq = 1

                def post(body, owner=session, author_host=host, thread=thread, journal=journal):
                    nonlocal seq
                    seq += 1
                    record = {
                        "thread_id": thread,
                        "id": f"msg_{seq}",
                        "body": body,
                        "author": {"kind": "agent", "host": author_host, "session": owner},
                    }
                    with journal.open("a") as stream:
                        print(json.dumps({"kind": "message", "seq": seq, "record": record}), file=stream)

                if host == "agy":
                    event = {"conversationId": session, "terminationReason": "NO_TOOL_CALL", "executionNum": 0}
                    repeated = {**event, "executionNum": 1}
                    unclean = {**event, "terminationReason": "USER_CANCELED"}
                    decision = "continue"
                else:
                    event = {"hook_event_name": "Stop", "session_id": session, "stop_hook_active": False}
                    repeated = {**event, "stop_hook_active": True}
                    unclean = {**event, "hook_event_name": "SessionEnd"}
                    decision = "block"

                self.assertEqual(evaluate_stop(host, event), {})
                post("Handoff: review accept Send review verdict")
                post("Handoff: review deliver\nWrong session", owner=str(uuid4()))
                self.assertIn(f"{thread}/review", evaluate_stop(host, event)["reason"])
                self.assertEqual(evaluate_stop(host, event)["decision"], decision)
                self.assertEqual(evaluate_stop(host, repeated), {})
                self.assertEqual(evaluate_stop(host, unclean), {})
                enabled.unlink()
                self.assertEqual(evaluate_stop(host, event), {})
                enabled.touch()
                post("Handoff: review wait Waiting for test build")
                self.assertEqual(evaluate_stop(host, event), {})
                post("Handoff: review reopen")
                self.assertEqual(evaluate_stop(host, event)["decision"], decision)
                # The Inbox shell transport can omit the agy host for a native session ID.
                post("Handoff: review deliver\nTest evidence and verdict", author_host=None if host == "agy" else host)
                self.assertEqual(evaluate_stop(host, event), {})
                journal.unlink()
                self.assertEqual(evaluate_stop(host, event), {})
                self.assertIn("handoff check unavailable", (member / "delivery.log").read_text())
