"""Workspace-owned stall supervision. The foreground monitor only observes."""

import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from traceback import extract_tb
from typing import Any
from uuid import uuid4

from . import team
from .handoffs import Handoff, Owner, project_handoffs, registrations
from .native_idle import CodexTerminal, agy_idle, codex_idle, file_version, stamp
from .workstream_health import STATUS_LOG_BYTES, STATUS_NATIVE_SECONDS, age, stall_evidence, topic_refs
from .workstream_quota import refresh_quota

SAMPLE_INTERVAL = 30
MIN_SAMPLE_GAP = timedelta(seconds=SAMPLE_INTERVAL)
MAX_SAMPLE_GAP = 3 * MIN_SAMPLE_GAP
MAX_SAMPLE_AGE = timedelta(seconds=15)
STALL_AFTER = timedelta(seconds=60)
NUDGE_INTERVAL = timedelta(minutes=15)
ADVISORY_AFTER = timedelta(minutes=90)
SAMPLE_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError)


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


def scoped_handoffs(
    posts: dict[str, team.InboxMessage], source: str, basis: object, handoffs: dict[str, Handoff]
) -> list[Handoff]:
    scope = {source, *topic_refs(posts[source], include_implements=True)}
    if isinstance(basis, str) and team.MESSAGE_OR_TOPIC.fullmatch(basis):
        scope.add(basis)
    return [
        handoff
        for handoff in handoffs.values()
        if handoff.state == "open"
        and (obligation := handoff.obligation_source) is not None
        and (obligation == source or scope & topic_refs(posts[obligation], include_implements=True))
    ]


def candidate_for(
    thread: team.InboxThread, observation: dict[str, Any], registered: dict[str, Owner]
) -> Candidate | None:
    """Require exact delivery identities and affirmative evidence from every observed participant."""
    if thread.get("resolved_at") or observation["state"] != "active" or observation["idle"] != "all_idle":
        return None
    source = observation["source"]
    posts = {message["id"]: message for message in thread["messages"]}
    if source not in posts or not team.THREAD_ID.fullmatch(source):
        return None
    participants = []
    progress = [stamp(message.get("updated_at") or message.get("created_at")) for message in thread["messages"]]
    for row in observation["hosts"]:
        if row["state"] != "idle" or len(row["sessions"]) != 1:
            return None
        participants.append(Owner(row["host"], row["sessions"][0]))
        completion = row["completion"]
        progress.append(stamp(completion["at"]))
        if "progress_at" in completion:
            progress.append(stamp(completion["progress_at"]))
    if not participants or set(participants) != set(registered.values()) or None in progress:
        return None
    last_progress = max(value for value in progress if value is not None)
    basis = observation["basis"]
    handoffs = project_handoffs(thread["messages"], registered_sessions=registered)
    assigned = {handoff.owner for handoff in scoped_handoffs(posts, source, basis, handoffs)}
    if not assigned:
        if not isinstance(basis, str) or basis.startswith("handoff "):
            return None
        assigned = {owner for owner in participants if owner.host == "agy"}
    if len(assigned) != 1 or not assigned.issubset(participants):
        return None
    (owner,) = assigned
    if owner.host not in team.STALL_WATCH_HOSTS:
        return None
    return Candidate(source, owner, tuple(participants), last_progress)


def lease_state(path: Path, project: Path) -> dict[str, Any]:
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return {"project": str(project), "epoch": None, "attempts": {}, "last_attempt": None}
    if state["project"] != str(project):
        raise ValueError("Stall supervisor belongs to a different Inbox project")
    return state


