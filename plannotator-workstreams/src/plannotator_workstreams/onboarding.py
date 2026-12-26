"""Prepare and inspect a first Workstreams installation."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import team

SKILL = "plannotator-workstreams"
CLAUDE_PLUGIN = f"{SKILL}@workstreams-local"


def dsh_issues() -> list[str]:
    """Check local bundle and TUI metadata without starting DSH or reading credentials."""
    profile = Path(os.getenv("DSH_HOME") or "~/.dsh").expanduser() / "profiles/dsh-tui"
    issues = []
    if not shutil.which("dsh"):
        issues.append("install dsh or add it to PATH")
    try:
        bundles = json.loads((profile / "package.json").read_text())["dsh"]["profile"]["bundles"]
        if not isinstance(bundles, list):
            bundles = []
    except OSError, ValueError, KeyError, TypeError:
        bundles = []
    installed = {
        package
        for package in ("@deepseek-harness-tui/dsh-tui", "@plannotator/dsh")
        if package in bundles and (profile / "node_modules" / package / "cordis.patch.yml").is_file()
    }
    if (
        "@deepseek-ai/dsh-base" not in bundles
        or "@deepseek-harness-tui/dsh-tui" not in installed
        or not (profile / "cordis.yml").is_file()
    ):
        issues.append("set up the dsh-tui profile")
    if "@plannotator/dsh" not in installed:
        issues.append("install @plannotator/dsh in dsh-tui")
    # Plannotator resolves the environment before the per-host or shared switch.
    switch = os.getenv("PLANNOTATOR_INBOX_TOOL", "").strip().lower()
    enabled = switch in {"1", "true", "on"}
    if not enabled and switch not in {"0", "false", "off", "disabled"}:
        try:
            root = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
            if not root.is_absolute():
                raise ValueError("Missing absolute Plannotator data directory")
            value = json.loads((root / "config.json").read_text())["inboxTool"]
            if isinstance(value, dict):
                value = value.get("dsh")
            enabled = value is True or isinstance(value, str) and value.strip().lower() in {"1", "true"}
        except OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError:
            enabled = False
    if not enabled:
        issues.append("enable inboxTool.dsh in Plannotator")
    try:
        route = json.loads((Path.home() / ".dsh-tui/model.json").read_text())
    except OSError, ValueError:
        route = None
    if not isinstance(route, dict) or (route.get("provider"), route.get("model")) != ("luminal", "deepseek-slow"):
        issues.append("select luminal/deepseek-slow in dsh-tui with /model")
    return issues


def require_inbox(*, allow_stopped: bool = False) -> None:
    try:
        status = json.loads(subprocess.check_output(["plannotator", "inbox", "status", "--json"], timeout=5, text=True))
        state, running, port = status.get("state"), status.get("running"), status.get("port")
    except OSError, ValueError, AttributeError, subprocess.SubprocessError:
        raise ValueError("Cannot verify Inbox status. Run plannotator inbox --open and workstream doctor.") from None
    if allow_stopped and state in ("stopped", "never_started") and running is False:
        print("Inbox is stopped. Run plannotator inbox --open before workstream doctor.")
        return
    if state != "running" or running is not True or type(port) is not int or not 0 < port <= 65535:
        raise ValueError("Unavailable  Plannotator Inbox. Run plannotator inbox --open.")


def setup(hosts: tuple[str, ...], source: Path | None) -> None:
    """Link the selected hosts without replacing existing skills."""
    source = source.expanduser().absolute() if source is not None else team.skill_root()
    if not (source / "SKILL.md").is_file():
        raise ValueError("Workstreams skill files are missing. Install with Homebrew or pass --skill-dir to setup.")
    hosts = hosts or tuple(host for host in team.HOSTS if shutil.which(host))
    if not hosts:
        raise ValueError("Install at least one agent CLI, then rerun workstream setup.")
    for host in hosts:
        if not shutil.which(host):
            raise ValueError(f"Install the {host} CLI or omit --host {host}.")
    if "claude" in hosts and not (source / ".claude-plugin" / "marketplace.json").is_file():
        raise ValueError("The Workstreams Claude plugin is missing from the selected skill directory.")
    require_inbox(allow_stopped=True)
    if set(hosts) & {"codex", "agy", "dsh"}:
        target = Path.home() / ".agents" / "skills" / SKILL
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            target.symlink_to(source, target_is_directory=True)
        except FileExistsError:
            try:
                same = target.samefile(source)
            except OSError:
                same = False
            if not same:
                raise ValueError(f"Existing skill at {target}. Remove or move it before running setup.") from None
        print(f"Workstreams skill available at {target}.")
    if "claude" in hosts:
        result = subprocess.run(
            ["claude", "plugin", "install", SKILL, "--marketplace", str(source), "--scope", "user"],
            timeout=45,
        )
        if result.returncode:
            raise ValueError("Claude could not install the Workstreams plugin. See its output and rerun setup.")
    print("Next, run plannotator inbox --open, then workstream doctor.")


def doctor(hosts: tuple[str, ...]) -> bool:
    """Print checks without starting the Inbox, installing anything, or requesting macOS permissions."""
    failed = []
    for executable in ("uv", "workstream", "workstream-thread", "plannotator"):
        found = shutil.which(executable)
        if not found:
            failed.append(executable)
        print(f"{'OK' if found else 'Missing'}  {executable} on PATH")
    hosts = hosts or tuple(host for host in team.HOSTS if shutil.which(host))
    if not hosts:
        failed.append("agent CLI")
        print("Missing  an agent CLI. Install codex, claude, agy or dsh.")
    for host in hosts:
        found = shutil.which(host)
        if not found:
            failed.append(host)
        print(f"{'OK' if found else 'Missing'}  {host} on PATH")
    if set(hosts) & {"codex", "agy", "dsh"}:
        linked = (Path.home() / ".agents" / "skills" / SKILL / "SKILL.md").is_file()
        if not linked:
            failed.append("agent skill")
        print("OK  shared agent skill" if linked else "Missing  shared agent skill. Run workstream setup.")
    for host, command in (
        ("codex", ["codex", "mcp", "get", "plannotator-inbox", "--json"]),
        ("agy", ["agy", "mcp", "list"]),
    ):
        if host not in hosts or not shutil.which(host):
            continue
        try:
            output = subprocess.check_output(command, text=True, timeout=5)
            if host == "codex":
                server = json.loads(output)
                wired = server.get("name") == "plannotator-inbox" and server.get("enabled") is True
            else:
                wired = any(
                    row[:3] == ["plannotator-inbox", "stdio", "enabled"]
                    for row in (line.split(maxsplit=3) for line in output.splitlines())
                )
        except OSError, ValueError, AttributeError, subprocess.SubprocessError:
            wired = False
        if wired:
            print(f"OK  {host} Inbox MCP is registered and enabled")
        else:
            failed.append(f"{host} Inbox MCP")
            print(f"Unverified  {host} Inbox MCP. Run plannotator inbox --open to connect it.")
    if "dsh" in hosts:
        if issues := dsh_issues():
            failed.append("dsh-tui")
            print("Unverified  DSH. " + ", ".join(issues) + ".")
        else:
            print("OK  DSH dsh-tui profile, @plannotator/dsh and luminal/deepseek-slow")
    if "claude" in hosts and shutil.which("claude"):
        try:
            plugins = json.loads(subprocess.check_output(["claude", "plugin", "list", "--json"], timeout=5))
            enabled = {row.get("id") for row in plugins if row.get("enabled") is True and not row.get("errors")}
        except OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError:
            enabled = set()
        for plugin in ("plannotator@plannotator", CLAUDE_PLUGIN):
            if plugin not in enabled:
                failed.append(plugin)
            print(f"{'OK' if plugin in enabled else 'Missing or disabled'}  Claude plugin {plugin}")
    if shutil.which("plannotator"):
        try:
            require_inbox()
        except ValueError as exc:
            failed.append("Inbox")
            print(exc)
        else:
            print("OK  Plannotator Inbox is running.")
    if any((root / "iTerm.app").is_dir() for root in (Path("/Applications"), Path.home() / "Applications")):
        print("OK  iTerm2 is installed. macOS may prompt for Automation permission on first launch.")
    else:
        print("Optional  iTerm2 for automatic panes. Use workstream start --dry-run for manual launch.")
    for member in sorted(team.workstreams_state_dir().glob("msg_*/*/*/enabled")):
        session = member.parent
        host = session.parent.name
        if host in team.STALL_WATCH_HOSTS and (state := team.watcher_status(session)) != "running":
            notice = "Watcher stale" if state == "stale" else "Watcher not running"
            print(
                f"Advisory  {notice} for {host} in {session.parent.parent.name}. Restart only from that agent session."
            )
    return not failed
