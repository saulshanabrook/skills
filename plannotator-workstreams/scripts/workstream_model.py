"""Executable Workstreams lifecycle rules and their generated reference."""

import argparse
from pathlib import Path

from legacy_compat import LEGACY_AGREEMENT_FIELDS, LEGACY_CHECK_MARKERS, LEGACY_CLOSURES

AGENT_KIND = "agent"
CAPTURE_CLASSES = ("EXPLORE", "CONSENT", "FIX", "ANSWER", "NOTE")
TRACKED_CLASSES = frozenset(("EXPLORE", "CONSENT", "FIX"))
OPERATIONAL_CARDS = frozenset(("action", "run", "secret"))
DECISION = "decision"
REOPEN = "reopened"
CLOSURES = ("closed", *LEGACY_CLOSURES)
CHECK_MARKERS = ("Measured", *LEGACY_CHECK_MARKERS)
SHIPPED = "Shipped"
PARTIAL = "Partial"
CHECK_OUTCOMES = ("working", "adjust", "reopen")
DELIVERY_REACHES = ("local", "branch", "main", "released")
AGREEMENT_FIELDS = ("Working if", "Review date", "Live", "Consent", "Implementation", *LEGACY_AGREEMENT_FIELDS)
LINK_MARKERS = {
    "Applies": (
        "msg_answer, msg_question/q-key",
        "Records follow-through on a native answer batch or a single answered card in a decision or capture.",
    ),
    "Corrects capture": ("msg_bad", "Retires the warning for the valid replacement slot named in Topic:."),
    "Topic": ("msg_capture/T1", "Links work or a question to a topic. A restated capture reclassifies it."),
    "Resolves": ("msg_capture/T1, msg_capture/T2", "Links a decision or closing note to its topics."),
    "Implements": (
        "msg_decision, msg_capture/T1",
        "Links delivery evidence to decision revisions or direct FIX topics with no decision.",
    ),
    "Supersedes": ("msg_old", "Marks an earlier decision revision as replaced."),
}

# Ordered guards take facts from the Inbox projection. A dynamic result takes
# its label from the matched fact (the current decision's computed stage).
DECISION_RULES = (
    ("replaced", "Superseded", "A later decision supersedes this revision"),
    ("attested", "Shipped", "A linked report attests full delivery"),
    ("reported", "Implementation reported", "At least one delivery report is linked"),
    (None, "Decided", "A decision is recorded"),
)
TOPIC_RULES = (
    ("reopened", "Reopened", "An agent reopened this topic after its current decision"),
    ("revision_stage", None, "A current decision revision exists"),
    ("closed", "Closed", "Closed explicitly or reclassified out of tracked work"),
    ("direct_shipped", "Shipped", "A report attests full delivery of a FIX with no decision"),
    ("direct_reported", "Implementation reported", "A delivery report targets a FIX with no decision"),
    ("waiting", "Waiting", "A linked question is open or has an unsent pick"),
    ("exploring", "Exploring", "A linked contribution or question started this round"),
    (None, "Captured", "A tracked topic has been captured"),
)

