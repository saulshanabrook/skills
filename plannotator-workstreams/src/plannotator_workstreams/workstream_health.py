"""Read-only flow, follow-through and native session observations."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

from . import team
from .handoffs import (
    HANDOFF_ID,
    Handoff,
    Owner,
    enabled_owners,
    journal_owner,
    message_owner,
    native_owner,
    project_handoffs,
    registered_by_session,
)
from .native_idle import (
    agy_idle,
    agy_transcript,
    codex_idle,
    codex_rollout,
    codex_top_level,
    codex_turn_event,
    file_version,
    log_records,
    stamp,
)
from .pieces import PendingPieceRound, pending_piece_rounds
from .session_live import dsh_mount_pid, is_session_live
from .startup_health import startup_findings
from .workstream_model import (
    COMPLETED_STAGES,
    OPERATIONAL_CARDS,
    QUESTION_STATES,
    UNKNOWN_QUESTION_STATE,
    question_reply_id,
)

# A refresh reads a bounded tail rather than replaying arbitrary-size native logs.
NATIVE_LOG_BYTES = 2 * 1024 * 1024
STATUS_LOG_BYTES = 128 * 1024
STATUS_NATIVE_SECONDS = 0.025
CLOSEOUT = re.compile(r"(?:all finished|\*\*all finished\*\*)([.!]?| for \S.*| \([^()]+\)[.!]?)", re.I)
TOKEN_FIELDS = {
    "codex": (
        "input_tokens",
        "cached_input_tokens",
        "cache_write_input_tokens",
        "output_tokens",
        "reasoning_output_tokens",
    ),
    "claude": ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"),
    "agy": ("input_tokens", "cache_read_tokens", "output_tokens"),
}


def interval(start: datetime | None, end: datetime | None) -> int | None:
    if start is not None and end is not None and end >= start:
        return int((end - start).total_seconds())
    return None


def flow_and_follow_through(
    thread: dict[str, Any], entries: team.DecisionEntries, now: datetime
) -> tuple[dict[str, Any], list[Mapping[str, str | None]]]:
    dates = {message["id"]: stamp(message.get("created_at")) for message in thread["messages"]}
    topics = []
    follow_through: list[Mapping[str, str | None]] = []
    for entry in entries:
        if entry.question is not None or (topic := entry.topic) is None:
            continue
        revision = entry.agreement.revision if entry.agreement else None
        capture = dates.get(entry.message_id)
        is_open = entry.stage not in COMPLETED_STAGES
        topics.append(
            {
                "id": topic.key,
                "state": entry.stage,
                "class": topic.process,
                "current_decision": revision,
                "revisions": len(topic.revisions),
                "open_age_seconds": interval(capture, now) if is_open else None,
                "direct_fix": topic.process == "FIX" and revision is None,
            }
        )
        # Pending entries are question cards, each with its native question record.
        follow_through.extend(
            {
                "type": "apply_answer",
                "source": question_reply_id(card.question),  # ty: ignore[invalid-argument-type]
                "topic": topic.key,
            }
            for card in topic.pending_questions
        )
    follow_through.extend(
        {"type": "unlinked_delivery", "source": message_id}
        for message_id, warning in entries.record_warnings
        if warning.startswith("Unlinked delivery")
    )
    flow = {
        "topics": topics,
        "counts": dict(Counter(topic["state"] for topic in topics)),
    }
    return flow, follow_through


def asks_without_reply(
    messages: Sequence[team.InboxMessage], owners: Mapping[str, Owner], thread_id: str
) -> list[dict[str, str]]:
    """Recognize exact evidence from the requested host after an ask was appended."""
    asks = []
    ask_sources = set()
    replies = set()
    for message in messages:
        author = message.get("author") or {}
        if author.get("kind") != "agent":
            continue
        body = message.get("body") or ""
        if owner := message_owner(message, owners):
            headers, _, _, _, _ = team.record_headers(body)
            references = set(headers.get("applies", ()))
            reply = message.get("reply_to")
            # Ordinary thread posts default to replying to the root.
            if isinstance(reply, str) and reply != thread_id:
                references.add(reply)
            replies.update((source, owner.host) for source in references & ask_sources)
        if requests := team.body_asks(body):
            ask_sources.add(message["id"])
            asks.extend(
                {"type": "ask_without_direct_reply", "source": message["id"], "host": host, "request": request}
                for host, request in requests
            )
    return [ask for ask in asks if (ask["source"], ask["host"]) not in replies]


def native_observations(
    path: Path,
    host: str,
    session: str,
    now: datetime | None = None,
    *,
    deadline: float | None = None,
    confirm_idle: bool = True,
    capture_root: bool = False,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    read_limit = STATUS_LOG_BYTES if deadline is not None else NATIVE_LOG_BYTES
    latest = activity = completion = progress = latest_input = None
    last_work = None
    active_turn = None
    usage = {}
    pending_counts_clear = False
    last_pending = last_claude_boundary = None
    initial = file_version(path)
    rows, tail_only, readable_tail = log_records(path, host, read_limit)
    top_level = False
    agy_root = host == "agy" and agy_transcript(path, session)
    for row in rows:
        if deadline is not None and monotonic() >= deadline:
            return {}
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
                if event == "turn_aborted" and turn_event == "work":
                    completion = None
                    if active_turn == payload.get("turn_id"):
                        active_turn = None
                        last_work = None
                    turn_event = None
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
            elif kind == "token_usage_record" and isinstance(payload, dict) and payload.get("thread_id") == session:
                totals = payload.get("thread_token_usage")
            if isinstance(totals, dict):
                usage["cumulative"] = totals
        elif host == "claude" and row.get("sessionId") == session and not row.get("isSidechain"):
            working = kind == "api-request" and row.get("querySource") == "repl_main_thread"
            if row.get("isSidechain") is False:
                working = working or kind in ("user", "assistant", "progress")
                if kind == "system" and row.get("subtype") == "turn_duration":
                    # A pending count can survive a failed child. It does not establish running work.
                    if when and (last_claude_boundary is None or when > last_claude_boundary):
                        last_claude_boundary = when
                    # Claude emits this boundary even while its background agents are pending.
                    # An absent count is the native no-pending form. Only a known idle
                    # boundary can establish a completion for the handoff comparison.
                    pending_counts_clear = all(
                        type(value) is int and value == 0
                        for key, value in row.items()
                        if key.startswith("pending") and key.endswith("Count")
                    )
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
            if kind == "USER_INPUT" and when is not None:
                latest_input = max(latest_input, when) if latest_input else when
            if kind == "PLANNER_RESPONSE" and type(row.get("step_index")) is int:
                usage[row["step_index"]] = row

        if (
            when is not None
            and when <= now
            and (
                (host == "claude" and (working or end_kind))
                or agy_root
                and (kind in ("PLANNER_RESPONSE", "USER_INPUT") or kind == "GENERIC" and row.get("status") == "DONE")
            )
        ):
            progress = max(progress, when) if progress else when
        if working:
            completion = None
            if when and (last_work is None or when > last_work):
                last_work = when
        elif end_kind:
            # Pair kind and time from the same record; later metadata cannot date a stop.
            ended = stamp(row.get("timestamp"))
            completion = (
                {"kind": end_kind, "at": ended.isoformat()}
                if ended and (last_work is None or ended >= last_work)
                else None
            )

    counts = {}
    for sample in usage.values():
        for field in TOKEN_FIELDS[host]:
            amount = sample.get(field)
            if type(amount) is int and amount >= 0:
                counts[field] = counts.get(field, 0) + amount
    complete = host == "codex" or not tail_only
    idle = None
    auth_failure = successful_turn_at = None
    confirmed_working = False
    if readable_tail:
        try:
            if host == "codex":
                root = codex_rollout(rows, session, None, now)
                if root and file_version(path) == initial:
                    progress = root.progress_at
                    successful_turn_at = root.successful_turn_at
                    confirmed_working = root.terminal is None and active_turn is not None
                    if root.unauthorized_at:
                        auth_failure = {"kind": "unauthorized", "at": root.unauthorized_at.isoformat()}
                        completion = None
                    elif confirm_idle and (root_end := root.terminal):
                        if root_end.kind == "task_complete" and not root_end.late_children:
                            completion = {"kind": root_end.kind, "at": root_end.at.isoformat()}
                        idle = codex_idle(path, session, root_end, now, read_limit, deadline=deadline)
            elif host == "agy":
                observed = agy_idle(
                    path,
                    session,
                    latest,
                    now,
                    deadline=deadline,
                    observe_working=True,
                    latest_input=latest_input,
                )
                if observed and observed["kind"] == "working":
                    if observed_at := stamp(observed["at"]):
                        progress = max(progress, observed_at) if progress else observed_at
                    confirmed_working = True
                else:
                    idle = observed
            elif host == "claude" and pending_counts_clear and completion:
                completed_at = stamp(completion["at"])
                if last_pending is None or (completed_at is not None and completed_at >= last_pending):
                    idle = completion
        except OSError, ValueError, sqlite3.Error:
            idle = None
            confirmed_working = False
    try:
        stable = readable_tail and file_version(path) == initial
    except OSError:
        stable = False
    if not stable:
        idle = auth_failure = progress = successful_turn_at = None
    if idle:
        if ended := stamp(idle.get("progress_at", idle["at"])):
            progress = max(progress, ended) if progress else ended
        if host == "codex" and idle["kind"] == "task_complete":
            completion = {key: idle[key] for key in ("kind", "at")}
    evidence: dict[str, Any] = {}
    if auth_failure:
        evidence["auth_failure"] = auth_failure
    if progress:
        evidence["progress_at"] = progress.isoformat()
    if successful_turn_at:
        evidence["successful_turn_at"] = successful_turn_at.isoformat()
    if idle and capture_root:
        evidence["root_snapshot"] = (initial, latest)
    if (
        stable
        and confirm_idle
        and not auth_failure
        and idle is None
        and latest is not None
        and latest <= now
        and (
            confirmed_working
            or host == "claude"
            and last_work is not None
            and (last_claude_boundary is None or last_work > last_claude_boundary)
        )
    ):
        evidence["working"] = True
    if deadline is not None:
        if monotonic() >= deadline or not stable:
            return {}
        working = (
            confirm_idle
            and not auth_failure
            and idle is None
            and completion is None
            and last_work is not None
            and latest is not None
            and latest <= now
        )
        return {"idle_completion": idle, "completion": idle, "working": working} | evidence
    return {
        "latest_record": latest.isoformat() if latest else None,
        "last_activity": activity,
        "completion": completion,
        "log_tail_only": tail_only,
        "idle_completion": idle,
        "token_scope": ("native session" if complete else "observed tail") if counts else None,
        "tokens": counts or None,
        "metered_records": len(usage) if counts else None,
    } | evidence


def runtime_and_usage(
    thread: dict[str, Any],
    now: datetime | None = None,
    *,
    include_native: bool = True,
    bounded_native: bool = False,
    capture_root: bool = False,
    data_dir: str | Path | None = None,
) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    sessions = []
    root = (thread.get("project") or {}).get("root")
    project = Path(root).resolve() if isinstance(root, str) and root else None
    expected_journal = None
    if data_dir is not None and project is not None:
        with suppress(OSError, ValueError):
            expected_journal = team.journal_for(project, data_dir=data_dir).resolve()
    deadline = monotonic() + STATUS_NATIVE_SECONDS if bounded_native else None
    for path in sorted(team.roster_dir(thread["thread_id"]).glob("*/*/registration.json")):
        try:
            registration = json.loads(path.read_text())
            host, session = registration["host"], registration["session"]
            if (
                host not in team.HOSTS
                or host != path.parent.parent.name
                or session != path.parent.name
                or registration.get("thread", thread["thread_id"]) != thread["thread_id"]
                or project is not None
                and Path(registration.get("project", "")).resolve() != project
                or native_owner(host, session) is None
            ):
                continue
        except OSError, ValueError, TypeError, KeyError:
            continue
        try:
            mount = None
            if host == "dsh":
                mount = dsh_mount_pid(session)
                presence = "live" if mount else "offline"
            else:
                presence = "live" if is_session_live(registration) else "offline"
        except OSError, ValueError, TypeError, KeyError:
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
        except OSError, ValueError, TypeError, KeyError:
            pass
        observations = None
        if (
            include_native
            or deadline is not None
            and (presence == "live" or host == "codex")
            and monotonic() < deadline
        ):
            try:
                log = Path(registration["log"]).expanduser()
                if host == "dsh":
                    if presence == "live":
                        state = json.loads((path.parent / "activity.json").read_text())
                        at, seen = stamp(state["at"]), stamp(state["seen"])
                        if (
                            state["pid"] == mount
                            and at
                            and seen
                            and at <= seen <= now
                            and (now - seen).total_seconds() <= 60
                        ):
                            if state["status"] == "idle":
                                idle = {"kind": "dsh_idle", "at": at.isoformat()}
                                observations = {
                                    "idle_completion": idle,
                                    "completion": idle,
                                    "progress_at": at.isoformat(),
                                }
                            elif state["status"] == "working":
                                observations = {"working": True, "progress_at": at.isoformat()}
                elif log.is_absolute():
                    observations = native_observations(
                        log,
                        host,
                        session,
                        now,
                        deadline=deadline,
                        confirm_idle=include_native or presence == "live",
                        capture_root=capture_root,
                    )
                    if (
                        observations.get("auth_failure")
                        and data_dir is not None
                        and Path(registration["journal"]).resolve() != expected_journal
                    ):
                        observations.pop("auth_failure")
            except OSError, ValueError, TypeError, KeyError:
                observations = None
        pending_children = []
        for receipt in (path.parent / "handoffs").glob("*.json"):
            try:
                child = json.loads(receipt.read_text())["child_id"]
                if not isinstance(child, str) or not HANDOFF_ID.fullmatch(child):
                    raise ValueError("Invalid delegated child ID")
                if not receipt.with_name(f"{receipt.stem}.{child}.done").is_file():
                    pending_children.append(receipt.stem)
            except OSError, TypeError, ValueError, KeyError:
                pending_children = None
                break
        watcher = None
        if host not in team.STALL_WATCH_HOSTS:
            watcher = "session-managed"
        else:
            with suppress(OSError):
                watcher = team.watcher_status(path.parent, lock_only=bounded_native or not include_native)
        sessions.append(
            {
                "host": host,
                "session": session,
                "presence": presence,
                "project": registration.get("project"),
                "pending_children": pending_children,
                "delivery_enabled": (path.parent / "enabled").is_file(),
                "watcher": watcher,
                "native": observations,
                "project_cursor_bytes_behind": cursor_bytes,
                "delivery_batch_pending": batch_pending,
            }
        )
    return sessions


def topic_refs(
    message: team.InboxMessage, question: dict[str, Any] | None = None, *, include_implements: bool = False
) -> set[str]:
    headers = team.record_headers(message.get("body") or "")[0]
    if question:
        context = team.record_headers(question.get("context") or "")[0]
        if "topic" in context:
            headers = context
    refs = {
        f"{message['id']}/{ref.upper()}" if team.LOCAL_TOPIC.fullmatch(ref) else ref for ref in headers.get("topic", ())
    }
    if include_implements:
        refs.update(headers.get("implements", ()))
    return refs


def handoff_findings(
    messages: Sequence[team.InboxMessage],
    registered: Mapping[Owner | None, dict[str, Any]],
    owners: Mapping[str, Owner],
    handoffs: Mapping[str, Handoff],
    now: datetime,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Compare open Inbox acceptances with witnessed completions from their current owners."""
    by_id = {message["id"]: message for message in messages}
    positions = {mid: index for index, mid in enumerate(by_id)}
    questions = defaultdict(list)
    for message in messages:
        for question in message.get("questions") or ():
            if (
                question.get("kind") in OPERATIONAL_CARDS
                or question["key"].startswith("a-")
                or not QUESTION_STATES.get(question["state"], UNKNOWN_QUESTION_STATE)[2]
            ):
                continue
            owner = message_owner(message, owners)
            if owner in registered:
                questions[owner].append((message["id"], message.get("reply_to"), topic_refs(message, question)))
    findings = []
    open_count = comparable = stopped_count = 0
    for key, handoff in handoffs.items():
        if handoff.state != "open":
            continue
        open_count += 1
        row = registered.get(handoff.owner)
        if not row:
            continue
        if row["delivery_enabled"] is False:
            findings.append(
                {
                    "type": "paused_owner",
                    "handoff": key,
                    "host": handoff.owner.host,
                    "session": handoff.owner.session,
                    "source": handoff.obligation_source,
                }
            )
            continue
        if row["presence"] != "live":
            continue
        native = row["native"] or {}
        completion = native.get("idle_completion") or native.get("completion")
        source = by_id[handoff.obligation_source]
        start = stamp(source.get("created_at"))
        end = stamp(completion["at"]) if completion else None
        if not start or not end or end > now:
            continue
        comparable += 1
        if start < end:
            scope = topic_refs(source) or topic_refs(by_id[handoff.acceptance_source])
            origins = (handoff.obligation_source, handoff.acceptance_source)
            if any(
                not scope.isdisjoint(topics)
                if scope and topics
                else mid in origins or reply in origins or positions[mid] >= positions[source["id"]]
                for mid, reply, topics in questions[handoff.owner]
            ):
                continue
            stopped_count += 1
            findings.append(
                {
                    "type": "stopped_owing",
                    "handoff": key,
                    "host": handoff.owner.host,
                    "session": handoff.owner.session,
                    "source": handoff.obligation_source,
                    "obligation_at": start.isoformat(),
                    "completion": completion,
                }
            )
    return findings, {
        "recorded_acceptances": len(handoffs),
        "open_recorded_acceptances": open_count,
        "comparable_open_acceptances": comparable,
        "observed_stopped_owing": stopped_count,
    }


