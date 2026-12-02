import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from routing_compliance import FALLBACK, LEAVES, PRIMARY, TABLE_PIN, classify_route, parse_delegation  # noqa: E402 - import the checked-out scripts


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
                "route-table": TABLE_PIN,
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
                    "route-table": TABLE_PIN,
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
        source = (SKILL / "references/model-routing.md").read_text()
        for i, leaf in enumerate(LEAVES):
            codex, claude = (PRIMARY[host][i] for host in ("codex", "claude"))
            tier = PRIMARY["agy"][i]
            agy = f"`{tier}`"
            if i == 0:
                agy += f" if offered, otherwise `{FALLBACK['agy'][i]}`"
            self.assertIn(f"| {leaf.title()} | `{codex[0]}` {codex[1]} | `{claude[0]}` {claude[1]} | {agy} |", source)
        for host, section, groups in (
            ("codex", "Codex", ("Mechanical", "Bounded or Deep", "Frontier")),
            ("claude", "Claude Code", tuple(leaf.title() for leaf in LEAVES)),
        ):
            body = source.split(f"### {section}\n", 1)[1].split("\n### ", 1)[0]
            self.assertIn(f"Documentation checked {TABLE_PIN}.", body)
            for group in groups:
                settings = [FALLBACK[host][LEAVES.index(leaf.lower())] for leaf in group.split(" or ")]
                self.assertEqual(len(set(settings)), 1)
                model, effort = settings[0]
                self.assertIn(f"{group} → `{model}` {effort}.", body)
        body = source.split("### Antigravity\n", 1)[1].split("\n### ", 1)[0]
        self.assertIn(f"Checked {TABLE_PIN} on Antigravity CLI", body)
        mechanical, bounded, *higher = FALLBACK["agy"]
        self.assertIn(f"Mechanical falls back to `{mechanical}` and Bounded to `{bounded}`", body)
        self.assertIn("Deep and Frontier both request `pro`", body)
        self.assertEqual(higher, [None, None])

    def test_codex_direction_and_overlapping_fallback(self):
        for leaf, model, effort, verdict in (
            ("Deep", "gpt-6.2-sol", "high", "primary"),
            ("Deep", "gpt-6.2-sol", "low", "below"),
            ("Deep", "gpt-6.2-sol", "xhigh", "above"),
            ("Deep", "gpt-6.2-astra", "medium", "fallback"),
            ("Mechanical", "gpt-6.2-sol", "medium", "fallback"),
            ("Mechanical", "gpt-6.2-astra", "medium", "above"),
            ("Frontier", "gpt-6-luna", "high", "below"),
            ("Frontier", "gpt-6.2-sol", "xhigh", "fallback"),
            ("Bounded", "gpt-5.6-sol", "high", "off-table"),
        ):
            with self.subTest(leaf=leaf, model=model, effort=effort):
                node = {"settings": {"model": model, "effort": effort}}
                self.assertEqual(classify_route("codex", leaf, node, table_pin=TABLE_PIN)["verdict"], verdict)

    def test_claude_alias_and_resolution(self):
        for requested, observed, effort, expected in (
            ("fable", "claude-fable-5-2", "high", "primary"),
            ("opus", "claude-opus-5-5-20261130", "high", "fallback"),
            ("haiku", "claude-haiku-5-5", "medium", "below"),
            ("fable", "claude-fable-5-2", None, "unknown"),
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
                self.assertEqual(classify_route("agy", leaf, node, table_pin=TABLE_PIN)["verdict"], verdict)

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


if __name__ == "__main__":
    unittest.main()
