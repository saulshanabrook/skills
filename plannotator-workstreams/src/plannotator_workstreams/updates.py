"""Select an updater for the active executable and verify its effect."""

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


def update_argv(tool: str, executable: Path) -> list[str]:
    target = executable.resolve(strict=True)
    if tool == "agy" and (target.parent.name == ".homebrew-command-wrappers" or "Caskroom" in target.parts):
        raise ValueError("managed installation. Update manually with Homebrew (brew upgrade --cask antigravity-cli).")
    if tool != "claude" or "Caskroom" not in target.parts:
        return [str(executable), "update"]

    # A cask elsewhere on the machine says nothing about this executable.
    version, cask, room = target.parents[:3]
    if room.name != "Caskroom" or cask.name not in {"claude-code", "claude-code@latest"} or target.name != "claude":
        raise ValueError("unrecognized Caskroom installation. Update manually.")
    brew = shutil.which("brew")
    if not brew or Path(subprocess.check_output([brew, "--caskroom"], text=True, timeout=10).strip()).resolve() != room:
        raise ValueError("brew on PATH does not own this Caskroom. Update manually.")
    receipt = json.loads((cask / ".metadata" / "INSTALL_RECEIPT.json").read_text())
    match receipt:
        case {"source": {"version": installed}, "uninstall_artifacts": list(artifacts)} if (
            installed == version.name and {"binary": ["claude"]} in artifacts
        ):
            return [brew, "upgrade", "--cask", cask.name]
    raise ValueError("Homebrew receipt does not match the selected Claude binary. Update manually.")


def installed_version(executable: Path) -> str:
    output = subprocess.check_output([executable, "--version"], text=True, timeout=10)
    if not (match := re.search(r"\d+(?:\.\d+)+(?:[-+][\w.-]+)?", output)):
        raise ValueError(f"unrecognized --version output: {output.strip()!r}")
    return match[0]


def update_tool(tool: str, *, dry_run: bool) -> bool:
    path = shutil.which(tool)
    if not path:
        raise ValueError("not found on PATH")
    executable = Path(path).absolute()
    print(f"{tool}: {executable}", flush=True)
    before = installed_version(executable)
    print(f"  installed: {before}", flush=True)
    command = update_argv(tool, executable)
    print(f"  {'would run' if dry_run else 'running'}: {shlex.join(command)}", flush=True)
    if dry_run:
        return True
    result = subprocess.run(command)
    if result.returncode:
        print(f"{tool}: updater exited with status {result.returncode}", file=sys.stderr)
    after = installed_version(executable)
    if before == after:
        change = "unchanged"
    elif re.fullmatch(r"[\d.]+", before) and re.fullmatch(r"[\d.]+", after):
        change = "upgraded" if tuple(map(int, after.split("."))) > tuple(map(int, before.split("."))) else "downgraded"
    else:
        change = "changed"
    print(f"  {tool} {change}: {before} → {after}", flush=True)
    return result.returncode == 0
