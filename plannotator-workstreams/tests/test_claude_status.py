import fcntl
import json
import os
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from selectors import EVENT_READ, DefaultSelector
from textwrap import dedent
from uuid import uuid4

import pytest

from plannotator_workstreams import claude_status, team, workspace
from plannotator_workstreams import workstream_quota as quota


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)


def test_capture_saves_only_recent_native_quota_and_keeps_first_capture_time(monkeypatch):
    now = 1_800_000_000
    payload = {
        "captured_at": 1,
        "session_id": "private-session",
        "rate_limits": {
            "five_hour": {"used_percentage": 40.5, "resets_at": now + 600, "name": "private-model"},
            "seven_day": {"used_percentage": 91, "resets_at": now + 86400},
            "spend_limit": {"used_percentage": 99, "resets_at": now + 60},
        },
    }
    monkeypatch.setattr(claude_status, "time", lambda: now)
    encoded = json.dumps(payload).encode()
    assert claude_status.capture(encoded) == "Quota · 5h 40.5% · weekly 91%"
    path = quota.quota_cache_path("claude")
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.with_suffix(".lock").stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_bytes()) == {
        "captured_at": now,
        "rate_limits": {
            "five_hour": {"used_percentage": 40.5, "resets_at": now + 600, "captured_at": now},
            "seven_day": {"used_percentage": 91, "resets_at": now + 86400, "captured_at": now},
        },
    }
    now += 1
    assert claude_status.capture(encoded)
    assert json.loads(path.read_bytes())["captured_at"] == now - 1


def test_api_activity_refreshes_only_matching_windows_from_the_active_session(monkeypatch):
    now = 1_800_000_000
    initial = now
    first, second = str(uuid4()), str(uuid4())
    short = {"used_percentage": 9, "resets_at": now + 14_400}
    weekly = {"used_percentage": 53, "resets_at": now + 86_000}
    limits = {"five_hour": short, "seven_day": weekly}
    monkeypatch.setattr(claude_status, "time", lambda: now)
    cache = quota.quota_cache_path("claude")

    def observe(session, api_duration, rate_limits):
        data = {
            "session_id": session,
            "session_name": "private-name",
            "rate_limits": rate_limits,
            "cost": {"total_api_duration_ms": api_duration, "total_duration_ms": now - initial, "total_cost_usd": 12},
        }
        assert claude_status.capture(json.dumps(data).encode())
        return json.loads(cache.read_bytes())

    observe(first, 100, limits)
    now += quota.WEEKLY_MAX_AGE + 1
    idle = observe(second, 900, limits)  # A different session's first sample only establishes a baseline.
    assert idle["captured_at"] == initial
    assert observe(first, 100, limits) == idle
    assert observe(second, 900, limits) == idle

    active = observe(first, 200, {"five_hour": short})
    assert active["rate_limits"]["five_hour"]["captured_at"] == now
    assert active["rate_limits"]["seven_day"]["captured_at"] == initial
    detail = quota.cached_quota(datetime.fromtimestamp(now, UTC))["claude"]
    assert detail["windows"][0]["reason"] is None
    assert detail["windows"][1]["reason"] == "stale sample"
    assert "api_activity" not in detail

    now += 1
    assert observe(first, 150, limits) == active
    advanced = observe(first, 300, {"five_hour": short | {"used_percentage": 8}, "seven_day": weekly})
    assert advanced["rate_limits"]["five_hour"] == short | {"captured_at": now - 1}
    assert advanced["rate_limits"]["seven_day"] == weekly | {"captured_at": now}
    assert sorted(advanced["api_activity"].values()) == [300, 900]
    for secret in (first, second, "private-name", "total_cost_usd", "total_duration_ms"):
        assert secret not in cache.read_text()


@pytest.mark.parametrize("short_changes", [False, True])
def test_weekly_stays_stale_when_short_window_disappears_or_changes(monkeypatch, short_changes):
    now = 1_800_000_000
    old_time = now - quota.WEEKLY_MAX_AGE - 1
    old_weekly = {"used_percentage": 97, "resets_at": now + 86000}
    quota.write_quota_cache(
        "claude",
        {
            "captured_at": old_time,
            "rate_limits": {"five_hour": {"used_percentage": 95, "resets_at": now - 1}, "seven_day": old_weekly},
        },
    )
    limits = {"seven_day": old_weekly}
    if short_changes:
        limits["five_hour"] = {"used_percentage": 15, "resets_at": now + 14400}
    monkeypatch.setattr(claude_status, "time", lambda: now)
    claude_status.capture(json.dumps({"rate_limits": limits}).encode())

    detail = quota.cached_quota(datetime.fromtimestamp(now, UTC))["claude"]
    assert detail["badge"]["color"] == ("green" if short_changes else "unknown")
    weekly = next(row for row in detail["windows"] if row["id"] == "seven_day")
    assert weekly["captured_at"] == datetime.fromtimestamp(old_time, UTC).isoformat()
    assert weekly["sample_age_seconds"] == quota.WEEKLY_MAX_AGE + 1
    assert weekly["assessment"]["reason"] == "stale sample"


