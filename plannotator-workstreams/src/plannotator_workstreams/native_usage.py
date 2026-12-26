"""Privacy-limited projection of registered native session trees and their metering."""

import json
import math
import re
import sqlite3
from collections import Counter, deque
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from . import team
from .handoffs import message_owner, native_owner, registered_by_session
from .native_idle import codex_top_level, file_version, native_database, stamp
from .routing_compliance import AGY_TIERS, CODEX_EFFORTS, EFFORTS
from .session_live import session_root
from .workstream_health import TOKEN_FIELDS

NODE_LIMIT = 64
READ_ERRORS = (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error, RecursionError)
# Only publish recognized model-name shapes. Native metadata may contain arbitrary text.
MODELS = {
    "codex": re.compile(
        r"(?:gpt-[0-9]o?(?:\.[0-9]{1,2})?(?:-(?:astra|sol|terra|luna|codex|mini|nano|pro))?"
        r"|gpt-daybreak-blue-latest|o[134](?:-(?:mini|pro))?)"
    ),
    "claude": re.compile(r"claude-(opus|sonnet|haiku|fable)-[0-9](?:-[0-9]{1,2})?(?:-[0-9]{8})?"),
    "agy": re.compile(
        r"gemini-[0-9](?:\.[0-9])?-(?:flash(?:-lite)?|pro|neon-(?:high|medium)|hydrogen-tiered-(?:high|xhigh))"
        r"|gemini-(?:4-(?:neon|hydrogen)|helium)-(?:low|medium|high|xhigh)"
        r"|gemini-helium-tiered-xhigh|gemini-pro-orchestrator(?:-neon)?"
        r"|(?:gemini-4-carbon|claude-(?:opus|sonnet)-5-5)-(?:low|medium|high)"
    ),
}
CLAUDE_ALIASES = {"haiku", "sonnet", "opus", "fable", "inherit"}
CLAUDE_AGENT = re.compile(r"a[0-9a-f]{6,40}")
CLAUDE_COMPLETION = re.compile(rf"\A<task-notification>\s*<task-id>({CLAUDE_AGENT.pattern})</task-id>")
CLAUDE_USAGE_TRAILER = re.compile(
    r"</result>\s*<usage>\s*<subagent_tokens>([0-9]{1,15})</subagent_tokens>\s*"
    r"<tool_uses>[0-9]{1,15}</tool_uses>\s*<duration_ms>[0-9]{1,15}</duration_ms>\s*"
    r"</usage>\s*</task-notification>\s*\Z"
)
AGY_INVOKE_SUBAGENT = b"type.googleapis.com/exa.cortex.core.tools.InvokeSubagent"


type NativeReadEvidence = tuple[set[str | int], set[str | None], set[str | None]]
type ClaudeCompletion = tuple[int | None, dict[str, str | int]] | tuple[None, None]


def new_node(host: str, session: str, root: str, parent: str | None) -> dict[str, Any]:
    node_id = f"{host}:{session}"
    if host == "claude" and parent:
        node_id = f"{root}:{session}"
    return {
        "id": node_id,
        "host": host,
        "session": session,
        "root_id": root,
        "parent_id": parent,
        "source": {
            "agy": "planner_response",
            "claude": "assistant_message",
            "codex": "thread_token_usage",
            "dsh": None,
        }[host],
        "tokens": None,
        "token_scope": "node",
        "cost_usd": None,
        "cost_scope": None,
        "cost_current": None,
        "coverage": "unknown",
        "reasons": [],
        "settings": {},
        "requested_settings": {"model": None, "effort": None},
        "errors": None,
        "tool_calls": None,
        "meter_bounds": None,
        "observed_span_seconds": None,
        "source_lines": None,
        "metered_records": None,
        "subagent_tokens": None,
        "subagent_tokens_source": None,
        "planner_tool_calls": None,
        "planner_tool_calls_source": None,
        "compactions": None,
        "compactions_source": None,
    }


def observe_claude_request(
    models: set[str | None], efforts: set[str | None], model: object, effort: str | None
) -> None:
    """Collect distinct explicit requests, preserving invalid values as ambiguity."""
    if model is not None:
        models.add(
            model if isinstance(model, str) and (model in CLAUDE_ALIASES or MODELS["claude"].fullmatch(model)) else None
        )
    if effort is not None:
        efforts.add(effort if effort in EFFORTS else None)


def claude_completion(record: dict[str, Any]) -> tuple[str, int | None] | None:
    """Recognize the harness's delivered root notification and numeric trailer."""
    origin = record.get("origin")
    message = record.get("message")
    if (
        record.get("type") != "user"
        or not isinstance(origin, dict)
        or origin.get("kind") != "task-notification"
        or origin.get("producer") != "session-task"
        or not isinstance(message, dict)
        or message.get("role") != "user"
    ):
        return None
    content = message.get("content")
    if not isinstance(content, str) or not (task := CLAUDE_COMPLETION.match(content)):
        return None
    trailer = CLAUDE_USAGE_TRAILER.search(content)
    if trailer is None or content.count("<task-notification>") != 1 or content.count("</task-notification>") != 1:
        return task[1], None
    # Status is recorded before the result, whose text may imitate metadata.
    head, result, _ = content[task.end() : trailer.start()].partition("<result>")
    if not result:
        return task[1], None
    return task[1], int(trailer[1]) if re.search(r"<status>completed</status>", head) else None


