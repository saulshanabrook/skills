"""Read one provider quota snapshot on demand."""

import json
import os
import stat
import subprocess
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from selectors import EVENT_READ, DefaultSelector
from time import monotonic

from .native_idle import stamp

SOURCES = {"codex": "Codex app-server", "agy": "agy usage", "claude": "Claude status line cache"}
PROVIDER_TIMEOUT = 3.0
MAX_BYTES = 256 * 1024
CLAUDE_MAX_AGE = 300
AGY_UNTOUCHED = "1970-01-01T00:00:00Z"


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
                bucket
                for group in groups
                if isinstance(group, dict) and isinstance(group.get("buckets"), list)
                for bucket in group["buckets"]
                if isinstance(bucket, dict)
            ]
        case _:
            raise ValueError("missing agy groups")
    windows = []
    for bucket in buckets:
        result = Window(id=label(bucket.get("id")), name=label(bucket.get("name")), window=label(bucket.get("window")))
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


def read_claude(cache: Path | None, now: datetime) -> ProviderQuota:
    result = ProviderQuota(SOURCES["claude"])
    if cache is None:
        result.reason = "no cache supplied"
        return result
    fd = os.open(cache.expanduser(), os.O_RDONLY | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("cache must be a regular file")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            output = stream.read(MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(output) > MAX_BYTES:
        raise ValueError("cache exceeds size limit")
    payload = json.loads(output)
    if not isinstance(payload, dict) or (captured := epoch_time(payload.get("captured_at"))) is None:
        raise ValueError("invalid cache capture time")
    age = (now - captured).total_seconds()
    if age < 0:
        result.reason = "cache capture time is in the future"
        return result
    result.captured_at = captured.isoformat()
    result.sample_age_seconds = int(age)
    if age > CLAUDE_MAX_AGE:
        result.reason = "cache sample is stale"
        return result
    windows = payload.get("rate_limits")
    if not isinstance(windows, dict):
        result.reason = "cache rate limits unavailable"
        return result
    for key, duration in (("five_hour", 300), ("seven_day", 10080)):
        if not isinstance(window := windows.get(key), dict):
            continue
        reset = epoch_time(window.get("resets_at"))
        row = Window(id=key, window_minutes=duration)
        if reset is None:
            row.reason = "reset time unavailable"
        elif reset <= now:
            row.reason = "cached window expired"
        else:
            row.reset_at = reset.isoformat()
            row.used_percent = percentage(window.get("used_percentage"))
            if row.used_percent is None:
                row.reason = "used percentage unavailable"
        result.windows.append(row)
    return result


def show_quota(hosts: list[str], claude_cache: Path | None, *, as_json: bool) -> None:
    providers = {}
    as_of = datetime.now(UTC)
    for host, source in SOURCES.items():
        if hosts and host not in hosts:
            continue
        try:
            if host == "claude":
                as_of = datetime.now(UTC)
                result = read_claude(claude_cache, as_of)
            else:
                reader, adapter = (read_codex, codex_windows) if host == "codex" else (read_agy, agy_windows)
                payload, captured = reader()
                result = ProviderQuota(source, adapter(payload), captured_at=captured.isoformat())
        except FileNotFoundError:
            result = ProviderQuota(source, reason="cache file missing" if host == "claude" else "provider CLI missing")
        except TimeoutError, subprocess.TimeoutExpired:
            result = ProviderQuota(source, reason="provider timed out")
        except ValueError, RecursionError:
            result = ProviderQuota(source, reason="invalid cache" if host == "claude" else "invalid provider response")
        except OSError, subprocess.SubprocessError, RuntimeError:
            result = ProviderQuota(source, reason="cache unreadable" if host == "claude" else "provider request failed")
        if not result.windows and result.reason is None:
            result.reason = "no quota windows reported"
        providers[host] = result
        if host != "claude":
            as_of = datetime.now(UTC)

    for result in providers.values():
        if result.sample_age_seconds is None and (captured := stamp(result.captured_at)) is not None:
            result.sample_age_seconds = max(0, int((as_of - captured).total_seconds()))
    if as_json:
        print(
            json.dumps(
                {
                    "as_of": as_of.isoformat(),
                    "providers": {
                        host: {"status": result.status, **asdict(result)} for host, result in providers.items()
                    },
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    for host, result in providers.items():
        age = f", sample age {result.sample_age_seconds}s" if result.sample_age_seconds is not None else ""
        reason = f" · unknown ({result.reason})" if result.reason else ""
        print(f"{host} ({result.source}{age}){reason}")
        for window in result.windows:
            name = window.name or window.id or "Quota"
            details = [window.window] if window.window else []
            if window.window_minutes is not None:
                details.append(f"{window.window_minutes} min")
            if window.used_percent is not None:
                details.append(f"{window.used_percent:g}% used")
            if window.remaining_percent is not None:
                details.append(f"{window.remaining_percent:g}% remaining")
            details.append(f"resets {window.reset_at}" if window.reset_at else "reset unknown")
            if window.reason:
                details.append(window.reason)
            print(f"  {name} · {' · '.join(details)}")
