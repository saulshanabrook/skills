import json
import os
import subprocess
import sys
from unittest.mock import MagicMock, Mock

import pytest

from plannotator_workstreams import team


def test_reload_polls_for_stability_and_rate_limits_failed_stamp(tmp_path, monkeypatch, capsys):
    loaded = (tmp_path, "1")
    candidate = (tmp_path, "2")
    observed = Mock(return_value=loaded)
    clock = Mock(return_value=0)
    monkeypatch.setattr(team, "release_stamp", observed)
    monkeypatch.setattr(team.time, "monotonic", clock)
    reload = team.ReleaseReload("team", ["wait"], lambda: True, team.loaded_release_stamp())
    replace = Mock(side_effect=subprocess.TimeoutExpired("preflight", 60))
    monkeypatch.setattr(reload, "replace", replace)
    observed.return_value = candidate
    for moment in (1, 60):
        clock.return_value = moment
        reload.poll()
        replace.assert_not_called()
    clock.return_value = 120
    reload.poll()
    replace.assert_called_once_with(candidate)
    for moment in (180, 360, 719):
        clock.return_value = moment
        reload.poll()
    replace.assert_called_once_with(candidate)
    clock.return_value = 779
    reload.poll()
    assert replace.call_count == 2
    assert capsys.readouterr().err.count("failed") == 1


def test_homebrew_baseline_comes_from_the_running_install_after_opt_switch(tmp_path, monkeypatch):
    old_root = tmp_path / "pruned-keg"
    new_root = tmp_path / "new-keg"
    new_root.mkdir()
    (new_root / "pyproject.toml").write_text('[project]\nversion = "1.3.8"\n')
    opt = tmp_path / "opt"
    opt.symlink_to(new_root)
    monkeypatch.setenv("PLANNOTATOR_WORKSTREAMS_SKILL_DIR", str(opt))
    monkeypatch.setenv("PLANNOTATOR_WORKSTREAMS_INSTALLED_ROOT", str(old_root))
    monkeypatch.setattr(team.importlib.metadata, "version", Mock(return_value="1.3.7"))
    reload = team.ReleaseReload("team", ["wait"], lambda: True, team.loaded_release_stamp())
    assert reload.loaded == (old_root, "1.3.7")
    assert team.release_stamp() == (new_root, "1.3.8")


def test_direct_exec_preserves_descriptor_and_checks_install(tmp_path, monkeypatch):
    stable = tmp_path / "opt"
    root = tmp_path / "cellar"
    root.mkdir()
    stable.symlink_to(root)
    (root / "pyproject.toml").write_text('[project]\nversion = "1.3.7"\n')
    prefix = tmp_path / "environment"
    python = prefix / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    module = prefix / "site-packages" / "plannotator_workstreams" / "team.py"
    module.parent.mkdir(parents=True)
    module.touch()
    monkeypatch.setenv("PLANNOTATOR_WORKSTREAMS_SKILL_DIR", str(stable))
    monkeypatch.setenv("PLANNOTATOR_WORKSTREAMS_BIN", str(stable / "bin"))
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "old"))
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "fake-token")
    report = {
        "root": str(root.resolve()),
        "version": "1.3.7",
        "python": str(python),
        "module": str(module),
        "environment": str(prefix),
    }
    preflight = MagicMock()
    child = preflight.return_value.__enter__.return_value
    child.returncode = 0
    child.communicate.return_value = json.dumps(report), None
    monkeypatch.setattr(team.subprocess, "Popen", preflight)

    with (tmp_path / "lock").open("w") as guard:

        def failed_exec(exe, argv, environment):
            assert exe == python  # Resolving it would leave the venv.
            assert argv == [str(python), "-I", "-B", "-m", "plannotator_workstreams.team", "serve"]
            assert os.get_inheritable(guard.fileno())
            assert environment["ANTIGRAVITY_CSRF_TOKEN"] == "fake-token"
            assert environment["UV_PROJECT_ENVIRONMENT"] == str(prefix)
            raise OSError("exec failed")

        execute = Mock(side_effect=failed_exec)
        monkeypatch.setattr(team.os, "execve", execute)
        reload = team.ReleaseReload("team", ["serve"], lambda: True, team.loaded_release_stamp(), guard.fileno())
        stamp = (root.resolve(), "1.3.7")
        with pytest.raises(OSError, match="exec failed"):
            reload.replace(stamp)
        assert not os.get_inheritable(guard.fileno())
        assert preflight.call_args.args[0] == [str(stable / "bin" / "workstream-thread"), "_preflight", "team"]
        assert preflight.call_args.kwargs["env"]["UV_OFFLINE"] == "1"
        assert "ANTIGRAVITY_CSRF_TOKEN" not in preflight.call_args.kwargs["env"]
        (tmp_path / "wrong").mkdir()
        for key in ("root", "version", "environment"):
            child.communicate.return_value = json.dumps(report | {key: str(tmp_path / "wrong")}), None
            with pytest.raises(ValueError):
                reload.replace(stamp)
        execute.assert_called_once()


def test_preflight_timeout_cleans_up_the_wrapper_child_group(tmp_path, monkeypatch):
    preflight = MagicMock()
    child = preflight.return_value.__enter__.return_value
    child.pid = 123
    child.communicate.side_effect = subprocess.TimeoutExpired("preflight", 60)
    monkeypatch.setattr(team.subprocess, "Popen", preflight)
    kill = Mock()
    monkeypatch.setattr(team.os, "killpg", kill)
    reload = team.ReleaseReload("team", ["wait"], lambda: True, team.loaded_release_stamp())
    with pytest.raises(subprocess.TimeoutExpired):
        reload.replace((tmp_path, "1.3.7"))
    assert preflight.call_args.kwargs["start_new_session"] is True
    kill.assert_called_once_with(child.pid, team.signal.SIGKILL)
