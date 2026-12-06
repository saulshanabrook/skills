import json
import os
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from selectors import SelectSelector
from textwrap import dedent
from time import monotonic
from unittest.mock import Mock

import pytest

from plannotator_workstreams import workspace
from plannotator_workstreams import workstream_quota as quota

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def quota_state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def test_periodic_quota_refresh_shares_a_lease_and_persists_attempts(monkeypatch):
    deadline = NOW + timedelta(hours=2)
    previous = NOW - timedelta(minutes=5)
    quota.write_quota_cache(
        "codex",
        {
            "captured_at": previous.isoformat(),
            "windows": [{"used_percent": 15, "window_minutes": 300, "reset_at": deadline.isoformat()}],
        },
    )
    older_codex = quota.quota_cache_path("codex").read_bytes()
    agy_sample = {"remaining_fraction": 0.25, "reset_time": deadline.isoformat()}
    agy = Mock(
        side_effect=[
            ({"command": {"data": {"groups": [{"buckets": [agy_sample]}]}}}, NOW),
            ({"command": {"data": {"groups": []}}}, NOW + quota.REFRESH_INTERVAL),
        ]
    )
    codex_sample = {"usedPercent": 16, "windowDurationMins": 300, "resetsAt": int(deadline.timestamp())}
    codex = Mock(side_effect=[TimeoutError, ({"rateLimits": {"primary": codex_sample}}, NOW + quota.REFRESH_INTERVAL)])
    monkeypatch.setattr(quota, "read_codex", codex)
    monkeypatch.setattr(quota, "read_agy", agy)
    with quota.team.lock(quota.quota_cache_path("codex").parent / "refresh.lock"):
        quota.refresh_quota(NOW)
    codex.assert_not_called()
    agy.assert_not_called()

    quota.refresh_quota(NOW)
    quota.refresh_quota(NOW + timedelta(minutes=1))
    codex.assert_called_once_with()
    agy.assert_called_once_with()
    assert quota.quota_cache_path("codex").read_bytes() == older_codex
    assert quota.cached_quota(NOW)["agy"]["captured_at"] == NOW.isoformat()
    assert not quota.quota_cache_path("claude").exists()

    quota.refresh_quota(NOW + quota.REFRESH_INTERVAL)
    assert codex.call_count == agy.call_count == 2
    cached = quota.cached_quota(NOW + quota.REFRESH_INTERVAL)
    assert cached["codex"]["captured_at"] == (NOW + quota.REFRESH_INTERVAL).isoformat()
    assert cached["agy"]["captured_at"] == NOW.isoformat()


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
    for age in (0, 900, 901, -1):
        captured = NOW - timedelta(seconds=age)
        cache.write_text(json.dumps({**payload, "captured_at": int(captured.timestamp())}))
        result = quota.read_claude(cache, NOW)
        if 0 <= age <= 900:
            assert result.status == "ok"
            assert result.sample_age_seconds == age
            assert result.captured_at == captured.isoformat()
            assert result.windows == [
                quota.Window(
                    id="five_hour",
                    window_minutes=300,
                    used_percent=11.5,
                    reset_at=(NOW + timedelta(seconds=1)).isoformat(),
                    captured_at=captured.isoformat(),
                ),
                quota.Window(
                    id="seven_day", window_minutes=10080, reason="window expired", captured_at=captured.isoformat()
                ),
            ]
        else:
            assert result.status == "unknown"
            if age < 0:
                assert result.windows == []
            else:
                assert [w.reason for w in result.windows] == ["stale sample", "window expired"]
            assert result.sample_age_seconds == (age if age > 0 else None)
    assert quota.read_cached_quota("claude", NOW).reason == "cache file missing"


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


@pytest.mark.parametrize(
    ("used", "pace", "color"),
    [
        (39.9, "behind", "green"),
        (40, "on pace", "green"),
        (60, "on pace", "green"),
        (60.1, "ahead", "yellow"),
        (90, "ahead", "yellow"),
        (90.1, "ahead", "red"),
    ],
)
def test_pace_band_and_red_override_use_elapsed_at_the_sample(used, pace, color):
    reset = NOW + timedelta(hours=2.5)
    window = quota.Window(window_minutes=300, used_percent=used, reset_at=reset.isoformat())
    assessment = quota.assess_window(window, NOW, NOW + timedelta(minutes=15), host="claude")
    assert assessment == quota.Assessment(used, 50, pace, color)


