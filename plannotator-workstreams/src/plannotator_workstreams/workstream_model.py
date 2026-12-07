"""Shared Workstreams lifecycle rules."""

from typing import Any

type InboxQuestion = dict[str, Any]

AGENT_KIND = "agent"
CAPTURE_CLASSES = ("EXPLORE", "CONSENT", "FIX", "ANSWER", "NOTE")
TRACKED_CLASSES = frozenset(("EXPLORE", "CONSENT", "FIX"))
OPERATIONAL_CARDS = frozenset(("action", "run", "secret"))
DECISION = "decision"
SHIPPED = "Shipped"
PARTIAL = "Partial"
DELIVERY_REACHES = ("local", "branch", "main", "released")
AGREEMENT_FIELDS = ("Implementation", "Review date")
LINK_MARKERS = {
    "Applies": "msg_answer, msg_question/q-key",
    "Topic": "msg_capture/T1",
    "Resolves": "msg_capture/T1, msg_capture/T2",
    "Implements": "msg_decision, msg_capture/T1",
    "Supersedes": "msg_old",
}

# Guards run in order within each scope. A dynamic stage uses its fact as the label.
TRANSITIONS = {
    "Decision revision": (
        ("replaced", "Superseded"),
        ("withdrawn", "Withdrawn"),
        ("attested", "Shipped"),
        ("reported", "Implementation reported"),
        (None, "Decided"),
    ),
    "Topic": (
        ("reopened", "Reopened"),
        ("revision_stage", None),
        ("closed", "Closed"),
        ("direct_shipped", "Shipped"),
        ("direct_reported", "Implementation reported"),
        ("waiting", "Waiting"),
        ("exploring", "Exploring"),
        (None, "Captured"),
    ),
}

COMPLETED_STAGES = frozenset(("Shipped", "Closed", "Superseded", "Withdrawn"))
# Each value is (stage, display detail, waits on person).
UNKNOWN_QUESTION_STATE = ("Unknown", "", False)
QUESTION_STATES = {
    "open": ("Open", "", True),
    "picked": ("Pending", "unsent pick", True),
    "sent": ("Answered", "", False),
    "answered_in_reply": ("Answered", "in reply", False),
    "skipped": ("Skipped", "", False),
    "closed": ("Closed", "", False),
    "superseded": ("Superseded", "", False),
}


def question_reply_id(question: InboxQuestion) -> str | None:
    """Return the native answer source for a submitted choice or a prose reply."""
    if question["state"] == "sent":
        return question.get("sent_reply_id")
    if question["state"] == "answered_in_reply":
        return (question.get("answered_in_reply") or {}).get("reply_id")
    return None


def project_stage(scope: str, **facts: bool | str) -> str:
    for guard, stage in TRANSITIONS[scope]:
        # Fallbacks name a fixed stage. The only dynamic stage uses the revision's stage string.
        if guard is None:
            return stage  # ty: ignore[invalid-explicit-return]
        if facts[guard]:
            return stage if stage is not None else facts[guard]  # ty: ignore[invalid-explicit-return]
    raise ValueError("Lifecycle transitions need a fallback")
