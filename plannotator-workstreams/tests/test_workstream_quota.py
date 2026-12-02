import json
import os
import sys
from datetime import UTC, datetime, timedelta
from textwrap import dedent
from time import monotonic

import pytest

from plannotator_workstreams import workspace
from plannotator_workstreams import workstream_quota as quota

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


def test_agy_reads_only_native_buckets_and_does_not_invent_an_untouched_reset():
    windows = quota.agy_windows(
        {
            "command": {
                "data": {
                    "groups": [
                        {
                            "buckets": [
                                {
                                    "id": "daily",
                                    "name": "Daily",
                                    "window": "24h",
                                    "remaining_fraction": 0.29,
                                    "reset_time": "2026-12-03T08:00:00-08:00",
                                },
                                {
                                    "id": "weekly",
                                    "name": "Weekly",
                                    "remaining_fraction": 1,
                                    "reset_time": "1970-01-01T00:00:00Z",
                                },
                            ]
                        },
                        {
                            "buckets": [
                                {
                                    "id": "fraction",
                                    "name": "\x1b[31mhidden\n",
                                    "remaining_fraction": -0.01,
                                    "reset_time": "0001-01-01T00:00:00+01:00",
                                },
                                {"id": "alternate", "remaining_fraction": 0, "reset_time": "1970-01-01T00:00:00+00:00"},
                                {"id": "nonfinite", "remaining_fraction": float("nan"), "reset_time": {}},
                            ]
                        },
                    ]
                }
            },
            "account": "private-metadata",
        }
    )
    assert windows[0] == quota.Window(
        id="daily", name="Daily", window="24h", remaining_percent=29, reset_at="2026-12-03T16:00:00+00:00"
    )
    assert windows[1] == quota.Window(id="weekly", name="Weekly", reason="untouched")
    assert windows[2] == quota.Window(id="fraction", reason="remaining percentage unavailable")
    assert windows[3] == quota.Window(id="alternate", remaining_percent=0, reset_at="1970-01-01T00:00:00+00:00")
    assert windows[4] == quota.Window(id="nonfinite", reason="remaining percentage unavailable")


def test_codex_structured_limits_replace_the_legacy_mirror_and_keep_native_durations():
    weekly = {
        "limitId": "codex",
        "limitName": "Codex",
        "primary": {"usedPercent": 0, "windowDurationMins": 10080, "resetsAt": int(NOW.timestamp())},
        "credits": {"balance": "secret"},
    }
    windows = quota.codex_windows(
        {
            "rateLimits": weekly,
            "rateLimitsByLimitId": {
                "codex": weekly,
                "other": {
                    "limitName": "Other",
                    "secondary": {"usedPercent": 100, "windowDurationMins": 180, "resetsAt": 10**50},
                    "primary": {"usedPercent": 101, "windowDurationMins": -1, "resetsAt": True},
                },
            },
        }
    )
    assert windows == [
        quota.Window("codex", "Codex", "primary", 10080, used_percent=0, reset_at=NOW.isoformat()),
        quota.Window("other", "Other", "primary", reason="used percentage unavailable"),
        quota.Window("other", "Other", "secondary", 180, used_percent=100),
    ]
    for multi in (None, {}):
        assert quota.codex_windows({"rateLimits": weekly, "rateLimitsByLimitId": multi}) == windows[:1]


@pytest.mark.parametrize("used", [True, False])
def test_codex_percentage_rejects_booleans(used):
    (window,) = quota.codex_windows({"rateLimits": {"primary": {"usedPercent": used}}})
    assert window.used_percent is None
    assert window.reason == "used percentage unavailable"


@pytest.mark.parametrize("field", ["id", "name", "window"])
def test_agy_empty_window_labels_are_unknown(field):
    (window,) = quota.agy_windows({"command": {"data": {"groups": [{"buckets": [{field: ""}]}]}}})
    assert getattr(window, field) is None


@pytest.mark.parametrize(("limit_id", "duration"), [(0, 0), ("", 0), (0, False)])
def test_codex_zero_id_and_duration_are_unknown(limit_id, duration):
    (window,) = quota.codex_windows(
        {"rateLimits": {"limitId": limit_id, "primary": {"usedPercent": 0, "windowDurationMins": duration}}}
    )
    assert window.id is None
    assert window.window_minutes is None
    assert window.used_percent == 0


