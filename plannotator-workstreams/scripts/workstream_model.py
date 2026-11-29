"""Executable Workstreams lifecycle rules and their generated reference."""

import argparse
from pathlib import Path


AGENT_KIND = "agent"
CAPTURE_CLASSES = ("EXPLORE", "CONSENT", "FIX", "ANSWER", "NOTE")
TRACKED_CLASSES = frozenset(CAPTURE_CLASSES[:2])
DECISION = "decision"
CLOSURES = ("closed", "dropped")
SHIPPED = "Shipped"
LINK_MARKERS = {
    "Topic": ("msg_capture/T1", "Links work or a question to a topic. A restated capture reclassifies it."),
    "Resolves": ("msg_capture/T1, msg_capture/T2", "Links a decision or closing note to its topics."),
    "Implements": ("msg_decision", "Links delivery evidence to specific decision revisions."),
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
    ("revision_stage", None, "A current decision revision exists"),
    ("closed", "Closed", "Closed explicitly or reclassified out of tracked work"),
    ("waiting", "Waiting", "A linked question is open or has an unsent pick"),
    ("exploring", "Exploring", "A linked contribution or question started this round"),
    (None, "Captured", "A tracked topic has been captured"),
)

STAGE_STYLES = {
    "Captured": "cyan", "Exploring": "cyan", "Waiting": "yellow",
    "Open": "yellow", "Pending": "yellow", "Answered": "green",
    "Decided": "cyan", "Implementation reported": "cyan", "Shipped": "green",
    "Closed": "dim", "Superseded": "dim", "Unknown": "dim",
}
TEXTUAL_STAGE_STYLES = {
    stage: f"ansi_bright_{style}" if style != "dim" else style
    for stage, style in STAGE_STYLES.items()
}
OPEN_TOPIC_STAGES = frozenset(stage for _, stage, _ in TOPIC_RULES if stage not in (None, "Closed"))
# Each value is (stage, display detail, waits on person).
UNKNOWN_QUESTION_STATE = ("Unknown", "", False)
QUESTION_STATES = {
    "open": ("Open", "", True),
    "picked": ("Pending", "unsent pick", True),
    "sent": ("Answered", "", False),
    "closed": ("Closed", "", False),
    "superseded": ("Superseded", "", False),
}

# The ERD describes identity and links, including references that share one
# Inbox message. It does not prescribe a separate store.
ENTITIES = {
    "THREAD": ("string id PK",),
    "MESSAGE": ("string id PK", "string thread_id FK", "string author_kind"),
    "TOPIC": ("string capture_id PK,FK", "string slot PK", "string process"),
    "QUESTION": ("string message_id PK,FK", "string key PK", "string state"),
    "DECISION_REVISION": ("string message_id PK,FK", "string outcome"),
    "DELIVERY_REPORT": ("string message_id PK,FK", "boolean attests_completion"),
}
RELATIONS = (
    ("THREAD", "||--o{", "MESSAGE", "orders"),
    ("MESSAGE", "||--o{", "TOPIC", "captures"),
    ("MESSAGE", "||--o{", "QUESTION", "carries"),
    ("MESSAGE", "||--o|", "DECISION_REVISION", "records"),
    ("MESSAGE", "||--o|", "DELIVERY_REPORT", "records"),
    ("TOPIC", "o|--o{", "QUESTION", "groups"),
    ("DECISION_REVISION", "}o--o{", "TOPIC", "resolves"),
    ("DECISION_REVISION", "o|--o{", "TOPIC", "is current for"),
    ("DECISION_REVISION", "o|--o{", "DECISION_REVISION", "supersedes"),
    ("DELIVERY_REPORT", "}o--|{", "DECISION_REVISION", "implements"),
)

BEGIN = "<!-- workstream-model:begin -->"
END = "<!-- workstream-model:end -->"
REFERENCE = Path(__file__).resolve().parents[1] / "references" / "collaboration.md"


def project_stage(rules, **facts):
    for fact, stage, _ in rules:
        if fact is None or facts[fact]:
            return stage if stage is not None else facts[fact]
    raise ValueError("Projection rules need a fallback")


def projection_diagram(rules):
    yield "stateDiagram-v2"
    yield "    direction TB"
    yield "    [*] --> rule0"
    for index, (fact, stage, description) in enumerate(rules):
        if fact is None:
            yield f'    state "{stage}" as rule{index}'
            continue
        yield f'    state "{description}?" as rule{index}'
        yield f'    state "{stage or "Current revision stage"}" as result{index}'
        yield f"    rule{index} --> result{index}: yes"
        yield f"    rule{index} --> rule{index + 1}: no"


def render_reference():
    lines = [
        "### Executable lifecycle model", "",
        "The model derives each stage from the latest Inbox snapshot. Arrows in the guard diagrams",
        "show evaluation order within a read. They do not represent a required path over time.", "",
        "```mermaid", "erDiagram",
    ]
    for entity, fields in ENTITIES.items():
        lines.extend([f"    {entity} {{", *(f"        {field}" for field in fields), "    }"])
    lines.extend(f'    {left} {edge} {right} : "{verb}"' for left, edge, right, verb in RELATIONS)
    lines.extend(("```", "", "A topic can retain several historical revisions alongside at most one current revision.",
                  "Native question state and the topic's headline stage can differ.", ""))
    for label, rules in (("Decision revision precedence", DECISION_RULES), ("Topic precedence", TOPIC_RULES)):
        lines.extend((f"**{label}**", "", "```mermaid", *projection_diagram(rules), "```", ""))

    lines.extend(("| Scope | First matching fact | Stage |", "| --- | --- | --- |"))
    for scope, rules in (("Decision revision", DECISION_RULES), ("Topic", TOPIC_RULES)):
        lines.extend(f"| {scope} | {description} | {stage or 'Current revision stage'} |"
                     for _, stage, description in rules)
    lines.append("")

    lines.extend((
        f"Lifecycle markers are recorded by Inbox authors of kind `{AGENT_KIND}`.",
        "The person can steer in prose or answer a native question.", "",
        "| Marker | Effect |", "| --- | --- |",
        f"| `T1: Title — Need → EXPLORE` | Captures a topic. Classes are {', '.join(CAPTURE_CLASSES)}. "
        f"Only {' and '.join(cls for cls in CAPTURE_CLASSES if cls in TRACKED_CLASSES)} first enter the live index. |",
        f"| `{DECISION}: Outcome` | Records a decision revision. |",
        *(f"| `{name}: {example}` | {effect} |" for name, (example, effect) in LINK_MARKERS.items()),
        f"| {' / '.join(f'`{marker}: Reason`' for marker in CLOSURES)} | Closes topics named in `Resolves:`. |",
        f"| `{SHIPPED}: Summary` | Attests completion for all decisions named in the report's `Implements:` header. |",
        "", "| Native question state | Display | Waits on person |", "| --- | --- | --- |",
        *(f"| `{state}` | {label}{f' ({detail})' if detail else ''} | {'Yes' if waiting else 'No'} |"
          for state, (label, detail, waiting) in QUESTION_STATES.items()),
        f"| Other | {UNKNOWN_QUESTION_STATE[0]} (native state) | No |",
    ))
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
