"""Cursor-neutral metadata reports for Workstreams."""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from . import team
from .handoffs import HANDOFF_ID, Owner, message_owner, native_owner, project_handoffs, registered_by_session
from .native_idle import stamp
from .native_usage import codex_direct_child_evidence, has_window_activity, select_child_usage, usage_snapshot
from .routing_compliance import HOST_REDACTED_CHILD, LEAVES, RouteClassification, classify_route, parse_delegation
from .workstream_health import health_question_records, health_snapshot, runtime_and_usage
from .workstream_model import QUESTION_STATES

RECIPIENTS = {"all"}.union(*team.ADDRESS_ALIASES.values())


def inbox_interval(
    thread: dict[str, Any], after: str | None, until: str | None
) -> tuple[dict[str, Any], list[team.InboxMessage], datetime | None, datetime | None]:
    """Keep the causal prefix for state and the requested slice for event selection."""
    messages = thread["messages"]
    index = {message["id"]: i for i, message in enumerate(messages)}
    for boundary in (after, until):
        if boundary is not None and boundary not in index:
            raise ValueError("Message boundary is outside this thread")
    start = index[after] + 1 if after is not None else 0
    stop = index[until] + 1 if until is not None else len(messages)
    if start > stop:
        raise ValueError("--after must not come after --until")
    lower = stamp(messages[start - 1].get("created_at")) if after is not None else None
    upper = stamp(messages[stop - 1].get("created_at")) if until is not None else None
    if (after is not None and lower is None) or (until is not None and upper is None):
        raise ValueError("Message boundaries must have valid timestamps")
    if lower and upper and lower > upper:
        raise ValueError("Message boundary timestamps are reversed")
    return thread | {"messages": messages[:stop]}, messages[start:stop], lower, upper


def topic_sources(entry: team.DecisionEntry) -> set[str]:
    """Source IDs used by the audit and export topic selections."""
    # Both callers supply entries selected for having a topic.
    return {
        entry.message_id,
        *entry.topic.sources,  # ty: ignore[missing-union-attribute]
        *entry.topic.revisions,  # ty: ignore[missing-union-attribute]
        *entry.related,
        *(delivery.source["id"] for delivery in entry.deliveries),
        *(check.source["id"] for check in entry.checks),
    }


def inbox_topic_selection(
    entries: Iterable[team.DecisionEntry], selected: list[team.InboxMessage], topic: str | None
) -> tuple[list[team.DecisionEntry], list[team.InboxMessage]]:
    topics = [entry for entry in entries if entry.topic is not None]
    if topic is not None:
        # The first filter retains only entries with a topic.
        topics = [entry for entry in topics if entry.topic.key == topic]  # ty: ignore[missing-union-attribute]
        if len(topics) != 1:
            raise ValueError("Topic is outside this thread")
        sources = topic_sources(topics[0])
        selected = [post for post in selected if post["id"] in sources]
    return topics, selected


