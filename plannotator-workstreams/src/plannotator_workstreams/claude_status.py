"""Capture Claude status-line quota and preview the optional user setting."""

import argparse
import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time
from uuid import UUID

from . import team
from .workstream_quota import (
    CLAUDE_WINDOWS,
    MAX_BYTES,
    atomic_write,
    claude_rate_limits,
    epoch_time,
    quota_cache_path,
    read_bounded_file,
    reject_extended_acl,
    write_quota_cache,
)

MODULE = "plannotator_workstreams.claude_status"
ACTIVITY_SESSIONS = 32


def observe_api_activity(existing: object, native: object) -> tuple[dict[str, int], bool]:
    cached = existing.get("api_activity") if isinstance(existing, dict) else None
    sessions = {
        key: value
        for key, value in (cached.items() if isinstance(cached, dict) else ())
        if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) and type(value) is int and 0 <= value < 2**53
    }
    advanced = False
    match native:
        case {"session_id": str(session), "cost": {"total_api_duration_ms": int(duration)}} if (
            type(duration) is int and 0 <= duration < 2**53
        ):
            with suppress(ValueError):
                key = sha256(UUID(session).bytes).hexdigest()
                prior = sessions.get(key)
                if prior is None or duration > prior:
                    sessions.pop(key, None)
                    sessions[key] = duration
                    advanced = prior is not None
    return dict(list(sessions.items())[-ACTIVITY_SESSIONS:]), advanced


def merge_windows(
    existing: object, limits: dict[str, dict[str, int | float]], now: int, *, active: bool = False
) -> dict[str, dict[str, int | float]]:
    previous = claude_rate_limits(existing)
    payload = existing if isinstance(existing, dict) else {}
    rows = {}
    for key, duration in CLAUDE_WINDOWS.items():
        current = limits.get(key)
        if (prior := previous.get(key)) is not None:
            raw = payload["rate_limits"][key]
            captured = raw.get("captured_at", payload.get("captured_at"))
            # The native input has no sample timestamp. Same-reset usage can arrive out of order.
            if (
                type(captured) is int
                and epoch_time(captured) is not None
                and captured <= now < prior["resets_at"] <= captured + duration * 60
                and (
                    current is None
                    or prior["resets_at"] > current["resets_at"]
                    or (
                        prior["resets_at"] == current["resets_at"]
                        and prior["used_percentage"] >= current["used_percentage"]
                    )
                )
            ):
                rows[key] = prior | {"captured_at": now if active and prior == current else captured}
                continue
        if current is not None:
            rows[key] = current | {"captured_at": now}
    return rows


def capture(data: bytes) -> str | None:
    if len(data) > MAX_BYTES:
        return None
    try:
        native = json.loads(data)
        limits = claude_rate_limits(native)
    except ValueError, RecursionError:
        return None
    if not limits:
        return None
    path = quota_cache_path("claude")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    if not lock.exists():
        lock.touch(mode=0o600)
    with team.lock(lock, blocking=False):
        now = int(time())
        limits = {
            key: window for key, window in limits.items() if now < window["resets_at"] <= now + CLAUDE_WINDOWS[key] * 60
        }
        if not limits:
            return None
        existing = None
        with suppress(OSError, ValueError, RecursionError):
            existing = json.loads(read_bounded_file(path)[0])
        activity, active = observe_api_activity(existing, native)
        rows = merge_windows(existing, limits, now, active=active)
        payload: dict[str, object] = {
            "captured_at": max(window["captured_at"] for window in rows.values()),
            "rate_limits": rows,
        }
        if activity:
            payload["api_activity"] = activity
        if payload != existing:
            write_quota_cache("claude", payload)
    labels = {"five_hour": "5h", "seven_day": "weekly"}
    fields = [f"{labels[key]} {window['used_percentage']:g}%" for key, window in rows.items() if key in limits]
    return "Quota · " + " · ".join(fields)


def settings_version(path: Path, *, reject_acl: bool = False) -> tuple[bytes | None, int]:
    try:
        return read_bounded_file(path, reject_acl=reject_acl)
    except FileNotFoundError:
        return None, 0o600


def skip_space(text: str, cursor: int) -> int:
    while text[cursor] in " \t\r\n":
        cursor += 1
    return cursor


def member_spans(text: str, start: int) -> dict[str, tuple[int, int]]:
    """Locate member values in a validated JSON object, with last duplicate keys winning."""
    spans = {}
    cursor = skip_space(text, start + 1)
    decode = json.JSONDecoder().raw_decode
    while text[cursor] != "}":
        key, end = decode(text, cursor)
        value = skip_space(text, skip_space(text, end) + 1)
        _, end = decode(text, value)
        spans[key] = value, end
        cursor = skip_space(text, end)
        if text[cursor] == ",":
            cursor = skip_space(text, cursor + 1)
    return spans


def edit_status_line(raw: bytes, status_line: dict[str, str]) -> bytes:
    """Splice the reviewed member or value without rewriting any surrounding bytes."""
    encoding = json.detect_encoding(raw)
    bom = b""
    if encoding == "utf-8-sig":
        bom, encoding = raw[:3], "utf-8"
    elif encoding in ("utf-16", "utf-32"):
        bom = raw[: 2 if encoding == "utf-16" else 4]
        encoding += "-be" if bom[0] in (0, 0xFE) else "-le"
    text = raw[len(bom) :].decode(encoding, errors="surrogatepass")
    start = skip_space(text, 0)
    spans = member_spans(text, start)
    if "statusLine" in spans:
        start, end = member_spans(text, spans["statusLine"][0])["command"]
        value = json.dumps(status_line["command"])
    else:
        start = end = max((end for _, end in spans.values()), default=start + 1)
        value = ("," if spans else "") + '\n  "statusLine": ' + json.dumps(status_line)
        if "\n" not in text[end : skip_space(text, end)]:
            value += "\n"
    return bom + (text[:start] + value + text[end:]).encode(encoding, errors="surrogatepass")


