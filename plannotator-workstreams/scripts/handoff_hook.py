"""Native turn-end adapters for explicit Workstreams handoffs."""

import json
from pathlib import Path
import sys
from datetime import datetime, timezone

import handoffs
import team


def evaluate_stop(host, event):
    if host == "agy":
        if (
            event.get("terminationReason") != "NO_TOOL_CALL"
            or event.get("fullyIdle") is False
            or event.get("continuationActive") is True
            or event.get("executionNum", 0) != 0
        ):
            return {}
        session = event.get("conversationId")
        decision = "continue"
    else:
        if event.get("hook_event_name") != "Stop" or event.get("stop_hook_active") is not False:
            return {}
        session = event.get("session_id")
        decision = "block"

    owner = handoffs.native_owner(host, session)
    if owner is None:
        return {}
    pending = []
    root = team.workstreams_state_dir()
    for enabled in sorted(root.glob(f"msg_*/{owner.host}/{owner.session}/enabled")):
        member = enabled.parent
        thread = member.parents[1].name
        try:
            entries = handoffs.session_handoffs(thread, owner)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            try:
                with (member / "delivery.log").open("a", encoding="utf-8") as log:
                    print(
                        f"{datetime.now(timezone.utc).isoformat()} handoff check unavailable: {type(exc).__name__}",
                        file=log,
                    )
            except OSError:
                pass
            continue
        if enabled.is_file():
            pending.extend(
                f"{thread}/{key}"
                for key, item in sorted(entries.items())
                if item.owner == owner and item.state == "open"
            )
    if not pending:
        return {}
    return {
        "decision": decision,
        "reason": "An Inbox handoff is still open (" + ", ".join(pending[:5]) + "). "
        "Post the result, record a named wait, or complete an accepted transfer using its Handoff marker.",
    }


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in team.HOSTS:
        sys.exit("Usage: workstream-stop-hook {codex,claude,agy}")
    try:
        event = json.load(sys.stdin)
    except (OSError, ValueError):
        event = None
    print(json.dumps(evaluate_stop(sys.argv[1], event) if isinstance(event, dict) else {}))


if __name__ == "__main__":
    main()
