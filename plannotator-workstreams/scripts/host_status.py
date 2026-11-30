"""Read registered native sessions and their last posts for the status view."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json

import team
from session_live import is_session_live


def host_status(thread, now=None, *, entries=()):
    now = now or datetime.now(timezone.utc)
    registrations = []
    for entry in sorted(team.roster_dir(thread["thread_id"]).glob("*/*/registration.json")):
        try:
            registration = json.loads(entry.read_text(encoding="utf-8"))
            host = registration["host"]
            session = registration["session"]
            if host in team.HOSTS and isinstance(session, str):
                registrations.append((host, session, entry.parent, registration))
        except (OSError, KeyError, TypeError, ValueError):
            continue

    if not registrations:
        return ""
    sessions = {session for _, session, _, _ in registrations}
    topic_rows = defaultdict(set)
    open_rows = set()
    for row, entry in enumerate(entries, 1):
        if entry.stage not in ("Shipped", "Closed", "Superseded", "Withdrawn", "Waiting") and (
                not entry.agreement or not entry.agreement.no_delivery):
            open_rows.add(row)
        related = {entry.message_id}
        if entry.topic:
            related.update(entry.topic.sources)
            related.update(entry.topic.revisions)
        related.update(report.source["id"] for report in entry.deliveries)
        related.update(check.source["id"] for check in entry.checks)
        for mid in related:
            topic_rows[mid].add(row)

    newest = {}
    newest_topic = {}
    for message in thread["messages"]:
        author = message.get("author") or {}
        session = author.get("session")
        if author.get("kind") != "agent" or not isinstance(session, str) or session not in sessions:
            continue
        try:
            stamp = datetime.fromisoformat(message["created_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                continue
        except (AttributeError, KeyError, ValueError):
            continue
        if session not in newest or newest[session] <= stamp:
            newest[session] = stamp
        if session not in newest_topic or newest_topic[session][0] <= stamp:
            rows = topic_rows.get(message.get("id"))
            if rows is None:
                headers, *_ = team.record_headers(message.get("body") or "")
                if not set(headers).intersection(("topic", "implements", "resolves")):
                    continue
            newest_topic[session] = (stamp, rows or set())

    counts = Counter(host for host, _, _, _ in registrations)
    parts = []
    for host, session, directory, registration in registrations:
        label = f"{host}/{session[:8]}" if counts[host] > 1 else host
        try:
            presence = "live" if is_session_live(registration) else "offline"
        except (OSError, ValueError):
            presence = "presence unknown"
        if not (directory / "enabled").exists():
            presence += ", delivery paused"
        if session in newest:
            minutes = max(0, int((now - newest[session]).total_seconds() // 60))
            if minutes < 60:
                age = f"{minutes}m"
            elif minutes < 1440:
                age = f"{minutes // 60}h"
            else:
                age = f"{minutes // 1440}d"
            last = f"{age} ago"
        else:
            last = "no post"
        topic = ""
        if session in newest_topic:
            _, rows = newest_topic[session]
            if len(rows) == 1 and rows <= open_rows:
                row, = rows
                topic = f" · last topic #{row}"
        parts.append(f"{label} {presence}, {last}{topic}")
    return "Hosts (last post) · " + "  |  ".join(parts)