NONBLOCKING_STOP = re.compile(r"(?:no|none|optional)(?:[.!?:;,]|\s*$)", re.IGNORECASE)


def workstream_activity(
    messages: Sequence[team.InboxMessage],
    entries: team.DecisionEntries,
    handoffs: Mapping[str, Handoff],
    owners: Mapping[str, Owner],
    asks: Sequence[dict[str, str]],
    thread_id: str,
    *,
    for_stall: bool = False,
    pending: Sequence[PendingPieceRound] = (),
) -> dict[str, Any]:
    """Find a current work source without treating general agent conversation as steering."""
    positions = {post["id"]: index for index, post in enumerate(messages)}
    done = stopped = open_stop = latest_real = -1
    has_facilitator = any(owner.host == "agy" for owner in owners.values())
    scoped_closeouts = {}
    people = set()
    handled: dict[str, set[str]] = {}
    settled = []
    active = {}
    blockers = []
    waiting_topics = {}
    waiting_inputs = set()
    unapplied_answers = set()
    for index, post in enumerate(messages):
        mid = post["id"]
        key = post.get("idempotency_key") or ""
        # A supervisor envelope remains machine traffic even if replay metadata gives it person attribution.
        if key.startswith(team.STALL_KEY_PREFIX):
            continue
        if (
            for_stall
            and post["author"]["kind"] == "agent"
            and re.fullmatch(
                rf"{team.FEEDBACK_RELAY_KEY_PREFIX}{team.THREAD_ID.pattern}/{re.escape(thread_id)}/[0-9a-f]{{64}}", key
            )
        ):
            body = (post.get("body") or "").removeprefix("To: agy\n")
            heading, _, note = body.partition("\n\n")
            if note.startswith("    Workstreams ") and (
                heading in ("Workstreams feedback", team.FEEDBACK_RELAY_HEADING)
                or heading.startswith(team.FEEDBACK_RELAY_HEADING + " — ")
            ):
                # The facilitator wake is handled by delivery, independently of stall supervision.
                continue
        if post["author"]["kind"] in ("person", "agent"):
            latest_real = index
        if post["author"]["kind"] == "person":
            if post.get("body") or post.get("attachments"):
                people.add(mid)
            continue
        if post["author"]["kind"] != "agent":
            continue
        headers, _, _, _, body = team.record_headers(post.get("body") or "")
        owner = journal_owner(post, owners)
        can_stop = owner is not None and (not for_stall or not has_facilitator or owner.host == "agy")
        if owner and not key.startswith("workstream-piece/"):
            replies = set(headers.get("applies", ()))
            if (reply := post.get("reply_to")) and reply != thread_id:
                replies.add(reply)
            # Only earlier person posts qualify. Edits preserve the first append order.
            for ref in replies & people:
                handled.setdefault(ref, set()).add(mid)
        if owner:
            for line in team.unfenced_lines(body, skip_cards=for_stall):
                if line:
                    line = line.rstrip()
                    if line.startswith("**") and line.endswith("**"):
                        line = line[2:-2]
                    if close := CLOSEOUT.fullmatch(line):
                        if close[1] in ("", ".", "!"):
                            if can_stop:
                                done = index
                        else:
                            scoped_closeouts[mid] = set(headers.get("topic", ())) | set(headers.get("implements", ()))
                        break
        for card in post.get("questions") or ():
            if card.get("kind") in OPERATIONAL_CARDS or card["key"].startswith("a-"):
                continue
            waiting = QUESTION_STATES.get(card["state"], UNKNOWN_QUESTION_STATE)[2]
            if waiting:
                blockers.append({"reason": "waiting for person", "source": mid, "question": card["key"]})
            if (
                for_stall
                and can_stop
                and (waiting or card["state"] in ("sent", "answered_in_reply"))
                and isinstance(reason := card.get("stopped"), str)
                and reason.strip()
                and not NONBLOCKING_STOP.match(reason.lstrip())
            ):
                stopped = index
                if waiting:
                    open_stop = index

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
            if (
                for_stall
                and entry.agreement
                and not entry.agreement.no_delivery
                and entry.stage not in COMPLETED_STAGES
            ):
                active[entry.message_id] = "decision awaiting delivery"
            continue
        topic = entry.topic
        sources = {entry.message_id, *topic.sources, *topic.revisions}
        sources.update(report.source["id"] for report in entry.deliveries if not report.late)
        activation = topic.revision or entry.message_id
        partials = [report.source["id"] for report in entry.deliveries if report.partial and not report.late]
        partials.extend(partial_topics[topic.key])
        partials.extend(partial_topics[topic.revision])
        shipped = [report.source["id"] for report in entry.deliveries if report.attested and not report.late]
        if entry.stage == "Shipped" and partials:
            # The lifecycle board retains the earlier shipment even after a new Partial.
            latest = max([*partials, *shipped], key=positions.__getitem__)
            if latest in partials:
                active[latest] = topic.key
                continue
        if entry.stage in COMPLETED_STAGES or (
            entry.agreement and entry.agreement.no_delivery and entry.stage != "Reopened"
        ):
            if entry.stage == "Shipped":
                witnesses = shipped
            elif topic.closure:
                witnesses = [
                    mid
                    for mid in topic.sources
                    if team.record_headers(messages[positions[mid]].get("body") or "")[2] == topic.closure
                ]
            else:
                witnesses = [topic.revision or entry.message_id]
            finish = max(witnesses, key=positions.__getitem__, default=entry.message_id)
            scoped = [
                mid
                for mid, refs in scoped_closeouts.items()
                if positions[mid] >= positions[finish] and (topic.key in refs or topic.revision in refs)
            ]
            settled.extend([finish, *scoped])
            genuine_finish = journal_owner(messages[positions[finish]], owners)
            if genuine_finish and scoped and topic.revision:
                # A scoped closeout can cover a person reply explicitly cited by the shipped
                # decision and addressed to this topic's earlier post. A citation alone is background.
                decision = messages[positions[topic.revision]]
                cited = {
                    ref.strip()
                    for line in team.unfenced_lines(decision.get("body") or "")
                    if line and line.startswith("Sources: ")
                    for ref in line.removeprefix("Sources: ").split(",")
                }
                for mid in people & cited:
                    parent = topic.sources.get(messages[positions[mid]].get("reply_to"))
                    if positions[mid] < positions[topic.revision] and parent and topic_refs(parent) == {topic.key}:
                        people.discard(mid)
            for mid in sources:
                if positions[mid] > positions[finish]:
                    continue
                if genuine_finish:
                    if positions[mid] < positions[finish]:
                        people.discard(mid)
                    people.difference_update({ref for ref in people if mid in handled.get(ref, ())})
            continue
        if partials:
            activation = max([activation, *partials], key=positions.__getitem__)
        if topic.reopening:
            reopened = [
                mid for mid in topic.sources if team.record_headers(messages[positions[mid]].get("body") or "")[3]
            ]
            activation = max([activation, *reopened], key=positions.__getitem__)
        if for_stall:
            for answer in topic.pending_questions:
                if answer.question is not None and (reply_id := question_reply_id(answer.question)) in positions:
                    unapplied_answers.add(reply_id)
            if entry.stage == "Waiting":
                blocking_cards = set()
                for card in topic.questions:
                    if (
                        card.question is None
                        or not QUESTION_STATES.get(card.question["state"], UNKNOWN_QUESTION_STATE)[2]
                        or journal_owner(messages[positions[card.message_id]], owners) is None
                    ):
                        continue
                    stopped_value = card.question.get("stopped")
                    if stopped_value is not None and not isinstance(stopped_value, str):
                        continue
                    reason = (stopped_value or "").strip()
                    if NONBLOCKING_STOP.match(reason) or (not reason and card.question.get("holds_up")):
                        continue
                    blocking_cards.add(card.message_id)
                latest_card = max((positions[mid] for mid in blocking_cards), default=-1)
                if latest_card >= positions[activation]:
                    waiting_topics[topic.key] = latest_card
                    witnesses = blocking_cards | {entry.message_id}
                    waiting_inputs.update(ref for ref, replies in handled.items() if witnesses & replies)
                    if topic.process in ("EXPLORE", "CONSENT"):
                        # Re-add the still-unapplied answers below, including answers shared by more than one topic.
                        waiting_inputs.update(
                            ref
                            for card in topic.questions
                            if card.question is not None and (ref := question_reply_id(card.question)) is not None
                        )
                    continue
        active[activation] = topic.key

    for mid in (people - waiting_inputs) | unapplied_answers:
        response = max((positions[ref] for ref in handled.get(mid, ())), default=None)
        if mid in unapplied_answers or response is None or response > done:
            active[mid] = "person steering"
    obligations = {}
    for key, handoff in handoffs.items():
        if handoff.state == "open":
            obligations[handoff.obligation_source] = f"handoff {key}"
    if for_stall:
        if latest_real < 0:
            return {"state": "unknown"}
        if latest_real in (done, open_stop):
            return {"state": "settled"}
        stop = max(done, stopped)
        if stop == latest_real:
            stop = -1  # An answered card can lift a stop before the next append is visible.
        active = {mid: reason for mid, reason in active.items() if positions[mid] > stop} or {
            mid: reason for mid, reason in obligations.items() if positions[mid] > stop
        }
        latest_wait = max(waiting_topics.values(), default=-1)
        if (
            not active
            and latest_wait > stop
            and not any(positions[mid] > latest_wait for mid in settled)
            and not any(positions[round_["source"]] > stop for round_ in pending)
        ):
            return {"state": "settled"}
        if not active:
            # A later scoped delivery can witness new work without a whole-thread closeout.
            active = {mid: "tracked work" for mid in settled if positions[mid] > stop}
        if not active and stop < 0:
            active = {row["source"]: row["reason"] for row in blockers}
        source = max(active, key=positions.__getitem__, default=messages[latest_real]["id"])
        basis = active.get(source, "thread activity")
        # Prefer a pending Driver within the same work, without replacing newer unrelated obligations.
        for round_ in reversed(pending):
            driver = round_["source"]
            if positions[driver] > stop and (
                not active
                or positions[driver] >= positions[source]
                or basis == round_["topic"]
                or (basis == "person steering" and messages[positions[source]].get("reply_to") == driver)
            ):
                source, basis = driver, round_["topic"]
                break
        return {"state": "active", "source": source, "basis": basis, "blockers": []}

    active = {mid: reason for mid, reason in active.items() if reason == "person steering" or positions[mid] > done}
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
    blockers.extend(
        {"reason": "person steering without a linked response", "source": mid}
        for mid in sorted(people, key=positions.__getitem__)
        if mid in active and mid not in handled
    )
    blockers.extend(ask for ask in asks if positions[ask["source"]] >= positions[source])
    return {"state": state, "source": source, "basis": active[source], "blockers": blockers}


