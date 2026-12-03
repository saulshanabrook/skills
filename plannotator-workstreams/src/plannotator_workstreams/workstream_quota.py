"""Collect provider quota and assess the local snapshots used by status."""

import ctypes
import errno
import json
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from selectors import EVENT_READ, DefaultSelector
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Literal

from . import team
from .native_idle import stamp

SOURCES = {"codex": "Codex app-server", "agy": "agy usage", "claude": "Claude status line cache"}
PROVIDER_TIMEOUT = 3.0
REFRESH_INTERVAL = timedelta(minutes=5)
MAX_BYTES = 256 * 1024
AGY_UNTOUCHED = "1970-01-01T00:00:00Z"
AGY_POOLS = {"gemini-5h": "gemini", "gemini-weekly": "gemini", "3p-5h": "3p", "3p-weekly": "3p"}
AGY_DURATIONS = {("5h", "Five Hour Limit Remaining"): 300, ("weekly", "Weekly Limit Remaining"): 10080}
WINDOW_LABELS = {300: "5h", 10080: "weekly"}
CLAUDE_WINDOWS = {"five_hour": 300, "seven_day": 10080}
SHORT_MAX_AGE = 15 * 60
WEEKLY_MAX_AGE = 60 * 60
PACE_BAND = 10


@dataclass
class Window:
    id: str | None = None
    name: str | None = None
    window: str | None = None
    window_minutes: int | None = None
    used_percent: int | float | None = None
    remaining_percent: float | None = None
    reset_at: str | None = None
    reason: str | None = None
    pool: str | None = None
    captured_at: str | None = None


@dataclass
class ProviderQuota:
    source: str
    windows: list[Window] = field(default_factory=list)
    reason: str | None = None
    captured_at: str | None = None
    sample_age_seconds: int | None = None

    @property
    def status(self) -> str:
        known = any(w.used_percent is not None or w.remaining_percent is not None for w in self.windows)
        return "ok" if known else "unknown"

    def sample_time(self, window: Window) -> datetime | None:
        # Claude gets independently observed windows, while the native CLI reads are one snapshot.
        return stamp(window.captured_at if self.source == SOURCES["claude"] else self.captured_at)


@dataclass(frozen=True)
class Assessment:
    used_percent: int | float | None = None
    elapsed_percent: float | None = None
    pace: Literal["behind", "on pace", "ahead", "unknown"] = "unknown"
    color: Literal["red", "yellow", "green", "unknown"] = "unknown"
    reason: str | None = None


def window_duration(window: Window, host: str) -> int | None:
    if host != "agy":
        return window.window_minutes
    pool = AGY_POOLS.get(window.id or "")
    if pool is not None and window.id == f"{pool}-{window.window}":
        return AGY_DURATIONS.get((window.window, window.name))
    return None


def assess_window(window: Window, captured: datetime | None, now: datetime, *, host: str) -> Assessment:
    if captured is None:
        return Assessment(reason=window.reason or "sample time unavailable")
    age = (now - captured).total_seconds()
    if age < 0:
        return Assessment(reason="sample time is in the future")
    duration = window_duration(window, host)
    if age > (WEEKLY_MAX_AGE if duration == 10080 else SHORT_MAX_AGE):
        return Assessment(reason="stale sample")
    if window.reason:
        return Assessment(reason=window.reason)
    if (reset := stamp(window.reset_at)) is None:
        return Assessment(reason="reset time unavailable")
    if reset <= now:
        return Assessment(reason="window expired")
    if host == "agy":
        remaining = window.remaining_percent
        used = round(100 - remaining, 12) if remaining is not None else None
    else:
        used = window.used_percent
    elapsed = None
    if duration is not None:
        remaining = (reset - captured).total_seconds()
        if remaining > duration * 60:
            return Assessment(reason="reset is outside the sampled window")
        elapsed = round(100 * (1 - remaining / (duration * 60)), 12)
    if used is None:
        return Assessment(elapsed_percent=elapsed, reason="used percentage unavailable")
    if elapsed is None:
        return Assessment(used, color="red" if used > 90 else "unknown", reason="window duration unavailable")
    difference = round(used - elapsed, 12)
    pace = "ahead" if difference > PACE_BAND else "behind" if difference < -PACE_BAND else "on pace"
    color = "red" if used > 90 else "yellow" if pace == "ahead" else "green"
    return Assessment(used, elapsed, pace, color)