def test_out_of_order_claude_input_cannot_replace_higher_usage_or_newer_reset(monkeypatch):
    now = 1_800_000_000
    reset = now + 600
    monkeypatch.setattr(claude_status, "time", lambda: now)
    for used, expires in ((5, reset), (94, reset), (5, reset), (6, reset - 1)):
        claude_status.capture(
            json.dumps({"rate_limits": {"five_hour": {"used_percentage": used, "resets_at": expires}}}).encode()
        )
        now += 1
    detail = quota.cached_quota(datetime.fromtimestamp(now, UTC))["claude"]
    assert detail["badge"]["color"] == "red"
    (window,) = detail["windows"]
    assert window["used_percent"] == 94
    assert window["reset_at"] == datetime.fromtimestamp(reset, UTC).isoformat()
    assert window["sample_age_seconds"] == 3


@pytest.mark.parametrize("captured_delta, reset_delta", [(1, 14401), (-2, 18000)])
def test_invalid_prior_time_cannot_suppress_fresh_input(monkeypatch, captured_delta, reset_delta):
    now = 1_800_000_000
    monkeypatch.setattr(claude_status, "time", lambda: now)
    quota.write_quota_cache(
        "claude",
        {
            "captured_at": now + captured_delta,
            "rate_limits": {"five_hour": {"used_percentage": 99, "resets_at": now + reset_delta}},
        },
    )
    data = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 20, "resets_at": now + 14400}}}).encode()
    assert claude_status.capture(data) == "Quota · 5h 20%"
    detail = quota.cached_quota(datetime.fromtimestamp(now, UTC))["claude"]
    assert detail["badge"]["color"] == "green"


def test_capture_accepts_byte_limit_and_rejects_out_of_range_resets(monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr(claude_status, "time", lambda: now)
    for reset in (now - 1, now, now + quota.CLAUDE_WINDOWS["five_hour"] * 60 + 1):
        data = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 99, "resets_at": reset}}}).encode()
        assert claude_status.capture(data) is None
    assert not quota.quota_cache_path("claude").exists()
    data = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 99, "resets_at": now + 1}}}).encode()
    data = data.ljust(quota.MAX_BYTES)
    assert claude_status.capture(data + b" ") is None
    assert claude_status.capture(data) == "Quota · 5h 99%"


@pytest.mark.parametrize("payload", [b"", b"invalid", b"[" * 2000 + b"]" * 2000, b" " * (quota.MAX_BYTES + 1)])
def test_invalid_input_exits_cleanly_and_does_not_write(payload):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", claude_status.MODULE], input=payload, capture_output=True
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, b"", b"")
    assert not quota.quota_cache_path("claude").exists()


@pytest.mark.parametrize("state", ["", "~no_such_workstream_user_"])
def test_unusable_state_configuration_falls_back_without_disrupting_chain(tmp_path, monkeypatch, state):
    monkeypatch.setenv("XDG_STATE_HOME", state)
    monkeypatch.chdir(tmp_path)
    now = int(claude_status.time())
    payload = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": now + 60}}}).encode()
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", claude_status.MODULE, "--chain=cat"], input=payload, capture_output=True
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, payload, b"")
    assert quota.quota_cache_path("claude") == tmp_path / ".local/state/plannotator-workstreams/quota/claude.json"
    assert quota.quota_cache_path("claude").is_file()
    assert not (tmp_path / "plannotator-workstreams").exists()


def test_busy_cache_lock_does_not_disrupt_existing_status_line():
    path = quota.quota_cache_path("claude")
    path.parent.mkdir(parents=True)
    now = int(claude_status.time())
    payload = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": now + 60}}}).encode()
    with team.lock(path.with_suffix(".lock")):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-m", claude_status.MODULE, "--chain=cat"],
            input=payload,
            capture_output=True,
            timeout=2,
        )
    assert (result.returncode, result.stdout, result.stderr) == (0, payload, b"")
    assert not path.exists()