@dataclass
class LaunchMembership:
    latest: dict[str, tuple[datetime, dict[str, Any], dict[str, Any]]]
    historical: set[Owner]
    known: bool | None


def launch_members(roster: Path, now: datetime) -> LaunchMembership:
    """Read current launch bindings and independent historical identity witnesses."""
    launches = LaunchMembership({}, set(), False)
    try:
        receipts = sorted(path for path in (roster / "startup").iterdir() if path.suffix == ".json")
    except FileNotFoundError:
        return launches
    except OSError:
        launches.known = None
        return launches
    for path in receipts:
        try:
            attempt = json.loads(path.read_text())
            started = stamp(attempt["started_at"])
            if started is None or attempt["attempt_id"] != path.stem or not isinstance(attempt["project"], str):
                raise ValueError("Invalid launch identity")
            if started > now:
                continue
            members = attempt["hosts"]
            if any(
                host not in team.HOSTS
                or not isinstance(member.get("prior_sessions"), list)
                or type(member.get("expects_hello")) is not bool
                for host, member in members.items()
            ):
                raise ValueError("Invalid launch member")
        except OSError, ValueError, TypeError, AttributeError, KeyError:
            launches.known = None
            continue
        for host, member in members.items():
            launches.historical.update(
                owner
                for session in [*member["prior_sessions"], member.get("resumed_session")]
                if (owner := native_owner(host, session))
            )
            if host not in launches.latest or started >= launches.latest[host][0]:
                launches.latest[host] = started, attempt, member
            if launches.known is not None:
                launches.known = True
    return launches