def test_claude_cache_uses_only_fresh_unexpired_window_samples(tmp_path):
    cache = tmp_path / "claude.json"
    payload = {
        "rate_limits": {
            "five_hour": {"used_percentage": 11.5, "resets_at": int(NOW.timestamp()) + 1},
            "seven_day": {"used_percentage": 88, "resets_at": int(NOW.timestamp())},
            "spend_limit": {"used_usd": 95},
        },
        "transcript_path": "private-path",
    }
    for age in (0, 300, 301, -1):
        captured = NOW - timedelta(seconds=age)
        cache.write_text(json.dumps({**payload, "captured_at": int(captured.timestamp())}))
        result = quota.read_claude(cache, NOW)
        if 0 <= age <= 300:
            assert result.status == "ok"
            assert result.sample_age_seconds == age
            assert result.captured_at == captured.isoformat()
            assert result.windows == [
                quota.Window(
                    id="five_hour",
                    window_minutes=300,
                    used_percent=11.5,
                    reset_at=(NOW + timedelta(seconds=1)).isoformat(),
                ),
                quota.Window(id="seven_day", window_minutes=10080, reason="cached window expired"),
            ]
        else:
            assert result.status == "unknown"
            assert result.windows == []
            assert result.sample_age_seconds == (age if age > 0 else None)
    assert quota.read_claude(None, NOW).reason == "no cache supplied"


def test_claude_cache_rejects_invalid_numbers_without_clamping(tmp_path):
    cache = tmp_path / "claude.json"
    cache.write_text(
        json.dumps(
            {
                "captured_at": int(NOW.timestamp()),
                "rate_limits": {
                    "five_hour": {"used_percentage": True, "resets_at": int(NOW.timestamp()) + 1},
                    "seven_day": {"used_percentage": 0, "resets_at": 10**50},
                },
            }
        )
    )
    sample = quota.read_claude(cache, NOW)
    assert sample.status == "unknown"
    assert [w.reason for w in sample.windows] == ["used percentage unavailable", "reset time unavailable"]
    assert all(w.used_percent is None for w in sample.windows)


@pytest.fixture
def provider_stub(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))

    def install(name, code):
        executable = tmp_path / name
        executable.write_text(f"#!{sys.executable}\n" + dedent(code))
        executable.chmod(0o700)

    return install


def test_quota_cli_matches_codex_ids_uses_only_one_rate_limits_read_and_reaps_child(
    provider_stub,
    tmp_path,
    monkeypatch,
    capfd,
):
    pid_file = tmp_path / "codex-pid"
    requests_file = tmp_path / "requests"
    provider_stub(
        "codex",
        f"""
        import json, os, signal, sys, time
        from pathlib import Path

        assert sys.argv[1:] == ["app-server", "--stdio"]
        Path({str(pid_file)!r}).write_text(str(os.getpid()))
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print("secret-stderr", file=sys.stderr, flush=True)
        initialize = json.loads(sys.stdin.readline())
        print(json.dumps({{"id": True, "error": "ignore invalid id"}}), flush=True)
        print(json.dumps({{"id": 999, "result": "ignore unrelated response"}}), flush=True)
        print(json.dumps({{"id": initialize["id"], "result": {{"accountId": "secret-init"}}}}), flush=True)
        notification = json.loads(sys.stdin.readline())
        request = json.loads(sys.stdin.readline())
        Path({str(requests_file)!r}).write_text(json.dumps([initialize, notification, request]))
        print(json.dumps({{"method": "account/rateLimits/updated", "params": {{"secret": "ignore notification"}}}}))
        print(json.dumps({{"id": request["id"], "result": {{
            "accountId": "secret-account",
            "rateLimits": {{ "limitName": "Native limit", "credits": {{"balance": "secret-credit"}},
                            "primary": {{"usedPercent": 7, "windowDurationMins": 10080}} }}
        }}}}), flush=True)
        time.sleep(30)
    """,
    )
    monkeypatch.setattr(sys, "argv", ["workstream", "quota", "--host", "codex", "--json"])
    workspace.main()
    stdout, stderr = capfd.readouterr()
    assert stderr == ""
    assert "secret" not in stdout
    data = json.loads(stdout)
    assert list(data["providers"]) == ["codex"]
    sample = data["providers"]["codex"]
    assert sample["status"] == "ok"
    assert sample["windows"][0]["window_minutes"] == 10080
    assert 0 <= sample["sample_age_seconds"] < 3
    assert datetime.fromisoformat(sample["captured_at"]) <= datetime.fromisoformat(data["as_of"])
    initialize, notification, request = json.loads(requests_file.read_text())
    assert initialize["method"] == "initialize" and initialize["id"] == 1
    assert initialize["params"]["clientInfo"]["name"]
    assert initialize["params"]["clientInfo"]["version"]
    assert notification == {"method": "initialized"}
    assert request == {"id": 2, "method": "account/rateLimits/read"}
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_codex_deadline_spans_handshake_and_quota_read(provider_stub, monkeypatch, capsys):
    provider_stub(
        "codex",
        """
        import json, sys, time

        json.loads(sys.stdin.readline())
        time.sleep(0.65)
        print('''{"id":1,"result":{}}''', flush=True)
        json.loads(sys.stdin.readline())
        json.loads(sys.stdin.readline())
        time.sleep(0.65)
        print('''{"id":2,"result":{"rateLimits":{}}}''', flush=True)
    """,
    )
    monkeypatch.setattr(quota, "PROVIDER_TIMEOUT", 1.0)
    started = monotonic()
    quota.show_quota(["codex"], None, as_json=True)
    assert monotonic() - started < 2
    result = json.loads(capsys.readouterr().out)["providers"]["codex"]
    assert result["status"] == "unknown"
    assert result["reason"] == "provider timed out"


