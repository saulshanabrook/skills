import unittest
from uuid import uuid4

from plannotator_workstreams.handoffs import Owner, project_handoffs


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

    def test_historical_wait_and_transfer_need_the_actual_owners(self):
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