def matches_launch(row: dict[str, Any], launch: tuple[datetime, dict[str, Any], dict[str, Any]]) -> bool:
    _, attempt, member = launch
    intended = member.get("resumed_session")
    return (
        row.get("project") == attempt["project"]
        and not attempt.get("dispatch_failure")
        and (row["session"] == intended if intended else row["session"] not in member["prior_sessions"])
    )


@dataclass
class CoverageRoster:
    expected: dict[str, tuple[datetime, dict[str, Any], dict[str, Any]]]
    known: bool | None
    members: dict[str, set[str]]
    groups: dict[str, list[dict[str, Any]]]
    retired: set[tuple[str, str]]
    unreadable_hosts: set[str]
    historical_owners: dict[str, Owner]


def historical_handoff_owners(
    roster: Path,
    registered: Iterable[Owner | None],
    witnessed: Iterable[Owner],
) -> dict[str, Owner]:
    return registered_by_session(
        [
            *registered,
            *(native_owner(path.parent.name, path.name) for path in roster.glob("*/*")),
            *witnessed,
        ]
    )


def coverage_roster(thread: str, sessions: Sequence[dict[str, Any]], now: datetime) -> CoverageRoster:
    roster = team.roster_dir(thread)
    launches = launch_members(roster, now)
    expected, known = launches.latest, launches.known
    groups = defaultdict(list)
    members = defaultdict(set)
    for row in sessions:
        groups[row["host"]].append(row)
        members[row["host"]].add(row["session"])
    enabled = set()
    unreadable_hosts = set()
    for host in team.HOSTS:
        try:
            enabled.update(enabled_owners(roster, hosts=(host,)))
        except OSError:
            unreadable_hosts.add(host)
    for owner in enabled:
        # An incomplete or foreign registration on an enabled path can still contradict a sole root.
        members[owner.host].add(owner.session)

    retired = set()
    for host, launch in expected.items():
        prior = [native_owner(host, session) for session in launch[2]["prior_sessions"]]
        if known is None or host in unreadable_hosts:
            continue
        replacements = [row for row in groups[host] if row["delivery_enabled"] and matches_launch(row, launch)]
        if len(replacements) == 1:
            current = replacements[0]["session"]
            retired.update(
                (host, owner.session)
                for owner in prior
                if owner
                and owner.session != current
                and owner not in enabled
                and not any(row["session"] == owner.session and row["delivery_enabled"] for row in groups[host])
            )
            members[host].difference_update(session for name, session in retired if name == host)
            groups[host] = [row for row in groups[host] if (host, row["session"]) not in retired]
    historical = historical_handoff_owners(
        roster, (native_owner(row["host"], row["session"]) for row in sessions), launches.historical
    )
    return CoverageRoster(expected, known, members, groups, retired, unreadable_hosts, historical)