def protobuf_field(data: bytes | int | None, *path: int) -> bytes | int | None:
    """Read one singular varint or length-delimited field from a native message."""

    def varint(payload: bytes, offset: int) -> tuple[int, int]:
        value = 0
        for shift in range(0, 70, 7):
            if offset >= len(payload):
                break
            byte = payload[offset]
            offset += 1
            value |= (byte & 127) << shift
            if byte < 128 and value < 2**64:
                return value, offset
        raise ValueError("invalid native varint")

    for tag in path:
        if not isinstance(data, bytes):
            return None
        offset = 0
        field = None
        while offset < len(data):
            key, offset = varint(data, offset)
            number, wire = divmod(key, 8)
            if not 0 < number < 2**29:
                raise ValueError("invalid native field")
            if wire == 0:
                value, offset = varint(data, offset)
            elif wire == 2:
                size, offset = varint(data, offset)
                value = data[offset : offset + size] if number == tag else None
                offset += size
            elif wire in (1, 5):
                offset += 8 if wire == 1 else 4
                value = None
            else:
                raise ValueError("unsupported native wire type")
            if offset > len(data):
                raise ValueError("truncated native field")
            if number == tag:
                if field is not None or value is None:
                    raise ValueError("ambiguous native field")
                field = value
        data = field
    return data


def agy_generation(metadata: bytes, parent: str) -> tuple[bytes, int] | None:
    """Match planner and tool steps by their native trajectory and generation within this cascade."""
    trajectory = protobuf_field(metadata, 20, 1)
    generation = protobuf_field(metadata, 20, 3)
    if (
        isinstance(trajectory, bytes)
        and trajectory
        and isinstance(generation, int)
        and protobuf_field(metadata, 20, 4) == parent.encode("ascii")
    ):
        return trajectory, generation
    return None


def agy_launches(
    home: Path, parent: str, cutoff: datetime, after: datetime | None, planners: dict[int, str | None]
) -> dict[str, list[tuple[str | None, str | None]]]:
    """Join allowlisted requested tiers and dispatch-time parent models to native child UUIDs."""
    result: dict[str, list[tuple[str | None, str | None]]] = {}
    try:
        with native_database(home / "conversations" / f"{parent}.db") as db:
            if db.execute("SELECT cascade_id FROM trajectory_meta").fetchall() != [(parent,)]:
                return {}
            # A mixed-model session has no single parent setting. Only a
            # unique native planner step with an in-window launch can attest it.
            generations: dict[tuple[bytes, int], int | None] = {}
            if planners:
                for index, metadata in db.execute(
                    "SELECT idx, metadata FROM steps WHERE step_type=15 AND step_format=0"
                ):
                    try:
                        key = agy_generation(metadata, parent)
                        if key is not None:
                            # Count every native identity before consulting the transcript.
                            # Missing model evidence cannot disambiguate two planner steps.
                            unique = key not in generations and type(index) is int
                            generations[key] = index if unique and protobuf_field(metadata, 20, 2) == index else None
                    except READ_ERRORS:
                        continue
            # The transcript JSONL exports resolved models and tool arguments, but omits
            # the structured child identity. The native tool step stores both.
            for index, metadata, payload in db.execute(
                "SELECT idx, metadata, step_payload FROM steps "
                "WHERE step_type=132 AND step_format=0 AND instr(step_payload, ?)",
                (AGY_INVOKE_SUBAGENT,),
            ):
                try:
                    # Step metadata field 1 is the creation Timestamp.
                    seconds = protobuf_field(metadata, 1, 1)
                    nanos = protobuf_field(metadata, 1, 2)
                    if not isinstance(seconds, int) or (
                        nanos is not None and (not isinstance(nanos, int) or not 0 <= nanos < 10**9)
                    ):
                        continue
                    micros, submicro = divmod(nanos or 0, 1000)
                    when = datetime.fromtimestamp(seconds, UTC) + timedelta(microseconds=micros)
                    if (when, submicro) > (cutoff, 0) or after is not None and (when, submicro) <= (after, 0):
                        continue
                    # The tool call names invoke_subagent and records its original JSON
                    # arguments. Tool output 140.2.6 has the typed InvokeSubagent request
                    # and result, whose fields 1.12 and 2.1 witness tier and child.
                    if (
                        protobuf_field(payload, 5, 4, 2) != b"invoke_subagent"
                        or protobuf_field(payload, 140, 2, 6, 1) != AGY_INVOKE_SUBAGENT
                    ):
                        continue
                    child = protobuf_field(payload, 140, 2, 6, 2, 2, 1)
                    if not isinstance(child, bytes) or not (owner := native_owner("agy", child.decode("ascii"))):
                        continue
                except READ_ERRORS:
                    continue
                try:
                    arguments = protobuf_field(payload, 5, 4, 3)
                    args = json.loads(arguments) if isinstance(arguments, bytes) else None
                    tier = args.get("Model") if isinstance(args, dict) else None
                    if (
                        not isinstance(tier, str)
                        or tier not in AGY_TIERS
                        or protobuf_field(payload, 140, 2, 6, 2, 1, 12) != tier.encode("ascii")
                    ):
                        tier = None
                except READ_ERRORS:
                    tier = None
                model = None
                if tier == "inherit" and generations:
                    try:
                        key = agy_generation(metadata, parent)
                        launch = protobuf_field(metadata, 20, 2)
                        planner = generations.get(key) if key is not None else None
                        if planner is not None and type(index) is int and planner < index == launch:
                            model = planners.get(planner)
                    except READ_ERRORS:
                        pass
                result.setdefault(owner.session, []).append((tier, model))
    except READ_ERRORS:
        return {}
    return result