def test_stale_short_window_cannot_hide_a_fresh_weekly_window():
    capture = NOW - timedelta(seconds=901)
    reset = NOW + timedelta(hours=2)
    payload = {
        "captured_at": capture.isoformat(),
        "windows": [
            {"id": "short", "window_minutes": 300, "used_percent": 99, "reset_at": reset.isoformat()},
            {"id": "weekly", "window_minutes": 10080, "used_percent": 90, "reset_at": reset.isoformat()},
        ],
    }
    quota.write_quota_cache("codex", payload)
    provider = quota.cached_quota(NOW)["codex"]
    assert provider["badge"] == {"color": "green", "text": "on pace", "window": 1}
    assert provider["windows"][0]["assessment"]["reason"] == "stale sample"
    assert provider["captured_at"] == capture.isoformat()
    assert provider["sample_age_seconds"] == 901
    assert quota.cached_quota(capture + timedelta(hours=1))["codex"]["status"] == "ok"
    assert quota.cached_quota(capture + timedelta(hours=1, seconds=1))["codex"]["status"] == "unknown"
    future = quota.cached_quota(capture - timedelta(seconds=1))["codex"]
    assert future["status"] == "unknown"
    assert future["sample_age_seconds"] is None
    assert future["reason"] == "cache capture time is in the future"


def test_bad_cached_row_cannot_hide_a_valid_window_or_supply_an_agy_duration():
    reset = (NOW + timedelta(hours=2)).isoformat()
    quota.write_quota_cache(
        "codex",
        {
            "captured_at": NOW.isoformat(),
            "windows": [None, {"id": "valid", "window_minutes": 300, "used_percent": 99, "reset_at": reset}],
        },
    )
    quota.write_quota_cache(
        "agy",
        {
            "captured_at": NOW.isoformat(),
            "windows": [
                {
                    "id": "gemini-5h",
                    "window_minutes": 10080,
                    "used_percent": 99,
                    "remaining_percent": 95,
                    "reset_at": reset,
                },
            ],
        },
    )
    details = quota.cached_quota(NOW)
    assert details["codex"]["badge"] == {"color": "red", "text": "near limit", "window": 0}
    (window,) = details["agy"]["windows"]
    assert window["window_minutes"] is None and window["assessment"]["elapsed_percent"] is None
    assert window["used_percent"] is None and window["assessment"]["used_percent"] == 5
    assert details["agy"]["badge"]["color"] == "unknown"


def test_codex_short_window_with_an_agy_weekly_id_still_expires_after_fifteen_minutes():
    (window,) = quota.codex_windows(
        {
            "rateLimits": {
                "limitId": "3p-weekly",
                "primary": {
                    "usedPercent": 99,
                    "windowDurationMins": 300,
                    "resetsAt": int((NOW + timedelta(hours=2)).timestamp()),
                },
            }
        }
    )
    assert window.id == "3p-weekly"
    assessment = quota.assess_window(window, NOW, NOW + timedelta(minutes=30), host="codex")
    assert assessment == quota.Assessment(reason="stale sample")


def test_future_claude_window_cannot_hide_a_fresh_independent_window():
    now = int(NOW.timestamp())
    quota.write_quota_cache(
        "claude",
        {
            "captured_at": now + 1,
            "rate_limits": {
                "five_hour": {"used_percentage": 30, "resets_at": now + 14400, "captured_at": now},
                "seven_day": {"used_percentage": 99, "resets_at": now + 86400, "captured_at": now + 1},
            },
        },
    )
    detail = quota.cached_quota(NOW)["claude"]
    assert detail["badge"] == {"color": "green", "text": "on pace", "window": 0}
    assert detail["windows"][1]["sample_age_seconds"] is None
    assert detail["windows"][1]["assessment"]["reason"] == "sample time is in the future"


@pytest.mark.parametrize(
    ("reset_delta", "expected"),
    [
        (timedelta(seconds=-1), "window expired"),
        (timedelta(), "window expired"),
        (timedelta(hours=5, seconds=1), "reset is outside the sampled window"),
    ],
)
@pytest.mark.parametrize("host", ["codex", "agy"])
def test_high_usage_with_unusable_window_stays_unknown(reset_delta, expected, host):
    reset = (NOW + reset_delta).isoformat()
    window = (
        quota.Window(window_minutes=300, used_percent=99, reset_at=reset)
        if host == "codex"
        else quota.Window(
            id="gemini-5h", name="Five Hour Limit Remaining", window="5h", remaining_percent=1, reset_at=reset
        )
    )
    assert quota.assess_window(window, NOW, NOW, host=host) == quota.Assessment(reason=expected)