def degraded_status(thread: str, project: Path | None) -> dict[str, str] | None:
    """Read the current local diagnostic independently of the Inbox window."""
    try:
        state = json.loads((team.roster_dir(thread) / "stall.json").read_text())
        if not state["epoch"] or (project is not None and Path(state["project"]) != project.resolve()):
            return None
        degraded = state.get("degraded")
        if degraded and stamp(degraded.get("first_at")) and isinstance(degraded.get("reason"), str):
            return {"first_at": degraded["first_at"], "reason": degraded["reason"]}
    except OSError, ValueError, TypeError, KeyError, AttributeError:
        pass
    return None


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
            state.pop("degraded", None)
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
        self.problem: tuple[str, datetime] | None = None

    def coverage(self, thread: team.InboxThread) -> tuple[dict[str, Any], datetime] | None:
        for index, message in enumerate(thread["messages"], 1):
            team.validate_message(message, index)
            if message.get("thread_id", self.thread) != self.thread:
                return None
        sampled_at = datetime.now(UTC)
        observation = stall_evidence(thread, sampled_at)
        if not timedelta(0) <= datetime.now(UTC) - sampled_at <= MAX_SAMPLE_AGE:
            return None
        return observation, sampled_at

    def sample(
        self, thread: team.InboxThread, journal: Path, epoch: str, observation: dict[str, Any], sampled_at: datetime
    ) -> Sample | None:
        registered = registrations(self.thread, journal, project=self.project)
        candidate = candidate_for(thread, observation, registered)
        if candidate is None or not timedelta(0) <= datetime.now(UTC) - sampled_at <= MAX_SAMPLE_AGE:
            return None
        if sampled_at - candidate.progress < STALL_AFTER:
            return None
        return Sample(epoch, candidate, sampled_at, thread_fingerprint(thread))

    def tick(self, previous: Sample | None) -> tuple[Sample | None, bool]:
        epoch = lease_state(self.path, self.project)["epoch"]
        if epoch is None:
            return None, False
        try:
            sample, running, reason = self.check(previous, epoch)
        except SAMPLE_ERRORS:
            self.record_degradation(epoch, "Stall supervision could not read the Inbox or complete a sample.")
            raise
        self.record_degradation(epoch, reason)
        return sample, running

    def check(self, previous: Sample | None, epoch: str) -> tuple[Sample | None, bool, str | None]:
        thread = team.read_window_decisions(self.inbox, self.thread, self.project)
        if thread.get("resolved_at"):
            with team.lock(self.gate):
                state = lease_state(self.path, self.project)
                if state["epoch"] == epoch:
                    state["epoch"] = None
                    state.pop("degraded", None)
                    team.save(self.path, state)
            return None, False, None
        refresh_quota()
        journal = team.journal_for(self.project, data_dir=self.data)
        coverage = self.coverage(thread)
        if coverage is None:
            return None, True, "Stall supervision could not obtain a fresh sample."
        observation, sampled_at = coverage
        # Verified work rules out a wake without disabling the no-progress advisory.
        hosts = observation.get("hosts")
        covered = (
            observation.get("roster_known")
            and hosts
            and not observation.get("blockers")
            and all(row["state"] in {"idle", "working"} for row in hosts)
        )
        degraded = observation["state"] == "active" and observation.get("idle") == "unknown" and not covered
        reason = "Stall supervision cannot verify native idle coverage." if degraded else None
        self.advise(thread, journal, observation, epoch, sampled_at)
        sample = self.sample(thread, journal, epoch, observation, sampled_at)
        if sample is None:
            return None, True, reason
        if previous is None or previous.epoch != sample.epoch:
            return sample, True, reason
        if (previous.candidate, previous.fingerprint) != (sample.candidate, sample.fingerprint):
            # An edit can preserve its original timestamp. A changed live snapshot is new evidence.
            return replace(sample, changed_at=sample.observed_at), True, reason
        sample = replace(sample, changed_at=previous.changed_at)
        if not MIN_SAMPLE_GAP <= sample.observed_at - previous.observed_at <= MAX_SAMPLE_GAP or (
            sample.changed_at is not None and previous.observed_at - sample.changed_at < STALL_AFTER
        ):
            return sample, True, reason
        self.nudge(thread, journal, sample)
        return sample, True, reason

    def record_degradation(self, epoch: str, reason: str | None) -> None:
        now = datetime.now(UTC)
        first_at = self.problem[1] if self.problem and self.problem[0] == epoch else now
        self.problem = (epoch, first_at) if reason else None
        with team.lock(self.gate):
            state = lease_state(self.path, self.project)
            if state["epoch"] != epoch:
                return
            previous = state.get("degraded")
            if reason is None:
                if previous is not None:
                    del state["degraded"]
                    team.save(self.path, state)
            elif previous or now - first_at >= MIN_SAMPLE_GAP:
                degraded = {"first_at": previous["first_at"] if previous else first_at.isoformat(), "reason": reason}
                if previous != degraded:
                    state["degraded"] = degraded
                    team.save(self.path, state)

    def handoff_advisory(
        self,
        thread: team.InboxThread,
        observation: dict[str, Any],
        handoffs: dict[str, Handoff],
        registered: dict[str, Owner],
        advisories: dict[str, Any],
        sampled_at: datetime,
        already_routed: set[Owner],
    ) -> tuple[str, Owner, str] | None:
        """Select one undelivered advisory from exact open acceptances in this sample."""
        posts = {post["id"]: post for post in thread["messages"]}
        hosts = {row["host"]: row for row in observation.get("hosts", ())}
        for handoff_id, handoff in handoffs.items():
            owner, acceptance = handoff.owner, handoff.acceptance_source
            if (
                handoff.state != "open"
                or acceptance is None
                or registered.get(owner.session) != owner
                or not (self.roster / owner.host / owner.session / "enabled").is_file()
                or owner in already_routed
            ):
                continue
            row = hosts.get(owner.host, {})
            if owner.session in row.get("working_sessions", ()):
                continue
            scope = f"handoff/{acceptance}/{owner.host}/{owner.session}"
            if advisories.get(scope, {}).get("receipt"):
                continue
            accepted_at = stamp(posts[acceptance].get("created_at"))
            if accepted_at is None or not timedelta(0) <= sampled_at - accepted_at:
                continue
            observed = "idle" if row.get("sessions") == [owner.session] and row.get("state") == "idle" else "unknown"
            elapsed = age((sampled_at - accepted_at).total_seconds())
            return scope, owner, f"Open handoff {handoff_id} · {owner.host} · {observed} · accepted {elapsed} ago."
        return None

    def advise(
        self, thread: team.InboxThread, journal: Path, observation: dict[str, Any], epoch: str, sampled_at: datetime
    ) -> None:
        if observation["state"] != "active" or observation.get("person_wait"):
            return
        source = observation["source"]
        if not team.THREAD_ID.fullmatch(source):
            return
        hosts = observation.get("hosts", ())
        codex = next((row for row in hosts if row["host"] == "codex"), {})
        real_posts = [
            post
            for post in thread["messages"]
            if post["author"]["kind"] in ("agent", "person")
            and not (post.get("idempotency_key") or "").startswith(team.STALL_KEY_PREFIX)
        ]
        fingerprint = thread_fingerprint({"messages": real_posts})
        progress = [stamp(post.get("updated_at") or post.get("created_at")) for post in real_posts]
        dated = bool(progress) and all(at is not None and at <= sampled_at for at in progress)
        for row in hosts:
            completion = row.get("completion", {})
            for value in (row.get("progress_at"), completion.get("progress_at"), completion.get("at")):
                if (at := stamp(value)) is not None and at <= sampled_at:
                    progress.append(at)
        last_progress = max((at for at in progress if at is not None and at <= sampled_at), default=sampled_at)
        with team.lock(self.gate):
            state = lease_state(self.path, self.project)
            if state["epoch"] != epoch:
                return
            clock = state.get("advisory_progress")
            if clock is None or clock["fingerprint"] != fingerprint:
                # An observed edit with unchanged timestamps is still real journal activity.
                changed_at = sampled_at if clock is not None else last_progress
                clock = {"fingerprint": fingerprint, "at": changed_at.isoformat()}
                state["advisory_progress"] = clock
                team.save(self.path, state)
            if (changed_at := stamp(clock["at"])) is not None:
                last_progress = max(last_progress, changed_at)

            attempt = state["attempts"].get(source, {})
            for nudge in state["attempts"].values():
                if nudge.get("receipt") and (nudge_at := stamp(nudge.get("receipt_at") or state["last_attempt"])):
                    last_progress = max(last_progress, nudge_at)

            failures = codex.get("auth_failures", ())
            successful = codex.get("successful_turns", {})
            registered = registrations(self.thread, journal, project=self.project)
            auth_candidates = [
                (at, session)
                for failure in failures
                if failure.get("kind") == "unauthorized"
                and isinstance(session := failure.get("session"), str)
                and registered.get(session) == Owner("codex", session)
                and (at := stamp(failure.get("at"))) is not None
                and at <= sampled_at
            ]
            failed_at, auth_id = max(auth_candidates, default=(sampled_at, ""))
            advisories = state.setdefault("advisories", {})
            for session, at in successful.items():
                episode = advisories.get(session)
                if (
                    episode
                    and registered.get(session) == Owner("codex", session)
                    and (began := stamp(episode["at"]))
                    and (recovered := stamp(at))
                    and recovered > began
                ):
                    del advisories[session]
                    team.save(self.path, state)
            auth_owner = Owner("codex", auth_id) if auth_id else None
            sending_auth = bool(auth_id and not advisories.get(auth_id, {}).get("receipt"))
            scope = auth_id if sending_auth else source
            owner = auth_owner if sending_auth else None
            if sending_auth:
                text = "Codex authentication failed. Sign in again in Codex, then resume this workstream."
            else:
                generic = advisories.get(source)
                if generic and (began := stamp(generic["at"])) is not None and last_progress > began:
                    del advisories[source]
                    team.save(self.path, state)
                if not dated or sampled_at - last_progress < ADVISORY_AFTER:
                    return
                idle = observation.get("idle")
                unknown = idle == "unknown"
                already_routed = {auth_owner} if auth_owner is not None else set()
                if idle == "all_idle" and (candidate := candidate_for(thread, observation, registered)):
                    target = candidate.owner
                    target_key = f"{team.STALL_KEY_PREFIX}{self.thread}/{source}/{target.host}/{target.session}"
                    if (
                        not attempt or attempt["key"] == target_key and not attempt.get("receipt")
                    ) and team.watcher_status(self.roster / target.host / target.session) == "running":
                        already_routed.add(target)
                handoffs = project_handoffs(thread["messages"], registered_sessions=registered)
                advisement = self.handoff_advisory(
                    thread, observation, handoffs, registered, advisories, sampled_at, already_routed
                )
                if advisement and (unknown or idle == "all_idle"):
                    scope, owner, detail = advisement
                else:
                    posts = {post["id"]: post for post in thread["messages"]}
                    if (
                        auth_owner is not None
                        or not (unknown or attempt.get("receipt"))
                        or source not in posts
                        or scoped_handoffs(posts, source, observation.get("basis"), handoffs)
                    ):
                        return
                    detail = ""
                reasons = sorted({reason for row in hosts for reason in row.get("reasons", ())})
                minutes = ADVISORY_AFTER // timedelta(minutes=1)
                text = f"Workstreams could not verify progress for at least {minutes} minutes."
                if detail:
                    text += f" {detail}"
                if reasons:
                    text += f" Observed: {', '.join(reasons)}."

            previous = advisories.get(scope)
            if previous and previous.get("receipt"):
                return
            current = team.read_window_decisions(self.inbox, self.thread, self.project)
            if (
                current.get("resolved_at")
                or thread_fingerprint(current) != thread_fingerprint(thread)
                or not timedelta(0) <= datetime.now(UTC) - sampled_at <= MAX_SAMPLE_AGE
            ):
                return
            if owner is not None and (
                registrations(self.thread, journal, project=self.project).get(owner.session) != owner
                or not sending_auth
                and not (self.roster / owner.host / owner.session / "enabled").is_file()
            ):
                return
            if previous is None:
                previous = {
                    "at": (failed_at if sending_auth else sampled_at).isoformat(),
                    "key": f"{team.STALL_KEY_PREFIX}{self.thread}/{source}{team.STALL_ADVISORY_SEGMENT}{uuid4()}",
                    "body": f"To: person\n\n{text}",
                }
                advisories[scope] = previous
                team.save(self.path, state)
            previous["receipt"] = self.send(previous["key"], previous["body"], "advisory")
            team.save(self.path, state)

    def send(self, key: str, body: str, label: str) -> str:
        """Append inside the supervisor's gate and verify the exact thread receipt."""
        receipt = team.send_launcher_message(
            {"project_path": str(self.project), "reply_to": self.thread, "body": body, "idempotency_key": key},
            timeout=5,
        )
        if (
            not isinstance(receipt, dict)
            or receipt.get("thread_id") != self.thread
            or not isinstance(receipt.get("message_id"), str)
            or not team.THREAD_ID.fullmatch(receipt["message_id"])
        ):
            raise ValueError(f"Stall {label} unconfirmed")
        return receipt["message_id"]

    def owner_still_idle(self, owner: Owner, row: dict[str, Any]) -> bool:
        """Refresh the exact native root against the transcript from the full idle sample."""
        if not (snapshot := row.get("root_snapshot")):
            return False
        version, latest = snapshot
        prior = row["completion"]
        ended = stamp(prior["at"])
        if ended is None:
            return False
        deadline = monotonic() + STATUS_NATIVE_SECONDS
        now = datetime.now(UTC)
        try:
            registration = json.loads((self.roster / owner.host / owner.session / "registration.json").read_text())
            log = Path(registration["log"]).expanduser()
            if not log.is_absolute() or file_version(log) != version:
                return False
            if owner.host == "agy":
                boundary = agy_idle(log, owner.session, latest, now, deadline=deadline, root_only=True)
            else:
                boundary = codex_idle(
                    log,
                    owner.session,
                    CodexTerminal(prior["kind"], ended, {}),
                    now,
                    STATUS_LOG_BYTES,
                    deadline=deadline,
                    root_only=True,
                )
            return (
                boundary is not None
                and boundary["kind"] == prior["kind"]
                and stamp(boundary["at"]) == ended
                and file_version(log) == version
                and monotonic() < deadline
            )
        except OSError, ValueError, KeyError, TypeError, sqlite3.Error:
            return False

    def nudge(self, thread: team.InboxThread, journal: Path, sample: Sample) -> None:
        # Native reads can take time. Do them before the pause/send gate, and reject any intervening progress.
        coverage = self.coverage(thread)
        if coverage is None:
            return
        fresh = self.sample(thread, journal, sample.epoch, *coverage)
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
            if (
                any(
                    not (self.roster / row.host / row.session / "enabled").is_file()
                    for row in fresh.candidate.participants
                )
                or team.watcher_status(self.roster / owner.host / owner.session) != "running"
            ):
                return
            observed, _ = coverage
            (owner_row,) = (
                row for row in observed["hosts"] if row["host"] == owner.host and row["sessions"] == [owner.session]
            )
            if not self.owner_still_idle(owner, owner_row):
                return
            now = datetime.now(UTC)
            if not timedelta(0) <= now - fresh.observed_at <= MAX_SAMPLE_AGE:
                return
            # Pin the recipient and stable transport key before a crash or uncertain reply can occur.
            state["last_attempt"] = now.isoformat()
            state["attempts"][source] = {"key": key}
            team.save(self.path, state)
            state["attempts"][source]["receipt"] = self.send(key, team.stall_body(owner.host, source), "nudge")
            state["attempts"][source]["receipt_at"] = datetime.now(UTC).isoformat()
            team.save(self.path, state)


def main() -> None:
    thread, project, descriptor = sys.argv[1:]
    loaded = team.loaded_release_stamp()
    with os.fdopen(int(descriptor)) as guard:
        if not os.path.samestat(os.fstat(guard.fileno()), (team.roster_dir(thread) / "stall-run.lock").stat()):
            raise ValueError("Stall supervision requires the workspace run lock")
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = Path(subprocess.check_output(["plannotator", "data-dir"], text=True, timeout=2).strip())
        supervisor = Supervisor(thread, Path(project), data)
        reload = team.ReleaseReload(
            "stall_supervisor",
            [thread, project, descriptor],
            lambda: lease_state(supervisor.path, supervisor.project)["epoch"],
            loaded,
            guard.fileno(),
        )
        previous = last_error = None
        while True:
            try:
                reload.poll()
                previous, running = supervisor.tick(previous)
            except SAMPLE_ERRORS as exc:
                frame = extract_tb(exc.__traceback__)[-1]
                error = f"{type(exc).__name__} in {Path(frame.filename).name}:{frame.lineno} ({frame.name})"
                if error != last_error:
                    print(
                        f"{datetime.now(UTC).isoformat()} "
                        f"Stall supervisor could not sample or send for {thread}: {error}.",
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
