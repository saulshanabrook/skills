"""Workspace-owned stall supervision. The foreground monitor only observes."""

import fcntl
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import sleep
from typing import Any
from uuid import uuid4

from . import team
from .handoffs import Owner, project_handoffs
from .native_idle import stamp
from .workstream_audit import observe
from .workstream_health import topic_refs
from .workstream_projection import validate_message
from .workstream_queue import registrations, replay_queue
from .workstream_quota import refresh_quota

SAMPLE_INTERVAL = 60
MIN_SAMPLE_GAP = timedelta(seconds=SAMPLE_INTERVAL)
MAX_SAMPLE_GAP = 3 * MIN_SAMPLE_GAP
MAX_SAMPLE_AGE = timedelta(seconds=15)
STALL_AFTER = timedelta(minutes=5)
NUDGE_INTERVAL = timedelta(minutes=15)


@dataclass(frozen=True)
class Candidate:
    source: str
    owner: Owner
    participants: tuple[Owner, ...]
    progress: datetime


@dataclass(frozen=True)
class Sample:
    epoch: str
    candidate: Candidate
    observed_at: datetime
    fingerprint: str
    changed_at: datetime | None = None


def thread_fingerprint(thread: team.InboxThread) -> str:
    """Ignore the window's Inbox cursor, which may also reflect other threads."""
    scoped = {key: value for key, value in thread.items() if key != "_inbox_cursor"}
    return hashlib.sha256(json.dumps(scoped, sort_keys=True).encode()).hexdigest()


def candidate_for(
    thread: team.InboxThread, observation: dict[str, Any], registered: dict[str, Owner]
) -> Candidate | None:
    """Require exact delivery identities and affirmative evidence from every observed participant."""
    if (
        thread.get("resolved_at")
        or observation["state"] != "active"
        or observation["idle"] != "all_idle"
        or observation["blockers"]
    ):
        return None
    source = observation["source"]
    posts = {message["id"]: message for message in thread["messages"]}
    if source not in posts or not team.THREAD_ID.fullmatch(source):
        return None
    participants = tuple(
        sorted(
            (Owner(row["host"], row["session"]) for row in observation["sessions"]),
            key=lambda owner: (owner.host, owner.session),
        )
    )
    if not participants or set(participants) != set(registered.values()):
        return None
    progress = [stamp(message.get("updated_at") or message.get("created_at")) for message in thread["messages"]]
    for row in observation["sessions"]:
        if row["idle"] != "idle" or row["presence"] != "live" or row["delivery_enabled"] is not True:
            return None
        completion = row["idle_evidence"]["completion"]
        progress.append(stamp(completion["at"]))
        if "progress_at" in completion:
            progress.append(stamp(completion["progress_at"]))
    if None in progress:
        return None
    last_progress = max(value for value in progress if value is not None)
    basis = observation["basis"]
    handoffs = project_handoffs(thread["messages"], registered_sessions=registered)
    scope = {source, *topic_refs(posts[source], include_implements=True)}
    if isinstance(basis, str) and team.MESSAGE_OR_TOPIC.fullmatch(basis):
        scope.add(basis)
    assigned = {
        handoff.owner
        for handoff in handoffs.values()
        if handoff.state == "open"
        and (
            handoff.obligation_source == source
            or scope & topic_refs(posts[handoff.obligation_source], include_implements=True)
        )
    }
    if any(
        offer.owner and offer.scope in scope for offer in replay_queue(thread["messages"], registered).offers.values()
    ):
        return None
    if not assigned:
        if not isinstance(basis, str) or basis.startswith("handoff "):
            return None
        assigned = {owner for owner in participants if owner.host == "agy"}
    if len(assigned) != 1 or not assigned.issubset(participants):
        return None
    (owner,) = assigned
    if owner.host not in team.STALL_WATCH_HOSTS:
        return None
    return Candidate(source, owner, participants, last_progress)


def lease_state(path: Path, project: Path) -> dict[str, Any]:
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return {"project": str(project), "epoch": None, "attempts": {}, "last_attempt": None}
    if state["project"] != str(project):
        raise ValueError("Stall supervisor belongs to a different Inbox project")
    return state


def start(thread: str, project: Path) -> None:
    project = project.resolve(strict=True)
    roster = team.roster_dir(thread)
    roster.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = roster / "stall.json"
    with team.lock(roster / "stall-state.lock"):
        state = lease_state(path, project)
        if state["epoch"] is None:
            state["epoch"] = str(uuid4())
            team.save(path, state)
        with (roster / "stall-run.lock").open("a+") as guard:
            try:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            with (roster / "stall.log").open("a") as out:
                subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-m",
                        __name__,
                        thread,
                        str(project),
                        str(guard.fileno()),
                    ],
                    pass_fds=(guard.fileno(),),
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=out,
                )


def pause(thread: str, project: Path) -> None:
    roster = team.roster_dir(thread)
    if not roster.is_dir():
        return
    path = roster / "stall.json"
    with team.lock(roster / "stall-state.lock"):
        state = lease_state(path, project.resolve(strict=True))
        if state["epoch"] is not None:
            state["epoch"] = None
            team.save(path, state)