def idle_coverage(
    thread: dict[str, Any],
    activity: dict[str, Any],
    roster: CoverageRoster,
    handoffs: Mapping[str, Handoff],
    now: datetime,
) -> dict[str, Any]:
    owners = roster.historical_owners
    messages = [
        post
        for post in thread["messages"]
        if not (
            (key := post.get("idempotency_key") or "").startswith(team.STALL_KEY_PREFIX)
            and team.STALL_ADVISORY_SEGMENT in key
        )
    ]

    # A quiet piece can complete after its peers stop. Only new work/routed input
    # changes the boundary against which their own native stops must be checked.
    history = {post["id"]: (index, post) for index, post in enumerate(messages)}
    quiet_replies = {post["id"]: team.quiet_ask_recipient(post, history, owners)[0] for post in messages}
    start = next(i for i, post in enumerate(messages) if post["id"] == activity["source"])
    hosts = []
    undated = datetime.max.replace(tzinfo=UTC)
    memberships = {host: ids.copy() for host, ids in roster.members.items()}
    attributed = True
    for post in messages[start:]:
        if post["author"]["kind"] != "agent" or not post["author"].get("session"):
            continue
        if (who := message_owner(post, owners)) is None:
            attributed = False
        elif (who.host, who.session) not in roster.retired:
            memberships.setdefault(who.host, set()).add(who.session)
    for host in sorted(memberships.keys() | roster.expected.keys()):
        group = roster.groups.get(host, ())
        members = memberships.get(host, set())
        inputs = [messages[start]]
        assigned = {h.obligation_source for h in handoffs.values() if h.state == "open" and h.owner.host == host}
        for post in messages[start + 1 :]:
            address = team.ADDRESS_LINE.match(post.get("body") or "")
            routed = address and (team.ADDRESS_ALIASES[host] | {"all"}).intersection(
                team.address_recipients(address[1])
            )
            if (
                routed
                or ((recipient := quiet_replies[post["id"]]) is not None and recipient.host == host)
                or post["id"] in assigned
                or post["author"]["kind"] == "person"
                or post["author"].get("session") in members
            ):
                inputs.append(post)
        # Undated input makes a later stop unverifiable, even if subsequent posts have dates.
        source = max(reversed(inputs), key=lambda post: stamp(post.get("created_at")) or undated)
        result = {"host": host, "sessions": sorted(members), "state": "unknown", "source": source["id"]}
        reasons = ["delivery registrations unreadable"] if host in roster.unreadable_hosts else []
        progress = []
        auth_failures = []
        successful_turns = {}
        working_sessions = []
        for row in group:
            native = row.get("native") or {}
            when = stamp(native.get("progress_at"))
            if when is not None and when <= now:
                progress.append(when)
            if native.get("working") and row["presence"] == "live":
                working_sessions.append(row["session"])
            if host == "codex" and row["session"] in owners:
                if failure := native.get("auth_failure"):
                    auth_failures.append(failure | {"session": row["session"]})
                if successful_turn_at := native.get("successful_turn_at"):
                    successful_turns[row["session"]] = successful_turn_at
        if working_sessions:
            result["working_sessions"] = working_sessions
        if successful_turns:
            result["successful_turns"] = successful_turns
        if progress:
            result["progress_at"] = max(progress).isoformat()
        if auth_failures:
            result["auth_failures"] = auth_failures
            reasons.append("native authorization failure")
        if host in {"codex", "agy"}:
            reasons.extend(
                sorted(
                    {
                        f"watcher {row['watcher']}"
                        for row in group
                        if row["delivery_enabled"] and row.get("watcher") in {"stopped", "stale"}
                    }
                )
            )
        if not group:
            reasons.append("missing registration")
        elif len(group) != 1 or len(members) != 1 or group[0]["session"] not in owners:
            reasons.append("ambiguous registration")
        else:
            (row,) = group
            native = row.get("native") or {}
            if host in roster.expected and not matches_launch(row, roster.expected[host]):
                reasons.append("launch registration unconfirmed")
            elif roster.known is not None and host not in roster.unreadable_hosts:
                result["current_session"] = row["session"]
                if host == "agy" and row["presence"] == "live" and row["delivery_enabled"]:
                    result["live_watcher"] = row.get("watcher")
            if row["presence"] != "live":
                reasons.append(row["presence"])
            if not row["delivery_enabled"]:
                reasons.append("delivery paused")
            if row.get("delivery_batch_pending") is not False or row.get("project_cursor_bytes_behind") != 0:
                reasons.append("delivery pending or unknown")
            if row.get("pending_children") != []:
                reasons.append("delegated child pending or unknown")
            if not auth_failures and row["session"] not in working_sessions:
                completion = native.get("idle_completion")
                end = stamp(completion.get("at")) if completion else None
                began = stamp(source.get("created_at"))
                if not end:
                    reasons.append("native idle boundary unavailable")
                elif not began or not began < end <= now:
                    reasons.append("no idle boundary after input")
                else:
                    result["completion"] = completion
                    if snapshot := native.get("root_snapshot"):
                        result["root_snapshot"] = snapshot
        if reasons:
            result["reasons"] = reasons
        else:
            result["state"] = "working" if working_sessions else "idle"
        hosts.append(result)
    known = bool(
        roster.known and not roster.unreadable_hosts and attributed and memberships.keys() <= roster.expected.keys()
    )
    return {
        "roster_known": known,
        "retired_sessions": sorted(roster.retired),
        "hosts": hosts,
        "idle": "all_idle"
        if known and hosts and not activity["blockers"] and all(host["state"] == "idle" for host in hosts)
        else "unknown",
    }


