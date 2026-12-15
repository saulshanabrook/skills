"""Prepare and inspect a first Workstreams installation."""

import json
import shutil
import subprocess
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from . import team

SKILL = "plannotator-workstreams"
CLAUDE_PLUGIN = f"{SKILL}@workstreams-local"
HOST_TOOLS = {"codex": "codex", "claude": "claude", "agy": "agy"}


def require_ghost(*, allow_stopped: bool = False) -> None:
    """Verify both the installed CLI and the running Inbox without creating a thread."""
    try:
        help_text = subprocess.check_output(
            ["plannotator", "inbox", "ghost", "--help"], timeout=5, text=True, stderr=subprocess.DEVNULL
        )
    except OSError, subprocess.SubprocessError, UnicodeError:
        help_text = ""
    if "plannotator inbox ghost --thread" not in help_text:
        raise ValueError("Ghost support is unavailable. Install or update the Plannotator CLI.")
    try:
        status = json.loads(subprocess.check_output(["plannotator", "inbox", "status", "--json"], timeout=5, text=True))
        state, running, port = status.get("state"), status.get("running"), status.get("port")
    except OSError, ValueError, AttributeError, subprocess.SubprocessError:
        raise ValueError("Cannot verify Inbox status. Run plannotator inbox --open and workstream doctor.") from None
    if allow_stopped and state in ("stopped", "never_started") and running is False:
        print("Inbox is stopped. Deferring the Ghost server check until workstream doctor.")
        return
    if state != "running" or running is not True or type(port) is not int or not 0 < port <= 65535:
        raise ValueError("Unavailable  Plannotator Inbox. Run plannotator inbox --open.")
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
            connection.request("GET", "/api/inbox/threads/workstreams_ghost_capability_probe/ghost")
            response = connection.getresponse()
            if response.status == 404 and json.loads(response.read(4096)).get("code") == "thread_not_found":
                return
    except OSError, HTTPException, ValueError, AttributeError:
        pass
    raise ValueError("Cannot verify Ghost support in the running Inbox. Update Plannotator and restart the Inbox.")


def setup(hosts: tuple[str, ...], source: Path | None) -> None:
    """Link the selected hosts without replacing existing skills."""
    source = source.expanduser().absolute() if source is not None else team.skill_root()
    if not (source / "SKILL.md").is_file():
        raise ValueError("Workstreams skill files are missing. Install with Homebrew or pass --skill-dir to setup.")
    hosts = hosts or tuple(host for host, executable in HOST_TOOLS.items() if shutil.which(executable))
    if not hosts:
        raise ValueError("Install at least one agent CLI, then rerun workstream setup.")
    for host in hosts:
        if not shutil.which(HOST_TOOLS[host]):
            raise ValueError(f"Install the {HOST_TOOLS[host]} CLI or omit --host {host}.")
    if "claude" in hosts and not (source / ".claude-plugin" / "marketplace.json").is_file():
        raise ValueError("The Workstreams Claude plugin is missing from the selected skill directory.")
    require_ghost(allow_stopped=True)
    if set(hosts) & {"codex", "agy"}:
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
    hosts = hosts or tuple(host for host, executable in HOST_TOOLS.items() if shutil.which(executable))
    if not hosts:
        failed.append("agent CLI")
        print("Missing  an agent CLI. Install codex, claude or agy.")
    for host in hosts:
        found = shutil.which(HOST_TOOLS[host])
        if not found:
            failed.append(host)
        print(f"{'OK' if found else 'Missing'}  {HOST_TOOLS[host]} on PATH")
    if set(hosts) & {"codex", "agy"}:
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
            require_ghost()
        except ValueError as exc:
            failed.append("Inbox")
            print(exc)
        else:
            print("OK  Plannotator Inbox is running. CLI and server support Ghost.")
    if any((root / "iTerm.app").is_dir() for root in (Path("/Applications"), Path.home() / "Applications")):
        print("OK  iTerm2 is installed. macOS may prompt for Automation permission on first launch.")
    else:
        print("Optional  iTerm2 for automatic panes. Use workstream start --dry-run for manual launch.")
    for member in sorted(team.workstreams_state_dir().glob("msg_*/*/*/enabled")):
        session = member.parent
        host = session.parent.name
        if host in team.STALL_WATCH_HOSTS and (state := team.watcher_status(session)) != "running":
            print(f"{state.title()}  {host} watcher for {session.parent.parent.name}. Restart from that agent session.")
    return not failed