def read_node(
    node: dict[str, Any],
    path: Path,
    root_session: str,
    cutoff: datetime,
    after: datetime | None,
    historical: bool,
    *,
    completions: dict[str, ClaudeCompletion] | None = None,
    agy_planners: dict[int, str | None] | None = None,
) -> NativeReadEvidence | None:
    """Stream one file. Preserve only request keys, counters, and allowlisted metadata."""
    host, sid, parent = node["host"], node["session"], node["parent_id"]
    seen_at_cutoff = False
    samples, errors = {}, Counter()
    tool_calls = set()
    planner_calls, earlier_planner_steps = {}, set()
    compactions = {}
    compaction_history_valid = True
    meter_reasons = set()
    observed_models, observed_efforts = set(), set()
    requested_models, requested_efforts = set(), set()
    allowed_efforts = CODEX_EFFORTS if host == "codex" else EFFORTS

    def observe_settings(model: object, effort: str | None = None) -> None:
        observed_models.add(model if isinstance(model, str) and MODELS[host].fullmatch(model) else None)
        observed_efforts.add(effort if effort in allowed_efforts else None)

    baseline = end = None
    header_at = terminal_at = completed_at = latest_event = None
    active_turn = root_turn = None
    terminal_history_valid = True
    previous_samples = {}
    previous_counter_at = None
    previous_counters = {}
    meter_first = meter_last = None
    agy_error_steps = set()
    claude_error_ids = set()
    first = last = first_line = last_line = None
    bad = False
    header_verified = False
    version = file_version(path)
    # Each native transcript is append-only. Freeze its byte boundary so an active
    # session can keep writing while we project the observed prefix.
    with path.open("rb") as stream:
        remaining = version[2]
        index = -1
        while remaining:
            line = stream.readline(remaining)
            if not line:
                raise ValueError()
            index += 1
            remaining -= len(line)
            try:
                r = json.loads(line)
                if not isinstance(r, dict) or not line.endswith(b"\n"):
                    raise ValueError()
            except ValueError, RecursionError:
                bad = True
                compaction_history_valid = False
                terminal_history_valid = False
                continue
            kind = r.get("type")
            when = stamp(r.get("timestamp") or r.get("created_at"))
            p = r.get("payload")
            if when is not None and when > cutoff:
                continue
            if host == "codex" and index == 0:
                if kind != "session_meta" or not isinstance(p, dict) or p.get("id") != sid:
                    raise ValueError()
                if parent:
                    source = p.get("source")
                    sub = source.get("subagent") if isinstance(source, dict) else None
                    spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
                    expected = parent.removeprefix("codex:")
                    if (
                        not isinstance(spawn, dict)
                        or spawn.get("parent_thread_id") != expected
                        or p.get("parent_thread_id", expected) != expected
                        or p.get("thread_source", "subagent") != "subagent"
                    ):
                        raise ValueError()
                elif not codex_top_level(r, sid) or p.get("parent_thread_id") is not None:
                    raise ValueError()
                header_verified = True
                header_at = when
            elif host == "codex" and kind == "session_meta":
                raise ValueError()

            is_compaction = (host == "codex" and kind == "compacted") or (
                host == "claude" and kind == "system" and r.get("subtype") == "compact_boundary"
            )
            if host == "claude":
                if r.get("sessionId") != root_session:
                    if is_compaction and not r.get("sessionId"):
                        compaction_history_valid = False
                    continue
                if parent and (r.get("agentId") != sid or r.get("isSidechain") is not True):
                    continue
                if not parent and (r.get("isSidechain") or r.get("agentId")):
                    continue
            if host == "codex" and (not isinstance(p, dict) or p.get("thread_id", sid) != sid):
                terminal_history_valid = False
                if is_compaction and not isinstance(p, dict):
                    compaction_history_valid = False
                continue
            if is_compaction:
                if when is None:
                    compaction_history_valid = False
                else:
                    # Claude supplies a stable record id. Codex witnesses a
                    # compaction with its native transcript item at this line.
                    marker = r.get("uuid") if host == "claude" else None
                    if not isinstance(marker, str) or not marker:
                        marker = index
                    previous = compactions.setdefault(marker, (when, index + 1))
                    if previous[0] != when:
                        compaction_history_valid = False
            if when is None and historical:
                terminal_history_valid = False
                if parent and after is not None and host != "codex":
                    bad = True
                if kind in ("PLANNER_RESPONSE", "assistant", "token_usage_record"):
                    bad = True
                continue
            if when is not None:
                seen_at_cutoff = True
            selected = after is None or when is not None and when > after
            if selected and when is not None:
                first = when if first is None else min(first, when)
                last = when if last is None else max(last, when)
                first_line = index + 1 if first_line is None else first_line
                last_line = index + 1

            if host == "claude":
                if completions is not None and when is not None and (completion := claude_completion(r)):
                    child, count = completion
                    source = {"node_id": node["id"], "line": index + 1, "at": when.isoformat()}
                    if child not in completions:
                        completions[child] = count, source
                    elif completions[child][0] != count:
                        completions[child] = None, None
                if kind == "cost-state" and not parent and not historical:
                    cost = r.get("totalCostUSD")
                    node["cost_scope"] = "tree"
                    node["cost_current"] = True
                    node["cost_usd"] = (
                        cost
                        if type(cost) in (float, int)
                        and math.isfinite(cost)
                        and cost >= 0
                        and r.get("hasUnknownModelCost") is False
                        else None
                    )
                message = r.get("message")
                if (
                    selected
                    and kind == "user"
                    and isinstance(message, dict)
                    and isinstance(message.get("content"), list)
                ):
                    for item in message["content"]:
                        if (
                            isinstance(item, dict)
                            and item.get("type") == "tool_result"
                            and item.get("is_error") is True
                        ):
                            tool = item.get("tool_use_id")
                            if isinstance(tool, str) and tool:
                                claude_error_ids.add(tool)
                            else:
                                bad = True
                if r.get("isApiErrorMessage") or (kind == "system" and r.get("subtype") == "api_error"):
                    if selected:
                        errors["api_error"] += 1
                    continue
                if kind != "assistant":
                    continue
                m = r.get("message")
                if not isinstance(m, dict):
                    bad = True
                    continue
                if m.get("model") == "<synthetic>":
                    continue
                if node["cost_usd"] is not None:
                    node["cost_current"] = False
                if selected:
                    observe_settings(m.get("model"), r.get("effort") or r.get("perTurnEffort"))
                    content = m.get("content")
                    if isinstance(content, list):
                        tool_calls.update(
                            item["id"]
                            for item in content
                            if isinstance(item, dict)
                            and item.get("type") == "tool_use"
                            and isinstance(item.get("id"), str)
                            and item["id"]
                        )
                    for source in (r, m):
                        observe_claude_request(
                            requested_models,
                            requested_efforts,
                            source.get("requestedModel"),
                            source.get("requestedEffort"),
                        )
                key, usage = m.get("id"), m.get("usage")
                if not isinstance(key, str) or not key:
                    bad = True
                    continue
            elif host == "agy":
                if selected and kind == "ERROR_MESSAGE" and type(r.get("step_index")) is int:
                    agy_error_steps.add(r["step_index"])
                if kind != "PLANNER_RESPONSE":
                    continue
                key, usage = r.get("step_index"), r
                if type(key) is not int or key < 0:
                    bad = True
                    continue
                if when is not None:
                    if not selected:
                        earlier_planner_steps.add(key)
                    elif "tool_calls" in r:
                        calls = r["tool_calls"]
                        count = (
                            len(calls)
                            if isinstance(calls, list)
                            and all(
                                isinstance(call, dict) and isinstance(call.get("name"), str) and call["name"]
                                for call in calls
                            )
                            else None
                        )
                        planner_calls[key] = count, when, index + 1
                        if (
                            agy_planners is not None
                            and count
                            and any(c["name"] == "invoke_subagent" for c in calls)
                            and isinstance(model := r.get("model"), str)
                            and MODELS["agy"].fullmatch(model)
                        ):
                            agy_planners[key] = model
                elif selected:
                    # An undated revision can replace a dated planner snapshot,
                    # but cannot substantiate a count at the observation cutoff.
                    planner_calls[key] = None, None, index + 1
                if selected:
                    observe_settings(r.get("model"))
                if agy_planners is not None and (key in samples or key in previous_samples):
                    # Do not resolve a revised planner step from only one snapshot.
                    agy_planners[key] = None
            else:
                # Any later row ends the zero-usage proof. A metering row
                # alone does not reopen the completed native turn.
                if parent:
                    terminal_at = None
                    if when is not None:
                        if latest_event is not None and when < latest_event:
                            terminal_history_valid = False
                        latest_event = when
                    event = p.get("type") if kind == "event_msg" else None
                    turn = p.get("turn_id")
                    if kind != "token_usage_record" and event != "token_count":
                        completed_at = None
                    if kind == "turn_context" or event == "task_started":
                        active_turn, root_turn = turn, p.get("root_turn_id")
                        if not isinstance(turn, str) or not turn:
                            terminal_history_valid = False
                    elif event in ("task_complete", "turn_aborted"):
                        if (
                            isinstance(turn, str)
                            and turn
                            and active_turn in (None, turn)
                            and (root_turn is None or p.get("root_turn_id", root_turn) == root_turn)
                        ):
                            terminal_at = when
                            if event == "task_complete":
                                completed_at = when
                        active_turn = root_turn = None
                    elif turn is not None and active_turn not in (None, turn):
                        terminal_history_valid = False
                if (
                    selected
                    and kind == "response_item"
                    and p.get("type") in ("function_call", "custom_tool_call")
                    and isinstance(p.get("call_id"), str)
                    and p["call_id"]
                ):
                    tool_calls.add(p["call_id"])
                if selected and kind == "turn_context":
                    observe_settings(p.get("model"), p.get("effort"))
                if selected and kind == "event_msg" and p.get("type") in ("error", "turn_aborted"):
                    errors[p["type"]] += 1
                # Legacy token_count and threads.tokens_used may overlap the tree.
                # Only a thread-identified cumulative record proves node scope.
                if kind != "token_usage_record" or p.get("thread_id") != sid:
                    continue
                key, usage = "thread", p.get("thread_token_usage")
            if when is not None and selected:
                meter_first = min(meter_first, when) if meter_first is not None else when
                meter_last = max(meter_last, when) if meter_last is not None else when
            fields = {}
            if isinstance(usage, dict):
                for field in TOKEN_FIELDS[host]:
                    if field in usage:
                        value = usage[field]
                        if type(value) is int and value >= 0:
                            fields[field] = value
                        else:
                            bad = True
            if host != "codex" and not selected:
                if key in samples:
                    bad = True
                    meter_reasons.add("request_crosses_boundary")
                previous_samples.setdefault(key, {}).update(fields)
                continue
            if key in previous_samples:
                bad = True
                meter_reasons.add("request_crosses_boundary")
            if host == "codex":
                if not {"input_tokens", "output_tokens"} <= fields.keys():
                    bad = True
                    meter_reasons.add("missing_request_counters")
                if when is None:
                    bad = True
                    meter_reasons.add("undated_counter")
                if previous_counter_at is not None and when is not None:
                    if when < previous_counter_at or any(
                        fields[k] < previous_counters[k] for k in fields.keys() & previous_counters.keys()
                    ):
                        bad = True
                        meter_reasons.add("counter_discontinuity")
                    elif (
                        when == previous_counter_at
                        and when in (after, cutoff)
                        and any(previous_counters.get(k) != v for k, v in fields.items())
                    ):
                        bad = True
                        meter_reasons.add("ambiguous_counter_boundary")
                if parent and header_at is not None and when is not None and when < header_at:
                    bad = True
                    meter_reasons.add("counter_discontinuity")
                previous_counter_at = when
                previous_counters.update(fields)
                if selected:
                    end = when, fields
                    samples[key] = fields
                else:
                    baseline = when, fields
            else:
                samples.setdefault(key, {}).update(fields)
    final_version = file_version(path)
    if (
        final_version[:2] != version[:2]
        or final_version[2] < version[2]
        or final_version[2] == version[2]
        and final_version != version
    ):
        raise ValueError()
    if historical and not seen_at_cutoff:
        return None
    if host == "codex" and not header_verified:
        raise ValueError()
    if host == "codex" and parent:
        if header_at is not None:
            node["started_at"] = header_at.isoformat()
        if completed_at is not None and terminal_history_valid:
            node["completed_at"] = completed_at.isoformat()
    node["reasons"].extend(sorted(meter_reasons))
    for field, values in (("model", observed_models), ("effort", observed_efforts)):
        if len(values) == 1 and None not in values:
            node["settings"][field] = next(iter(values))
    if tool_calls:
        node["tool_calls"] = len(tool_calls)
    if (
        planner_calls
        and not bad
        and earlier_planner_steps.isdisjoint(planner_calls)
        and all(count is not None for count, _, _ in planner_calls.values())
    ):
        node["planner_tool_calls"] = sum(count for count, _, _ in planner_calls.values())
        times = [when for _, when, _ in planner_calls.values()]
        lines = [line for _, _, line in planner_calls.values()]
        node["planner_tool_calls_source"] = {
            "node_id": node["id"],
            "lines": [min(lines), max(lines)],
            "from": min(times).isoformat(),
            "through": max(times).isoformat(),
        }
    selected_compactions = [(when, line) for when, line in compactions.values() if after is None or when > after]
    if host in ("codex", "claude") and compaction_history_valid and first is not None:
        if selected_compactions:
            times, lines = zip(*selected_compactions, strict=True)
        else:
            # The bounds and their lines are recorded together for each dated row.
            assert last is not None and first_line is not None and last_line is not None
            times, lines = (first, last), (first_line, last_line)
        node["compactions"] = len(selected_compactions)
        node["compactions_source"] = {
            "node_id": node["id"],
            "lines": [min(lines), max(lines)],
            "from": min(times).isoformat(),
            "through": max(times).isoformat(),
            "event": "compacted" if host == "codex" else "compact_boundary",
            "basis": "native_markers" if selected_compactions else "decoded_native_rows",
        }
    inactive_fields = set()
    # A dated, previously metered child with no selected activity can have a
    # known zero request sum. A cumulative counter needs a terminal event as well.
    if parent and after is not None and first is None and not bad:
        if (
            host == "codex"
            and terminal_history_valid
            and terminal_at is not None
            and terminal_at <= after
            and baseline is not None
            # A baseline is only recorded for a dated row in this historical window.
            and baseline[0] <= terminal_at  # ty: ignore[unsupported-operator]
        ):
            inactive_fields = baseline[1].keys()
        elif (
            host != "codex"
            and previous_samples
            and all({"input_tokens", "output_tokens"} <= fields.keys() for fields in previous_samples.values())
        ):
            inactive_fields = set.intersection(*(set(s) for s in previous_samples.values()))
    if host == "codex" and after is not None and not inactive_fields:
        # The verified spawn header starts this child's own cumulative
        # counters at zero. Its first native sample can follow the first turn.
        if parent and header_at is not None and after < header_at <= cutoff and end is not None:
            meter_first = header_at
        elif baseline is None or end is None:
            bad = True
            node["reasons"].append("missing_counter_endpoint")
        else:
            meter_first = baseline[0]
            samples["thread"] = {k: v - baseline[1][k] for k, v in end[1].items() if k in baseline[1]}
    if meter_first is not None and meter_last is not None:
        node["meter_bounds"] = {"from": meter_first.isoformat(), "through": meter_last.isoformat()}
    if agy_error_steps:
        errors["error_message"] = len(agy_error_steps)
    if claude_error_ids:
        errors["tool_result_error"] = len(claude_error_ids)
    if first is not None:
        # Both endpoints are set together for dated rows.
        node["observed_span_seconds"] = (last - first).total_seconds()  # ty: ignore[unsupported-operator]
        node["source_lines"] = [first_line, last_line]
    # Presence of an explicit error marker is evidence. Its absence is not a
    # general zero-error assertion across provider schemas and rotated logs.
    if errors:
        node["errors"] = dict(sorted(errors.items()))
    if bad and not node["reasons"]:
        node["reasons"].append("incomplete_transcript")
    if samples:
        # A partially metered transcript cannot establish a session total.
        common = set.intersection(*(set(s) for s in samples.values()))
        if not {"input_tokens", "output_tokens"} <= common:
            if "missing_request_counters" not in node["reasons"]:
                node["reasons"].append("missing_request_counters")
        elif not bad:
            node["tokens"] = {k: sum(s[k] for s in samples.values()) for k in TOKEN_FIELDS[host] if k in common}
            node["metered_records"] = len(samples)
            node["coverage"] = "complete"
    elif inactive_fields and not bad:
        node.update(
            tokens={k: 0 for k in TOKEN_FIELDS[host] if k in inactive_fields}, metered_records=0, coverage="complete"
        )
    else:
        node["reasons"].append("no_verified_counters")
    return samples.keys() | previous_samples.keys(), requested_models, requested_efforts


