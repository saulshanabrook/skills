"""Read-only shadow sampling of the Workstreams Health projection."""

import json
import sys
from itertools import count
from pathlib import Path
from time import sleep
from typing import Any

from . import team
from .workstream_audit import observe
from .workstream_projection import validate_message


def idle_advisory(thread_id: str, observation: dict[str, Any]) -> dict[str, Any] | None:
    if observation["state"] != "active" or observation["idle"] != "all_idle":
        return None
    hosts = []
    for session in observation["sessions"]:
        if session["idle"] == "idle":
            boundary = session["idle_evidence"]
            hosts.append(
                {
                    "host": session["host"],
                    "session": session["session"],
                    "source": boundary["source"],
                    "completion": {key: boundary["completion"][key] for key in ("kind", "at")},
                }
            )
    return {
        "type": "all_idle",
        "thread_id": thread_id,
        "as_of": observation["as_of"],
        "source": observation["source"],
        "hosts": hosts,
    }


def monitor(inbox_file: Path, thread_id: str, project: Path | None, *, interval: float, samples: int | None) -> None:
    reported = last_error = None
    for sample in count(1):
        try:
            thread = team.read_window_decisions(inbox_file, thread_id, project)
            advisory = evidence = None
            if not thread.get("resolved_at"):
                for index, message in enumerate(thread["messages"], 1):
                    validate_message(message, index)
                advisory = idle_advisory(thread_id, observe(thread, inspect_native=True))
            if advisory is not None:
                evidence = advisory["source"], advisory["hosts"]
                # A new post or question change during the native reads can supersede the result.
                if evidence == reported or team.read_window_decisions(inbox_file, thread_id, project) != thread:
                    advisory = None
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            error = type(exc).__name__
            if error != last_error:
                print(
                    f"Monitor could not sample {thread_id} ({error}). Check the local Inbox and host registrations.",
                    file=sys.stderr,
                    flush=True,
                )
            last_error = error
        else:
            last_error = None
            if advisory is not None:
                print(json.dumps(advisory), flush=True)
                reported = evidence
        if sample == samples:
            return
        sleep(interval)
