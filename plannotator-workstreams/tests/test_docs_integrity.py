import json
import re
import tomllib
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
REFERENCES_DIR = SKILL_ROOT / "src" / "plannotator_workstreams" / "references"
DOCS_DIR = SKILL_ROOT / "docs"
SKILL_WORD_CAP = 950

LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.MULTILINE)
FENCE_RE = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
FORBIDDEN_PATTERNS = (
    "~/p/workstreams",
    "$HOME/p/skills",
    "/Users/saul",
    "Improve plannotator-team-thread",
)


def _strip_fences(text: str) -> str:
    return FENCE_RE.sub("", text)


def _github_anchors(text: str) -> set[str]:
    anchors: set[str] = set()
    counts: dict[str, int] = {}
    for match in HEADING_RE.finditer(_strip_fences(text)):
        heading = match.group(1).strip()
        heading = re.sub(r"`([^`]*)`", r"\1", heading)
        heading = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", heading)
        slug = heading.lower()
        slug = re.sub(r"[^\w\s-]", "", slug)
        slug = re.sub(r"\s+", "-", slug).strip("-")
        seen = counts.get(slug, 0)
        counts[slug] = seen + 1
        anchors.add(slug if seen == 0 else f"{slug}-{seen}")
    return anchors


def _doc_files() -> list[Path]:
    files = [SKILL_ROOT / "SKILL.md", SKILL_ROOT / "README.md"]
    files.extend(sorted(REFERENCES_DIR.glob("*.md")))
    files.extend(sorted(DOCS_DIR.glob("*.md")))
    return files


def test_skill_word_cap_and_no_maintainer_doc_links() -> None:
    skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    words = len(skill.split())
    assert words <= SKILL_WORD_CAP, f"SKILL.md has {words} words (cap {SKILL_WORD_CAP})"
    for target in LINK_RE.findall(_strip_fences(skill)):
        path_part = target.split("#", 1)[0]
        assert not path_part.startswith("docs/") and "/docs/" not in path_part, (
            f"SKILL.md must not link to maintainer docs: {target}"
        )


def test_all_relative_markdown_links_and_anchors_resolve() -> None:
    anchor_cache: dict[Path, set[str]] = {}
    errors: list[str] = []
    for doc in _doc_files():
        text = doc.read_text(encoding="utf-8")
        for raw_target in LINK_RE.findall(_strip_fences(text)):
            if raw_target.startswith(("http://", "https://", "mailto:")):
                continue
            path_part, _, anchor = raw_target.partition("#")
            target = (doc.parent / path_part).resolve() if path_part else doc.resolve()
            if not target.exists():
                errors.append(f"{doc.relative_to(SKILL_ROOT)}: missing target {raw_target}")
                continue
            if anchor and target.suffix == ".md":
                if target not in anchor_cache:
                    anchor_cache[target] = _github_anchors(target.read_text(encoding="utf-8"))
                if anchor not in anchor_cache[target]:
                    errors.append(f"{doc.relative_to(SKILL_ROOT)}: missing anchor #{anchor} in {target.name}")
    assert not errors, "\n".join(errors)


def test_shared_person_card_protocol_is_reachable_from_both_routes() -> None:
    skill = _strip_fences((SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8"))
    intake = _strip_fences((REFERENCES_DIR / "intake.md").read_text(encoding="utf-8"))
    thread = _strip_fences((REFERENCES_DIR / "thread.md").read_text(encoding="utf-8"))

    assert any(
        line.startswith("- Person cards") and target == "src/plannotator_workstreams/references/thread.md#person-cards"
        for line in skill.splitlines()
        for target in LINK_RE.findall(line)
    )
    assert any(
        line.startswith("5. ") and "thread.md#person-cards" in LINK_RE.findall(line) for line in intake.splitlines()
    )
    _, heading, person_cards = thread.partition("## Person cards\n")
    assert heading
    protocol = person_cards.split("\n## ", 1)[0]
    assert "`Holds up: <slice>`" in protocol and "`Stopped: <why>`" in protocol


def test_public_docs_contain_no_local_maintainer_paths() -> None:
    hits: list[str] = []
    for doc in _doc_files():
        text = doc.read_text(encoding="utf-8")
        for forbidden in FORBIDDEN_PATTERNS:
            if forbidden in text:
                hits.append(f"{doc.relative_to(SKILL_ROOT)} contains {forbidden!r}")
    assert not hits, "\n".join(hits)


def test_glossary_does_not_teach_retired_markers() -> None:
    glossary = (DOCS_DIR / "glossary.md").read_text(encoding="utf-8")
    for marker in ("Consent:", "Live:", "Measured:", "Working if:", "Review-after:", "Withdrawn:", "reopened:"):
        assert f"`{marker}`" not in glossary


def test_claude_plugin_version_matches_package() -> None:
    plugin = json.loads((SKILL_ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    with (SKILL_ROOT / "pyproject.toml").open("rb") as file:
        package = tomllib.load(file)
    assert plugin["version"] == package["project"]["version"]