def has_window_activity(node: dict[str, Any]) -> bool:
    """A dated transcript row or a completion witnessed by the parent is in the window."""
    return node.get("source_lines") is not None or node.get("subagent_tokens_source") is not None


def project_root(
    host: str,
    sid: str,
    log: Path,
    cutoff: datetime,
    after: datetime | None,
    historical: bool,
    claude_requests: dict[str | int, dict[str, Any]],
    inbox_witness: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[str]]:
    rid = f"{host}:{sid}"
    root = new_node(host, sid, rid, None)
    if host == "dsh":
        if historical and not inbox_witness:
            return [], [], set()
        root["reasons"].append("unsupported_native_usage")
        return [root], [], set(root["reasons"])
    nodes = {rid: root}
    required = {rid}
    reasons = set()
    completions = {}
    agy_planners: dict[str, dict[int, str | None]] = {}

    def include_child(node: dict[str, Any]) -> bool:
        # Traverse inactive ancestors and check old request ownership, but
        # reserve display slots only for dated activity and its lineage.
        if after is None or has_window_activity(node):
            chain = [node["id"]]
            parent_id = node["parent_id"]
            while parent_id not in required:
                chain.append(parent_id)
                parent_id = nodes[parent_id]["parent_id"]
            if len(required) + len(chain) > NODE_LIMIT:
                reasons.add("node_limit")
                return False
            required.update(chain)
        nodes[node["id"]] = node
        return True

    def selected_nodes() -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[str]]:
        return (
            [node for node_id, node in nodes.items() if node_id in required],
            [node for node_id, node in nodes.items() if node_id not in required],
            reasons,
        )

    def observe(node: dict[str, Any], path: Path) -> NativeReadEvidence | None:
        try:
            return read_node(
                node,
                path,
                sid,
                cutoff,
                after,
                historical,
                completions=completions if host == "claude" and node is root else None,
                agy_planners=agy_planners.setdefault(node["id"], {}) if host == "agy" else None,
            )
        except READ_ERRORS:
            agy_planners.pop(node["id"], None)
            node.update(new_node(host, node["session"], rid, node["parent_id"]))
            node["reasons"].append("unreadable_native_log")
            return None

    def accept(node: dict[str, Any], evidence: NativeReadEvidence | None) -> None:
        if host != "claude" or evidence is None:
            return
        keys, models, efforts = evidence
        versions = models - CLAUDE_ALIASES - {None}
        if len(versions) == 1:
            version = next(iter(versions))
            # Set subtraction above removes None along with the aliases.
            if (match := MODELS["claude"].fullmatch(version)) and models == {match[1], version}:  # ty: ignore[no-matching-overload]
                models = versions
        for field, values in (("model", models), ("effort", efforts)):
            if len(values) == 1:
                node["requested_settings"][field] = next(iter(values))
            if len(values) > 1 or None in values:
                node["requested_settings"]["ambiguous"] = True
        for key in keys:
            previous = claude_requests.setdefault(key, node)
            # A shared request entirely outside the window contributes zero
            # in both logs. Keep its key to detect a cross-window duplicate.
            if previous is not node and (node["metered_records"], previous["metered_records"]) != (0, 0):
                for candidate in (node, previous):
                    candidate.update(tokens=None, coverage="unknown", metered_records=None)
                    if "overlapping_request_ids" not in candidate["reasons"]:
                        candidate["reasons"].append("overlapping_request_ids")

    if host == "agy" and (
        log.parent.parts[-4:] != ("brain", sid, ".system_generated", "logs")
        or log.name not in ("transcript.jsonl", "transcript_full.jsonl")
    ):
        raise ValueError()
    evidence = observe(root, log)
    if evidence is None:
        completions.clear()
        if historical and not inbox_witness:
            return [], [], reasons
        if not root["reasons"]:
            root["reasons"].append("no_dated_native_evidence")
    accept(root, evidence)
    home = session_root(host, sid, log)
    seen = {sid}
    try:
        if host == "claude":
            directory = log.parent / sid / "subagents"
            for path in sorted(directory.glob("**/agent-*.jsonl")):
                child = path.stem.removeprefix("agent-")
                if not CLAUDE_AGENT.fullmatch(child) or child in seen:
                    if not historical:
                        reasons.add("unverified_child_identity")
                    continue
                node = new_node(host, child, rid, rid)
                evidence = observe(node, path)
                if evidence is not None or not historical:
                    if evidence is not None and child in completions:
                        count, source = completions[child]
                        # Counted completions carry a source with an ISO timestamp from stamp().
                        if count is not None and (after is None or stamp(source["at"]) > after):  # ty: ignore[unsupported-operator]
                            node.update(subagent_tokens=count, subagent_tokens_source=source)
                    if not include_child(node):
                        break
                    seen.add(child)
                    if not historical:
                        try:
                            meta_path = path.with_suffix(".meta.json")
                            with meta_path.open("rb") as handle:
                                meta = json.loads(handle.read(128 * 1024))
                            if evidence is not None:
                                observe_claude_request(evidence[1], evidence[2], meta.get("model"), meta.get("effort"))
                        except (*READ_ERRORS, AttributeError):
                            pass
                    accept(node, evidence)
        else:
            database = "state_5.sqlite" if host == "codex" else "conversation_summaries.db"
            with native_database(home / database) as db:
                pending = deque([root])
                while pending:
                    parent = pending.popleft()
                    launches = None
                    if host == "agy":
                        children = db.execute(
                            """
                            SELECT conversation_id FROM conversation_summaries WHERE parent_conversation_id=?
                            UNION SELECT conversation_id FROM conversation_parents WHERE parent_id=? ORDER BY 1""",
                            (parent["session"], parent["session"]),
                        )
                    else:
                        children = db.execute(
                            """
                            SELECT e.child_thread_id, t.rollout_path FROM thread_spawn_edges e
                            LEFT JOIN threads t ON t.id=e.child_thread_id WHERE e.parent_thread_id=? ORDER BY 1""",
                            (parent["session"],),
                        )
                    for record in children:
                        child = record[0]
                        owner = native_owner(host, child)
                        if owner is None or child in seen:
                            if not historical:
                                reasons.add("unverified_child_identity")
                            continue
                        if host == "agy":
                            parents = {
                                row[0]
                                for row in db.execute(
                                    """
                                SELECT parent_conversation_id FROM conversation_summaries WHERE conversation_id=?
                                UNION SELECT parent_id FROM conversation_parents WHERE conversation_id=?""",
                                    (child, child),
                                )
                                if row[0]
                            }
                            if parents != {parent["session"]}:
                                if not historical:
                                    reasons.add("unverified_child_identity")
                                continue
                        node = new_node(host, child, rid, parent["id"])
                        if host == "agy":
                            directory = home / "brain" / child / ".system_generated/logs"
                            path = directory / "transcript.jsonl"
                            if not path.exists():
                                path = directory / "transcript_full.jsonl"
                        else:
                            path = Path(record[1]) if isinstance(record[1], str) else None
                        if path is None or not path.is_absolute():
                            node["reasons"].append("missing_native_log")
                            include = not historical
                        else:
                            include = observe(node, path) is not None or not historical
                        if include:
                            if include_child(node):
                                if host == "agy":
                                    if launches is None:
                                        launches = agy_launches(
                                            home, parent["session"], cutoff, after, agy_planners.get(parent["id"], {})
                                        )
                                    records = launches.get(owner.session, [])
                                    tiers = {tier for tier, _ in records}
                                    if len(tiers) == 1 and None not in tiers:
                                        node["requested_settings"]["tier"] = next(iter(tiers))
                                        if len(records) == 1 and records[0][1] is not None:
                                            node["launch_parent_model"] = records[0][1]
                                    elif len(tiers) > 1:
                                        node["requested_settings"]["ambiguous"] = True
                                seen.add(child)
                                pending.append(node)
                            elif len(required) == NODE_LIMIT:
                                return selected_nodes()
    except READ_ERRORS:
        reasons.add("incomplete_native_tree")
    return selected_nodes()