def status_line_command(executable: str, chain: str | None = None) -> str:
    command = shlex.join((executable, "-I", "-B", "-m", MODULE))
    if chain is not None:
        command += " --chain=" + shlex.quote(chain)
    return command


def existing_chain(command: str) -> str | None:
    """Unwrap the exact setup command, including an interpreter path that has since moved."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return command
    if len(parts) not in (5, 6) or parts[1:5] != ["-I", "-B", "-m", MODULE]:
        return command
    executable = Path(parts[0])
    if not executable.is_absolute() or (
        parts[0] != sys.executable and not re.fullmatch(r"python(?:3(?:\.[0-9]+){0,2}t?)?", executable.name)
    ):
        return command
    if len(parts) == 6 and not parts[5].startswith("--chain="):
        return command
    chain = parts[5].removeprefix("--chain=") if len(parts) == 6 else None
    return chain if command == status_line_command(parts[0], chain) else command


def setup(*, write: bool, expect: str | None = None) -> None:
    if write != (expect is not None):
        raise ValueError("Use --write with --expect REVISION from the Claude status line preview")
    requested = Path.home() / ".claude" / "settings.json"
    settings = requested.resolve()
    raw, mode = settings_version(settings)
    try:
        document = json.loads(raw) if raw is not None else {}
    except ValueError, RecursionError:
        raise ValueError(f"Invalid JSON in {settings}") from None
    if not isinstance(document, dict):
        raise ValueError(f"Expected a settings object in {settings}")
    patch = []
    if "statusLine" not in document:
        new_status = {"type": "command", "command": status_line_command(sys.executable)}
        patch.append({"op": "add", "path": "/statusLine", "value": new_status})
        document["statusLine"] = new_status
    else:
        current = document["statusLine"]
        if (
            not isinstance(current, dict)
            or current.get("type") != "command"
            or not isinstance(previous := current.get("command"), str)
            or not previous.strip()
        ):
            raise ValueError(f"Expected statusLine with a shell command in {settings}")
        command = status_line_command(sys.executable, existing_chain(previous))
        if command != previous:
            patch.append({"op": "replace", "path": "/statusLine/command", "value": command})
            current["command"] = command
    plan = {"settings": str(settings), "mode": f"{mode:04o}", "patch": patch}
    source = sha256(raw).hexdigest() if raw is not None else None
    reviewed = json.dumps({"source": source, **plan}, sort_keys=True, separators=(",", ":")).encode()
    revision = f"sha256:{sha256(reviewed).hexdigest()}"
    if not write:
        print(json.dumps({**plan, "revision": revision}, indent=2))
        return
    if expect != revision:
        raise ValueError("Claude settings or setup command changed after the preview. Run the preview again.")
    if not patch:
        print("Claude quota capture is already configured.")
        return

    changed = "Claude settings changed after the preview. Run the preview again."

    def check_current() -> None:
        reject_extended_acl(fd)
        if requested.resolve() != settings or settings_version(settings, reject_acl=True) != (raw, mode):
            raise ValueError(changed)

    data = (
        edit_status_line(raw, document["statusLine"])
        if raw is not None
        else (json.dumps(document, indent=2) + "\n").encode()
    )
    settings.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(settings.parent, os.O_RDONLY | os.O_DIRECTORY)
    backup_path = None
    try:
        # Keep Workstreams setup writes serialized without adding a file to the settings directory.
        fcntl.flock(fd, fcntl.LOCK_EX)
        check_current()
        if raw is not None:
            with NamedTemporaryFile(
                dir=settings.parent, prefix=f"{settings.name}.workstreams-", suffix=".bak", delete=False
            ) as backup:
                backup_path = Path(backup.name)
                reject_extended_acl(backup.fileno())
                backup.write(raw)
                backup.flush()
                os.fchmod(backup.fileno(), 0o600)
        try:
            atomic_write(settings, data, before_replace=check_current, exclusive=raw is None, mode=mode)
        except FileExistsError:
            raise ValueError(changed) from None
    except Exception:
        if backup_path is not None:
            backup_path.unlink(missing_ok=True)
        raise
    finally:
        os.close(fd)
    if backup_path is not None:
        print(f"Backup: {backup_path}")
    print(f"Updated {settings}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chain", metavar="COMMAND", help="Pass the original stdin through to an existing status line")
    args = parser.parse_args()
    stream = sys.stdin.buffer
    try:
        data = stream.read(MAX_BYTES + 1)
    except OSError:
        data = b""
    summary = None
    with suppress(OSError, ValueError, RuntimeError):
        summary = capture(data)
    if args.chain is None:
        if summary:
            print(summary)
        return 0
    # Forward the original bytes, including any suffix beyond our capture limit.
    # Leave output and exit behavior to the user's command.
    with subprocess.Popen(args.chain, shell=True, stdin=subprocess.PIPE) as process:
        assert process.stdin is not None
        with suppress(BrokenPipeError), process.stdin as destination:
            destination.write(data)
            shutil.copyfileobj(stream, destination, length=8192)
        code = process.wait()
        return code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(main())
