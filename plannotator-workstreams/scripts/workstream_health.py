"""Read-only flow, follow-through and native session observations."""

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from statistics import median

from handoffs import HANDOFF_ID, message_owner, native_owner, project_handoffs, registered_by_session
from native_idle import agy_idle, codex_idle, codex_top_level, file_version, log_records, stamp
from startup_health import startup_findings
import team
from session_live import is_session_live
from workstream_model import (COMPLETED_STAGES, OPERATIONAL_CARDS, QUESTION_STATES, UNKNOWN_QUESTION_STATE,
                              question_reply_id)


# A refresh reads a bounded tail rather than replaying arbitrary-size native logs.
NATIVE_LOG_BYTES = 2 * 1024 * 1024
ASK = re.compile(r"(claude(?: code)?|codex|agy|antigravity)\s*\(([^()]+)\)", re.IGNORECASE)
CLOSEOUT = re.compile(r"(?:all finished|\*\*all finished\*\*)([.!]?| for \S.*| \([^()]+\)[.!]?)", re.I)
HOST_NAMES = {"claude-code": "claude", "claude code": "claude", "antigravity": "agy"}
TOKEN_FIELDS = {
    "codex": ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens"),
    "claude": ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"),
    "agy": ("input_tokens", "cache_read_tokens", "output_tokens"),
}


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
            follow_through.extend({"type": "apply_answer", "source": question_reply_id(card.question), "topic": key}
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


def codex_turn_event(kind, payload, session):
    """Recognize work and completion on the registered session's root turn."""
    if not isinstance(payload, dict) or payload.get("thread_id", session) != session:
        return None
    root = payload.get("root_turn_id")
    if root is not None and root != payload.get("turn_id"):
        return None
    if kind in ("response_item", "turn_context"):
        return "work"
    if kind == "event_msg":
        event = payload.get("type")
        if event in ("task_complete", "task_started"):
            return event
        if event in ("turn_aborted", "user_message", "agent_message", "agent_reasoning",
                     "item_started", "item_completed", "exec_command_begin", "exec_command_end"):
            return "work"
    return None


def native_observations(path, host, session, now=None):
    latest = activity = completion = None
    last_work = None
    active_turn = None
    usage = {}
    pending_counts_clear = False
    last_pending = None
    initial = file_version(path)
    rows, tail_only, readable_tail = log_records(path, host, NATIVE_LOG_BYTES)
    top_level = False
    for row in rows:
        when = stamp(row.get("timestamp") or row.get("created_at"))
        if when and (latest is None or when > latest):
            latest = when
        kind = row.get("type")
        payload = row.get("payload") or {}
        message = row.get("message") or {}
        end_kind = None
        working = False
        if host == "codex":
            event = payload.get("type") if isinstance(payload, dict) else None
            if kind == "event_msg" and event in ("task_started", "task_complete", "turn_aborted"):
                activity = event
            if kind == "session_meta":
                top_level = codex_top_level(row, session)
                completion = last_work = active_turn = None
            if top_level and not row.get("isSidechain"):
                turn_event = codex_turn_event(kind, payload, session)
                if turn_event == "task_complete":
                    if active_turn is None or active_turn == payload.get("turn_id"):
                        end_kind = turn_event
                        active_turn = None
                elif turn_event:
                    working = True
                    if turn_event == "task_started" or kind == "turn_context":
                        active_turn = payload.get("turn_id")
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
            working = kind == "api-request" and row.get("querySource") == "repl_main_thread"
            if row.get("isSidechain") is False:
                working = working or kind in ("user", "assistant", "progress")
                if kind == "system" and row.get("subtype") == "turn_duration":
                    # Claude emits this boundary even while its background agents are pending.
                    # An absent count is the native no-pending form. Only a known idle
                    # boundary can establish a completion for the handoff comparison.
                    pending_counts_clear = all(type(value) is int and value == 0 for key, value in row.items()
                                               if key.startswith("pending") and key.endswith("Count"))
                    if not pending_counts_clear and when and (last_pending is None or when > last_pending):
                        last_pending = when
                    pending = row.get("pendingBackgroundAgentCount", 0)
                    if type(pending) is int and pending == 0:
                        end_kind = "turn_duration"
                    else:
                        working = True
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
            if when is None:
                readable_tail = False
            if kind in ("PLANNER_RESPONSE", "USER_INPUT", "GENERIC", "ERROR_MESSAGE"):
                activity = f"{kind} {row.get('status') or ''}".strip()
            if kind == "PLANNER_RESPONSE" and type(row.get("step_index")) is int:
                usage[row["step_index"]] = row

        if working:
            completion = None
            if when and (last_work is None or when > last_work):
                last_work = when
        elif end_kind:
            # Pair kind and time from the same record; later metadata cannot date a stop.
            ended = stamp(row.get("timestamp"))
            completion = ({"kind": end_kind, "at": ended.isoformat()}
                          if ended and (last_work is None or ended >= last_work) else None)

    counts = {}
    for sample in usage.values():
        for field in TOKEN_FIELDS[host]:
            amount = sample.get(field)
            if type(amount) is int and amount >= 0:
                counts[field] = counts.get(field, 0) + amount
    complete = host == "codex" or not tail_only
    idle = None
    if readable_tail:
        now = now or datetime.now(timezone.utc)
        try:
            if host == "codex":
                idle = codex_idle(path, session, rows, now, NATIVE_LOG_BYTES)
            elif host == "agy":
                idle = agy_idle(path, session, latest, now)
            elif host == "claude" and pending_counts_clear and completion:
                if last_pending is None or stamp(completion["at"]) >= last_pending:
                    idle = completion
            if idle and file_version(path) != initial:
                idle = None
        except (OSError, ValueError, sqlite3.Error):
            idle = None
    return {
        "latest_record": latest.isoformat() if latest else None,
        "last_activity": activity, "completion": completion, "log_tail_only": tail_only,
        "idle_completion": idle,
        "token_scope": ("native session" if complete else "observed tail") if counts else None,
        "tokens": counts or None,
        "metered_records": len(usage) if counts else None,
    }


def runtime_and_usage(thread, now=None):
    sessions = []
    for path in sorted(team.roster_dir(thread["thread_id"]).glob("*/*/registration.json")):
        try:
            registration = json.loads(path.read_text())
            host, session = registration["host"], registration["session"]
            if (host not in team.HOSTS or host != path.parent.parent.name or session != path.parent.name or
                    registration.get("thread", thread["thread_id"]) != thread["thread_id"] or
                    native_owner(host, session) is None):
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
                observations = native_observations(log, host, session, now)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        pending_children = []
        for receipt in (path.parent / "handoffs").glob("*.json"):
            try:
                child = json.loads(receipt.read_text())["child_id"]
                if not isinstance(child, str) or not HANDOFF_ID.fullmatch(child):
                    raise ValueError("Invalid delegated child ID")
                if not receipt.with_name(f"{receipt.stem}.{child}.done").is_file():
                    pending_children.append(receipt.stem)
            except (OSError, TypeError, ValueError, KeyError):
                pending_children = None
                break
        sessions.append({
            "host": host, "session": session, "presence": presence, "project": registration.get("project"),
            "pending_children": pending_children,
            "delivery_enabled": (path.parent / "enabled").is_file(), "native": observations,
            "project_cursor_bytes_behind": cursor_bytes, "delivery_batch_pending": batch_pending,
        })
    return sessions


def topic_refs(message, question=None):
    headers = team.record_headers(message.get("body") or "")[0]
    if question:
        context = team.record_headers(question.get("context") or "")[0]
        if "topic" in context:
            headers = context
    return {f"{message['id']}/{ref.upper()}" if team.LOCAL_TOPIC.fullmatch(ref) else ref
            for ref in headers.get("topic", ())}


def handoff_findings(messages, registered, owners, handoffs, now):
    """Compare open Inbox acceptances with witnessed completions from their current owners."""
    by_id = {message["id"]: message for message in messages}
    positions = {mid: index for index, mid in enumerate(by_id)}
    questions = defaultdict(list)
    for message in messages:
        for question in message.get("questions") or ():
            if (question.get("kind") in OPERATIONAL_CARDS or question["key"].startswith("a-") or
                    not QUESTION_STATES.get(question["state"], UNKNOWN_QUESTION_STATE)[2]):
                continue
            owner = message_owner(message, owners)
            if owner in registered:
                questions[owner].append((message["id"], message.get("reply_to"), topic_refs(message, question)))
    findings = []
    open_count = comparable = 0
    for key, handoff in handoffs.items():
        if handoff.state != "open":
            continue
        open_count += 1
        row = registered.get(handoff.owner)
        if not row or row["presence"] != "live" or not row["delivery_enabled"]:
            continue
        completion = (row["native"] or {}).get("completion")
        source = by_id[handoff.obligation_source]
        start = stamp(source.get("created_at"))
        end = stamp(completion["at"]) if completion else None
        if not start or not end or end > now:
            continue
        comparable += 1
        if start < end:
            scope = topic_refs(source) or topic_refs(by_id[handoff.acceptance_source])
            origins = (handoff.obligation_source, handoff.acceptance_source)
            if any(not scope.isdisjoint(topics) if scope and topics else
                   mid in origins or reply in origins or positions[mid] >= positions[source["id"]]
                   for mid, reply, topics in questions[handoff.owner]):
                continue
            findings.append({"type": "stopped_owing", "handoff": key,
                             "host": handoff.owner.host, "session": handoff.owner.session,
                             "source": handoff.obligation_source, "obligation_at": start.isoformat(),
                             "completion": completion})
    return findings, {"recorded_acceptances": len(handoffs), "open_recorded_acceptances": open_count,
                      "comparable_open_acceptances": comparable, "observed_stopped_owing": len(findings)}


def workstream_activity(messages, entries, handoffs, owners, asks):
    """Find a current work source without treating general agent conversation as steering."""
    positions = {post["id"]: index for index, post in enumerate(messages)}
    done = -1
    scoped_closeouts = {}
    people = set()
    handled = set()
    settled = []
    active = {}
    blockers = []
    for index, post in enumerate(messages):
        mid = post["id"]
        if post["author"]["kind"] == "person":
            if post.get("body") or post.get("attachments"):
                people.add(mid)
            continue
        if post["author"]["kind"] != "agent":
            continue
        headers, _, _, _, body = team.record_headers(post.get("body") or "")
        handled.update(headers.get("applies", ()))
        if post.get("reply_to"):
            handled.add(post["reply_to"])
        if message_owner(post, owners):
            for line in team.unfenced_lines(body):
                if line:
                    line = line.rstrip()
                    if line.startswith("**") and line.endswith("**"):
                        line = line[2:-2]
                    if close := CLOSEOUT.fullmatch(line):
                        if close[1] in ("", ".", "!"):
                            done = index
                        else:
                            scoped_closeouts[mid] = set(headers.get("topic", ())) | set(headers.get("implements", ()))
                        break
        for card in post.get("questions") or ():
            if (card.get("kind") not in OPERATIONAL_CARDS and not card["key"].startswith("a-")
                    and QUESTION_STATES.get(card["state"], UNKNOWN_QUESTION_STATE)[2]):
                blockers.append({"reason": "waiting for person", "source": mid, "question": card["key"]})

    partial_topics = defaultdict(list)
    for mid, warning in entries.record_warnings:
        if warning.startswith("Unlinked delivery"):
            post = messages[positions[mid]]
            headers, _, _, _, body = team.record_headers(post.get("body") or "")
            if any(line and team.PARTIAL_SUMMARY.match(line) for line in team.unfenced_lines(body)):
                for ref in headers.get("topic", ()):
                    partial_topics[ref].append(mid)

    for entry in entries:
        if not entry.topic:
            continue
        topic = entry.topic
        sources = {entry.message_id, *topic.sources, *topic.revisions}
        sources.update(report.source["id"] for report in entry.deliveries)
        activation = topic.revision or entry.message_id
        partials = [report.source["id"] for report in entry.deliveries if report.partial]
        partials.extend(partial_topics[topic.key])
        partials.extend(partial_topics[topic.revision])
        shipped = [report.source["id"] for report in entry.deliveries if report.attested]
        if entry.stage == "Shipped" and partials:
            # The lifecycle board retains the earlier shipment even after a new Partial.
            latest = max([*partials, *shipped], key=positions.__getitem__)
            if latest in partials:
                active[latest] = topic.key
                continue
        if entry.stage in COMPLETED_STAGES or (entry.agreement and entry.agreement.no_delivery
                                                and entry.stage != "Reopened"):
            if entry.stage == "Shipped":
                witnesses = shipped
            elif topic.closure:
                witnesses = [mid for mid in topic.sources
                             if team.record_headers(messages[positions[mid]].get("body") or "")[2] == topic.closure]
            else:
                witnesses = [topic.revision or entry.message_id]
            finish = max(witnesses, key=positions.__getitem__, default=entry.message_id)
            scoped = [mid for mid, refs in scoped_closeouts.items()
                      if positions[mid] >= positions[finish] and (topic.key in refs or topic.revision in refs)]
            settled.extend([finish, *scoped])
            if scoped and topic.revision:
                # A scoped closeout can cover a person reply explicitly cited by the shipped
                # decision and addressed to this topic's earlier post. A citation alone is background.
                decision = messages[positions[topic.revision]]
                cited = {ref.strip() for line in team.unfenced_lines(decision.get("body") or "")
                         if line and line.startswith("Sources: ") for ref in line.removeprefix("Sources: ").split(",")}
                for mid in people & cited:
                    parent = topic.sources.get(messages[positions[mid]].get("reply_to"))
                    if positions[mid] < positions[topic.revision] and parent and topic_refs(parent) == {topic.key}:
                        people.discard(mid)
            for mid in sources:
                if positions[mid] > positions[finish]:
                    continue
                post = messages[positions[mid]]
                people.discard(mid)
                for ref in team.record_headers(post.get("body") or "")[0].get("applies", ()):
                    people.discard(ref)
                people.discard(post.get("reply_to"))
            continue
        if partials:
            activation = max([activation, *partials], key=positions.__getitem__)
        if topic.reopening:
            reopened = [mid for mid in topic.sources if team.record_headers(messages[positions[mid]].get("body") or "")[3]]
            activation = max([activation, *reopened], key=positions.__getitem__)
        active[activation] = topic.key

    active.update(dict.fromkeys(people, "person steering"))
    obligations = {}
    for key, handoff in handoffs.items():
        if handoff.state == "waiting":
            wait = next((post["id"] for post in reversed(messages)
                         if post.get("created_at") == handoff.waited_since and message_owner(post, owners) == handoff.owner),
                        handoff.obligation_source)
            blockers.append({"reason": "named handoff wait", "source": wait,
                             "handoff": key, "dependency": handoff.dependency})
        elif handoff.state == "open":
            obligations[handoff.obligation_source] = f"handoff {key}"
    active = {mid: reason for mid, reason in active.items() if positions[mid] > done}
    if not active:
        active = {mid: reason for mid, reason in obligations.items() if positions[mid] > done}
    blockers = [item for item in blockers if positions[item["source"]] >= done]
    if done >= 0:
        settled.append(messages[done]["id"])
    if not active:
        if blockers:
            return {"state": "waiting", "source": blockers[-1]["source"], "blockers": blockers}
        source = max(settled, key=positions.__getitem__, default=None)
        return {"state": "settled" if source else "unknown", "source": source, "blockers": blockers}
    source = max(active, key=positions.__getitem__)
    state = "waiting" if blockers else "active"
    blockers.extend({"reason": "person steering without a linked response", "source": mid}
                    for mid in people if mid in active and mid not in handled)
    blockers.extend(ask for ask in asks if positions[ask["source"]] >= positions[source])
    return {"state": state, "source": source, "basis": active[source], "blockers": blockers}


def launch_members(roster, now):
    """A receipt can launch only a subset; retain the latest expectation for each host."""
    expected = {}
    known = False
    try:
        for path in sorted((roster / "startup").glob("*.json")):
            attempt = json.loads(path.read_text())
            started = stamp(attempt["started_at"])
            if started is None or attempt["attempt_id"] != path.stem:
                raise ValueError("Invalid launch identity")
            if started > now:
                continue
            for host, member in attempt["hosts"].items():
                if (host not in team.HOSTS or not isinstance(attempt["project"], str)
                        or not isinstance(member.get("prior_sessions"), list)
                        or type(member.get("expects_hello")) is not bool):
                    raise ValueError("Invalid launch member")
                if host not in expected or started >= expected[host][0]:
                    expected[host] = started, attempt, member
                known = True
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        known = False
    return expected, known


def idle_coverage(thread, activity, sessions, handoffs, now):
    roster = team.roster_dir(thread["thread_id"])
    expected, known = launch_members(roster, now)
    members = defaultdict(set)
    for directory in roster.glob("*/*"):
        owner = native_owner(directory.parent.name, directory.name)
        if owner:
            members[owner.host].add(owner.session)
    for row in sessions:
        members[row["host"]].add(row["session"])
    owners = registered_by_session(native_owner(host, sid) for host, sids in members.items() for sid in sids)
    for post in thread["messages"]:
        who = message_owner(post, owners)
        if who:
            members[who.host].add(who.session)
        elif post["author"]["kind"] == "agent" and post["author"].get("session"):
            known = False

    # A quiet piece can complete after its peers stop. Only new work/routed input
    # changes the boundary against which their own native stops must be checked.
    messages = thread["messages"]
    start = next(i for i, post in enumerate(messages) if post["id"] == activity["source"])
    hosts = []
    undated = datetime.max.replace(tzinfo=timezone.utc)
    for host in sorted(members.keys() | expected.keys()):
        inputs = [messages[start]]
        assigned = {h.obligation_source for h in handoffs.values() if h.state == "open" and h.owner.host == host}
        for post in messages[start + 1:]:
            address = team.ADDRESS_LINE.match(post.get("body") or "")
            routed = address and (team.ADDRESS_ALIASES[host] | {"all"}).intersection(
                name.strip().casefold() for name in address[1].split(","))
            if (routed or post["id"] in assigned or post["author"]["kind"] == "person"
                    or post["author"].get("session") in members[host]):
                inputs.append(post)
        # Undated input makes a later stop unverifiable, even if subsequent posts have dates.
        source = max(reversed(inputs), key=lambda post: stamp(post.get("created_at")) or undated)
        group = [row for row in sessions if row["host"] == host]
        result = {"host": host, "sessions": sorted(members[host]), "state": "unknown", "source": source["id"]}
        reasons = []
        if not group:
            reasons.append("missing registration")
        elif len(group) != 1 or len(members[host]) != 1 or group[0]["session"] not in owners:
            reasons.append("ambiguous registration")
        else:
            row, = group
            if host in expected:
                _, attempt, member = expected[host]
                sid = row["session"]
                intended = member.get("resumed_session")
                if (row.get("project") != attempt["project"] or attempt.get("dispatch_failure")
                        or (intended != sid if intended else sid in member["prior_sessions"])):
                    reasons.append("launch registration unconfirmed")
            if row["presence"] != "live":
                reasons.append(row["presence"])
            if not row["delivery_enabled"]:
                reasons.append("delivery paused")
            if row.get("delivery_batch_pending") is not False or row.get("project_cursor_bytes_behind") != 0:
                reasons.append("delivery pending or unknown")
            if row.get("pending_children") != []:
                reasons.append("delegated child pending or unknown")
            completion = (row.get("native") or {}).get("idle_completion")
            end = stamp(completion.get("at")) if completion else None
            began = stamp(source.get("created_at"))
            if not end:
                reasons.append("native idle boundary unavailable")
            elif not began or not began < end <= now:
                reasons.append("no idle boundary after input")
            else:
                result["completion"] = completion
        if reasons:
            result["reasons"] = reasons
        else:
            result["state"] = "idle"
        hosts.append(result)
    known = known and members.keys() <= expected.keys()
    return {"roster_known": known, "hosts": hosts,
            "idle": "all_idle" if known and hosts and not activity["blockers"]
                    and all(host["state"] == "idle" for host in hosts) else "unknown"}


def health_question_records(thread):
    """Keep usable native cards in the projection and identify uncertain person waits."""
    posts = []
    unknown = []
    for post in thread["messages"]:
        cards = post.get("questions")
        if not cards:
            posts.append(post)
            continue
        valid = []
        if not isinstance(cards, (list, tuple)):
            unknown.append(post["id"])
        else:
            for card in cards:
                try:
                    key, state, prompt = (card.get(field) for field in ("key", "state", "prompt"))
                    if card.get("kind") in OPERATIONAL_CARDS or isinstance(key, str) and key.startswith("a-"):
                        continue
                    if not all(isinstance(value, str) and value for value in (key, state, prompt)):
                        raise ValueError("Incomplete question")
                    if state not in QUESTION_STATES:
                        unknown.append(post["id"])
                    # Validate the same optional answer fields the decision projection consumes.
                    team.question_entry(post, "", card)
                    reply = (card.get("answered_in_reply") or {}).get("reply_id")
                    if any(value is not None and not isinstance(value, str)
                           for value in (card.get("context"), card.get("sent_reply_id"), reply)):
                        raise ValueError("Invalid question reference")
                except (AttributeError, KeyError, TypeError, ValueError):
                    unknown.append(post["id"])
                    continue
                valid.append(card)
        posts.append(post | {"questions": valid})
    return thread | {"messages": posts}, list(dict.fromkeys(unknown))


def health_snapshot(thread, now=None):
    now = now or datetime.now(timezone.utc)
    thread, unknown_questions = health_question_records(thread)
    entries = team.decision_entries(thread)
    flow, governance = flow_and_outcomes(thread, entries, now)
    asks = asks_without_reply(thread["messages"])
    governance.extend(asks)
    sessions = runtime_and_usage(thread, now)
    registered = {native_owner(row["host"], row["session"]): row for row in sessions}
    owners = registered_by_session(registered)
    handoffs = project_handoffs(thread["messages"], registered_sessions=owners)
    stopped, coverage = handoff_findings(thread["messages"], registered, owners, handoffs, now)
    activity = workstream_activity(thread["messages"], entries, handoffs, owners, asks)
    activity["blockers"].extend({"reason": "malformed native question", "source": mid} for mid in unknown_questions)
    startup = startup_findings(thread, now)
    findings = startup + stopped
    if activity["state"] == "active":
        activity["blockers"].extend({"reason": row["type"], "host": row["host"], "attempt": row["attempt_id"]}
                                    for row in startup)
        activity.update(idle_coverage(thread, activity, sessions, handoffs, now))
        if activity["idle"] == "all_idle":
            findings.append({"type": "all_idle", "source": activity["source"]})
    return {"version": 1, "thread_id": thread["thread_id"], "as_of": now.isoformat(),
            "flow": flow, "follow_through": governance, "sessions": sessions,
            "coordination": findings, "activity": activity, "handoff_coverage": coverage}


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
    covered = sum(bool(row["native"] and row["native"].get("tokens")) for row in sessions)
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
    if not sessions:
        runtime.append("No registered sessions.")
    activity = snapshot["activity"]
    runtime.append(f"Workstream {activity['state']}" + (f" · source {activity['source']}" if activity['source'] else ""))
    if activity["state"] == "waiting":
        runtime.extend(f"  {item['reason']} · source {item['source']}" for item in activity["blockers"] if "reason" in item)
    if activity.get("idle") == "unknown":
        unknown = [f"{host['host']} ({', '.join(host['reasons'])})"
                   for host in activity["hosts"] if host["state"] == "unknown"]
        if not activity["roster_known"]:
            unknown.append("expected roster unknown")
        unknown.extend(item.get("reason") or item["type"] for item in activity["blockers"])
        runtime.append("All-host idle unknown · " + ", ".join(unknown))
    for finding in snapshot["coordination"]:
        kind = finding["type"]
        if kind == "stopped_owing":
            end = finding["completion"]
            runtime.append(f"{finding['host']}/{finding['session'][:8]} · stopped owing {finding['handoff']}"
                           f"\n  {end['kind']} at {end['at']} · source {finding['source']}")
        elif kind == "all_idle":
            runtime.append(f"Active work with all expected hosts idle · source {finding['source']}")
        elif kind == "launch_failed":
            failure = finding["evidence"]["dispatch_failure"]
            result = (f"osascript exit {failure['returncode']}" if "returncode" in failure else
                      f"process error {failure['errno']}" if failure.get("errno") is not None else "process error")
            runtime.append(f"{finding['host']} · launcher reported a failure · {age(finding['elapsed_seconds'])} since launch"
                           f"\n  Attempt {finding['attempt_id']} · {result}")
        else:
            status = "not yet registered" if kind == "not_started" else "registered, no hello"
            runtime.append(f"{finding['host']} · {status} · {age(finding['elapsed_seconds'])} since launch"
                           f"\n  Attempt {finding['attempt_id']}")
    coverage = snapshot["handoff_coverage"]
    runtime.append(f"Observed stopped owing for {coverage['observed_stopped_owing']} of "
                   f"{coverage['open_recorded_acceptances']} open recorded handoffs "
                   f"({coverage['recorded_acceptances']} acceptances total).")
    runtime.append(f"{coverage['comparable_open_acceptances']} open handoffs have a dated obligation and "
                   "a witnessed completion for a live, unpaused owner. Unmarked obligations are unknown.")
    return [("Follow-through", governance), ("Flow", flow_lines), ("Runtime", runtime),
            ("Usage", usage)]