def registration_log(entry: Path, host: str, sid: str, thread: str) -> Path:
    registration = json.loads(entry.read_text(encoding="utf-8"))
    if (registration["host"], registration["session"], registration["thread"]) != (host, sid, thread):
        raise ValueError()
    path = Path(registration["log"]).expanduser()
    if not path.is_absolute():
        raise ValueError()
    return path


def codex_direct_child_evidence(
    thread: str,
    candidates: Iterable[tuple[str, str]],
    *,
    cutoff: datetime,
    after: datetime | None,
    historical: bool,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Verify explicit Codex dispatches outside the capped session inventory."""
    targets: dict[str, set[str]] = {}
    for root, child in candidates:
        host, _, sid = root.partition(":")
        if host != "codex" or sid == child:
            continue
        owner = native_owner(host, sid)
        native_child = native_owner(host, child)
        if owner and owner.session == sid and native_child and native_child.session == child:
            children = targets.setdefault(sid, set())
            if len(children) < NODE_LIMIT:
                children.add(child)
    matches = {}
    for sid, children in targets.items():
        if not children:
            continue
        root = f"codex:{sid}"
        try:
            entry = team.roster_dir(thread) / "codex" / sid / "registration.json"
            log = registration_log(entry, "codex", sid, thread)
            home = session_root("codex", sid, log)
            with native_database(home / "state_5.sqlite") as db:
                placeholders = ", ".join("?" for _ in children)
                rows = db.execute(
                    f"""
                    SELECT e.child_thread_id, t.rollout_path FROM thread_spawn_edges e
                    JOIN threads t ON t.id=e.child_thread_id
                    WHERE e.parent_thread_id=? AND e.child_thread_id IN ({placeholders})
                    """,
                    (sid, *sorted(children)),
                ).fetchall()
        except READ_ERRORS:
            continue
        counts = Counter(child for child, _ in rows)
        for child, log in rows:
            if counts[child] != 1 or not isinstance(log, str) or not (path := Path(log)).is_absolute():
                continue
            node = new_node("codex", child, root, root)
            try:
                if read_node(node, path, sid, cutoff, after, historical) is not None and (
                    after is None or has_window_activity(node)
                ):
                    matches[root, child] = node
            except READ_ERRORS:
                continue
    return matches


def usage_snapshot(
    thread: dict[str, Any], *, as_of: datetime, after: datetime | None = None, until: datetime | None = None
) -> dict[str, Any]:
    """Observe native usage through the cutoff, or within (after, cutoff]."""
    if not isinstance(as_of, datetime):
        raise ValueError("as_of must be a timezone-aware datetime")
    for bound in (as_of, after, until):
        if bound is not None and (not isinstance(bound, datetime) or bound.utcoffset() is None):
            raise ValueError("usage bounds must be timezone-aware datetimes")
    cutoff = min(as_of, until) if until is not None else as_of
    if after is not None and after > cutoff:
        raise ValueError("after exceeds the observation cutoff")
    historical = after is not None or until is not None
    roster = team.roster_dir(thread["thread_id"])
    registrations = sorted(roster.glob("*/*/registration.json"))
    claude_requests = {}
    nodes, reasons = [], set()
    omitted = []
    incomplete_hosts = set()
    witnesses = set()
    if historical:
        registered_owners = registered_by_session(
            native_owner(entry.parent.parent.name, entry.parent.name)
            for entry in registrations
            if entry.parent.parent.name in team.HOSTS
        )
        for post in thread.get("messages", []):
            when = stamp(post.get("created_at"))
            if when is not None and when <= cutoff and (owner := message_owner(post, registered_owners)):
                witnesses.add((owner.host, owner.session))
    for entry in registrations:
        host, sid = entry.parent.parent.name, entry.parent.name
        try:
            if not native_owner(host, sid) or host not in team.HOSTS:
                if historical:
                    continue
                reasons.add("invalid_registration")
                continue
            path = registration_log(entry, host, sid, thread["thread_id"])
            tree, undisplayed, gaps = project_root(
                host, sid, path, cutoff, after, historical, claude_requests, (host, sid) in witnesses
            )
            nodes.extend(tree)
            omitted.extend(undisplayed)
            reasons.update(gaps)
            if gaps:
                incomplete_hosts.add(host)
        except READ_ERRORS:
            if historical and (host, sid) not in witnesses:
                continue
            row = new_node(host, sid, f"{host}:{sid}", None)
            row["reasons"].append("invalid_registration")
            nodes.append(row)
            reasons.add("invalid_registration")
            incomplete_hosts.add(host)

    # Usage from request records is a sum of observed records. Codex provides
    # cumulative counters, and interval differences cover their actual endpoints.
    for row in nodes:
        row["meter_scope"] = (
            None
            if row["host"] == "dsh"
            else "observed_request_sum"
            if row["host"] != "codex"
            else "observed_counter_delta"
            if after is not None
            else "observed_lifetime_counter"
        )
    inventory = [*nodes, *omitted]
    groups = {}
    for row in inventory:
        groups.setdefault(row["host"], []).append(row)
    duplicate_ids = len({row["id"] for row in inventory}) != len(inventory)
    if duplicate_ids:
        reasons.add("overlapping_roots")
        duplicates = Counter(row["id"] for row in inventory)
        incomplete_hosts.update(row["host"] for row in inventory if duplicates[row["id"]] > 1)
    totals, output_delegation = {}, {}
    for host, rows in groups.items():
        common = set(TOKEN_FIELDS.get(host, ()))
        for row in rows:
            common.intersection_update(row["tokens"] or {})
        totals[host] = (
            {k: sum(row["tokens"][k] for row in rows) for k in sorted(common)}
            if common and host not in incomplete_hosts
            else None
        )
        # These node counters exclude native subtree and completion counters.
        root_output = child_output = share = known_child = unmetered = total_children = share_min = None
        roots = [(row["tokens"] or {}).get("output_tokens") for row in rows if row["parent_id"] is None]
        children = [
            (row["tokens"] or {}).get("output_tokens")
            for row in rows
            if row["parent_id"] is not None and (after is None or has_window_activity(row))
        ]
        metered_roots = bool(roots) and None not in roots
        if host not in incomplete_hosts and (metered_roots or any(output is not None for output in children)):
            known_child = sum(output for output in children if output is not None)
            unmetered = children.count(None)
            total_children = len(children)
            if metered_roots:
                root_output = sum(output for output in roots if output is not None)
                observed = root_output + known_child
                share_min = known_child / observed if observed else None
                # An undated gap still blocks an exact total, even when all
                # children with dated activity have counters.
                if not unmetered and all(row["tokens"] is not None for row in rows):
                    child_output = known_child
                    share = share_min
        output_delegation[host] = {
            "scope": "witnessed_native_inventory",
            "root_output_tokens": root_output,
            "child_output_tokens": child_output,
            "child_output_share": share,
            "known_child_output_tokens": known_child,
            "unmetered_children": unmetered,
            "total_children": total_children,
            "child_output_share_min": share_min,
        }
    costs = [row["cost_usd"] for row in nodes if row["parent_id"] is None]
    known_cost = [x for x in costs if x is not None]
    complete = bool(nodes) and not reasons and all(row["coverage"] == "complete" for row in inventory)
    return {
        "version": 1,
        "thread_id": thread["thread_id"],
        "as_of": as_of.isoformat(),
        "observed_through": cutoff.isoformat(),
        "inventory_scope": "dated_evidence_from_current_inventory" if historical else "current_inventory",
        "interval": {
            "after": after.isoformat() if after is not None else None,
            "until": cutoff.isoformat(),
            "bounds": "(after, until]",
        },
        "node_limit_per_root": NODE_LIMIT,
        "nodes": nodes,
        "coverage": "complete" if complete else "incomplete" if nodes or reasons else "unknown",
        "reasons": sorted(reasons),
        "scope": (
            "native_session_window"
            if after is not None
            else "native_session_through_cutoff"
            if historical
            else "native_session_lifetime"
        ),
        "totals": {
            "tokens": totals,
            "output_delegation": output_delegation,
            "cost_usd": sum(costs)
            if costs
            and len(known_cost) == len(costs)
            and not reasons
            and all(row["cost_current"] for row in nodes if not row["parent_id"])
            else None,
            "reported_cost_usd": sum(known_cost) if known_cost and not duplicate_ids else None,
            "nodes": len(nodes),
            "nodes_with_tokens": sum(row["tokens"] is not None for row in nodes),
        },
    }


def select_child_usage(usage: dict[str, Any], child: str) -> dict[str, Any]:
    """Return one native child and the bounds used to observe it."""
    claude_id = CLAUDE_AGENT.fullmatch(child)
    try:
        child_uuid = str(UUID(child))
    except ValueError as exc:
        if not claude_id:
            raise ValueError("Use the native child UUID (Codex or agy) or Claude agent ID for --child") from exc
        child_uuid = None
    children = [row for row in usage["nodes"] if row["parent_id"] is not None]
    matches = [row for row in children if claude_id and row["host"] == "claude" and row["session"] == child]
    if child_uuid is not None:
        matches.extend(
            row
            for row in children
            if row["host"] in ("codex", "agy")
            and (owner := native_owner(row["host"], row["session"])) is not None
            and owner.session == child_uuid
        )
    if not matches:
        raise ValueError(f"Native child {child} is outside the selected thread or observation bounds")
    if len(matches) != 1:
        raise ValueError(f"Native child {child} has multiple attributions in the selected thread")
    (row,) = matches
    child_id = child if row["host"] == "claude" else child_uuid
    return {key: value for key, value in usage.items() if key not in ("nodes", "totals", "coverage", "reasons")} | {
        "selection": {"scope": "selected_native_child", "child_id": child_id, "native_id": row["id"]},
        "nodes": [row],
        "coverage": row["coverage"],
        "reasons": row["reasons"],
    }
