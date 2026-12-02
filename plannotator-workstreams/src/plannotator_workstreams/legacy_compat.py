"""Spellings retained when reading existing Workstreams records."""

import re

LEGACY_CLOSURES = ("dropped",)
HISTORICAL_LINK_MARKERS = ("Corrects capture",)
HISTORICAL_AGREEMENT_FIELDS = ("Working if", "Live", "Consent", "Review-after", "In effect", "Delivery")
HISTORICAL_OUTCOME_MARKERS = ("Measured", "Checked")
HISTORICAL_OUTCOMES = ("working", "adjust", "reopen")
HISTORICAL_HANDOFF_ACTIONS = ("wait", "reopen", "transfer", "take")
LEGACY_NATIVE_HOSTS = {"claude-code": "claude", "antigravity": "agy"}
LEGACY_ASK_HOSTS = {**LEGACY_NATIVE_HOSTS, "claude code": "claude"}

# Older reports put delivery evidence in the summary or in prose.
INLINE_DELIVERY = re.compile(r" \((ref|reach):\s*([^()]+)\)\s*$", re.IGNORECASE)
LEGACY_DELIVERY = re.compile(
    r"(?:^Published (?:in|as) |^(?:Shipped:[ \t]+)?Local commit )"
    r"[\x60]*([a-f0-9]{7,40})\b(.*)",
    re.IGNORECASE,
)
COMMIT_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/commit/[a-f0-9]{7,40}(?=$|[)> \t])", re.IGNORECASE)


def legacy_capture_fields(title: str, separator: str, need: str) -> tuple[str, str]:
    """Older backlog captures put a label before the title and optional need."""
    if title == "Backlog" and separator.strip() == "—":
        backlog_title, _, backlog_need = need.partition(" — ")
        if backlog_title.strip():
            return backlog_title.strip(), backlog_need.strip()
    return title, need
