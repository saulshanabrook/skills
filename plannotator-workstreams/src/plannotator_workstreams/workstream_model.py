"""Native Inbox question states."""

from typing import Any

type InboxQuestion = dict[str, Any]

OPERATIONAL_CARDS = frozenset(("action", "run", "secret"))
WAITING_STATES = frozenset(("open", "picked"))
QUESTION_STATES = WAITING_STATES | {"sent", "answered_in_reply", "skipped", "closed", "superseded"}


def record_reply_cards(membership: dict[str, set[str]], card_id: str, card: InboxQuestion) -> None:
    """A prior submission still establishes sharedness when the card no longer needs follow-through."""
    for reply in (card.get("sent_reply_id"), (card.get("answered_in_reply") or {}).get("reply_id")):
        if reply:
            membership.setdefault(reply, set()).add(card_id)


def question_reply_id(question: InboxQuestion) -> str | None:
    """Return the native answer source for a submitted choice or a prose reply."""
    if question["state"] == "sent":
        return question.get("sent_reply_id")
    if question["state"] == "answered_in_reply":
        return (question.get("answered_in_reply") or {}).get("reply_id")
    return None
