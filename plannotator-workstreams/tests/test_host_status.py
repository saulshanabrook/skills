from plannotator_workstreams.workspace import print_status


def test_plain_status_reports_host_presence_pause_and_auth_diagnostics(capsys):
    observation = {
        "idle": "all_idle",
        "quota": {},
        "sessions": [
            {
                "host": "codex",
                "session": "codex-session",
                "presence": "live",
                "delivery_enabled": True,
                "idle": "idle",
                "watcher": "stale",
                "auth_failure": {"kind": "unauthorized", "at": "2026-11-30T07:29:59Z"},
                "auth_current": True,
            },
            {"host": "claude", "presence": "live", "delivery_enabled": False, "idle": "unknown"},
            {"host": "agy", "presence": "offline", "delivery_enabled": True, "idle": "unknown"},
        ],
        "stall_supervisor": {"first_at": "2026-11-30T07:10:00Z", "reason": "Inbox did not respond"},
    }
    evidence = {
        "aim": None,
        "recent_person_posts": [],
        "card_coverage": "unknown",
        "open_questions": [],
        "owed": [],
        "handoffs": [],
        "topics": [],
    }
    print_status({"thread_id": "msg_start", "name": "Agent status"}, observation, evidence)
    lines = capsys.readouterr().out.splitlines()
    assert "Hosts · codex live/idle · claude live/unknown (paused) · agy offline/unknown" in lines
    assert "Inbox sampling degraded since 2026-11-30T07:10:00Z · Inbox did not respond" in lines
    assert "Codex push watcher stale. · codex-session" in lines
    assert "Codex authentication failed. Sign in again in Codex. · 2026-11-30T07:29:59Z" in lines
    assert "All expected hosts idle" in lines
    assert "Open questions ? · Owed ? · Open handoffs 0" in lines
    assert "Question coverage unknown · counts may be incomplete" in lines