def test_chain_preserves_signal_exit_when_the_old_command_stops_reading():
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", claude_status.MODULE, "--chain=kill -TERM $$"],
        input=b"x" * (quota.MAX_BYTES + 8192),
        capture_output=True,
        timeout=3,
    )
    assert (result.returncode, result.stdout, result.stderr) == (143, b"", b"")


def test_setup_preview_then_write_chain_and_preserve_existing_settings(tmp_path, monkeypatch, capsys):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    # The old command prints the last input byte even if the capture helper's byte limit is exceeded.
    previous = shlex.join((sys.executable, "-c", "import sys; print(sys.stdin.buffer.read()[-1:].hex())"))
    document = {
        "env": {"OTHER_SECRET": "secret-setting"},
        "statusLine": {"type": "command", "command": previous, "padding": 2, "refreshInterval": 30},
    }
    before = ("\t" + json.dumps(document, indent=4) + "\r\n").encode()
    settings.write_bytes(before)
    settings.chmod(0o640)
    args = ["workstream", "config", "claude-status-line"]
    monkeypatch.setattr(sys, "argv", args)
    workspace.main()
    preview = capsys.readouterr().out
    report = json.loads(preview)
    (patch,) = report["patch"]
    revision = report["revision"]
    assert report["settings"] == str(settings.resolve())
    assert revision.startswith("sha256:")
    assert report["mode"] == "0640"
    assert "secret-setting" not in preview and "refreshInterval" not in preview
    assert patch["path"] == "/statusLine/command"
    command = patch["value"]
    assert shlex.split(command)[-1] == f"--chain={previous}"
    assert settings.read_bytes() == before
    assert list(settings.parent.iterdir()) == [settings]

    monkeypatch.setattr(sys, "argv", [*args, "--write", "--expect", revision])
    workspace.main()
    backups = list(settings.parent.glob("settings.json.workstreams-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == before
    assert backups[0].stat().st_mode & 0o777 == 0o600
    assert settings.stat().st_mode & 0o777 == 0o640
    assert settings.read_bytes() == before.replace(json.dumps(previous).encode(), json.dumps(command).encode(), 1)
    assert json.loads(settings.read_bytes()) == document | {"statusLine": document["statusLine"] | {"command": command}}

    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", args)
    workspace.main()
    assert json.loads(capsys.readouterr().out)["patch"] == []
    assert list(settings.parent.glob("settings.json.workstreams-*.bak")) == backups
    result = subprocess.run(shlex.split(command), input=b"x" * (quota.MAX_BYTES + 1) + b"y", capture_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, b"79\n", b"")
    assert not quota.quota_cache_path("claude").exists()


def test_setup_previews_addition_when_settings_are_absent(tmp_path, capsys):
    claude_status.setup(write=False)
    report = json.loads(capsys.readouterr().out)
    (patch,) = report["patch"]
    assert report["revision"].startswith("sha256:")
    assert patch == {
        "op": "add",
        "path": "/statusLine",
        "value": {"type": "command", "command": shlex.join((sys.executable, "-I", "-B", "-m", claude_status.MODULE))},
    }
    assert not (tmp_path / ".claude").exists()
    claude_status.setup(write=True, expect=report["revision"])
    settings = tmp_path / ".claude/settings.json"
    assert json.loads(settings.read_bytes()) == {"statusLine": patch["value"]}
    assert settings.stat().st_mode & 0o777 == 0o600
    assert list(settings.parent.iterdir()) == [settings]


def test_preview_repoints_an_old_workstreams_interpreter_without_nesting_it(tmp_path, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    original = "env FOO=bar cat"
    outdated = shlex.join(("/old Python/bin/python", "-I", "-B", "-m", claude_status.MODULE))
    outdated += " --chain=" + shlex.quote(original)
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": outdated}}))
    claude_status.setup(write=False)
    report = json.loads(capsys.readouterr().out)
    (patch,) = report["patch"]
    assert shlex.split(patch["value"]) == [
        sys.executable,
        "-I",
        "-B",
        "-m",
        claude_status.MODULE,
        f"--chain={original}",
    ]


@pytest.mark.parametrize("executable", ["echo", "/bin/echo"])
def test_preview_preserves_an_existing_status_line_with_lookalike_arguments(tmp_path, capsys, executable):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    previous = f"{executable} -I -B -m {claude_status.MODULE}"
    settings.write_text(json.dumps({"statusLine": {"type": "command", "command": previous}}))
    claude_status.setup(write=False)
    (patch,) = json.loads(capsys.readouterr().out)["patch"]
    command = shlex.split(patch["value"])
    assert command[-1] == f"--chain={previous}"
    result = subprocess.run(command, input=b"{}", capture_output=True, timeout=3)
    assert (result.returncode, result.stdout, result.stderr) == (0, f"-I -B -m {claude_status.MODULE}\n".encode(), b"")


def test_write_rejects_a_different_python_than_the_one_in_the_preview(tmp_path, monkeypatch, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    monkeypatch.setattr(claude_status.sys, "executable", "/another/workstreams/python")
    with pytest.raises(ValueError, match="setup command changed after the preview"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b"{}"
    assert list(settings.parent.iterdir()) == [settings]


def test_setting_insert_preserves_utf16_bom_and_surrounding_text():
    raw = b"\xfe\xff" + ' {\n  "x" : [ "é", {"command": "other"} ]\n}\n'.encode("utf-16-be")
    status_line = {"type": "command", "command": "test"}
    result = claude_status.edit_status_line(raw, status_line)
    insertion = (',\n  "statusLine": ' + json.dumps(status_line)).encode("utf-16-be")
    assert result == raw.replace(" ]".encode("utf-16-be"), " ]".encode("utf-16-be") + insertion, 1)
    assert json.loads(result) == {"x": ["é", {"command": "other"}], "statusLine": status_line}


@pytest.mark.parametrize("raw", [b"invalid SECRET", b"[]", b'{"statusLine":{"type":"command","command":[]}}'])
def test_invalid_settings_shape_stays_byte_identical_and_private(tmp_path, capsys, raw):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(raw)
    with pytest.raises(ValueError) as error:
        claude_status.setup(write=False)
    assert "SECRET" not in str(error.value)
    assert capsys.readouterr().out == ""
    assert settings.read_bytes() == raw


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (("--w", "--expect", "absent"), "Unknown option: --w"),
        (("--write=true", "--expect", "absent"), "--write --expect REVISION"),
        (("--write=false",), "--write --expect REVISION"),
        (("--write",), "--write --expect REVISION"),
        (("--expect", "absent"), "--write --expect REVISION"),
    ],
)
def test_setup_requires_literal_write_and_expected_revision(tmp_path, monkeypatch, capsys, flags, message):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["workstream", "config", "claude-status-line", *flags])
    with pytest.raises(SystemExit) as error:
        workspace.main()
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    assert not (tmp_path / ".claude").exists()


def test_write_is_rejected_for_other_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["workstream", "quota", "--write", "--expect", "absent"])
    with pytest.raises(SystemExit) as error:
        workspace.main()
    assert error.value.code == 2
    assert not (tmp_path / ".claude").exists()


@pytest.mark.parametrize("already_exists", [False, True])
def test_setup_rejects_edit_or_creation_after_preview(tmp_path, capsys, already_exists):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    if already_exists:
        settings.write_bytes(b"{}")
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    settings.write_bytes(b'{"env":{"external":"edited"}}')
    with pytest.raises(ValueError, match="changed after the preview"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b'{"env":{"external":"edited"}}'
    assert list(settings.parent.iterdir()) == [settings]


def test_setup_rechecks_actual_bytes_after_backup(tmp_path, monkeypatch, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    original = claude_status.atomic_write

    def write_after_external_edit(path, data, **kwargs):
        settings.write_bytes(b'{"env":{"external":"edited"}}')
        original(path, data, **kwargs)

    monkeypatch.setattr(claude_status, "atomic_write", write_after_external_edit)
    with pytest.raises(ValueError, match="changed after the preview"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b'{"env":{"external":"edited"}}'
    assert list(settings.parent.iterdir()) == [settings]


def test_setup_rejects_permission_changes_after_preview(tmp_path, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    settings.chmod(0o640)
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    settings.chmod(0o600)
    with pytest.raises(ValueError, match="changed after the preview"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b"{}"
    assert list(settings.parent.iterdir()) == [settings]


def test_two_setup_writers_cannot_apply_the_same_revision(tmp_path, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    command = [
        sys.executable,
        "-I",
        "-B",
        "-m",
        "plannotator_workstreams.workspace",
        "config",
        "claude-status-line",
        "--write",
        "--expect",
        revision,
    ]
    with (
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first,
        subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as second,
    ):
        outputs = [process.communicate(timeout=5) for process in (first, second)]
    assert sorted((first.returncode, second.returncode)) == [0, 1]
    assert any(b"changed after the preview" in stderr for _, stderr in outputs)
    (backup,) = settings.parent.glob("settings.json.workstreams-*.bak")
    assert backup.read_bytes() == b"{}"


def test_setup_waits_for_the_directory_flock_before_editing_compact_json(tmp_path, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    before = b'{"env":{"private":"fixture"} }\n'
    settings.write_bytes(before)
    claude_status.setup(write=False)
    preview = json.loads(capsys.readouterr().out)
    (patch,) = preview["patch"]
    worker = dedent("""
        import fcntl
        import sys
        from plannotator_workstreams.claude_status import setup

        lock = fcntl.flock
        def observed_lock(fd, operation):
            try:
                lock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                print("lock contended", flush=True)
            else:
                raise AssertionError("directory lock should be held by the fixture")
            lock(fd, operation)

        fcntl.flock = observed_lock
        setup(write=True, expect=sys.argv[1])
    """)
    command = [sys.executable, "-I", "-B", "-c", worker, preview["revision"]]
    directory = os.open(settings.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as contender:
            try:
                with DefaultSelector() as selector:
                    selector.register(contender.stdout, EVENT_READ)
                    assert selector.select(timeout=5)
                    assert contender.stdout.readline() == b"lock contended\n"
                assert list(settings.parent.iterdir()) == [settings]
                assert settings.read_bytes() == before
            finally:
                fcntl.flock(directory, fcntl.LOCK_UN)
            stdout, stderr = contender.communicate(timeout=5)
            assert (contender.returncode, stderr) == (0, b"")
            assert b"Updated" in stdout
    finally:
        os.close(directory)
    member = (',\n  "statusLine": ' + json.dumps(patch["value"]) + "\n").encode()
    updated = settings.read_bytes()
    assert updated == before.replace(b" }\n", member + b" }\n")
    assert json.loads(updated) == json.loads(before) | {"statusLine": patch["value"]}


def test_failed_backup_leaves_existing_settings_and_removes_the_partial_backup(tmp_path, monkeypatch, capsys):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]

    def fail_mode(fd, mode):
        raise OSError("could not finalize backup")

    monkeypatch.setattr(claude_status.os, "fchmod", fail_mode)
    with pytest.raises(OSError, match="could not finalize backup"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b"{}"
    assert list(settings.parent.iterdir()) == [settings]


def test_setup_never_overwrites_a_file_created_after_the_last_check(tmp_path, monkeypatch, capsys):
    settings = tmp_path / ".claude/settings.json"
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    original = quota.os.link

    def link_after_external_create(source, destination):
        settings.write_bytes(b'{"env":{"external":"created"}}')
        original(source, destination)

    monkeypatch.setattr(quota.os, "link", link_after_external_create)
    with pytest.raises(ValueError, match="changed after the preview"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b'{"env":{"external":"created"}}'
    assert list(settings.parent.iterdir()) == [settings]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS extended ACL")
@pytest.mark.parametrize("directory", [False, True])
def test_setup_rejects_extended_acl_before_backup(tmp_path, capsys, directory):
    settings = tmp_path / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b"{}")
    target = settings.parent if directory else settings
    grant = "everyone allow read,readattr" + (",file_inherit,directory_inherit" if directory else "")
    subprocess.run(["/bin/chmod", "+a", grant, str(target)], check=True)
    claude_status.setup(write=False)
    revision = json.loads(capsys.readouterr().out)["revision"]
    with pytest.raises(PermissionError, match="extended ACL"):
        claude_status.setup(write=True, expect=revision)
    assert settings.read_bytes() == b"{}"
    assert list(settings.parent.iterdir()) == [settings]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS extended ACL")
def test_private_cache_refuses_inherited_acl_and_claude_chain_still_runs():
    path = quota.quota_cache_path("claude")
    path.parent.mkdir(parents=True)
    subprocess.run(
        ["/bin/chmod", "+a", "everyone allow read,readattr,file_inherit,directory_inherit", str(path.parent)],
        check=True,
    )
    with pytest.raises(PermissionError, match="extended ACL"):
        quota.write_quota_cache("codex", {"captured_at": "fixture"})
    assert list(path.parent.iterdir()) == []
    now = int(claude_status.time())
    payload = json.dumps({"rate_limits": {"five_hour": {"used_percentage": 8, "resets_at": now + 60}}}).encode()
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-m", claude_status.MODULE, "--chain=cat"],
        input=payload,
        capture_output=True,
        timeout=3,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, payload, b"")
    assert all(found.name == "claude.lock" and found.stat().st_size == 0 for found in path.parent.iterdir())
