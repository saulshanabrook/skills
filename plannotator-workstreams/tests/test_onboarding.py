import json

import pytest

from plannotator_workstreams import onboarding


@pytest.fixture
def inbox(monkeypatch):
    status = {"state": "running", "running": True, "port": 12345}
    server = {}

    def run(command, **kwargs):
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
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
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
    assert onboarding.doctor(("codex",))
    assert "Inbox is running" in capsys.readouterr().out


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