def label(value: object) -> str | None:
    if isinstance(value, str) and value.isprintable() and 0 < len(value) <= 120:
        return value
    return None


def percentage(value: object, maximum: int = 100) -> int | float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= maximum:
        return value
    return None


def epoch_time(value: object) -> datetime | None:
    if type(value) is int and value > 0:
        try:
            return datetime.fromtimestamp(value, UTC)
        except OSError, OverflowError, ValueError:
            pass
    return None


@contextmanager
def quota_process(command: list[str], *, writable: bool = False) -> Generator[subprocess.Popen[bytes]]:
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if writable else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    try:
        yield process
    finally:
        if process.stdin is not None:
            process.stdin.close()
        if process.stdout is not None:
            process.stdout.close()
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=0.2)


def output_chunks(stdout_fd: int, deadline: float) -> Generator[bytes]:
    with DefaultSelector() as selector:
        selector.register(stdout_fd, EVENT_READ)
        remaining = MAX_BYTES
        while True:
            wait = deadline - monotonic()
            if wait <= 0 or not selector.select(wait):
                raise TimeoutError
            chunk = os.read(stdout_fd, min(8192, remaining + 1))
            if not chunk:
                return
            if len(chunk) > remaining:
                raise ValueError("provider output exceeded size limit")
            remaining -= len(chunk)
            yield chunk


def read_agy() -> tuple[object, datetime]:
    deadline = monotonic() + PROVIDER_TIMEOUT
    with quota_process(["agy", "usage", "--json"]) as process:
        assert process.stdout is not None
        with closing(output_chunks(process.stdout.fileno(), deadline)) as chunks:
            output = b"".join(chunks)
        if process.wait(timeout=max(0.0, deadline - monotonic())):
            raise subprocess.SubprocessError
        return json.loads(output), datetime.now(UTC)


def agy_windows(payload: object) -> list[Window]:
    match payload:
        case {"command": {"data": {"groups": list(groups)}}}:
            buckets = [
                (group, bucket)
                for group in groups
                if isinstance(group, dict) and isinstance(group.get("buckets"), list)
                for bucket in group["buckets"]
                if isinstance(bucket, dict)
            ]
        case _:
            raise ValueError("missing agy groups")
    windows = []
    for group, bucket in buckets:
        result = Window(id=label(bucket.get("id")), name=label(bucket.get("name")), window=label(bucket.get("window")))
        result.pool = AGY_POOLS.get(result.id or "") or label(group.get("name")) or label(group.get("id"))
        reset = bucket.get("reset_time")
        if reset == AGY_UNTOUCHED:
            result.reason = "untouched"
        else:
            if (remaining := percentage(bucket.get("remaining_fraction"), 1)) is not None:
                result.remaining_percent = round(remaining * 100.0, 12)
            else:
                result.reason = "remaining percentage unavailable"
            if (reset_at := stamp(reset)) is not None:
                result.reset_at = reset_at.isoformat()
        windows.append(result)
    return windows


