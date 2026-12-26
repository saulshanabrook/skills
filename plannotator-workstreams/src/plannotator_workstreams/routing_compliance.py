"""Compare an identified child's settings to an explicitly pinned dispatch policy."""

import re
from dataclasses import dataclass
from typing import TypedDict

# Snapshots of references/model-routing.md. A route-table pin names one revision of the
# normative rows and fallbacks, so a dispatch that cites an older pin keeps its original
# classification. Host documentation check dates are independent of the route.
# The current rows, fallbacks and review dates are checked in test_routing_compliance.
TABLE_PIN = "2026-12-14"
DOC_CHECK_PINS = {"codex": "2026-12-21", "claude": "2026-12-23", "agy": "2026-12-21"}
LEAVES = ("mechanical", "bounded", "deep", "frontier")
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
PERSISTENT = "persistent"
CODEX_EFFORTS = (*EFFORTS, PERSISTENT)
PRIMARY = {
    "codex": (("gpt-6-luna", "high"), ("gpt-6.2-sol", "medium"), ("gpt-6.3-astra", "high"), ("gpt-6.3-astra", "xhigh")),
    "claude": (("haiku", "medium"), ("sonnet", "medium"), ("opus", "high"), ("fable", "high")),
    "agy": ("flash_lite", "flash", "pro", "inherit"),
}
# Fallbacks are ordered choices for each leaf. Classification checks the witnessed settings,
# while dispatch guidance specifies when to use each choice.
FALLBACK = {
    "codex": (
        (("gpt-6.2-sol", "medium"),),
        (("gpt-6.3-astra", "medium"),),
        (("gpt-6.2-sol", "high"),),
        (("gpt-6.2-astra", "high"), ("gpt-6.2-sol", "xhigh")),
    ),
    "claude": ((("sonnet", "medium"),), (("opus", "medium"),), (("sonnet", "xhigh"),), (("opus", "xhigh"),)),
    "agy": (("flash",), ("pro",), (), ()),
}
# Keep prior snapshots as literal data, independent of the current rows.
PRIMARY_2026_12_03 = {
    "codex": (("gpt-6-luna", "high"), ("gpt-6.2-sol", "medium"), ("gpt-6.2-sol", "high"), ("gpt-6.2-astra", "high")),
    "claude": (("haiku", "medium"), ("sonnet", "medium"), ("opus", "high"), ("fable", "high")),
    "agy": ("flash_lite", "flash", "pro", "inherit"),
}
FALLBACK_2026_12_03 = {
    "codex": (
        (("gpt-6.2-sol", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-sol", "xhigh"),),
    ),
    "claude": ((("sonnet", "medium"),), (("opus", "medium"),), (("sonnet", "xhigh"),), (("opus", "xhigh"),)),
    "agy": (("flash",), ("pro",), (), ()),
}
PRIMARY_2026_12_02 = {
    "codex": (("gpt-6-luna", "high"), ("gpt-6.2-sol", "medium"), ("gpt-6.2-sol", "high"), ("gpt-6.2-astra", "high")),
    "claude": (("haiku", "medium"), ("sonnet", "medium"), ("opus", "high"), ("fable", "high")),
    "agy": ("flash_lite", "flash", "pro", "pro"),
}
FALLBACK_2026_12_02 = {
    "codex": (
        (("gpt-6.2-sol", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-sol", "xhigh"),),
    ),
    "claude": ((("sonnet", "medium"),), (("opus", "medium"),), (("sonnet", "xhigh"),), (("opus", "xhigh"),)),
    "agy": (("flash",), ("pro",), (), ()),
}
PRIMARY_2026_11_30 = {
    "codex": (("gpt-6-luna", "high"), ("gpt-6.2-sol", "medium"), ("gpt-6.2-sol", "high"), ("gpt-6.2-astra", "medium")),
    "claude": (("haiku", "medium"), ("sonnet", "medium"), ("opus", "high"), ("fable", "high")),
    "agy": ("flash_lite", "flash", "pro", "pro"),
}
FALLBACK_2026_11_30 = {
    "codex": (
        (("gpt-6.2-sol", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-astra", "medium"),),
        (("gpt-6.2-sol", "xhigh"),),
    ),
    "claude": ((("sonnet", "medium"),), (("opus", "medium"),), (("sonnet", "high"),), (("opus", "high"),)),
    "agy": (("flash",), ("pro",), (), ()),
}
POLICIES = {
    "2026-11-30": (PRIMARY_2026_11_30, FALLBACK_2026_11_30),
    "2026-12-02": (PRIMARY_2026_12_02, FALLBACK_2026_12_02),
    "2026-12-03": (PRIMARY_2026_12_03, FALLBACK_2026_12_03),
    TABLE_PIN: (PRIMARY, FALLBACK),
}

# Only recognize the Claude resolutions named by the dated policy.
CLAUDE_MODEL = re.compile(r"claude-(?:(haiku)-5-5|(sonnet|opus)-5-[56]|(fable)-5-2)(?:-[0-9]{8})?")
DSH_MODEL = "luminal/deepseek-slow"
NATIVE_MODEL = {
    "dsh": re.compile(re.escape(DSH_MODEL)),
    "codex": re.compile(r"(?:gpt-[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}|o[134](?:-[a-zA-Z0-9][a-zA-Z0-9._-]{0,79})?)"),
    "claude": re.compile(r"claude-[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}"),
}
DISPATCH_LINE = re.compile(r" {0,3}(?P<bold>\*\*)?Delegation( skipped)?:(?(bold)\*\*)[ \t]*(.*)", re.IGNORECASE)
CHILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")
HOST_REDACTED_CHILD = "host-redacted"
LEGACY_DISPATCH_FIELD = re.compile(
    rf"(?:^|[ (\t])(?P<key>child|tokens|leaf|route-table)=[ \t]*"
    rf"`?(?P<value>{CHILD_ID.pattern})`?(?=$|[ \t,;.)])",
    re.IGNORECASE,
)
DISPATCH_KEYS = frozenset(("child", "leaf", "model", "effort", "tier", "route-table", "tokens"))
CLAUDE_ALIASES = {model for model, _ in PRIMARY["claude"]}
AGY_TIERS = {*PRIMARY["agy"], "inherit"}


@dataclass(frozen=True)
class Delegation:
    skipped: bool
    fields: dict[str, str]
    canonical: bool
    missing: tuple[str, ...] = ()


class RouteClassification(TypedDict):
    verdict: str
    reason: str
    table_pin: str | None


def parse_delegation(line: str) -> Delegation | None:
    """Read one top-level dispatch line, preserving allowlisted historical fields."""
    match = DISPATCH_LINE.fullmatch(line)
    if not match:
        return None
    _, skipped, value = match.groups()
    prefix, separator, rationale = value.partition(";")
    reason_key, assignment, reason = rationale.strip().partition("=")
    fields = {}
    malformed = False
    for token in prefix.split():
        key, equals, field = token.partition("=")
        key = key.casefold()
        if not equals or not field or key not in DISPATCH_KEYS or key in fields:
            malformed = True
        else:
            fields[key] = field

    missing = []
    for key, pattern in (
        ("child", CHILD_ID),
        ("route-table", r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
        ("tokens", r"[0-9]{1,15}"),
    ):
        if key in fields and not re.fullmatch(pattern, fields[key]):
            if key == "child" and "/" in fields[key]:
                missing.append("child path")
            else:
                malformed = True
    if malformed:
        missing.append("structured fields")
    if fields.get("leaf", "").casefold() not in LEAVES:
        missing.append("leaf")
    model = fields.get("model", "")
    native_model = model in CLAUDE_ALIASES or any(pattern.fullmatch(model) for pattern in NATIVE_MODEL.values())
    if "tier" in fields:
        usable = fields["tier"] in AGY_TIERS and "model" not in fields and "effort" not in fields
    else:
        usable = native_model
    redacted = fields.get("child") == HOST_REDACTED_CHILD
    if not usable or (redacted and not (model in CLAUDE_ALIASES or NATIVE_MODEL["claude"].fullmatch(model))):
        missing.append("settings")
    allowed_efforts = CODEX_EFFORTS if NATIVE_MODEL["codex"].fullmatch(model) else EFFORTS
    if (redacted or "effort" in fields) and fields.get("effort") not in allowed_efforts:
        missing.append("effort")
    first_word, field_assignment, _ = reason.strip().partition("=")
    explicit_reason = bool(separator and reason_key.casefold() == "reason" and assignment)
    if (
        not explicit_reason
        or not any(char.isalnum() for char in reason)
        or (field_assignment and first_word.rstrip().casefold() in DISPATCH_KEYS)
    ):
        missing.append("reason")
    if not skipped and not missing:
        return Delegation(False, fields, True)
    if not fields and not explicit_reason:
        missing = ["format"]

    historical: dict[str, set[str]] = {}
    for field in LEGACY_DISPATCH_FIELD.finditer(value):
        historical.setdefault(field["key"].casefold(), set()).add(field["value"])
    # A duplicate spelling is harmless historically; conflicting values supply no evidence.
    fields = {key: next(iter(values)) for key, values in historical.items() if len(values) == 1}
    return Delegation(bool(skipped), fields, False, tuple(missing))


def classify_route(
    host: object, leaf: object, node: object, *, table_pin: str | None = None, parent_settings: object = None
) -> RouteClassification:
    """Return advisory metadata only. The caller supplies the stable dispatch/child join."""
    policy = POLICIES.get(table_pin) if isinstance(table_pin, str) else None
    pin = table_pin if policy else None

    def result(verdict: str, reason: str) -> RouteClassification:
        return {"verdict": verdict, "reason": reason, "table_pin": pin}

    if policy is None:
        return result("unknown", "unverified_table_pin")
    primary_rows, fallback_rows = policy
    if not isinstance(host, str) or host not in primary_rows:
        return result("unknown", "unknown_host")
    if not isinstance(leaf, str) or leaf.lower() not in LEAVES:
        return result("unknown", "unknown_leaf")
    index = LEAVES.index(leaf.lower())
    primary = primary_rows[host]
    expected = primary[index]
    if not isinstance(node, dict):
        return result("unknown", "missing_settings")
    requested = node.get("requested_settings", {})
    observed = node.get("settings", {})
    if not isinstance(requested, dict) or not isinstance(observed, dict):
        return result("unknown", "missing_settings")
    if requested.get("ambiguous"):
        return result("unknown", "conflicting_settings")
    if host == "agy":
        tier = requested.get("tier") or node.get("requested_tier") or requested.get("model")
        if tier not in primary:
            return result("unknown", "unverified_native_tier")
        if tier == "inherit":
            parent_model = parent_settings.get("model") if isinstance(parent_settings, dict) else None
            launch_model = node.get("launch_parent_model")
            parent_models = [model for model in (parent_model, launch_model) if model is not None]
            if (
                not parent_models
                or any(model != "gemini-4-neon-high" for model in parent_models)
                or observed.get("model") != "gemini-4-neon-high"
            ):
                return result("unknown", "unverified_neon_high_inheritance")
        for value in (requested.get("tier"), node.get("requested_tier"), requested.get("model")):
            if value is not None and value != tier:
                return result("unknown", "conflicting_settings")
        if expected == tier == primary[-1] == "pro":
            return result("indistinguishable", "deep_frontier_share_tier")
        actual = tier
    else:
        model, effort = observed.get("model"), observed.get("effort")
        allowed_efforts = CODEX_EFFORTS if host == "codex" else EFFORTS
        if not isinstance(model, str) or effort not in allowed_efforts:
            return result("unknown", "missing_observed_settings")
        if not NATIVE_MODEL[host].fullmatch(model):
            return result("unknown", "unverified_native_model")
        family = model
        if host == "claude" and (match := CLAUDE_MODEL.fullmatch(model)):
            family = match[1] or match[2] or match[3]
        model_request = requested.get("model")
        if model_request not in (None, model, family) or requested.get("effort") not in (None, effort):
            return result("unknown", "conflicting_settings")
        if effort == PERSISTENT:
            return result("incomparable", "persistent_is_adaptive")
        actual = (family, effort)
    if actual == expected:
        return result("primary", "matches_primary")
    if actual in fallback_rows[host][index]:
        return result("fallback", "matches_fallback")
    if actual in primary:
        direction = "above" if primary.index(actual) > index else "below"
        return result(direction, "other_leaf_primary")
    if host != "agy" and actual[0] == expected[0]:
        direction = "above" if EFFORTS.index(actual[1]) > EFFORTS.index(expected[1]) else "below"
        return result(direction, "same_model_effort")
    return result("off-table", "no_applicable_setting")
