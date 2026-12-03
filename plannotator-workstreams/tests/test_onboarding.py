import json

import pytest

from plannotator_workstreams import onboarding


def test_setup_reuses_skill_link_and_refuses_to_replace_existing_skill(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    source = tmp_path / "installed"
    source.mkdir()
    (source / "SKILL.md").touch()
    onboarding.setup(("codex", "agy"), source)
    onboarding.setup(("agy",), source)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    assert linked.readlink() == source
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").touch()
    with pytest.raises(ValueError, match="Existing skill"):
        onboarding.setup(("codex",), other)
    assert linked.readlink() == source


def test_doctor_checks_listening_inbox_without_starting_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    calls = []
    status = {"state": "stopped", "running": False}
    server = {}

    def run(command, **kwargs):
        calls.append(command)
        if command == ["codex", "mcp", "get", "plannotator-inbox", "--json"]:
            return json.dumps(server)
        assert command == ["plannotator", "inbox", "status", "--json"]
        return json.dumps(status)

    monkeypatch.setattr(onboarding.subprocess, "check_output", run)
    assert not onboarding.doctor(("codex",))
    output = capsys.readouterr().out
    assert "plannotator inbox --open" in output
    assert "Unverified  codex Inbox MCP" in output

    status.update(state="running", running=True)
    server.update(name="plannotator-inbox", enabled=True)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    linked.mkdir(parents=True)
    (linked / "SKILL.md").touch()
    assert onboarding.doctor(("codex",))
    assert "Inbox is running" in capsys.readouterr().out
    assert len(calls) == 4
