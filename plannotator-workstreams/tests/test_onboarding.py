import json

import pytest

from plannotator_workstreams import onboarding


@pytest.fixture
def inbox(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    status = {"state": "running", "running": True, "port": 12345}
    server = {}

    def run(command, **kwargs):
        if command == ["plannotator", "data-dir"]:
            return str(tmp_path)
        if command == ["codex", "mcp", "get", "plannotator-inbox", "--json"]:
            return json.dumps(server)
        assert command == ["plannotator", "inbox", "status", "--json"]
        return json.dumps(status)

    monkeypatch.setattr(onboarding.subprocess, "check_output", run)
    return status, server


@pytest.mark.parametrize("state", ["stopped", "never_started"])
def test_setup_reuses_skill_link_and_refuses_to_replace_existing_skill(tmp_path, monkeypatch, capsys, inbox, state):
    status, _ = inbox
    status.update(state=state, running=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    source = tmp_path / "installed"
    source.mkdir()
    (source / "SKILL.md").touch()
    onboarding.setup(("codex", "agy"), source)
    assert "Inbox is stopped" in capsys.readouterr().out
    onboarding.setup(("agy",), source)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    assert linked.readlink() == source
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").touch()
    with pytest.raises(ValueError, match="Existing skill"):
        onboarding.setup(("codex",), other)
    assert linked.readlink() == source


def test_doctor_checks_listening_inbox_without_starting_it(tmp_path, monkeypatch, capsys, inbox):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    status, server = inbox
    status.update(state="stopped", running=False)
    assert not onboarding.doctor(("codex",))
    output = capsys.readouterr().out
    assert "plannotator inbox --open" in output
    assert "Unverified  codex Inbox MCP" in output

    status.update(state="running", running=True)
    server.update(name="plannotator-inbox", enabled=True)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    linked.mkdir(parents=True)
    (linked / "SKILL.md").touch()
    for host, state in (("codex", "stopped"), ("agy", "stale"), ("codex", "running")):
        session = onboarding.team.workstreams_state_dir() / "msg_test" / host / state
        session.mkdir(parents=True)
        (session / "enabled").touch()
    monkeypatch.setattr(onboarding.team, "watcher_status", lambda session: session.name)
    assert onboarding.doctor(("codex",))
    output = capsys.readouterr().out
    assert "Inbox is running" in output
    assert "Advisory  Watcher not running for codex in msg_test." in output
    assert "Advisory  Watcher stale for agy in msg_test." in output
    assert output.count("Restart only from that agent session.") == 2


@pytest.mark.parametrize("port", [False, True, 0, 65536, "12345", None])
def test_running_inbox_needs_valid_port(inbox, port):
    status, _ = inbox
    status["port"] = port
    with pytest.raises(ValueError, match="plannotator inbox --open"):
        onboarding.require_inbox()


@pytest.mark.parametrize("output", ["not JSON", "[]", "{}", '{"state":"running","running":false,"port":12345}'])
def test_setup_rejects_unverified_status(monkeypatch, output):
    monkeypatch.setattr(onboarding.subprocess, "check_output", lambda *a, **kw: output)
    with pytest.raises(ValueError, match="plannotator inbox --open"):
        onboarding.require_inbox(allow_stopped=True)


def test_dsh_doctor_requires_installed_profile_bundles_and_saved_slow_route(tmp_path, monkeypatch, capsys, inbox):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "custom"))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    linked.mkdir(parents=True)
    (linked / "SKILL.md").touch()
    assert not onboarding.doctor(("dsh",))
    text = capsys.readouterr().out
    assert all(name in text for name in ("dsh-tui", "luminal/deepseek-slow", "@plannotator/dsh"))
    profile = tmp_path / "custom/profiles/dsh-tui"
    profile.mkdir(parents=True)
    (profile / "cordis.yml").touch()
    bundles = ["@deepseek-ai/dsh-base", "@deepseek-harness-tui/dsh-tui", "@plannotator/dsh"]
    manifest = profile / "package.json"
    manifest.write_text(json.dumps({"dsh": {"profile": {"bundles": bundles}}}))
    for package in bundles:
        directory = profile / "node_modules" / package
        directory.mkdir(parents=True)
        (directory / "cordis.patch.yml").touch()
    route = tmp_path / ".dsh-tui/model.json"
    route.parent.mkdir()
    for wrong in ('{"provider": "luminal", "model": "deepseek-fast"}', '{"provider":"private data"', "[]"):
        route.write_text(wrong)
        assert not onboarding.doctor(("dsh",))
        output = capsys.readouterr().out
        assert "select luminal/deepseek-slow" in output and "private data" not in output
    route.write_text(json.dumps({"provider": "luminal", "model": "deepseek-slow"}))
    legacy = tmp_path / ".plannotator"
    legacy.mkdir(exist_ok=True)
    (legacy / "config.json").write_text('{"inboxTool":true}')
    monkeypatch.delenv("PLANNOTATOR_INBOX_TOOL", raising=False)
    config = tmp_path / "config.json"
    for switch in (False, {"dsh": False}, {"codex": True}, "on", None):
        config.write_text(json.dumps({"inboxTool": switch}))
        assert onboarding.dsh_issues() == ["enable inboxTool.dsh in Plannotator"]
    monkeypatch.setenv("PLANNOTATOR_INBOX_TOOL", "on")
    assert not onboarding.dsh_issues()
    config.write_text(json.dumps({"inboxTool": {"dsh": True}}))
    monkeypatch.setenv("PLANNOTATOR_INBOX_TOOL", "off")
    assert not onboarding.doctor(("dsh",))
    monkeypatch.delenv("PLANNOTATOR_INBOX_TOOL")
    assert onboarding.doctor(("dsh",))
    plugin = profile / "node_modules/@plannotator/dsh/cordis.patch.yml"
    plugin.unlink()
    assert onboarding.dsh_issues() == ["install @plannotator/dsh in dsh-tui"]
    plugin.touch()
    manifest.write_text(json.dumps({"dsh": {"profile": {"bundles": bundles[:-1]}}}))
    assert onboarding.dsh_issues() == ["install @plannotator/dsh in dsh-tui"]
