"""Check a published Workstreams release: check_release.py SOURCE_SHA FORMULA_SHA (full SHAs)."""

import hashlib
import json
import re
import subprocess
import sys
import tomllib
from urllib.request import urlopen

REPO = "saulshanabrook/skills"
FORMULA = "Formula/plannotator-workstreams.rb"
PACKAGE = "plannotator-workstreams"


def run(*args: str) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


def show(sha: str, path: str) -> str:
    return run("git", "show", f"{sha}:{path}")


def field(formula: str, name: str) -> str:
    match = re.search(rf'^  {name} "([^"]+)"$', formula, re.MULTILINE)
    return match[1] if match else ""


def main(source: str, release: str) -> int:
    run("git", "fetch", "-q", "origin", "main")
    formula = show(release, FORMULA)
    version = field(formula, "version")
    tag = f"workstreams-v{version}"
    url = f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz"
    remote = run("git", "ls-remote", "--tags", "origin", f"{tag}*").splitlines()
    tags = {ref: sha for sha, ref in (line.split("\t") for line in remote)}
    lock = tomllib.loads(show(source, f"{PACKAGE}/uv.lock"))["package"]
    fields = "headSha,conclusion"
    runs = run("gh", "run", "list", "-R", REPO, "-w", "workstreams.yml", "-e", "push", "-L", "50", "--json", fields)
    green = {row["headSha"] for row in json.loads(runs) if row["conclusion"] == "success"}
    with urlopen(url, timeout=60) as response:
        digest = hashlib.sha256(response.read()).hexdigest()
    versions = {
        tomllib.loads(show(source, f"{PACKAGE}/pyproject.toml"))["project"]["version"],
        next(row["version"] for row in lock if row["name"] == PACKAGE),
        json.loads(show(source, f"{PACKAGE}/.claude-plugin/plugin.json"))["version"],
    }
    ancestor = ["git", "merge-base", "--is-ancestor", release, "origin/main"]
    on_main = subprocess.run(ancestor, check=False).returncode == 0
    checks = {
        "annotated remote tag points at the reviewed commit": tags.get(f"refs/tags/{tag}^{{}}") == source,
        "release commit directly follows it, on main": on_main and run("git", "rev-parse", f"{release}^") == source,
        "release commit changes only the Formula": run("git", "diff", "--name-only", source, release) == FORMULA,
        "Formula names the canonical archive": field(formula, "url") == url,
        "archive matches the Formula digest": field(formula, "sha256") == digest,
        "Formula has no leftover Homebrew revision": not re.search(r"^\s*revision\b", formula, re.MULTILINE),
        "package, lock and plugin versions match": versions == {version},
        "macOS CI passed on both commits": {source, release} <= green,
    }
    for name, passed in checks.items():
        print("ok  " if passed else "FAIL", name)
    return not all(checks.values())


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