class Supervisor:
    def __init__(self, thread: str, project: Path, data: Path) -> None:
        self.thread = thread
        self.project = project
        self.roster = team.roster_dir(thread)
        self.path = self.roster / "stall.json"
        self.gate = self.roster / "stall-state.lock"
        self.inbox = data / "inbox" / "inbox.json"
        self.data = data

    def sample(self, thread: team.InboxThread, journal: Path, epoch: str) -> Sample | None:
        for index, message in enumerate(thread["messages"], 1):
            validate_message(message, index)
            if message.get("thread_id", self.thread) != self.thread:
                return None
        observation = observe(thread, inspect_native=True)
        registered = registrations(self.thread, journal, project=self.project)
        candidate = candidate_for(thread, observation, registered)
        sampled_at = stamp(observation["as_of"])
        if (
            candidate is None
            or sampled_at is None
            or not timedelta(0) <= datetime.now(UTC) - sampled_at <= MAX_SAMPLE_AGE
        ):
            return None
        if sampled_at - candidate.progress < STALL_AFTER:
            return None
        return Sample(epoch, candidate, sampled_at, thread_fingerprint(thread))

    def tick(self, previous: Sample | None) -> tuple[Sample | None, bool]:
        epoch = lease_state(self.path, self.project)["epoch"]
        if epoch is None:
            return None, False
        thread = team.read_window_decisions(self.inbox, self.thread, self.project)
        if thread.get("resolved_at"):
            with team.lock(self.gate):
                state = lease_state(self.path, self.project)
                if state["epoch"] == epoch:
                    state["epoch"] = None
                    team.save(self.path, state)
            return None, False
        refresh_quota()
        journal = team.journal_for(self.project, data_dir=self.data)
        sample = self.sample(thread, journal, epoch)
        if sample is None:
            return None, True
        if previous is None or previous.epoch != sample.epoch:
            return sample, True
        if (previous.candidate, previous.fingerprint) != (sample.candidate, sample.fingerprint):
            # An edit can preserve its original timestamp. A changed live snapshot is new evidence.
            return replace(sample, changed_at=sample.observed_at), True
        sample = replace(sample, changed_at=previous.changed_at)
        if not MIN_SAMPLE_GAP <= sample.observed_at - previous.observed_at <= MAX_SAMPLE_GAP or (
            sample.changed_at is not None and sample.observed_at - sample.changed_at < STALL_AFTER
        ):
            return sample, True
        self.nudge(thread, journal, sample)
        return sample, True

    def nudge(self, thread: team.InboxThread, journal: Path, sample: Sample) -> None:
        # Native reads can take time. Do them before the pause/send gate, and reject any intervening progress.
        fresh = self.sample(thread, journal, sample.epoch)
        if fresh is None or fresh.candidate != sample.candidate:
            return
        source, owner = fresh.candidate.source, fresh.candidate.owner
        with team.lock(self.gate):
            state = lease_state(self.path, self.project)
            if state["epoch"] != fresh.epoch:
                return
            key = f"{team.STALL_KEY_PREFIX}{self.thread}/{source}/{owner.host}/{owner.session}"
            attempt = state["attempts"].get(source)
            if attempt is not None and (attempt["key"] != key or attempt.get("receipt")):
                return
            last = stamp(state["last_attempt"])
            now = datetime.now(UTC)
            if last is not None and now - last < NUDGE_INTERVAL:
                return
            current = team.read_window_decisions(self.inbox, self.thread, self.project)
            if (
                thread_fingerprint(current) != fresh.fingerprint
                or datetime.now(UTC) - fresh.observed_at > MAX_SAMPLE_AGE
            ):
                return
            if set(registrations(self.thread, journal, project=self.project).values()) != set(
                fresh.candidate.participants
            ):
                return
            if any(
                not (self.roster / row.host / row.session / "enabled").is_file() for row in fresh.candidate.participants
            ) or not team.watcher_running(self.roster / owner.host / owner.session):
                return
            # Pin the recipient and stable transport key before a crash or uncertain reply can occur.
            state["last_attempt"] = now.isoformat()
            state["attempts"][source] = {"key": key}
            team.save(self.path, state)
            receipt = team.send_launcher_message(
                {
                    "project_path": str(self.project),
                    "reply_to": self.thread,
                    "body": team.stall_body(owner.host, source),
                    "idempotency_key": key,
                },
                timeout=5,
            )
            if (
                not isinstance(receipt, dict)
                or receipt.get("thread_id") != self.thread
                or not isinstance(receipt.get("message_id"), str)
                or not team.THREAD_ID.fullmatch(receipt["message_id"])
            ):
                raise ValueError("Stall nudge unconfirmed")
            state["attempts"][source]["receipt"] = receipt["message_id"]
            team.save(self.path, state)


def main() -> None:
    thread, project, descriptor = sys.argv[1:]
    with os.fdopen(int(descriptor)) as guard:
        if not os.path.samestat(os.fstat(guard.fileno()), (team.roster_dir(thread) / "stall-run.lock").stat()):
            raise ValueError("Stall supervision requires the workspace run lock")
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
        supervisor = Supervisor(thread, Path(project), data)
        previous = last_error = None
        while True:
            try:
                previous, running = supervisor.tick(previous)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
                error = type(exc).__name__
                if error != last_error:
                    print(
                        f"Stall supervisor could not sample or send for {thread} ({error}).",
                        file=sys.stderr,
                        flush=True,
                    )
                previous, last_error = None, error
            else:
                last_error = None
                if not running:
                    # A concurrent resume observes either this worker or a released run lock.
                    with team.lock(supervisor.gate):
                        if lease_state(supervisor.path, supervisor.project)["epoch"] is None:
                            guard.close()
                            return
            sleep(SAMPLE_INTERVAL)


if __name__ == "__main__":
    main()
