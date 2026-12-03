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

    def test_retired_verbs_cannot_change_ownership_or_evidence(self):
        posts = [
            self.message(self.codex, "Handoff: review accept Report the review") | {"id": "msg_accept"},
            self.message(self.codex, "Handoff: review wait Awaiting msg_question"),
            self.message(self.codex, "Handoff: review reopen"),
            self.message(self.codex, f"Handoff: review transfer claude-code/{self.claude.session}"),
            self.message(self.claude, "Handoff: review take"),
            self.message(self.claude, "Handoff: review deliver\nA peer result"),
        ]
        handoff = project_handoffs(posts)["review"]
        self.assertEqual((handoff.owner, handoff.state, handoff.source_ids), (self.codex, "open", ("msg_accept",)))