def read_codex() -> tuple[object, datetime]:
    deadline = monotonic() + PROVIDER_TIMEOUT
    with quota_process(["codex", "app-server", "--stdio"], writable=True) as process:
        assert process.stdout is not None and process.stdin is not None
        # These writes fit in the pipe even when the child hasn't read them yet.
        process.stdin.write(
            b'{"id":1,"method":"initialize","params":{"clientInfo":{"name":"workstreams-quota","version":"1"}}}\n'
        )
        pending = b""
        expected_id = 1
        with closing(output_chunks(process.stdout.fileno(), deadline)) as chunks:
            for chunk in chunks:
                *lines, pending = (pending + chunk).split(b"\n")
                for line in lines:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        continue
                    message_id = message.get("id")
                    if type(message_id) is not int or message_id != expected_id:
                        continue
                    if "error" in message or "result" not in message:
                        raise subprocess.SubprocessError
                    if expected_id == 2:
                        return message["result"], datetime.now(UTC)
                    if not isinstance(message["result"], dict):
                        raise ValueError("invalid Codex initialization response")
                    process.stdin.write(b'{"method":"initialized"}\n{"id":2,"method":"account/rateLimits/read"}\n')
                    expected_id = 2
    raise ValueError("missing Codex response")


def codex_windows(payload: object) -> list[Window]:
    if not isinstance(payload, dict):
        raise ValueError("invalid Codex response")
    buckets = payload.get("rateLimitsByLimitId")
    legacy = payload.get("rateLimits")
    # The structured map includes the historical single-bucket view.
    if isinstance(buckets, dict) and buckets:
        snapshots = buckets.items()
    elif isinstance(legacy, dict):
        snapshots = [(None, legacy)]
    else:
        raise ValueError("missing Codex rate limits")
    windows = []
    for key, bucket in snapshots:
        if not isinstance(bucket, dict):
            continue
        for slot in ("primary", "secondary"):
            if not isinstance(window := bucket.get(slot), dict):
                continue
            duration = window.get("windowDurationMins")
            reset = epoch_time(window.get("resetsAt"))
            used = window.get("usedPercent")
            if type(used) is not int or not 0 <= used <= 100:
                used = None
            windows.append(
                Window(
                    id=label(bucket.get("limitId")) or label(key),
                    name=label(bucket.get("limitName")),
                    window=slot,
                    window_minutes=duration if type(duration) is int and 0 < duration < 2**63 else None,
                    used_percent=used,
                    reset_at=reset.isoformat() if reset else None,
                    reason="used percentage unavailable" if used is None else None,
                )
            )
    return windows


def quota_cache_path(host: str) -> Path:
    state = team.workstreams_state_dir()
    with suppress(RuntimeError):
        if (expanded := state.expanduser()).is_absolute():
            return expanded / "quota" / f"{host}.json"
    return Path.home() / ".local/state" / state.name / "quota" / f"{host}.json"


def reject_extended_acl(fd: int) -> None:
    """On macOS, an ACL grant can bypass the permission mode of a staged file."""
    if sys.platform != "darwin":
        return
    libc = ctypes.CDLL(None, use_errno=True)
    libc.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_int]
    libc.acl_get_fd_np.restype = ctypes.c_void_p
    libc.acl_free.argtypes = [ctypes.c_void_p]
    if acl := libc.acl_get_fd_np(fd, 0x100):  # Darwin ACL_TYPE_EXTENDED from sys/acl.h
        libc.acl_free(acl)
        raise PermissionError("Workstreams settings and quota writes require files without macOS extended ACLs.")
    error = ctypes.get_errno()
    if error not in (errno.ENOENT, errno.ENOTSUP, errno.EOPNOTSUPP):
        raise OSError(error, "Could not check the macOS extended ACL")