def test_quota_text_uses_common_window_labels_and_keeps_json_precision(monkeypatch, capsys):
    capture = datetime.now(UTC)
    reset = int((capture + timedelta(hours=2.5)).timestamp())
    monkeypatch.setattr(
        quota,
        "read_codex",
        lambda: (
            {"rateLimits": {"primary": {"usedPercent": 30, "windowDurationMins": 300, "resetsAt": reset}}},
            capture,
        ),
    )
    quota.write_quota_cache(
        "claude",
        {
            "captured_at": int(capture.timestamp()),
            "rate_limits": {
                "five_hour": {
                    "used_percentage": 18,
                    "resets_at": reset,
                    "captured_at": int(capture.timestamp()) - 37 * 60,
                },
                "seven_day": {"used_percentage": 30.625, "resets_at": int(capture.timestamp()) + 302400},
            },
        },
    )
    quota.show_quota(["codex", "claude"], None, as_json=False)
    text = capsys.readouterr().out
    assert "codex 5h · 30% used · 50% elapsed · behind pace" in text
    assert "claude weekly · 31% used · 50% elapsed · behind pace" in text
    assert f"resets {datetime.fromtimestamp(reset).astimezone():%a %H:%M %Z}" in text
    assert "stale (37m old)" in text
    quota.show_quota(["claude"], None, as_json=True)
    short, weekly = json.loads(capsys.readouterr().out)["providers"]["claude"]["windows"]
    assert short["reason"] == "stale sample"
    assert weekly["used_percent"] == 30.625


def test_red_overrides_yellow_for_verified_agy_windows():
    reset = NOW + timedelta(hours=2)
    quota.write_quota_cache(
        "codex",
        {
            "captured_at": NOW.isoformat(),
            "windows": [
                {"window_minutes": 300, "used_percent": 90, "reset_at": reset.isoformat()},
                {"window_minutes": 10080, "used_percent": 91, "reset_at": reset.isoformat()},
            ],
        },
    )
    quota.write_quota_cache(
        "agy",
        {
            "captured_at": NOW.isoformat(),
            "windows": [
                {
                    "id": "3p-5h",
                    "window": "5h",
                    "name": "Five Hour Limit Remaining",
                    "remaining_percent": 10,
                    "reset_at": reset.isoformat(),
                },
                {
                    "id": "3p-weekly",
                    "window": "weekly",
                    "name": "Weekly Limit Remaining",
                    "remaining_percent": 8,
                    "reset_at": reset.isoformat(),
                },
            ],
        },
    )
    details = quota.cached_quota(NOW)
    assert details["codex"]["badge"] == {"color": "red", "text": "near limit", "window": 1}
    assert details["codex"]["windows"][0]["assessment"]["color"] == "yellow"
    assert details["agy"]["badge"] == {"color": "red", "text": "near limit", "window": 1}
    short, weekly = details["agy"]["windows"]
    assert short["window_minutes"] is weekly["window_minutes"] is None
    assert short["assessment"] == {
        "used_percent": 90,
        "elapsed_percent": 60,
        "pace": "ahead",
        "color": "yellow",
        "reason": None,
    }
    assert weekly["assessment"] == {
        "used_percent": 92,
        "elapsed_percent": pytest.approx(100 * (1 - 2 / 168)),
        "pace": "on pace",
        "color": "red",
        "reason": None,
    }
    assert details["claude"]["badge"] == {"color": "unknown", "text": "unknown", "window": None}
    aged = quota.cached_quota(NOW + timedelta(seconds=quota.SHORT_MAX_AGE + 1))["agy"]
    assert aged["windows"][0]["assessment"]["reason"] == "stale sample"
    assert aged["badge"] == {"color": "red", "text": "near limit", "window": 1}
    stale = quota.cached_quota(NOW + timedelta(seconds=quota.WEEKLY_MAX_AGE + 1))["agy"]
    assert stale["windows"][1]["assessment"]["reason"] == "stale sample"
    assert stale["badge"]["color"] == "unknown"


def test_badge_uses_pace_urgency_when_two_windows_are_ahead():
    quota.write_quota_cache(
        "codex",
        {
            "captured_at": NOW.isoformat(),
            "windows": [
                {
                    "window_minutes": 300,
                    "used_percent": 70,
                    "reset_at": (NOW + timedelta(minutes=150)).isoformat(),
                },
                {
                    "window_minutes": 300,
                    "used_percent": 45,
                    "reset_at": (NOW + timedelta(minutes=270)).isoformat(),
                },
            ],
        },
    )
    detail = quota.cached_quota(NOW)["codex"]
    assert [w["assessment"]["pace"] for w in detail["windows"]] == ["ahead", "ahead"]
    assert detail["badge"] == {"color": "yellow", "text": "ahead", "window": 1}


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
    # This test checks protocol and cleanup. The separate deadline test checks timing.
    monkeypatch.setattr(quota, "PROVIDER_TIMEOUT", 15.0)
    monkeypatch.setattr(sys, "argv", ["workstream", "quota", "--host", "codex", "--json"])
    workspace.main()
    stdout, stderr = capfd.readouterr()
    assert stderr == ""
    assert "secret" not in stdout
    data = json.loads(stdout)
    assert list(data["providers"]) == ["codex"]
    sample = data["providers"]["codex"]
    assert sample["status"] == "ok", sample["reason"]
    assert sample["windows"][0]["window_minutes"] == 10080
    age = datetime.fromisoformat(data["as_of"]) - datetime.fromisoformat(sample["captured_at"])
    assert age >= timedelta(0)
    assert sample["sample_age_seconds"] == int(age.total_seconds())
    cache = quota.quota_cache_path("codex")
    assert cache.stat().st_mode & 0o777 == 0o600
    assert "secret" not in cache.read_text()
    assert cache.parent.stat().st_mode & 0o777 == 0o700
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