def health_question_records(thread: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Keep usable native cards in the projection and identify uncertain person waits."""
    posts = []
    unknown = []
    for post in thread["messages"]:
        cards = post.get("questions")
        if cards is None:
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
                    if any(
                        value is not None and not isinstance(value, str)
                        for value in (card.get("context"), card.get("sent_reply_id"), reply)
                    ):
                        raise ValueError("Invalid question reference")
                except AttributeError, KeyError, TypeError, ValueError:
                    unknown.append(post["id"])
                    continue
                valid.append(card)
        posts.append(post | {"questions": valid})
    return thread | {"messages": posts}, list(dict.fromkeys(unknown))


def stall_evidence(thread: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Read affirmative idle and delivery evidence using the supervisor's explicit-stop policy."""
    thread, unknown_questions = health_question_records(thread)
    sessions = runtime_and_usage(thread, now, capture_root=True)
    owners = registered_by_session(native_owner(row["host"], row["session"]) for row in sessions)
    roster = coverage_roster(thread["thread_id"], sessions, now)
    handoffs = project_handoffs(thread["messages"], registered_sessions=roster.historical_owners)
    entries = team.decision_entries(thread)
    activity = workstream_activity(
        thread["messages"],
        entries,
        handoffs,
        owners,
        (),
        thread["thread_id"],
        for_stall=True,
        pending=pending_piece_rounds(thread["messages"], entries, owners, now),
    )
    if activity["state"] == "active":
        activity.update(idle_coverage(thread, activity, roster, handoffs, now))
        activity["historical_owners"] = roster.historical_owners
        activity["person_wait"] = bool(unknown_questions) or any(
            QUESTION_STATES.get(card["state"], UNKNOWN_QUESTION_STATE)[2]
            for post in thread["messages"]
            for card in post.get("questions") or ()
        )
    return activity


def health_snapshot(
    thread: dict[str, Any],
    now: datetime | None = None,
    *,
    sessions: Sequence[dict[str, Any]] | None = None,
    entries: team.DecisionEntries | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    thread, unknown_questions = health_question_records(thread)
    if entries is None:
        entries = team.decision_entries(thread)
    flow, governance = flow_and_follow_through(thread, entries, now)
    if sessions is None:
        sessions = runtime_and_usage(thread, now)
    registered = {native_owner(row["host"], row["session"]): row for row in sessions}
    owners = registered_by_session(registered)
    asks = asks_without_reply(thread["messages"], owners, thread["thread_id"])
    governance.extend(asks)
    roster = coverage_roster(thread["thread_id"], sessions, now)
    handoffs = project_handoffs(thread["messages"], registered_sessions=roster.historical_owners)
    stopped, coverage = handoff_findings(thread["messages"], registered, owners, handoffs, now)
    activity = workstream_activity(thread["messages"], entries, handoffs, owners, asks, thread["thread_id"])
    activity["blockers"].extend({"reason": "malformed native question", "source": mid} for mid in unknown_questions)
    startup = startup_findings(thread, now)
    findings = startup + stopped
    if activity["state"] == "active":
        activity["blockers"].extend(
            {"reason": row["type"], "host": row["host"], "attempt": row["attempt_id"]} for row in startup
        )
        activity.update(idle_coverage(thread, activity, roster, handoffs, now))
        if activity["idle"] == "all_idle":
            findings.append({"type": "all_idle", "source": activity["source"]})
    return {
        "version": 1,
        "thread_id": thread["thread_id"],
        "as_of": now.isoformat(),
        "flow": flow,
        "follow_through": governance,
        "sessions": sessions,
        "coordination": findings,
        "pending_pieces": []
        if thread.get("resolved_at")
        else pending_piece_rounds(thread["messages"], entries, owners, now),
        "activity": activity,
        "ambiguous_registrations": sorted(host for host, ids in roster.members.items() if len(ids) > 1),
        "handoff_coverage": coverage,
    }


def age(seconds: float) -> str:
    if seconds >= 86400:
        return f"{seconds / 86400:.1f}d"
    if seconds >= 3600:
        return f"{seconds / 3600:.1f}h"
    if seconds >= 60:
        return f"{seconds / 60:.0f}m"
    return f"{seconds:g}s"