def read_bounded_file(path: Path, *, reject_acl: bool = False) -> tuple[bytes, int]:
    """Read bytes and permission mode from a single bounded regular file."""
    fd = os.open(path.expanduser(), os.O_RDONLY | os.O_NONBLOCK)
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise ValueError("expected a regular file")
        if reject_acl:
            reject_extended_acl(fd)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            output = stream.read(MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(output) > MAX_BYTES:
        raise ValueError("cache exceeds size limit")
    return output, stat.S_IMODE(mode)


def atomic_write(
    path: Path,
    data: bytes,
    *,
    before_replace: Callable[[], None] | None = None,
    exclusive: bool = False,
    mode: int = 0o600,
) -> None:
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            reject_extended_acl(stream.fileno())
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
        if before_replace is not None:
            before_replace()
        if exclusive:
            os.link(temp, path)
        else:
            os.replace(temp, path)
            temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def write_quota_cache(host: str, payload: object) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode()
    if len(data) > MAX_BYTES:
        raise ValueError("cache exceeds size limit")
    path = quota_cache_path(host)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_write(path, data)


def claude_rate_limits(payload: object) -> dict[str, dict[str, int | float]]:
    result = {}
    match payload:
        case {"rate_limits": dict(windows)}:
            for key in CLAUDE_WINDOWS:
                if isinstance(window := windows.get(key), dict):
                    used, reset = percentage(window.get("used_percentage")), window.get("resets_at")
                    if used is not None and type(reset) is int and epoch_time(reset) is not None:
                        result[key] = {"used_percentage": used, "resets_at": reset}
    return result


def read_claude(cache: Path | None, now: datetime) -> ProviderQuota:
    result = ProviderQuota(SOURCES["claude"])
    payload = json.loads(read_bounded_file(cache if cache is not None else quota_cache_path("claude"))[0])
    if not isinstance(payload, dict) or (captured := epoch_time(payload.get("captured_at"))) is None:
        raise ValueError("invalid cache capture time")
    age = (now - captured).total_seconds()
    if age >= 0:
        result.captured_at = captured.isoformat()
        result.sample_age_seconds = int(age)
    windows = payload.get("rate_limits")
    if not isinstance(windows, dict):
        result.reason = "cache rate limits unavailable"
        return result
    for key, duration in CLAUDE_WINDOWS.items():
        if not isinstance(window := windows.get(key), dict):
            continue
        if age < 0 and "captured_at" not in window:
            continue
        reset = epoch_time(window.get("resets_at"))
        row = Window(id=key, window_minutes=duration)
        window_capture = epoch_time(window.get("captured_at")) if "captured_at" in window else captured
        if window_capture is not None:
            row.captured_at = window_capture.isoformat()
        if window_capture is None:
            row.reason = "invalid window capture time"
        elif window_capture > now:
            row.reason = "window capture time is in the future"
        elif (now - window_capture).total_seconds() > (WEEKLY_MAX_AGE if key == "seven_day" else SHORT_MAX_AGE):
            row.reason = "stale sample"
        elif reset is None:
            row.reason = "reset time unavailable"
        elif reset <= now:
            row.reason = "window expired"
        else:
            row.reset_at = reset.isoformat()
            row.used_percent = percentage(window.get("used_percentage"))
            if row.used_percent is None:
                row.reason = "used percentage unavailable"
        result.windows.append(row)
    if age < 0 and not result.windows:
        result.reason = "cache capture time is in the future"
    return result


def read_cached_quota(host: str, now: datetime, claude_cache: Path | None = None) -> ProviderQuota:
    source = SOURCES[host]
    try:
        if host == "claude":
            result = read_claude(claude_cache, now)
        else:
            payload = json.loads(read_bounded_file(quota_cache_path(host))[0])
            match payload:
                case {"captured_at": str(capture), "windows": list(windows)} if captured := stamp(capture):
                    age = (now - captured).total_seconds()
                    if age < 0:
                        return ProviderQuota(source, reason="cache capture time is in the future")
                    rows = []
                    for row in windows:
                        if not isinstance(row, dict):
                            continue
                        duration = row.get("window_minutes")
                        remaining = percentage(row.get("remaining_percent")) if host == "agy" else None
                        rows.append(
                            Window(
                                id=label(row.get("id")),
                                name=label(row.get("name")),
                                window=label(row.get("window")),
                                window_minutes=(
                                    duration
                                    if host == "codex" and type(duration) is int and 0 < duration < 2**63
                                    else None
                                ),
                                used_percent=percentage(row.get("used_percent")) if host == "codex" else None,
                                remaining_percent=float(remaining) if remaining is not None else None,
                                reset_at=label(row.get("reset_at")),
                                reason=label(row.get("reason")),
                                pool=label(row.get("pool")),
                            )
                        )
                    result = ProviderQuota(source, rows, captured_at=captured.isoformat(), sample_age_seconds=int(age))
                case _:
                    raise ValueError("invalid cache capture time or windows")
    except FileNotFoundError:
        return ProviderQuota(source, reason="cache file missing")
    except ValueError, RecursionError:
        return ProviderQuota(source, reason="invalid cache")
    except OSError:
        return ProviderQuota(source, reason="cache unreadable")
    if not result.windows and result.reason is None:
        result.reason = "no quota windows reported"
    return result


def quota_detail(result: ProviderQuota, now: datetime, *, host: str, include_badge: bool = False) -> dict[str, object]:
    windows = []
    badge: dict[str, object] = {"color": "unknown", "text": "unknown", "window": None}
    rank = {"green": 1, "yellow": 2, "red": 3}
    best: tuple[int, float] = (0, 0)
    for index, window in enumerate(result.windows):
        window_capture = result.sample_time(window)
        assessment = assess_window(window, window_capture, now, host=host)
        window_age = (now - window_capture).total_seconds() if window_capture is not None else -1
        windows.append(
            {
                **asdict(window),
                "captured_at": window_capture.isoformat() if window_capture is not None else None,
                "sample_age_seconds": int(window_age) if window_age >= 0 else None,
                "assessment": asdict(assessment),
            }
        )
        if not include_badge or assessment.used_percent is None or assessment.color == "unknown":
            continue
        urgency = assessment.used_percent
        if assessment.color != "red" and assessment.elapsed_percent is not None:
            urgency -= assessment.elapsed_percent
        score = (rank[assessment.color], urgency)
        if score > best:
            best = score
            badge = {
                "color": assessment.color,
                "text": "near limit" if assessment.color == "red" else assessment.pace,
                "window": index,
            }
    detail = {
        "status": result.status,
        "source": result.source,
        "reason": result.reason,
        "captured_at": result.captured_at,
        "sample_age_seconds": result.sample_age_seconds,
        "windows": windows,
    }
    if include_badge:
        detail.update(status="unknown" if badge["color"] == "unknown" else "ok", badge=badge)
    return detail


def cached_quota(now: datetime) -> dict[str, dict[str, object]]:
    return {host: quota_detail(read_cached_quota(host, now), now, host=host, include_badge=True) for host in team.HOSTS}


def collect_quota(host: str, *, cache_unknown: bool) -> ProviderQuota:
    source = SOURCES[host]
    reader, adapter = (read_codex, codex_windows) if host == "codex" else (read_agy, agy_windows)
    try:
        payload, captured = reader()
        result = ProviderQuota(source, adapter(payload), captured_at=captured.isoformat())
    except FileNotFoundError:
        return ProviderQuota(source, reason="provider CLI missing")
    except TimeoutError, subprocess.TimeoutExpired:
        return ProviderQuota(source, reason="provider timed out")
    except ValueError, RecursionError:
        return ProviderQuota(source, reason="invalid provider response")
    except OSError, subprocess.SubprocessError, RuntimeError:
        return ProviderQuota(source, reason="provider request failed")
    if cache_unknown or any(
        assess_window(window, captured, captured, host=host).used_percent is not None for window in result.windows
    ):
        with suppress(OSError, ValueError):
            write_quota_cache(
                host,
                {
                    "captured_at": result.captured_at,
                    "windows": [
                        {key: value for key, value in asdict(window).items() if value is not None}
                        for window in result.windows
                    ],
                },
            )
    if not result.windows:
        result.reason = "no quota windows reported"
    return result


def refresh_quota(now: datetime | None = None) -> None:
    """Run at most one periodic attempt per state root, even across supervisor restarts."""
    directory = quota_cache_path("codex").parent
    attempt = directory / "refresh-attempt"
    with suppress(OSError, ValueError):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with team.lock(directory / "refresh.lock", blocking=False):
            now = now or datetime.now(UTC)
            last_attempt = None
            with suppress(FileNotFoundError):
                last_attempt = stamp(read_bounded_file(attempt)[0].decode())
            if last_attempt is not None and timedelta(0) <= now - last_attempt < REFRESH_INTERVAL:
                return
            # Charge the interval before contacting either provider, including failed attempts.
            atomic_write(attempt, now.isoformat().encode())
            for host in ("codex", "agy"):
                collect_quota(host, cache_unknown=False)


def show_quota(hosts: list[str], claude_cache: Path | None, *, as_json: bool) -> None:
    providers = {}
    as_of = datetime.now(UTC)
    for host in SOURCES:
        if hosts and host not in hosts:
            continue
        if host == "claude":
            as_of = datetime.now(UTC)
            providers[host] = read_cached_quota(host, as_of, claude_cache)
        else:
            providers[host] = collect_quota(host, cache_unknown=True)
            as_of = datetime.now(UTC)

    for result in providers.values():
        if result.sample_age_seconds is None and (captured := stamp(result.captured_at)) is not None:
            result.sample_age_seconds = max(0, int((as_of - captured).total_seconds()))
    if as_json:
        print(
            json.dumps(
                {
                    "as_of": as_of.isoformat(),
                    "providers": {host: quota_detail(result, as_of, host=host) for host, result in providers.items()},
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    from .workstream_health import age

    for host, result in providers.items():
        if result.reason:
            print(f"{host} · unknown ({result.reason})")
        untouched: dict[str | None, list[str]] = {}
        for window in result.windows:
            duration = window_duration(window, host)
            if duration is None:
                period = window.id or window.name or window.window or "quota"
            else:
                period = WINDOW_LABELS.get(duration, f"{duration}m")
            if window.reason == "untouched":
                untouched.setdefault(window.pool, []).append(period)
                continue
            name = f"{host} {period}"
            if host == "agy" and window.pool not in (None, "gemini"):
                name = f"{name} ({window.pool})"
            if host == "codex" and duration is not None and window.id not in (None, "codex"):
                name = f"{name} ({window.name or window.id})"
            captured = result.sample_time(window)
            assessment = assess_window(window, captured, as_of, host=host)
            used = 100 - window.remaining_percent if window.remaining_percent is not None else window.used_percent
            details = [f"{used:.0f}% used" if used is not None else "used unknown"]
            if assessment.elapsed_percent is None:
                details.append("elapsed unknown")
            else:
                details.append(f"{assessment.elapsed_percent:.0f}% elapsed")
                pace = {"on pace": "on pace", "ahead": "ahead of pace", "behind": "behind pace"}.get(assessment.pace)
                if pace is not None:
                    details.append(pace)
            if (reset := stamp(window.reset_at)) is not None:
                with suppress(OSError, OverflowError, ValueError):
                    reset = reset.astimezone()
                details.append(f"resets {reset:%a %H:%M %Z}")
            else:
                details.append("reset unknown")
            reason = assessment.reason
            if captured is not None and captured <= as_of:
                sample_age = age(int((as_of - captured).total_seconds()))
                if reason == "stale sample":
                    reason = f"stale ({sample_age} old)"
                else:
                    details.append(f"{sample_age} old")
            if reason:
                details.append(reason)
            print(f"{name} · {' · '.join(details)}")
        if untouched:
            pools = " · ".join(
                f"{pool} ({', '.join(names)})" if pool else ", ".join(names) for pool, names in untouched.items()
            )
            print(f"{host} untouched · {pools}")