def test_quota_cli_multiple_providers_and_text_unknowns(provider_stub, monkeypatch, capfd):
    provider_stub(
        "agy",
        """
        import json, sys
        assert sys.argv[1:] == ["usage", "--json"]
        print("secret-stderr", file=sys.stderr)
        print(json.dumps({"command": {"data": {"groups": [{"buckets": [
            {"name": "Daily", "remaining_fraction": 0.5, "reset_time": "2026-12-03T16:00:00Z"},
            {"name": "Weekly", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"},
        ]}]}}}, indent=2))
    """,
    )
    monkeypatch.setattr(sys, "argv", ["workstream", "quota"])
    workspace.main()
    stdout, stderr = capfd.readouterr()
    assert stderr == ""
    assert "50% remaining" in stdout
    assert "Weekly · reset unknown · untouched" in stdout
    assert "1970" not in stdout and "100% remaining" not in stdout
    assert "provider CLI missing" in stdout
    assert "no cache supplied" in stdout


@pytest.mark.parametrize(
    ("provider_code", "reason"),
    [
        ("print('{}')", "invalid provider response"),
        ("print('secret-provider-content')", "invalid provider response"),
        ("print(' ' * 300000)", "invalid provider response"),
        ("print('{}')\nraise SystemExit(1)", "provider request failed"),
    ],
)
def test_agy_reports_provider_failure_without_echoing_the_response(provider_code, reason, provider_stub, capfd):
    provider_stub("agy", provider_code)
    quota.show_quota(["agy"], None, as_json=True)
    stdout, stderr = capfd.readouterr()
    assert stderr == "" and "secret-provider-content" not in stdout
    result = json.loads(stdout)["providers"]["agy"]
    assert result["status"] == "unknown"
    assert result["reason"] == reason


@pytest.mark.parametrize("size", [256 * 1024, 256 * 1024 + 1])
def test_quota_byte_cap_accepts_exactly_256_kibibytes(size, provider_stub, tmp_path):
    agy = json.dumps({"command": {"data": {"groups": []}}}).encode()
    provider_stub("agy", f"import sys\nsys.stdout.buffer.write({agy!r}.ljust({size}))")
    cache = tmp_path / "claude.json"
    claude = json.dumps({"captured_at": int(NOW.timestamp()), "rate_limits": {}}).encode()
    cache.write_bytes(claude.ljust(size))

    if size == 256 * 1024:
        assert quota.read_agy()[0] == json.loads(agy)
        assert quota.read_claude(cache, NOW).sample_age_seconds == 0
    else:
        with pytest.raises(ValueError, match="size limit"):
            quota.read_agy()
        with pytest.raises(ValueError, match="size limit"):
            quota.read_claude(cache, NOW)


@pytest.mark.parametrize("bad_input", ["fifo", "directory", "oversized", "invalid", "deep"])
def test_quota_cli_handles_bad_claude_cache_inputs(bad_input, tmp_path, monkeypatch, capsys):
    cache = tmp_path / "claude-cache"
    if bad_input == "fifo":
        os.mkfifo(cache)
    elif bad_input == "directory":
        cache.mkdir()
    elif bad_input == "oversized":
        cache.write_bytes(b" " * (quota.MAX_BYTES + 1))
    elif bad_input == "deep":
        cache.write_text("[" * 2000 + "]" * 2000)
    else:
        cache.write_text("invalid cache content")
    monkeypatch.setattr(
        sys, "argv", ["workstream", "quota", "--host", "claude", "--claude-cache", str(cache), "--json"]
    )
    workspace.main()
    result = json.loads(capsys.readouterr().out)["providers"]["claude"]
    assert result["status"] == "unknown"
    assert result["reason"] == "invalid cache"


@pytest.mark.parametrize(
    "args",
    [
        ["quota", "thread"],
        ["quota", "--host", "agy", "--claude-cache", "path"],
        ["status", "thread", "--claude-cache", "path"],
    ],
)
def test_quota_cli_rejects_inapplicable_arguments(args, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["workstream", *args])
    with pytest.raises(SystemExit) as error:
        workspace.main()
    assert error.value.code == 2