@pytest.fixture
def agy_output(tmp_path, monkeypatch):
    def install(payload, *, exit_code=0):
        output = tmp_path / "agy-output"
        output.write_bytes(payload)

        @contextmanager
        def transport(command):
            assert command == ["agy", "usage", "--json"]
            with output.open("rb") as stdout:
                yield Mock(stdout=stdout, wait=Mock(return_value=exit_code))

        monkeypatch.setattr(quota, "quota_process", transport)
        monkeypatch.setattr(quota, "DefaultSelector", SelectSelector)
        monkeypatch.setattr(quota, "monotonic", lambda: 0.0)

    return install


def test_quota_cli_multiple_providers_and_text_unknowns(agy_output, monkeypatch, capsys):
    captured = datetime.now(UTC)
    reset = captured + timedelta(hours=2.5)
    buckets = [
        {
            "id": "gemini-5h",
            "name": "Five Hour Limit Remaining",
            "window": "5h",
            "remaining_fraction": 0.50123,
            "reset_time": reset.isoformat(),
        },
        {
            "id": "3p-5h",
            "name": "Five Hour Limit Remaining",
            "window": "5h",
            "remaining_fraction": 1,
            "reset_time": quota.AGY_UNTOUCHED,
        },
        {
            "id": "3p-weekly",
            "name": "Weekly Limit Remaining",
            "window": "weekly",
            "remaining_fraction": 1,
            "reset_time": quota.AGY_UNTOUCHED,
        },
    ]
    agy_output(json.dumps({"command": {"data": {"groups": [{"buckets": buckets}]}}}).encode())
    monkeypatch.setattr(quota, "read_codex", Mock(side_effect=FileNotFoundError))
    monkeypatch.setattr(sys, "argv", ["workstream", "quota"])
    workspace.main()
    stdout, stderr = capsys.readouterr()
    assert stderr == ""
    assert "agy 5h · 50% used · 50% elapsed · on pace" in stdout
    assert "agy untouched · 3p (5h, weekly)" in stdout
    assert "1970" not in stdout and "100% remaining" not in stdout
    assert "provider CLI missing" in stdout
    assert "cache file missing" in stdout
    quota.show_quota(["agy"], None, as_json=True)
    rows = json.loads(capsys.readouterr().out)["providers"]["agy"]["windows"]
    assert [(w["id"], w["pool"], w["reason"]) for w in rows] == [
        ("gemini-5h", "gemini", None),
        ("3p-5h", "3p", "untouched"),
        ("3p-weekly", "3p", "untouched"),
    ]
    assert rows[0]["remaining_percent"] == 50.123
    assert rows[0]["assessment"]["elapsed_percent"] == pytest.approx(50, abs=0.1)
    assert rows[1]["assessment"]["elapsed_percent"] is rows[2]["assessment"]["elapsed_percent"] is None


@pytest.mark.parametrize(
    ("payload", "exit_code", "reason"),
    [
        (b"{}", 0, "invalid provider response"),
        (b"secret-provider-content", 0, "invalid provider response"),
        (b"{}", 1, "provider request failed"),
    ],
)
def test_agy_reports_provider_failure_without_echoing_the_response(payload, exit_code, reason, agy_output, capsys):
    agy_output(payload, exit_code=exit_code)
    quota.show_quota(["agy"], None, as_json=True)
    stdout, stderr = capsys.readouterr()
    assert stderr == "" and "secret-provider-content" not in stdout
    result = json.loads(stdout)["providers"]["agy"]
    assert result["status"] == "unknown"
    assert result["reason"] == reason


@pytest.mark.parametrize("size", [256 * 1024, 256 * 1024 + 1])
def test_quota_byte_cap_accepts_exactly_256_kibibytes(size, agy_output, tmp_path):
    agy = json.dumps({"command": {"data": {"groups": []}}}).encode()
    agy_output(agy.ljust(size))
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
