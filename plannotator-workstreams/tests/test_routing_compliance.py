import unittest
from pathlib import Path

from plannotator_workstreams.routing_compliance import (
    DOC_CHECK_PINS,
    FALLBACK,
    FALLBACK_2026_11_30,
    LEAVES,
    POLICIES,
    PRIMARY,
    PRIMARY_2026_11_30,
    TABLE_PIN,
    classify_route,
    parse_delegation,
)

SKILL = Path(__file__).resolve().parents[1]


class RoutingComplianceTest(unittest.TestCase):
    def test_canonical_dispatch_fields_stay_with_their_own_record(self):
        record = parse_delegation(
            "Delegation: child=c-123 leaf=Deep model=gpt-6.2-sol effort=high route-table=2026-11-30 tokens=42; "
            "reason=The review includes a child=other example and leaf=Bounded comparison."
        )
        self.assertTrue(record.canonical)
        self.assertFalse(record.skipped)
        self.assertEqual(record.missing, ())
        self.assertEqual(
            record.fields,
            {
                "child": "c-123",
                "leaf": "Deep",
                "model": "gpt-6.2-sol",
                "effort": "high",
                "route-table": "2026-11-30",
                "tokens": "42",
            },
        )
        for value in ("model=sonnet", "model=o3 effort=high", "model=claude-opus-5-5", "tier=inherit"):
            with self.subTest(value=value):
                record = parse_delegation(f"   **Delegation:** leaf=Bounded {value}; reason=Compare prior runs.")
                self.assertTrue(record.canonical)
                self.assertNotIn("child", record.fields)
                self.assertNotIn("route-table", record.fields)

    def test_historical_evidence_and_skipped_dispatch(self):
        for line, fields, missing in (
            (
                "Delegation: (child=`native-123` leaf=Deep route-table=2026-11-30 tokens=42). Historical assignment.",
                {
                    "child": "native-123",
                    "leaf": "Deep",
                    "route-table": "2026-11-30",
                    "tokens": "42",
                },
                ("structured fields", "settings", "reason"),
            ),
            (
                "Delegation: child=alpha child=beta leaf=Deep leaf=Deep",
                {"leaf": "Deep"},
                ("structured fields", "settings", "reason"),
            ),
            ("Delegation: Routing leaf: Bounded because evidence already covers the plan.", {}, ("format",)),
            ("Delegation: leaf=Deep model=gpt-; reason=Check history.", {"leaf": "Deep"}, ("settings",)),
            ("Delegation: leaf=Deep tier=pro effort=max; reason=Check history.", {"leaf": "Deep"}, ("settings",)),
            ("Delegation: leaf=Deep tier=pro model=opus; reason=Check history.", {"leaf": "Deep"}, ("settings",)),
        ):
            with self.subTest(line=line):
                record = parse_delegation(line)
                self.assertFalse(record.canonical)
                self.assertFalse(record.skipped)
                self.assertEqual(record.fields, fields)
                self.assertEqual(record.missing, missing)
        skipped = parse_delegation("Delegation skipped: the prior audit covers the assignment.")
        self.assertTrue(skipped.skipped)
        self.assertFalse(skipped.canonical)
        self.assertIsNone(parse_delegation("> Delegation: leaf=Deep tier=pro; reason=Quoted example."))
        self.assertIsNone(parse_delegation("    Delegation: leaf=Deep tier=pro; reason=Indented code."))

    def test_dated_policy_matches_snapshot(self):
        source = (SKILL / "src/plannotator_workstreams/references/model-routing.md").read_text()
        for i, leaf in enumerate(LEAVES):
            codex, claude = (PRIMARY[host][i] for host in ("codex", "claude"))
            tier = PRIMARY["agy"][i]
            agy = f"`{tier}`"
            if i == 0:
                (fallback,) = FALLBACK["agy"][i]
                agy += f" if offered, otherwise `{fallback}`"
            if tier == "inherit":
                agy += " (verified Neon-high parent only)"
            self.assertIn(f"| {leaf.title()} | `{codex[0]}` {codex[1]} | `{claude[0]}` {claude[1]} | {agy} |", source)
        for host, section in (("codex", "Codex"), ("claude", "Claude Code")):
            body = source.split(f"### {section}\n", 1)[1].split("\n### ", 1)[0]
            self.assertIn(f"Documentation checked {DOC_CHECK_PINS[host]}.", body)
            for leaf, (first_fallback, *alternates) in zip(LEAVES, FALLBACK[host], strict=True):
                model, effort = first_fallback
                self.assertIn(f"{leaf.title()} → `{model}` {effort}.", body)
                if alternates:
                    [(model, effort)] = alternates
                    self.assertIn(
                        f"If neither Astra setting is available for {leaf.title()}, use `{model}` {effort}.", body
                    )
        body = source.split("### Antigravity\n", 1)[1].split("\n### ", 1)[0]
        self.assertIn(f"Checked {DOC_CHECK_PINS['agy']} on Antigravity CLI", body)
        self.assertIn(f"Route table pin {TABLE_PIN}", source)
        (mechanical,), (bounded,), *higher = FALLBACK["agy"]
        self.assertIn(f"Mechanical falls back to `{mechanical}` and Bounded to `{bounded}`", body)
        self.assertIn("Frontier uses `inherit` only with a verified `gemini-4-neon-high` coordinator.", body)
        self.assertEqual(higher, [(), ()])

    def test_codex_direction_and_overlapping_fallback(self):
        for leaf, model, effort, verdict in (
            ("Mechanical", "gpt-6-luna", "high", "primary"),
            ("Mechanical", "gpt-6.2-sol", "medium", "fallback"),
            ("Mechanical", "gpt-6.3-astra", "high", "above"),
            ("Bounded", "gpt-6.2-sol", "medium", "primary"),
            ("Bounded", "gpt-6.3-astra", "medium", "fallback"),
            ("Deep", "gpt-6.3-astra", "high", "primary"),
            ("Deep", "gpt-6.3-astra", "low", "below"),
            ("Deep", "gpt-6.3-astra", "xhigh", "above"),
            ("Deep", "gpt-6.2-sol", "high", "fallback"),
            ("Deep", "gpt-6.2-astra", "medium", "off-table"),
            ("Frontier", "gpt-6.3-astra", "xhigh", "primary"),
            ("Frontier", "gpt-6.3-astra", "high", "below"),
            ("Frontier", "gpt-6.2-astra", "high", "fallback"),
            ("Frontier", "gpt-6.2-sol", "xhigh", "fallback"),
            ("Frontier", "gpt-6-luna", "high", "below"),
            ("Bounded", "gpt-5.6-sol", "high", "off-table"),
        ):
            with self.subTest(leaf=leaf, model=model, effort=effort):
                node = {"settings": {"model": model, "effort": effort}}
                self.assertEqual(classify_route("codex", leaf, node, table_pin=TABLE_PIN)["verdict"], verdict)

    def test_new_and_prior_pins_have_the_same_claude_and_agy_rows(self):
        previous_rows = POLICIES["2026-12-03"]
        current_rows = POLICIES[TABLE_PIN]
        for previous, current in zip(previous_rows, current_rows, strict=True):
            self.assertIsNot(previous, current)
            for host in ("claude", "agy"):
                self.assertEqual(previous[host], current[host])

    def test_codex_persistent_is_accepted_without_fixed_effort_rank(self):
        record = parse_delegation(
            "Delegation: leaf=Frontier model=gpt-6.3-astra effort=persistent; reason=Audit a long run."
        )
        self.assertTrue(record.canonical)
        node = {
            "requested_settings": {"model": "gpt-6.3-astra", "effort": "persistent"},
            "settings": {"model": "gpt-6.3-astra", "effort": "persistent"},
        }
        self.assertEqual(
            classify_route("codex", "frontier", node, table_pin=TABLE_PIN),
            {"verdict": "incomparable", "reason": "persistent_is_adaptive", "table_pin": TABLE_PIN},
        )
        node["settings"]["effort"] = "high"
        self.assertEqual(classify_route("codex", "frontier", node, table_pin=TABLE_PIN)["verdict"], "unknown")

    def test_claude_primary_alias_versions(self):
        for alias, leaf, effort in (("opus", "Deep", "high"), ("sonnet", "Bounded", "medium")):
            for version in ("5-5", "5-6"):
                for suffix in ("", "-20261221"):
                    model = f"claude-{alias}-{version}{suffix}"
                    with self.subTest(model=model):
                        node = {"requested_settings": {"model": alias}, "settings": {"model": model, "effort": effort}}
                        verdict = classify_route("claude", leaf, node, table_pin=TABLE_PIN)
                        self.assertEqual(verdict["verdict"], "primary")

    def test_claude_alias_and_resolution(self):
        for requested, observed, effort, expected in (
            ("fable", "claude-fable-5-2", "high", "primary"),
            ("opus", "claude-opus-5-5-20261130", "xhigh", "fallback"),
            ("opus", "claude-opus-5-5-20261130", "high", "below"),
            ("haiku", "claude-haiku-5-5", "medium", "below"),
            ("fable", "claude-fable-5-2", None, "unknown"),
            ("opus", "claude-opus-5-6", "xhigh", "fallback"),
            ("sonnet", "claude-opus-5-6", "high", "unknown"),
            ("opus", "claude-opus-5-6-extra", "high", "unknown"),
            ("haiku", "claude-haiku-5-6", "medium", "unknown"),
            ("fable", "claude-fable-5-6", "high", "unknown"),
            ("fable", "claude-fable-9-9", "high", "unknown"),
            ("sonnet", "claude-opus-5-5", "high", "unknown"),
        ):
            with self.subTest(requested=requested, observed=observed, effort=effort):
                node = {"requested_settings": {"model": requested}, "settings": {"model": observed, "effort": effort}}
                self.assertEqual(classify_route("claude", "frontier", node, table_pin=TABLE_PIN)["verdict"], expected)
        node = {
            "requested_settings": {"model": "fable", "effort": "high"},
            "settings": {"model": "claude-fable-5-2", "effort": "medium"},
        }
        self.assertEqual(classify_route("claude", "frontier", node, table_pin=TABLE_PIN)["verdict"], "unknown")

    def test_native_tiers_and_floating_model(self):
        for leaf, tier, verdict in (
            ("deep", "pro", "indistinguishable"),
            ("frontier", "pro", "indistinguishable"),
            ("bounded", "pro", "fallback"),
            ("mechanical", "flash", "fallback"),
            ("mechanical", "flash_lite", "primary"),
            ("frontier", "flash", "below"),
            ("deep", "inherit", "unknown"),
            ("deep", None, "unknown"),
        ):
            with self.subTest(leaf=leaf, tier=tier):
                node = {"requested_settings": {"tier": tier}, "settings": {"model": "gemini-4-hydrogen-tiered-xhigh"}}
                self.assertEqual(classify_route("agy", leaf, node, table_pin="2026-12-02")["verdict"], verdict)

    def test_agy_frontier_inheritance_requires_native_parent_and_child_model(self):
        neon = {"model": "gemini-4-neon-high"}
        node = {"requested_settings": {"tier": "inherit"}, "settings": neon}
        for launch, parent, verdict in (
            ("gemini-4-neon-high", {}, "primary"),
            ("gemini-4-neon-medium", neon, "unknown"),
            ("gemini-4-neon-high", {"model": "gemini-4-neon-medium"}, "unknown"),
        ):
            route = classify_route(
                "agy", "frontier", node | {"launch_parent_model": launch}, table_pin=TABLE_PIN, parent_settings=parent
            )
            self.assertEqual(route["verdict"], verdict)
        self.assertEqual(
            classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings=neon)["verdict"],
            "primary",
        )
        for parent in (None, {"model": "gemini-4-neon-medium"}):
            with self.subTest(parent=parent):
                self.assertEqual(
                    classify_route("agy", "frontier", node, table_pin=TABLE_PIN, parent_settings=parent)["reason"],
                    "unverified_neon_high_inheritance",
                )
        self.assertEqual(
            classify_route("agy", "frontier", node | {"settings": {}}, table_pin=TABLE_PIN, parent_settings=neon)[
                "verdict"
            ],
            "unknown",
        )

    def test_policy_gaps_and_allowlisted_output(self):
        secret = "private settings | [link](https://example.invalid)"
        for host, leaf, pin, node in (
            (None, None, TABLE_PIN, None),
            ("codex", None, TABLE_PIN, None),
            ("codex", "deep", TABLE_PIN, None),
            ("codex", "deep", None, {}),
            ("codex", "deep", "2026-11-29", {}),
            ("codex", "deep", secret, {}),
            (secret, "deep", TABLE_PIN, {}),
            ("codex", secret, TABLE_PIN, {}),
            ("codex", "deep", TABLE_PIN, {"settings": secret}),
            ("codex", "deep", TABLE_PIN, {"settings": {"model": secret, "effort": "high"}}),
            ("agy", "deep", TABLE_PIN, {"requested_settings": {"tier": "flash", "model": "pro"}}),
        ):
            with self.subTest(host=host, leaf=leaf, pin=pin):
                result = classify_route(host, leaf, node, table_pin=pin)
                self.assertEqual(result["verdict"], "unknown")
                self.assertEqual(result["table_pin"], pin if pin == TABLE_PIN else None)
                self.assertNotIn(secret, str(result))

    def test_effort_never_drops_within_a_model_family(self):
        efforts = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra")
        for host in ("codex", "claude"):
            seen = {}
            for leaf, (model, effort) in zip(LEAVES, PRIMARY[host], strict=True):
                with self.subTest(host=host, leaf=leaf):
                    self.assertGreaterEqual(efforts.index(effort), efforts.index(seen.get(model, effort)))
                seen[model] = effort

    def test_older_pin_keeps_its_own_classification(self):
        self.assertEqual(set(POLICIES), {"2026-11-30", "2026-12-02", "2026-12-03", TABLE_PIN})
        # The historical rows are explicit data, never derived from the current table.
        self.assertEqual(
            PRIMARY_2026_11_30["codex"],
            (
                ("gpt-6-luna", "high"),
                ("gpt-6.2-sol", "medium"),
                ("gpt-6.2-sol", "high"),
                ("gpt-6.2-astra", "medium"),
            ),
        )
        self.assertEqual(PRIMARY_2026_11_30["claude"], PRIMARY["claude"])
        self.assertEqual(FALLBACK_2026_11_30["codex"][3], (("gpt-6.2-sol", "xhigh"),))
        self.assertIsNot(PRIMARY_2026_11_30, PRIMARY)
        self.assertIsNot(FALLBACK_2026_11_30, FALLBACK)
        for leaf, model, effort, november, december, current in (
            ("Bounded", "gpt-6.2-astra", "medium", "fallback", "fallback", "off-table"),
            ("Deep", "gpt-6.2-sol", "high", "primary", "primary", "fallback"),
            ("Deep", "gpt-6.3-astra", "high", "off-table", "off-table", "primary"),
            ("Frontier", "gpt-6.2-astra", "medium", "primary", "below", "off-table"),
            ("Frontier", "gpt-6.2-astra", "high", "above", "primary", "fallback"),
            ("Frontier", "gpt-6.2-sol", "xhigh", "fallback", "fallback", "fallback"),
            ("Frontier", "gpt-6.3-astra", "xhigh", "off-table", "off-table", "primary"),
        ):
            node = {"settings": {"model": model, "effort": effort}}
            for pin, verdict in (
                ("2026-11-30", november),
                ("2026-12-02", december),
                ("2026-12-03", december),
                (TABLE_PIN, current),
            ):
                with self.subTest(leaf=leaf, model=model, effort=effort, pin=pin):
                    self.assertEqual(classify_route("codex", leaf, node, table_pin=pin)["verdict"], verdict)
        node = {"settings": {"model": "gpt-6.2-astra", "effort": "high"}}
        unknown = classify_route("codex", "Frontier", node, table_pin="2026-01-01")
        self.assertEqual(unknown["reason"], "unverified_table_pin")


if __name__ == "__main__":
    unittest.main()
