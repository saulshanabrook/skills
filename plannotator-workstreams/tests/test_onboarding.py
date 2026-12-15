import json
from unittest.mock import Mock

import pytest

from plannotator_workstreams import onboarding


@pytest.fixture
def ghost(monkeypatch):
    status = {"state": "running", "running": True, "port": 12345}
    server = {}

    def run(command, **kwargs):
        if command == ["codex", "mcp", "get", "plannotator-inbox", "--json"]:
            return json.dumps(server)
        if command == ["plannotator", "inbox", "ghost", "--help"]:
            return "Usage: plannotator inbox ghost --thread <id> [--to name] text"
        assert command == ["plannotator", "inbox", "status", "--json"]
        return json.dumps(status)

    connection = Mock()
    response = connection.return_value.getresponse.return_value
    response.status = 404
    response.read.return_value = b'{"code":"thread_not_found","error":"No thread workstreams_ghost_capability_probe"}'
    monkeypatch.setattr(onboarding, "HTTPConnection", connection)
    monkeypatch.setattr(onboarding.subprocess, "check_output", run)
    return status, server, connection


@pytest.mark.parametrize("state", ["stopped", "never_started"])
def test_setup_reuses_skill_link_and_refuses_to_replace_existing_skill(tmp_path, monkeypatch, capsys, ghost, state):
    status, _, connection = ghost
    status.update(state=state, running=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    source = tmp_path / "installed"
    source.mkdir()
    (source / "SKILL.md").touch()
    onboarding.setup(("codex", "agy"), source)
    assert "Deferring the Ghost server check" in capsys.readouterr().out
    connection.assert_not_called()
    onboarding.setup(("agy",), source)
    linked = tmp_path / ".agents" / "skills" / onboarding.SKILL
    assert linked.readlink() == source
    other = tmp_path / "other"
    other.mkdir()
    (other / "SKILL.md").touch()
    with pytest.raises(ValueError, match="Existing skill"):
        onboarding.setup(("codex",), other)
    assert linked.readlink() == source


def test_doctor_checks_listening_inbox_without_starting_it(tmp_path, monkeypatch, capsys, ghost):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    status, server, connection = ghost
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
    connection.assert_called_once_with("127.0.0.1", 12345, timeout=5)
    connection.return_value.request.assert_called_once_with(
        "GET", "/api/inbox/threads/workstreams_ghost_capability_probe/ghost"
    )
    connection.return_value.close.assert_called_once()
    connection.return_value.getresponse.return_value.read.return_value = b'{"error": "Not found"}'
    assert not onboarding.doctor(("codex",))
    assert "restart the Inbox" in capsys.readouterr().out


@pytest.mark.parametrize(
    "code,body",
    [(404, b"Not found"), (404, b'{"code":"not_found"}'), (302, b'{"code":"thread_not_found"}'), (200, b"{}")],
)
def test_setup_refuses_unsupported_running_inbox_before_linking(tmp_path, monkeypatch, ghost, code, body):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(onboarding.shutil, "which", lambda name: name)
    (tmp_path / "SKILL.md").touch()
    _, _, connection = ghost
    response = connection.return_value.getresponse.return_value
    response.status, response.read.return_value = code, body
    with pytest.raises(ValueError, match="restart the Inbox"):
        onboarding.setup(("codex",), tmp_path)
    connection.return_value.request.assert_called_once()
    assert not (tmp_path / ".agents").exists()


def test_generic_cli_help_does_not_prove_ghost_support(monkeypatch, ghost):
    _, _, connection = ghost
    monkeypatch.setattr(onboarding.subprocess, "check_output", lambda *a, **kw: "Usage: plannotator inbox")
    with pytest.raises(ValueError, match="Plannotator CLI"):
        onboarding.require_ghost()
    connection.assert_not_called()