def observe(
    thread: dict[str, Any],
    now: datetime | None = None,
    *,
    inspect_native: bool = False,
    bounded_native: bool = False,
    entries: team.DecisionEntries | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Live evidence, optionally using the status view's bounded native read."""
    now = now or datetime.now(UTC)
    sessions = runtime_and_usage(
        thread, now, include_native=inspect_native, bounded_native=bounded_native, data_dir=data_dir
    )
    snapshot = health_snapshot(thread, now=now, sessions=sessions, entries=entries)
    activity = snapshot["activity"]
    coverage = {row["host"]: row for row in activity.get("hosts", ())}
    owners = registered_by_session(native_owner(row["host"], row["session"]) for row in sessions)
    latest = {}
    for message in thread["messages"]:
        who = message_owner(message, owners)
        at = stamp(message.get("created_at"))
        if who is not None and at is not None and at <= now:
            key = (who.host, who.session)
            if at >= latest.get(key, (at, None))[0]:
                latest[key] = (at, message["id"])

    hosts = []
    for row in sessions:
        key = row["host"], row["session"]
        group = coverage.get(row["host"], {})
        boundary = group if row["session"] in group.get("sessions", ()) else {}
        post = latest.get(key)
        state = boundary.get("state", "unknown")
        if state != "idle" and row["presence"] == "live" and (row["native"] or {}).get("working"):
            state = "working"
        reason = None
        if state == "unknown":
            if row["presence"] != "live":
                reason = "offline" if row["presence"] == "offline" else "presence unconfirmed"
            elif not inspect_native and not bounded_native:
                reason = "native turn unchecked"
            else:
                reason = next(iter(boundary.get("reasons", ())), "no verified idle boundary")
        host = {
            "host": row["host"],
            "session": row["session"],
            "presence": row["presence"],
            "delivery_enabled": row["delivery_enabled"],
            "watcher": row.get("watcher"),
            "idle": state,
            "state_reason": reason,
            "last_post": {"at": post[0].isoformat(), "source": post[1]} if post else None,
        }
        if auth := (row.get("native") or {}).get("auth_failure"):
            host["auth_failure"] = auth
            host["auth_current"] = group.get("current_session") == row["session"]
        if inspect_native:
            host["idle_evidence"] = {
                "source": boundary.get("source"),
                "completion": boundary.get("completion"),
                "reasons": boundary.get("reasons", []),
            }
        hosts.append(host)
    findings = []
    for row in snapshot["coordination"]:
        finding = {
            "type": row["type"],
            "source": row.get("source"),
            "host": row.get("host"),
            "attempt": row.get("attempt_id"),
            **{key: row[key] for key in ("session", "handoff") if key in row},
        }
        registrations = row.get("evidence", {}).get("registrations", [])
        if len(registrations) == 1:
            finding.setdefault("session", registrations[0]["session"])
        findings.append(finding)
    findings.extend(
        {"type": "apply_answer", "source": row["source"], "host": None, "attempt": None}
        for row in snapshot["follow_through"]
        if row["type"] == "apply_answer"
    )
    result = {
        "as_of": snapshot["as_of"],
        "state": activity["state"],
        "idle": activity.get("idle"),
        "sessions": hosts,
        "findings": findings,
        "pending_pieces": snapshot["pending_pieces"],
        "native_checked": inspect_native or bounded_native,
    }
    ambiguous = sorted(
        set(snapshot["ambiguous_registrations"])
        | {host for host, row in coverage.items() if "ambiguous registration" in row.get("reasons", ())}
    )
    if ambiguous:
        result["ambiguous_registrations"] = ambiguous
    if inspect_native:
        blocker_fields = ("reason", "source", "question", "handoff", "type", "host", "attempt")
        result.update(
            source=activity["source"],
            basis=activity.get("basis"),
            blockers=[
                {key: blocker[key] for key in blocker_fields if key in blocker} for blocker in activity["blockers"]
            ],
        )
        result["handoff_coverage"] = snapshot["handoff_coverage"]
    return result


def addresses(body: str) -> list[str]:
    address = team.ADDRESS_LINE.match(body)
    if not address:
        return []
    return sorted(RECIPIENTS.intersection(team.address_recipients(address[1])))


def dispatch_timing(
    route: RouteClassification, post: team.InboxMessage, native: dict[str, Any] | None
) -> Mapping[str, object]:
    """Distinguish a below-table dispatch from a later claim about the child."""
    if route["verdict"] != "below":
        return route
    posted = stamp(post.get("created_at"))
    # classify_route only emits "below" for a matched native node.
    started = stamp(native.get("started_at"))  # ty: ignore[missing-union-attribute]
    # The parent notification witnesses completion by its date. It cannot
    # establish that a post before the notification was a dispatch.
    returned = stamp(native.get("completed_at") or (native.get("subagent_tokens_source") or {}).get("at"))  # ty: ignore[missing-union-attribute]
    timing = {
        name: when.isoformat()
        for name, when in (("posted_at", posted), ("started_at", started), ("returned_by", returned))
        if when is not None
    }
    result = route | {"timing": timing}
    if posted is not None and not (started is not None and returned is not None and started > returned):
        if returned is not None and returned < posted:
            return result | {"verdict": "label_mismatch", "reason": "below_table_label_posted_after_return"}
        if started is not None and posted < started:
            return result
    return result | {"verdict": "unknown", "reason": "unverified_dispatch_timing"}


def delegation_records(
    messages: Iterable[team.InboxMessage],
    owners: Mapping[str, Owner],
    nodes: Iterable[dict[str, Any]],
    *,
    windowed: bool = False,
    recover: Callable[[Iterable[tuple[str, str]]], dict[tuple[str, str], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Match explicitly linked children inside the author's registered native tree."""
    children = {}
    roots = set()
    node_settings = {}
    for node in nodes:
        node_settings[node["id"]] = node.get("settings")
        if node["parent_id"] is not None:
            children.setdefault((node["root_id"], node["session"]), []).append(node)
        elif "invalid_registration" not in node.get("reasons", ()):
            roots.add(node["id"])
    declarations = {}
    preferred = {}
    for ordinal, post in enumerate(messages):
        if post["author"]["kind"] != "agent":
            continue
        owner = message_owner(post, owners)
        root = f"{owner.host}:{owner.session}" if owner else None
        lines = team.unfenced_lines(team.message_content(post.get("body") or ""), skip_cards=True)
        for line_number, line in enumerate(lines):
            record = parse_delegation(line) if line is not None else None
            if record is None:
                continue
            child = record.fields.get("child") if not record.skipped else None
            position = ordinal, line_number
            key = (
                (root, child)
                if root is not None and root in roots and child is not None and child != HOST_REDACTED_CHILD
                else None
            )
            if key is not None:
                # Prefer canonical evidence and use the latest record of the same kind.
                previous = preferred.get(key)
                if previous is not None:
                    previous_position, previous_canonical = previous
                    if previous_canonical and not record.canonical:
                        continue
                    del declarations[previous_position]
                preferred[key] = position, record.canonical
            declarations[position] = post, owner, root, key, record
    recovered = (
        recover(
            key
            for _, _, _, key, record in reversed(declarations.values())
            if record.canonical and key is not None and key not in children
        )
        if recover is not None
        else {}
    )
    links = []
    matched = set()
    for post, owner, root, key, record in declarations.values():
        explicit = record.fields
        child = explicit.get("child") if not record.skipped else None
        redacted = child == HOST_REDACTED_CHILD and record.canonical and owner is not None and owner.host == "claude"
        leaf = explicit.get("leaf", "").casefold()
        leaf = leaf if leaf in LEAVES else None
        tokens = explicit.get("tokens", "")
        claimed = int(tokens) if tokens.isascii() and tokens.isdecimal() and len(tokens) <= 15 else None
        candidates = children.get(key, []) if key is not None else []
        exact = recovered.get(key) if key is not None else None
        native = candidates[0] if len(candidates) == 1 else exact
        if native:
            matched.add(native["id"])
        route = classify_route(
            owner.host if owner else None,
            leaf,
            native,
            table_pin=explicit.get("route-table"),
            parent_settings=node_settings.get(native["parent_id"]) if native else None,
        )
        if redacted:
            route["verdict"] = "unknown"
            route["reason"] = "host_redacted"
        links.append(
            {
                "source": post["id"],
                "owner": root,
                "skipped": record.skipped,
                "evidence": HOST_REDACTED_CHILD if redacted else "canonical" if record.canonical else "legacy",
                "explicit_child": child not in (None, HOST_REDACTED_CHILD),
                "child": native["session"] if native else None,
                "native_id": native["id"] if native else None,
                "leaf": leaf,
                "claimed_tokens": claimed,
                "routing": dispatch_timing(route, post, native),
                **({"native_evidence": "codex_spawn_edge_and_rollout"} if exact else {}),
            }
        )
    return {
        "records": links,
        "unmatched_native_children": sorted(
            node["id"]
            for group in children.values()
            for node in group
            if node["id"] not in matched and (not windowed or has_window_activity(node))
        ),
    }


def report(
    thread: dict[str, Any],
    *,
    after: str | None = None,
    until: str | None = None,
    topic: str | None = None,
    as_of: datetime | None = None,
    audit: bool = False,
    offline: bool = False,
    archived_cards: Mapping[str, list[dict[str, Any]]] | None = None,
    child: str | None = None,
) -> dict[str, Any]:
    """Project exact Inbox bounds and separately scoped native observations."""
    if audit and child is not None:
        raise ValueError("--child applies only to usage")
    as_of = as_of or datetime.now(UTC)
    if topic is not None and (after is not None or until is not None):
        raise ValueError("Use --topic or message bounds")
    for post in thread["messages"]:
        author, body = post.get("author"), post.get("body")
        if (
            not isinstance(author, dict)
            or not isinstance(author.get("kind"), str)
            or body is not None
            and not isinstance(body, str)
            or not isinstance(post.get("id"), str)
            or not team.THREAD_ID.fullmatch(post["id"])
            or stamp(post.get("created_at")) is None
        ):
            raise ValueError("Invalid Inbox message metadata in journal")
    prefix, selected, lower, upper = inbox_interval(thread, after, until)
    historical = lower is not None or upper is not None or offline
    if offline and upper is None:
        stamps = [when for post in selected if (when := stamp(post.get("created_at")))]
        if not stamps:
            raise ValueError("Saved journal has no dated message to bound native evidence")
        upper = max(stamps)
    usage = usage_snapshot(prefix, as_of=as_of, after=lower, until=upper)
    child_usage = select_child_usage(usage, child) if child is not None else None
    if historical:
        # Mutable cards on a message cannot prove any historical state.
        projection = prefix | {
            "messages": [
                post | {"questions": (archived_cards or {}).get(post["id"], [])} for post in prefix["messages"]
            ]
        }
    else:
        projection = prefix
    projection, unknown_cards = health_question_records(projection)
    questions_known = historical and archived_cards is not None and not unknown_cards
    entries = team.decision_entries(projection)
    topics, selected = inbox_topic_selection(entries, selected, topic)

    interval = {
        "after": after,
        "until": until,
        "topic": topic,
        "after_at": lower.isoformat() if lower else None,
        "until_at": upper.isoformat() if upper else None,
        "native_attribution": "session evidence; topic selects Inbox records"
        if topic
        else "timestamp window; task attribution not assumed",
        "question_state": "current" if not historical else "verified" if questions_known else "unknown (mutable cards)",
    }
    if historical:
        interval["question_count"] = (
            sum(
                QUESTION_STATES[card["state"]][2]
                for post in projection["messages"]
                for card in (post.get("questions") or ())
            )
            if questions_known
            else None
        )
    roots = [node for node in usage["nodes"] if node["parent_id"] is None]
    owners = registered_by_session(native_owner(node["host"], node["session"]) for node in roots)
    inventory_capped = "node_limit" in usage.get("reasons", ())
    recover = (
        partial(
            codex_direct_child_evidence,
            thread["thread_id"],
            cutoff=min(as_of, upper) if upper else as_of,
            after=lower,
            historical=historical,
        )
        if inventory_capped
        else None
    )
    delegation = delegation_records(selected, owners, usage["nodes"], windowed=lower is not None, recover=recover)
    if inventory_capped:
        delegation["native_inventory_complete"] = False
    if audit and topic is not None:
        interval["native_attribution"] = (
            "Native totals are session-level evidence. The topic selects Inbox records and delegation links."
        )
        delegation["unmatched_native_children_scope"] = "native_session"
    if not audit:
        if child_usage is not None:
            native_id = child_usage["selection"]["native_id"]
            delegation = {
                "records": [record for record in delegation["records"] if record["native_id"] == native_id],
                "unmatched_native_children": [
                    candidate for candidate in delegation["unmatched_native_children"] if candidate == native_id
                ],
            }
            interval["native_attribution"] = (
                "selected native child session evidence. Topic selects Inbox records"
                if topic
                else "selected native child session evidence"
            )
            usage = child_usage
        return usage | {"inbox_interval": interval, "delegation": delegation}

    timeline = []
    for post in selected:
        author = post["author"]
        agent = author["kind"] == "agent"
        owner = message_owner(post, owners)
        body = (post.get("body") or "") if agent else ""
        fields, decision, closure, reopening, _ = team.record_headers(body)
        reply = post.get("reply_to")
        mid = post["id"]
        timeline.append(
            {
                "id": mid,
                "at": post["created_at"],
                "author": {
                    "kind": "agent" if agent else "person" if author["kind"] == "person" else "other",
                    "host": owner.host if owner else None,
                    "session": owner.session if owner else None,
                },
                "to": addresses(body),
                "reply_to": reply if isinstance(reply, str) and team.THREAD_ID.fullmatch(reply) else None,
                "references": {key: ids for key, ids in fields.items() if isinstance(ids, list)},
                "decision": bool(decision),
                "closure": bool(closure),
                "reopening": bool(reopening),
                **({"after_close": sorted(entries.after_close[mid])} if mid in entries.after_close else {}),
                **({"late": entries.late_measurements[mid]} if mid in entries.late_measurements else {}),
            }
        )
    selected_ids = {post["id"] for post in selected}
    handoffs = project_handoffs(prefix["messages"], registered_sessions=owners)
    # Replay the prefix for state, but count only topics and handoffs touched in the interval.
    evidence = {
        "version": 1,
        "thread_id": thread["thread_id"],
        "as_of": as_of.isoformat(),
        "interval": interval,
        "registrations": [{"host": node["host"], "session": node["session"]} for node in roots],
        "timeline": timeline,
        # inbox_topic_selection retains only entries with a topic.
        "topics": [
            {
                "id": entry.topic.key,  # ty: ignore[missing-union-attribute]
                "process": entry.topic.process,  # ty: ignore[missing-union-attribute]
                "stage": entry.stage,
                "revision": entry.topic.revision or None,  # ty: ignore[missing-union-attribute]
                "revisions": list(entry.topic.revisions),  # ty: ignore[missing-union-attribute]
                "deliveries": [
                    {
                        "source": delivery.source["id"],
                        "attested": delivery.attested,
                        "partial": delivery.partial,
                        "reach": delivery.reach or None,
                    }
                    for delivery in entry.deliveries
                ],
            }
            for entry in topics
            if lower is None or not selected_ids.isdisjoint(topic_sources(entry))
        ],
        "handoffs": [
            {
                "id": key,
                "host": value.owner.host,
                "session": value.owner.session,
                "state": value.state,
                "source": value.obligation_source,
            }
            for key, value in sorted(handoffs.items())
            if HANDOFF_ID.fullmatch(key)
            and (topic is None or value.obligation_source in selected_ids)
            and (lower is None or not selected_ids.isdisjoint(value.source_ids))
        ],
        "parser_warnings": [
            {"source": source, "warning": warning}
            for source, warning in entries.record_warnings
            if source in selected_ids
        ],
        "unparsed_captures": [source for source in entries.unparsed_captures if source in selected_ids],
        "unlinked_questions": [
            {"source": entry.message_id, "key": entry.question_key}
            for entry in entries.unlinked_questions
            if entry.message_id in selected_ids and re.fullmatch(r"[qa]-[A-Za-z0-9_-]{1,80}", entry.question_key)
        ],
        "delegation": delegation,
        "usage": usage,
        "observation": None if historical else observe(prefix, as_of),
    }
    if questions_known:
        evidence["questions"] = [
            {"source": post["id"], "key": card["key"], "state": card["state"]}
            for post in projection["messages"]
            if post["id"] in selected_ids
            for card in (post.get("questions") or ())
        ]
    # Keep the observation clock in the output. Fingerprint the selected evidence
    # rather than a newly sampled clock, preserving explicitly requested bounds.
    payload = {key: value for key, value in evidence.items() if key not in ("as_of", "usage", "observation")}
    usage_payload = {key: value for key, value in usage.items() if key != "as_of"}
    if interval["until_at"] is None:
        usage_payload.pop("observed_through", None)
        if native_interval := usage_payload.get("interval"):
            assert isinstance(native_interval, dict)
            usage_payload["interval"] = {key: value for key, value in native_interval.items() if key != "until"}
    payload["usage"] = usage_payload
    if evidence["observation"] is not None:
        payload["observation"] = {key: value for key, value in evidence["observation"].items() if key != "as_of"}
    frozen = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return evidence | {"evidence_digest": hashlib.sha256(frozen.encode()).hexdigest()}


def usage_coverage(usage: dict[str, Any]) -> str:
    details = [reason.replace("_", " ") for reason in usage["reasons"] if reason != "node_limit"]
    if "node_limit" in usage["reasons"]:
        details.append(f"cap {usage['node_limit_per_root']} nodes per root")
    return usage["coverage"] + (f" ({', '.join(details)})" if details else "")


def report_markdown(report: dict[str, Any]) -> str:
    usage = report.get("usage", report)
    lines = [f"Observed `{usage['as_of']}` · `{usage['scope']}` · {usage_coverage(usage)}."]
    if summary := team.ghost_summary(report):
        lines.append(summary)
    if selection := usage.get("selection"):
        lines.append(f"Selected native child `{selection['native_id']}`.")
    interval = report.get("interval", report.get("inbox_interval", {}))
    if interval.get("question_state") in ("verified", "unknown (mutable cards)"):
        count = interval.get("question_count")
        lines.append(f"Questions waiting on the person · {count if count is not None else 'unknown'}")
    if "timeline" in report:
        links = report["delegation"]
        matched = sum(item["native_id"] is not None for item in links["records"])
        topic_filtered = links.get("unmatched_native_children_scope") == "native_session"
        if topic_filtered:
            lines.append(interval["native_attribution"])
        if links.get("native_inventory_complete") is False:
            lines.append("Unmatched counts cover the displayed native inventory, which reached the session node cap.")
        join_label = "exact topic-linked delegation joins" if topic_filtered else "exact delegation joins"
        unmatched_label = "unmatched native session children" if topic_filtered else "unmatched native children"
        lines.extend(
            (
                "",
                f"{len(report['timeline'])} Inbox events, {len(report['topics'])} topics, "
                f"{len(report['handoffs'])} handoffs, {len(report['parser_warnings'])} parser warnings.",
                f"{matched}/{len(links['records'])} {join_label}, "
                f"{len(links['unmatched_native_children'])} {unmatched_label}.",
                f"Evidence digest `{report['evidence_digest']}`. Use `--json` for citations and coverage.",
            )
        )
        redacted = sum(item["evidence"] == HOST_REDACTED_CHILD for item in links["records"])
        if redacted:
            lines.append(
                f"{redacted} Claude dispatch records declared with host-redacted IDs; no native join inferred."
            )
    delegation = usage.get("totals", {}).get("output_delegation", {})
    if delegation:
        lines.extend(
            (
                "",
                "| Host | Root output tokens | Child output tokens | "
                "Child share of witnessed root + child output tokens |",
                "| --- | ---: | ---: | ---: |",
            )
        )
        for host, counts in sorted(delegation.items()):
            root = counts["root_output_tokens"]
            child = counts["child_output_tokens"]
            share = counts["child_output_share"]
            root = root if root is not None else "unknown"
            share = f"{share:.1%}" if share is not None else "unknown"
            if child is None and (total := counts.get("total_children")):
                known = counts["known_child_output_tokens"]
                child = f"{known} known"
                if counts["child_output_share_min"] is not None:
                    # Round the lower bound down so the printed inequality holds.
                    tenths = known * 1000 // (root + known)
                    share = f">= {tenths / 10:.1f}%"
                if unmetered := counts["unmetered_children"]:
                    share += f" ({unmetered}/{total} children unmetered)"
                else:
                    child += f" ({total} {'child' if total == 1 else 'children'})"
            elif child is None:
                child = "unknown"
            lines.append(f"| {host} | {root} | {child} | {share} |")
    lines.extend(
        (
            "",
            "| Host | Native node | Observed model / effort | Span (s) | "
            "Native token counters | Other native metrics |",
            "| --- | --- | --- | ---: | --- | --- |",
        )
    )
    for node in usage["nodes"]:
        tokens = node["tokens"]
        counts = ", ".join(f"{key} {value}" for key, value in sorted(tokens.items())) if tokens else "unknown"
        settings = " / ".join(node["settings"].get(key, "unknown") for key in ("model", "effort"))
        span = node["observed_span_seconds"]
        details = ", ".join(reason.replace("_", " ") for reason in node["reasons"])
        if details:
            counts += f" ({details})"
        other = []
        if node["host"] == "claude" and node["parent_id"]:
            count = node.get("subagent_tokens")
            count = count if count is not None else "unknown"
            other.append(f"Parent-recorded completion tokens (Claude harness): {count}")
        elif node["host"] == "agy":
            count = node.get("planner_tool_calls")
            other.append(f"Planner-emitted tool calls: {count if count is not None else 'unknown'}")
        compactions = node.get("compactions")
        other.append(f"Observed compactions: {compactions if compactions is not None else 'unknown'}")
        lines.append(
            f"| {node['host']} | `{node['id']}` | {settings} | "
            f"{span if span is not None else 'unknown'} | {counts} | {', '.join(other)} |"
        )
    if not usage["nodes"]:
        lines.append("| — | No native nodes observed | unknown | unknown | unknown | — |")
    return "\n".join(lines)