STAGE_STYLES = {
    "Captured": "cyan",
    "Exploring": "cyan",
    "Reopened": "cyan",
    "Waiting": "yellow",
    "Open": "yellow",
    "Pending": "yellow",
    "Answered": "green",
    "Decided": "cyan",
    "Implementation reported": "cyan",
    "Shipped": "green",
    "Recorded": "cyan",
    "Consented": "cyan",
    "Live": "green",
    "Implemented": "green",
    "Reported (no ref)": "cyan",
    "Implemented (local)": "green",
    "Implemented (branch)": "green",
    "Closed": "dim",
    "Skipped": "dim",
    "Superseded": "dim",
    "Withdrawn": "dim",
    "Unknown": "dim",
}
TEXTUAL_STAGE_STYLES = {
    stage: f"ansi_bright_{style}" if style != "dim" else style for stage, style in STAGE_STYLES.items()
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

# The process arrows describe possible authoring sequences. Dotted paths show
# examples outside the replay assertions, including actions before capture.
PROCESS_DIAGRAM = """flowchart TD
    request["Person raises a request"] -.-> triage["Agent captures and triages"]
    triage -. "ANSWER / NOTE" .-> direct["Answer or note"]
    triage -->|"EXPLORE / CONSENT / FIX"| captured["Captured"]
    direct -->|"Reclassify as tracked work"| captured
    captured -->|"Direct FIX: Implements: + Shipped:"| fixed["Shipped (direct fix)"]
    captured -->|"Linked contribution"| exploring["Exploring"]
    exploring -->|"Open or picked question"| waiting["Waiting"]
    waiting -->|"Answer sent or recorded from a reply"| exploring
    exploring -->|"decision: + Resolves:"| decided["Decision recorded"]
    decided -->|"Implements:"| reported["Implementation reported"]
    decided -->|"Implements: + Shipped:"| shipped["Shipped"]
    reported -. "Later attested report" .-> shipped
    reported -->|"Supersedes: + decision:"| decided
    shipped -->|"reopened: + Topic: or Resolves:"| reopened["Reopened"]
    reopened -->|"Supersedes: + decision:"| decided
    decided -->|"closed: / dropped: + Resolves:"| closed["Closed"]
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a"""

STORAGE_DIAGRAM = (
    """flowchart TD
    subgraph native["1 · Stored by Plannotator Inbox"]
        inbox["Thread and ordered messages<br/>Native questions, answers and steps"]
    end
    subgraph projection["2 · Derived by Workstreams"]
        topics["Topics → current decision and prior revisions<br/>"""
    """Implementation and measurements → decision or direct fix"]
        routing["Recipient routing<br/>To: and native replies or tags"]
    end
    subgraph local["3 · Stored locally by Workstreams"]
        registration["Registration links thread + host + session<br/>Cursor and enabled flag control delivery"]
    end
    inbox -->|"Parse lifecycle markers and question state"| topics
    inbox -->|"Read recipients"| routing
    routing -->|"Check subscription and advance cursor"| registration
    session["Native harness session<br/>Displayed in an iTerm2 pane or tab"] -. "Session ID" .-> registration
    classDef default fill:#f1f5f9,stroke:#64748b,color:#0f172a
    style native fill:#fff,stroke:#94a3b8,color:#0f172a
    style projection fill:#fff,stroke:#94a3b8,color:#0f172a
    style local fill:#fff,stroke:#94a3b8,color:#0f172a"""
)


BEGIN = "<!-- workstream-model:begin -->"
END = "<!-- workstream-model:end -->"
REFERENCE = Path(__file__).resolve().parents[1] / "references" / "collaboration.md"


def question_reply_id(question):
    """Return the native answer source for a submitted choice or a prose reply."""
    if question["state"] == "sent":
        return question.get("sent_reply_id")
    if question["state"] == "answered_in_reply":
        return (question.get("answered_in_reply") or {}).get("reply_id")
    return None


def project_stage(rules, **facts):
    for fact, stage, _ in rules:
        if fact is None or facts[fact]:
            return stage if stage is not None else facts[fact]
    raise ValueError("Projection rules need a fallback")


def render_reference():
    lines = [
        "### Executable lifecycle model",
        "",
        "**How work moves over time**",
        "",
        "```mermaid",
        PROCESS_DIAGRAM,
        "```",
        "",
        "Solid arrows have replay coverage. Dotted arrows show other possible workflow paths.",
        "Any topic with a current decision can reopen, including before delivery. Closing a topic",
        "clears its current decision. A replaced decision revision is marked `Superseded`, while",
        "the topic row shows the replacement's stage.",
        "",
        "**Where the data lives**",
        "",
        "```mermaid",
        STORAGE_DIAGRAM,
        "```",
        "",
        "- Plannotator stores the native thread, messages, questions, and steps under",
        "  `~/.plannotator/inbox/projects/` by default (`messages.jsonl`, `questions.jsonl`, `steps.jsonl`).",
        "- Workstreams reads agent markers to identify topics by `msg_capture/T1` and decisions by",
        "  message ID. A revision can resolve several topics, and each topic has at most one current",
        "  revision. A delivery report names the revisions or direct FIX topics it implements.",
        "- Workstreams stores `registration.json`, `cursor.json`, and the `enabled` flag under",
        "  `~/.local/state/plannotator-workstreams/<thread>/<host>/<session>/` by default.",
        "  Each harness owns its native sessions and transcripts. iTerm2 displays their panes or tabs.",
        "",
        "**How the browser chooses a label**",
        "",
        "Every read evaluates the facts below in order within each scope. A native question can",
        "have a different state from the topic that groups it.",
        "",
    ]
    lines.extend(("| Scope | First matching fact | Stage |", "| --- | --- | --- |"))
    for scope, rules in (("Decision revision", DECISION_RULES), ("Topic", TOPIC_RULES)):
        lines.extend(
            f"| {scope} | {description} | {stage or 'Current revision stage'} |" for _, stage, description in rules
        )
    lines.append("")

    lines.extend(
        (
            f"Lifecycle markers are recorded by Inbox authors of kind `{AGENT_KIND}`.",
            "The person can steer in prose or answer a native question.",
            "",
            "| Marker | Effect |",
            "| --- | --- |",
            f"| `T1: Title — Need → EXPLORE` | Captures a topic. Classes are {', '.join(CAPTURE_CLASSES)}. "
            f"Tracked classes: {', '.join(cls for cls in CAPTURE_CLASSES if cls in TRACKED_CLASSES)}. |",
            f"| `{DECISION}: Outcome` | Records a decision revision. |",
            *(f"| `{name}: {example}` | {effect} |" for name, (example, effect) in LINK_MARKERS.items()),
            "| `Topic: T1` | Links a question to a slot captured in the same message. |",
            f"| `{REOPEN}: Reason` | Reopens a decided topic named in `Topic:` or `Resolves:`. "
            "The previous decision and delivery reports remain readable until a new decision or closure. |",
            f"| {' / '.join(f'`{marker}: Reason`' for marker in CLOSURES)} | Closes topics named in `Resolves:`. |",
            f"| `{SHIPPED}: Summary` | Attests completion for all targets named in the report's "
            "`Implements:` header. |",
            "| `Working if: Criterion` / `Review date: Date or condition` | "
            "Records an outcome criterion or review term on a decision. |",
            "| `Consent: Evidence` / `Live: Evidence` | Records evidence of consent or that a decision is in effect. |",
            "| `Implementation: none` | Records that no deliverable is expected. |",
            "| `Topic: msg_decision` + `Withdrawn: Reason` | "
            "Withdraws that exact decision revision and retains its implementation and measurements. |",
            "| `Ref: Reference` / `Reach: local` | "
            "Names a delivery reference and its reported destination independently. "
            "Allowed reach: " + ", ".join(DELIVERY_REACHES) + ". |",
            "| `Topic: msg_decision` + `Measured: working — Evidence` | "
            "Records a measurement of the outcome on that revision "
            "or a direct FIX topic. Outcomes: " + ", ".join(CHECK_OUTCOMES) + ". |",
            "| `Partial: Summary` | Records a delivered slice of the linked work with optional `Ref:` and `Reach:`. "
            "Only a `Shipped:` attestation completes its target. |",
            "| `Aim: Statement` | Records the current aim in the owning thread after the team has established it. "
            "A revision uses `Supersedes: msg_previous_aim` and `Review date:`. |",
            "",
            "Start with `Partial:` when work remains. Use `Shipped:` only when the whole target is done.",
            "A report with both markers is flagged and does not complete the target.",
            "Delivery references and reach are reported by the author. The projection does not resolve them.",
            "Delivery fields can also appear together at the end of the attestation, as in",
            "`Shipped: Added the cache (ref: c0ffee1, reach: branch)`.",
            "Each measurement names one target. A missing or ambiguous target is flagged.",
            "A measurement asking to reopen leaves the existing decision in place until a reopening is recorded.",
            "Older `Review-after:`, `In effect:`, `Delivery: none`, and `Checked:` markers remain readable.",
            "Some historical reports name a commit in prose. A published commit or local commit",
            "can be shown as reported evidence when the report names it explicitly.",
            "",
            "Operational cards and questions without a tracked topic stay in Inbox. A question with",
            "no explicit link can attach to the sole tracked topic captured in its own message.",
            "",
            "| Native question state | Display | Waits on person |",
            "| --- | --- | --- |",
            *(
                f"| `{state}` | {label}{f' ({detail})' if detail else ''} | {'Yes' if waiting else 'No'} |"
                for state, (label, detail, waiting) in QUESTION_STATES.items()
            ),
            f"| Other | {UNKNOWN_QUESTION_STATE[0]} (native state) | No |",
        )
    )
    return "\n".join(lines)


def synced_reference(text):
    before, start, remainder = text.partition(BEGIN)
    _, end, after = remainder.partition(END)
    if not start or not end:
        raise ValueError("Lifecycle reference must contain both model block markers")
    return f"{before}{start}\n\n{render_reference()}\n\n{end}{after}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write", action="store_true", help="Update the generated reference block")
    action.add_argument("--check", action="store_true", help="Check the committed reference block for drift")
    args = parser.parse_args()
    if args.write or args.check:
        original = REFERENCE.read_text(encoding="utf-8")
        updated = synced_reference(original)
        if args.write:
            REFERENCE.write_text(updated, encoding="utf-8")
        elif original != updated:
            parser.exit(1, "Lifecycle reference drifted; run scripts/workstream_model.py --write\n")
    else:
        print(render_reference())
