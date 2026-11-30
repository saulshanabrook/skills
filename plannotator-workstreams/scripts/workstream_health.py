"""Read-only flow, follow-through and native session observations."""

from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
from statistics import median

import team
from session_live import is_session_live
from workstream_model import COMPLETED_STAGES


# A refresh reads a bounded tail rather than replaying arbitrary-size native logs.
NATIVE_LOG_BYTES = 2 * 1024 * 1024
ASK = re.compile(r"(claude(?: code)?|codex|agy|antigravity)\s*\(([^()]+)\)", re.IGNORECASE)
HOST_NAMES = {"claude-code": "claude", "claude code": "claude", "antigravity": "agy"}
TOKEN_FIELDS = {
    "codex": ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens"),
    "claude": ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"),
    "agy": ("input_tokens", "cache_read_tokens", "output_tokens"),
}


def stamp(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is not None:
                return parsed.astimezone(timezone.utc)
        except ValueError:
            pass
    return None


def interval(start, end):
    if start is not None and end is not None and end >= start:
        return int((end - start).total_seconds())
    return None


def flow_and_outcomes(thread, entries, now):
    dates = {message["id"]: stamp(message.get("created_at")) for message in thread["messages"]}
    order = {mid: position for position, mid in enumerate(dates)}
    clocks = {key: [] for key in ("capture_to_first_decision", "current_decision_to_delivery", "delivery_to_measurement")}
    topics = []
    follow_through = []
    for entry in entries:
        if entry.question is not None:
            continue
        topic = entry.topic
        key = topic.key if topic else entry.message_id
        revision = entry.agreement.revision if entry.agreement else None
        capture = dates.get(entry.message_id) if topic else None
        is_open = entry.stage not in COMPLETED_STAGES
        if topic:
            topic_clock = interval(capture, dates.get(topic.revisions[0])) if topic.revisions else None
            if topic_clock is not None:
                clocks["capture_to_first_decision"].append(topic_clock)
            topics.append({
                "id": key, "state": entry.stage, "class": topic.process, "current_decision": revision,
                "revisions": len(topic.revisions), "open_age_seconds": interval(capture, now) if is_open else None,
                "direct_fix": topic.process == "FIX" and revision is None,
            })

        delivered = [report for report in entry.deliveries if report.attested]
        delivery = delivered[0] if delivered else None
        check = entry.checks[-1] if entry.checks else None
        milestone = dates.get(delivery.source["id"]) if delivery else None
        decision_clock = interval(dates.get(revision), milestone)
        if decision_clock is not None:
            clocks["current_decision_to_delivery"].append(decision_clock)
        measured_clock = interval(milestone, dates.get(check.source["id"])) if check else None
        if measured_clock is not None:
            clocks["delivery_to_measurement"].append(measured_clock)

        if topic:
            follow_through.extend({"type": "apply_answer", "source": card.question["sent_reply_id"], "topic": key}
                                  for card in topic.pending_questions)
        if check and check.outcome in ("adjust", "reopen") and entry.stage not in ("Closed", "Superseded", "Withdrawn"):
            delivery_after_check = [report.source["id"] for report in delivered
                                    if order[report.source["id"]] > order[check.source["id"]]]
            follow_through.append({"type": "remeasure" if delivery_after_check else "outcome_needs_follow_through",
                                   "topic": key, "source": check.source["id"], "deliveries": delivery_after_check,
                                   "outcome": check.outcome})
        if entry.agreement and entry.stage not in ("Closed", "Superseded", "Withdrawn"):
            term = entry.agreement.review_after
            try:
                due = date.fromisoformat(term) if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", term) else None
            except ValueError:
                due = None
            if term and (due is None or (due <= now.date() and
                          (not check or not dates.get(check.source["id"]) or dates[check.source["id"]].date() < due))):
                follow_through.append({"type": "review_due" if due else "review_term_manual", "topic": key,
                                       "source": revision, "term": term})
    follow_through.extend({"type": "unlinked_delivery", "source": message_id}
                          for message_id, warning in entries.record_warnings if warning.startswith("Unlinked delivery"))
    flow = {
        "topics": topics, "counts": dict(Counter(topic["state"] for topic in topics)),
        "clocks": {key: {"samples": len(values), "median_seconds": median(values) if values else None}
                   for key, values in clocks.items()},
    }
    return flow, follow_through


def asks_without_reply(messages):
    """A direct reply is observable; prose quality or acceptance is a human judgment."""
    asks = []
    replies = set()
    for message in messages:
        author = message.get("author") or {}
        if author.get("kind") != "agent":
            continue
        host = author.get("host")
        host = HOST_NAMES.get(host, host)
        if host and message.get("reply_to"):
            replies.add((message["reply_to"], host))
        body = team.message_content(message.get("body") or "")
        for line in team.unfenced_lines(body):
            if line and line.startswith("Asks: "):
                value = line.removeprefix("Asks: ")
                matches = list(ASK.finditer(value))
                if not ASK.sub("", value).strip(" ,\t"):
                    asks.extend({"type": "ask_without_direct_reply", "source": message["id"],
                                 "host": HOST_NAMES.get(match[1].lower(), match[1].lower()),
                                 "request": match[2].strip()} for match in matches)
                break
    return [ask for ask in asks if (ask["source"], ask["host"]) not in replies]


def native_observations(path, host, session):
    latest = activity = None
    usage = {}
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        offset = max(0, size - NATIVE_LOG_BYTES)
        stream.seek(offset)
        tail = stream.read(size - offset)
        if offset:
            stream.seek(offset - 1)
            if stream.read(1) != b"\n":
                tail = tail.partition(b"\n")[2]
        for line in tail.splitlines(keepends=True):
            if not line.endswith(b"\n"):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            when = stamp(row.get("timestamp") or row.get("created_at"))
            if when and (latest is None or when > latest):
                latest = when
            kind = row.get("type")
            payload = row.get("payload") or {}
            message = row.get("message") or {}
            if host == "codex":
                event = payload.get("type") if isinstance(payload, dict) else None
                if kind == "event_msg" and event in ("task_started", "task_complete", "turn_aborted"):
                    activity = event
                totals = None
                if kind == "event_msg" and event == "token_count":
                    info = payload.get("info") or {}
                    totals = info.get("total_token_usage") if isinstance(info, dict) else None
                elif (kind == "token_usage_record" and isinstance(payload, dict)
                      and payload.get("thread_id") == session):
                    totals = payload.get("thread_token_usage")
                if isinstance(totals, dict):
                    usage["cumulative"] = totals
            elif host == "claude" and row.get("sessionId") == session and not row.get("isSidechain"):
                if kind == "assistant" and isinstance(message, dict):
                    if message.get("stop_reason") == "tool_use":
                        activity = "assistant tool_use"
                    sample = message.get("usage")
                    message_id = message.get("id")
                    if isinstance(message_id, str) and isinstance(sample, dict):
                        # Mirrored assistant blocks share one billable request. Keep its latest fields.
                        usage.setdefault(message_id, {}).update(sample)
                elif kind == "system" and row.get("subtype") == "turn_duration":
                    activity = "turn_duration"
            elif host == "agy":
                if kind in ("PLANNER_RESPONSE", "USER_INPUT", "GENERIC", "ERROR_MESSAGE"):
                    activity = f"{kind} {row.get('status') or ''}".strip()
                if kind == "PLANNER_RESPONSE" and type(row.get("step_index")) is int:
                    usage[row["step_index"]] = row

    counts = {}
    for sample in usage.values():
        for field in TOKEN_FIELDS[host]:
            amount = sample.get(field)
            if type(amount) is int and amount >= 0:
                counts[field] = counts.get(field, 0) + amount
    complete = host == "codex" or not offset
    return {
        "latest_record": latest.isoformat() if latest else None,
        "last_activity": activity, "log_tail_only": bool(offset),
        "token_scope": ("native session" if complete else "observed tail") if counts else None,
        "tokens": counts or None,
        "metered_records": len(usage) if counts else None,
    }


def runtime_and_usage(thread):
    sessions = []
    for path in sorted(team.roster_dir(thread["thread_id"]).glob("*/*/registration.json")):
        try:
            registration = json.loads(path.read_text())
            host, session = registration["host"], registration["session"]
            if host not in team.HOSTS or not isinstance(session, str):
                continue
        except (OSError, ValueError, TypeError, KeyError):
            continue
        try:
            presence = "live" if is_session_live(registration) else "offline"
        except (OSError, ValueError, TypeError, KeyError):
            presence = "unknown"
        cursor_bytes = None
        batch_pending = None
        try:
            cursor = json.loads((path.parent / "cursor.json").read_text(encoding="utf-8"))
            journal = Path(registration["journal"]).stat()
            offset = cursor["offset"]
            if type(offset) is int and 0 <= offset <= journal.st_size and journal.st_ino == cursor.get("inode"):
                cursor_bytes = journal.st_size - offset
                batch_pending = bool(cursor.get("pending"))
        except (OSError, ValueError, TypeError, KeyError):
            pass
        observations = None
        try:
            log = Path(registration["log"]).expanduser()
            if log.is_absolute():
                observations = native_observations(log, host, session)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        sessions.append({
            "host": host, "session": session, "presence": presence,
            "delivery_enabled": (path.parent / "enabled").is_file(), "native": observations,
            "project_cursor_bytes_behind": cursor_bytes, "delivery_batch_pending": batch_pending,
        })
    return sessions


def health_snapshot(thread, now=None):
    now = now or datetime.now(timezone.utc)
    entries = team.decision_entries(thread)
    flow, governance = flow_and_outcomes(thread, entries, now)
    governance.extend(asks_without_reply(thread["messages"]))
    return {"version": 1, "thread_id": thread["thread_id"], "as_of": now.isoformat(),
            "flow": flow, "follow_through": governance, "sessions": runtime_and_usage(thread)}


def age(seconds):
    if seconds >= 86400:
        return f"{seconds / 86400:.1f}d"
    if seconds >= 3600:
        return f"{seconds / 3600:.1f}h"
    if seconds >= 60:
        return f"{seconds / 60:.0f}m"
    return f"{seconds:g}s"


def health_sections(snapshot):
    follow_through = snapshot["follow_through"]
    action_counts = Counter(item["type"] for item in follow_through)
    actions = {
        "remeasure": "Adjustments delivered since the last measurement",
        "outcome_needs_follow_through": "Outcomes requesting follow-through",
        "apply_answer": "Answers awaiting an Applies record",
        "review_due": "Calendar reviews with no matching measurement",
        "unlinked_delivery": "Unlinked delivery reports",
        "ask_without_direct_reply": "Asks with no direct reply",
    }
    governance = []
    for kind, label in actions.items():
        count = action_counts[kind]
        if count:
            sample = next(item for item in reversed(follow_through) if item["type"] == kind)
            governance.append(f"{label} · {count}\n  Source {sample['source']}")
    if not governance:
        governance.append("No follow-through signals in the current records.")
    if action_counts["ask_without_direct_reply"]:
        governance.append("Check the source for replies posted separately.")
    if action_counts["review_term_manual"]:
        governance.append(f"{action_counts['review_term_manual']} free-text review terms · see --json")
    governance.append("Review of shipped revisions needs source inspection.")

    flow = snapshot["flow"]
    topics = flow["topics"]
    open_topics = [topic for topic in topics if topic["state"] not in COMPLETED_STAGES]
    flow_lines = [f"{len(topics)} topics · {len(open_topics)} open · {len(topics) - len(open_topics)} settled",
                  f"{sum(topic['direct_fix'] for topic in topics)} direct fixes · "
                  f"{sum(max(0, topic['revisions'] - 1) for topic in topics)} revisions"]
    oldest = max((topic for topic in open_topics if topic["open_age_seconds"] is not None),
                 key=lambda topic: topic["open_age_seconds"], default=None)
    if oldest:
        flow_lines.append(f"Oldest open · {age(oldest['open_age_seconds'])}\n  {oldest['id']}")
    for label, clock in zip(("Capture → decision", "Decision → delivery", "Delivery → measurement"),
                            flow["clocks"].values()):
        middle = clock["median_seconds"]
        flow_lines.append(f"{label} · {age(middle) + ' median' if middle is not None else '—'}"
                          f" · n={clock['samples']}")

    sessions = snapshot["sessions"]
    covered = sum(bool(row["native"] and row["native"]["tokens"]) for row in sessions)
    usage = [f"Token data for {covered} of {len(sessions)} registered sessions.",
             "See --json for session counters and which logs are partial."]
    runtime = []
    for row in sessions:
        native = row["native"] or {}
        activity = native.get("last_activity") or "native activity unavailable"
        delivery = " · delivery paused" if not row["delivery_enabled"] else ""
        lag = interval(stamp(native.get("latest_record")), stamp(snapshot["as_of"]))
        fresh = f" · last log {age(lag)} ago" if lag is not None else ""
        runtime.append(f"{row['host']} · {row['presence']}{delivery} · {activity}{fresh}")
        if row.get("delivery_batch_pending"):
            runtime.append("  Delivery batch awaiting acknowledgment")
        elif row.get("project_cursor_bytes_behind"):
            runtime.append(f"  Project journal cursor {row['project_cursor_bytes_behind']:,} bytes behind")
    return [("Follow-through", governance), ("Flow", flow_lines), ("Runtime", runtime or ["No registered sessions."]),
            ("Usage", usage)]
