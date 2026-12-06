import argparse
import asyncio
import contextlib
import fcntl
import io
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from base64 import b64decode
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from rich.cells import cell_len
from textual.widgets import Static

from plannotator_workstreams import native_session, workspace
from plannotator_workstreams import workstream_quota as quota
from plannotator_workstreams.decision_browser import DecisionBrowser


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.thread = "msg_first"
        self.title = "Team's migration"
        self.journal = self.root / "messages.jsonl"
        self.add_thread(self.thread, self.title)
        self.patch(workspace.team, "journal_for", return_value=self.journal)
        self.patch(workspace.shutil, "which", side_effect=lambda host: f"/bin/{host}")
        self.patch(workspace, "is_session_live", return_value=False)
        self.patch(workspace, "launch_directory", side_effect=lambda reg: Path(reg["cwd"]) if reg.get("cwd") else None)
        self.stall_start = self.patch(workspace.stall_supervisor, "start")
        self.stall_pause = self.patch(workspace.stall_supervisor, "pause")
        env = patch.dict(os.environ, XDG_STATE_HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)

    def patch(self, *args, **kwargs):
        mock = patch.object(*args, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def add_thread(self, thread, title, **fields):
        record = {"id": thread, "thread_id": thread, "thread_name": title, **fields}
        with self.journal.open("a") as stream:
            stream.write(json.dumps({"seq": 1, "kind": "message", "record": record}) + "\n")

    def register(self, host, cwd=None, *, thread=None, project=None):
        sid = str(uuid4())
        thread = thread or self.thread
        folder = workspace.team.roster_dir(thread) / host / sid
        folder.mkdir(parents=True)
        registration = {
            "host": host,
            "session": sid,
            "thread": thread,
            "project": str(project or self.root),
            "journal": str(self.journal),
        }
        if cwd:
            registration["cwd"] = str(cwd)
        (folder / "registration.json").write_text(json.dumps(registration))
        (folder / "enabled").touch()
        return sid

    def plan(self, action, **kwargs):
        options = dict(
            thread=self.thread,
            project=self.root,
            host=[],
            session=[],
            cwd=[],
            dry_run=False,
            task=None,
            no_codex_memory=False,
            agy_model=workspace.DEFAULT_AGY_MODEL,
        )
        return workspace.launch_plan(argparse.Namespace(action=action, **(options | kwargs)))

    def test_start_disables_memories_only_for_codex_when_requested(self):
        default = dict(self.plan("start", dry_run=True))
        scoped = self.plan("start", no_codex_memory=True, dry_run=True)
        for name, command in scoped:
            with self.subTest(pane=name):
                if name.endswith(" (codex)"):
                    actual = shlex.split(command)
                    i = actual.index("--disable")
                    self.assertEqual(actual[i : i + 2], ["--disable", "memories"])
                    self.assertEqual(actual[:i] + actual[i + 2 :], shlex.split(default[name]))
                else:
                    self.assertEqual(command, default[name])

    def test_thread_id_does_not_match_a_title(self):
        missing = "msg_missing"
        self.add_thread("msg_other", missing)
        self.register("agy", self.root, thread="msg_other")
        with self.assertRaisesRegex(ValueError, "Expected one Inbox thread"):
            workspace.resolve_thread(missing, self.root)
        with self.assertRaisesRegex(ValueError, "No registered workstream"):
            workspace.resolve_thread(missing, self.root, registered=True)

    def test_orchestration_opt_in_applies_to_launch_and_resume_and_can_be_revoked(self):
        def config(*args):
            output = io.StringIO()
            with patch.object(sys, "argv", ["workstream", "config", *args]), contextlib.redirect_stdout(output):
                workspace.main()
            return output.getvalue().strip()

        self.assertEqual(config("get", "orchestration"), "ask")
        self.assertEqual(config("set", "orchestration", "allow"), "allow")
        hosts = list(workspace.team.HOSTS)
        grant = (
            "The person allows multi-agent orchestration (Workflow, Swarm) "
            "for this launch, within host approval limits."
        )
        started = self.plan("start", host=hosts, dry_run=True)
        for host in hosts:
            self.register(host, self.root)
        resumed = self.plan("resume", host=hosts, dry_run=True)
        for action, panes in (("start", started), ("resume", resumed)):
            for host, (_, command) in zip(hosts, panes, strict=True):
                with self.subTest(action=action, host=host):
                    if host == "claude":
                        self.assertTrue(shlex.split(command)[-1].endswith(grant))
                    else:
                        self.assertNotIn(grant, command)
        self.assertEqual(config("set", "orchestration", "ask"), "ask")
        self.assertNotIn(grant, self.plan("resume", host=["claude"], dry_run=True)[0][1])

    def test_orchestration_offer_only_on_first_interactive_start(self):
        setting = workspace.team.workstreams_state_dir() / "orchestration.json"
        with (
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.object(sys.stdout, "isatty", return_value=True),
            patch("builtins.input", return_value="") as ask,
        ):
            self.plan("start", dry_run=True)
            self.assertFalse(setting.exists())
            ask.assert_not_called()
            self.plan("start")
            self.plan("start")
            ask.assert_called_once()
        self.assertEqual(json.loads(setting.read_text()), "ask")

    def test_noninteractive_launch_does_not_opt_in_or_create_settings(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch("builtins.input") as ask:
            panes = self.plan("start")
        ask.assert_not_called()
        self.assertFalse((workspace.team.workstreams_state_dir() / "orchestration.json").exists())
        self.assertTrue(all(workspace.ORCHESTRATION_PROMPT not in shlex.split(command) for _, command in panes))

    def test_start_sends_task_to_existing_agy_without_launching_or_prompting(self):
        for host in workspace.team.HOSTS:
            self.register(host, self.root)
        self.patch(workspace, "is_session_live", return_value=True)
        send = self.patch(
            workspace, "send_launcher_message", return_value={"thread_id": self.thread, "message_id": "msg_delivered"}
        )
        with (
            patch("builtins.input") as ask,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(self.plan("start", task="Investigate"), [])
        ask.assert_not_called()
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0]["body"], "To: agy\n\nInvestigate")

    def test_start_targets_agy_for_focus_without_reordering_panes(self):
        run = self.patch(workspace.subprocess, "run")
        with (
            patch.dict(os.environ, PATH="/caller tools/bin:/usr/bin"),
            patch.object(
                sys,
                "argv",
                [
                    "workspace",
                    "start",
                    self.title,
                    "--project",
                    str(self.root),
                    "--layout",
                    "tabs",
                    "--host",
                    "codex",
                    "--host",
                    "agy",
                    "--host",
                    "claude",
                ],
            ),
        ):
            workspace.main()
        launch = run.call_args.args[0]
        self.assertEqual(launch[3:5], ["tabs", "2"])
        self.assertEqual(len(launch[5:]), 3)
        for cmd, host in zip(launch[5:], ("codex", "agy", "claude"), strict=True):
            script = b64decode(shlex.split(cmd)[-1]).decode()
            self.assertEqual(
                shlex.split(script.splitlines()[0])[:2],
                ["export", f"PATH=/caller tools/bin:/usr/bin:{Path(sys.executable).parent}:/opt/homebrew/bin"],
            )
            self.assertIn(f"/bin/{host}", script)

    def test_real_launch_records_the_attempt_even_if_iterm_fails(self):
        prior = self.register("claude", self.root)
        receipts = workspace.team.roster_dir(self.thread) / "startup"
        directory = self.root / "agy project"
        directory.mkdir()
        failures = iter(
            (
                subprocess.CalledProcessError(
                    1, ["/usr/bin/osascript"], stderr="Not authorized to send Apple events to iTerm2. (-1743)\n"
                ),
                FileNotFoundError(2, "No such file or directory", "/usr/bin/osascript"),
            )
        )

        def fail(command, *, check, stderr, text):
            self.assertEqual(command[0], "/usr/bin/osascript")
            self.assertTrue(check)
            self.assertEqual(stderr, subprocess.PIPE)
            self.assertTrue(text)
            unmarked = [
                path for path in receipts.glob("*.json") if "dispatch_failure" not in json.loads(path.read_text())
            ]
            self.assertEqual(len(unmarked), 1)
            raise next(failures)

        run = self.patch(workspace.subprocess, "run", side_effect=fail)
        with patch.object(
            sys,
            "argv",
            [
                "workspace",
                "start",
                self.thread,
                "--project",
                str(self.root),
                "--host",
                "agy",
                "--host",
                "claude",
                "--cwd",
                f"agy={directory}",
                "--cwd",
                f"claude={self.root}",
            ],
        ):
            for _ in range(2):
                with contextlib.redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit) as result:
                    workspace.main()
                self.assertEqual(result.exception.code, 1)
                error = output.getvalue()
                self.assertIn("Install iTerm2", error)
                self.assertIn("Privacy & Security → Automation", error)
                self.assertIn(f"join Inbox thread {self.thread}", error)
                self.assertIn(f"cd -- {shlex.quote(str(directory))} && /bin/agy", error)
                self.assertIn("--dry-run", error)
        self.assertEqual(run.call_count, 2)
        paths = sorted(receipts.glob("*.json"))
        self.assertEqual(len(paths), 2)
        outcomes = []
        for path in paths:
            receipt = json.loads(path.read_text())
            outcomes.append(receipt["dispatch_failure"])
            self.assertEqual(receipt["attempt_id"], path.stem)
            self.assertEqual(UUID(path.stem).version, 4)
            self.assertEqual(datetime.fromisoformat(receipt["started_at"]).tzinfo, UTC)
            self.assertEqual(receipt["project"], str(self.root))
            self.assertEqual(
                receipt["hosts"],
                {
                    "agy": {
                        "cwd": str(directory),
                        "resumed_session": None,
                        "expects_hello": True,
                        "prior_sessions": [],
                    },
                    "claude": {
                        "cwd": str(self.root),
                        "resumed_session": None,
                        "expects_hello": True,
                        "prior_sessions": [prior],
                    },
                },
            )
        self.assertCountEqual(outcomes, [{"returncode": 1}, {"errno": 2}])

    def test_dispatch_error_survives_failure_to_update_the_attempt_receipt(self):
        self.patch(workspace.subprocess, "run", side_effect=OSError("iTerm dispatch failed"))
        original_save = workspace.team.save

        def save(path, record):
            if "dispatch_failure" in record:
                raise OSError("receipt update failed")
            original_save(path, record)

        write = self.patch(workspace.team, "save", side_effect=save)
        output = io.StringIO()
        with (
            patch.object(
                sys, "argv", ["workspace", "start", self.thread, "--project", str(self.root), "--host", "agy"]
            ),
            contextlib.redirect_stderr(output),
            self.assertRaises(SystemExit),
        ):
            workspace.main()
        self.assertEqual(write.call_count, 2)
        self.assertTrue(output.getvalue().endswith("iTerm dispatch failed\n"))
        (path,) = (workspace.team.roster_dir(self.thread) / "startup").glob("*.json")
        self.assertNotIn("dispatch_failure", json.loads(path.read_text()))

    def test_dry_run_previews_hello_without_dispatching_or_recording_attempt(self):
        run = self.patch(workspace.subprocess, "run")
        create = self.patch(workspace, "create_thread")
        with (
            patch.object(
                sys,
                "argv",
                ["workspace", "start", "New plan", "--project", str(self.root), "--host", "agy", "--dry-run"],
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            workspace.main()
        self.assertIn("Would create Inbox thread 'New plan'", output.getvalue())
        self.assertIn("Hello: registered and subscribed", output.getvalue())
        self.assertFalse(workspace.team.workstreams_state_dir().exists())
        run.assert_not_called()
        create.assert_not_called()
        self.stall_start.assert_not_called()

    def test_resume_leaves_focus_to_iterm_even_when_opening_agy(self):
        sid = self.register("agy", self.root)
        run = self.patch(workspace.subprocess, "run")
        with patch.object(sys, "argv", ["workspace", "resume", self.title, "--project", str(self.root)]):
            workspace.main()
        self.stall_start.assert_called_once_with(self.thread, self.root)
        self.assertEqual(run.call_args.args[0][3:5], ["split", "0"])
        (receipt,) = (workspace.team.roster_dir(self.thread) / "startup").glob("*.json")
        expected = json.loads(receipt.read_text())["hosts"]["agy"]
        self.assertEqual(expected["resumed_session"], sid)
        self.assertFalse(expected["expects_hello"])

    def test_start_without_task_or_agy_focuses_the_first_launched_host(self):
        launch = self.patch(workspace.subprocess, "run")
        with patch.object(
            sys,
            "argv",
            ["workstream", "start", self.thread, "--project", str(self.root), "--host", "codex", "--host", "claude"],
        ):
            workspace.main()
        self.assertEqual(launch.call_args.args[0][3:5], ["split", "1"])

    def test_interactive_start_opens_status_and_the_matching_inbox_thread(self):
        run = self.patch(
            workspace.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "http://localhost:4321\n")
        )
        isolated = str(self.root / "isolated Inbox data")
        settings = workspace.team.workstreams_state_dir() / "orchestration.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('"ask"')
        with (
            patch.object(
                sys, "argv", ["workstream", "start", self.thread, "--project", str(self.root), "--host", "agy"]
            ),
            patch.object(sys, "platform", "darwin"),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch.dict(os.environ, CI="", SSH_CONNECTION="", PLANNOTATOR_DATA_DIR=isolated, GH_TOKEN="never-forward"),
            contextlib.redirect_stdout(io.StringIO()) as output,
            patch.object(output, "isatty", return_value=True),
        ):
            workspace.main()
        agent, status, inbox = run.call_args_list
        self.assertEqual(agent.args[0][2], workspace.ITERM)
        self.assertEqual(status.args[0][2:4], [workspace.ITERM_STATUS, self.thread])
        script = b64decode(shlex.split(status.args[0][4])[-1]).decode()
        agent_script = b64decode(shlex.split(agent.args[0][5])[-1]).decode()
        for pane in (agent_script, script):
            self.assertIn(f"PLANNOTATOR_DATA_DIR={shlex.quote(isolated)}", pane)
            self.assertIn(f"XDG_STATE_HOME={shlex.quote(os.environ['XDG_STATE_HOME'])}", pane)
            self.assertNotIn("never-forward", pane)
        self.assertIn(
            f"plannotator_workstreams.workspace status {self.thread} --project {shlex.quote(str(self.root))}", script
        )
        self.assertEqual(inbox.args[0], ["plannotator", "inbox", "--open", self.thread])
        self.assertEqual(inbox.kwargs["env"]["PLANNOTATOR_INBOX_CONNECT"], "0")
        self.assertIn(f"workstream status {self.thread}", output.getvalue())
        self.assertIn("Inbox: http://localhost:4321", output.getvalue())

    def test_homebrew_launcher_keeps_project_python_ahead_of_workstreams_runtime(self):
        runtime = Path(sys.executable).parent
        with patch.dict(
            os.environ,
            {
                "PATH": f"{runtime}:/project/bin:/usr/bin",
                "PLANNOTATOR_WORKSTREAMS_SKILL_DIR": "/formula/skill",
                "UV_PROJECT_ENVIRONMENT": str(runtime.parent),
            },
            clear=True,
        ):
            assignments = shlex.split(workspace.pane_environment())
        self.assertEqual(assignments, ["export", "PATH=/project/bin:/usr/bin:/opt/homebrew/bin"])

    def test_pane_bootstrap_anchors_relative_roots_and_clears_unselected_roots(self):
        with patch.dict(os.environ, {"PLANNOTATOR_DATA_DIR": "relative Inbox"}, clear=True):
            script = b64decode(shlex.split(workspace.iterm_command("status", "true"))[-1]).decode()
        self.assertIn(f"PLANNOTATOR_DATA_DIR={shlex.quote(str(Path('relative Inbox').absolute()))}", script)
        self.assertIn("\nunset XDG_STATE_HOME\n", script)

    def test_ci_and_remote_starts_only_print_surface_commands(self):
        run = self.patch(workspace.subprocess, "run")
        for env in ({"CI": "true"}, {"SSH_CONNECTION": "example"}):
            with (
                self.subTest(env=env),
                patch.object(sys, "platform", "darwin"),
                patch.object(sys.stdin, "isatty", return_value=True),
                patch.dict(os.environ, env),
                contextlib.redirect_stdout(io.StringIO()) as output,
                patch.object(output, "isatty", return_value=True),
            ):
                workspace.show_start_surfaces(self.thread, self.title, self.root)
                self.assertIn(f"workstream status {self.thread}", output.getvalue())
                self.assertIn(f"plannotator inbox --open {self.thread}", output.getvalue())
        run.assert_not_called()

    def test_exact_resume_by_name_and_per_host_directory(self):
        first_dir = self.root / "one host's checkout"
        first_dir.mkdir()
        second_dir = self.root / "override"
        second_dir.mkdir()
        codex_id = self.register("codex", first_dir)
        claude_id = self.register("claude", first_dir)
        aliased = self.root / "logical checkout"
        aliased.symlink_to(first_dir)
        agy_id = self.register("agy", aliased)
        plan = self.plan("resume", thread=self.title, cwd=[f"claude={second_dir}"])
        self.assertEqual(
            [(label, shlex.split(cmd)) for label, cmd in plan],
            [
                (
                    f"{self.title} (codex)",
                    [
                        "cd",
                        "--",
                        str(first_dir),
                        "&&",
                        "/bin/codex",
                        "resume",
                        "--sandbox",
                        "danger-full-access",
                        "--ask-for-approval",
                        "never",
                        "--config",
                        'model_reasoning_effort="medium"',
                        "--config",
                        "tui.notifications=false",
                        "--config",
                        "notify=[]",
                        codex_id,
                    ],
                ),
                (
                    f"{self.title} (claude)",
                    [
                        "cd",
                        "--",
                        str(second_dir),
                        "&&",
                        "/bin/claude",
                        "--dangerously-skip-permissions",
                        "--effort",
                        "medium",
                        "--name",
                        self.title,
                        "--model",
                        "sonnet",
                        "--settings",
                        '{"preferredNotifChannel":"notifications_disabled"}',
                        "--resume",
                        claude_id,
                    ],
                ),
                (
                    f"{self.title} (agy)",
                    [
                        "cd",
                        "--",
                        str(aliased),
                        "&&",
                        "/bin/agy",
                        "--dangerously-skip-permissions",
                        "--settings",
                        '{"notifications":false}',
                        "--model",
                        "gemini-4-neon-high",
                        "--conversation",
                        agy_id,
                    ],
                ),
            ],
        )

    def test_ambiguous_session_requires_explicit_selection(self):
        self.register("codex", self.root)
        chosen = self.register("codex", self.root)
        self.register("claude", self.root)
        with self.assertRaisesRegex(ValueError, "Choose a registered codex"):
            self.plan("resume")
        ((_, cmd),) = self.plan("resume", session=[f"codex={chosen}"])
        self.assertEqual(shlex.split(cmd)[-1], chosen)

    def test_new_agents_receive_join_prompt_and_bypass_permissions(self):
        alias = self.root / "project alias"
        alias.symlink_to(self.root)
        plan = self.plan("start", host=["codex", "claude", "agy"], project=alias)
        for host, (_, cmd) in zip(workspace.team.HOSTS, plan, strict=False):
            args = shlex.split(cmd)[4:]
            self.assertEqual(args[0], f"/bin/{host}")
            if host == "codex":
                self.assertEqual(args[1:5], ["--sandbox", "danger-full-access", "--ask-for-approval", "never"])
                self.assertIn('model_reasoning_effort="medium"', args)
            else:
                self.assertIn("--dangerously-skip-permissions", args)
            if host == "claude":
                self.assertEqual(args[args.index("--effort") + 1], "medium")
                self.assertEqual(args[args.index("--model") + 1], "sonnet")
            elif host == "agy":
                self.assertEqual(args[args.index("--model") + 1], "gemini-4-neon-high")
                self.assertNotIn("--effort", args)
            self.assertIn(f"join Inbox thread {self.thread} in {shlex.quote(str(alias))}", args[-1])
            self.assertIn("'Hello: registered and subscribed' before triaging work", args[-1])
        self.assertIn("--prompt-interactive", shlex.split(plan[2][1]))

    def test_start_reopens_unregistered_native_sessions_and_asks_them_to_join(self):
        self.patch(workspace, "launch_directory", wraps=native_session.launch_directory)
        project = self.root / "saved checkout"
        project.mkdir()
        codex_id, claude_id, agy_id = [str(uuid4()) for _ in range(3)]
        with patch.dict(
            os.environ,
            CODEX_HOME=str(self.root),
            CLAUDE_CONFIG_DIR=str(self.root),
            ANTIGRAVITY_APP_DATA_DIR=str(self.root),
        ):
            codex_log = self.root / "sessions/2026/11/28" / f"rollout-{codex_id}.jsonl"
            claude_log = self.root / "projects/example" / f"{claude_id}.jsonl"
            agy_log = self.root / "brain" / agy_id / ".system_generated/logs/transcript.jsonl"
            for path, row in [
                (codex_log, {"type": "session_meta", "payload": {"id": codex_id, "cwd": str(project)}}),
                (claude_log, {"sessionId": claude_id, "isSidechain": False, "cwd": str(project)}),
                (agy_log, {}),
            ]:
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(row) + "\n")
            with contextlib.closing(sqlite3.connect(self.root / "conversation_summaries.db")) as db:
                db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
                db.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (agy_id, json.dumps([project.as_uri()])))
                db.commit()
            selections = [f"codex={codex_id}", f"claude={claude_id}", f"agy={agy_id}"]
            plan = self.plan("start", session=selections)
            for (_, cmd), sid, flag in zip(
                plan, [codex_id, claude_id, agy_id], ["resume", "--resume", "--conversation"], strict=False
            ):
                args = shlex.split(cmd)
                self.assertEqual(args[2], str(project))
                self.assertIn(flag, args[:-1])
                suffix = [sid, "--prompt-interactive"] if sid == agy_id else [sid]
                self.assertEqual(args[-len(suffix) - 1 : -1], suffix)
                self.assertIn(f"join Inbox thread {self.thread}", args[-1])
                self.assertIn("Register this session, subscribe", args[-1])
                if sid == codex_id:
                    self.assertEqual(args[args.index("--config") + 1], 'model_reasoning_effort="medium"')
                elif sid == claude_id:
                    self.assertEqual(args[args.index("--effort") + 1], "medium")
                    self.assertEqual(args[args.index("--model") + 1], "sonnet")
                else:
                    self.assertEqual(args[args.index("--model") + 1], "gemini-4-neon-high")
                    self.assertNotIn("--effort", args)
            workspace.is_session_live.return_value = True
            with contextlib.redirect_stderr(io.StringIO()) as messages:
                self.assertEqual(self.plan("start", session=[f"claude={claude_id}"]), [])
            self.assertIn(f"{claude_id} is already active", messages.getvalue())
            self.assertFalse(workspace.team.roster_dir(self.thread).exists())

    def test_start_from_linked_worktree_resolves_primary_inbox_project(self):
        primary = self.root / "primary repo"
        linked = self.root / "linked checkout"
        subprocess.run(["git", "init", "-q", str(primary)], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(primary),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "Initial",
                "--allow-empty",
                "--no-gpg-sign",
            ],
            check=True,
        )
        subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "--detach", str(linked)], check=True)
        local_journal = self.root / "worktree.jsonl"
        local_journal.write_text("")
        self.patch(workspace.Path, "cwd", return_value=linked)

        def find_journal(project):
            if project == primary:
                return self.journal
            raise workspace.team.ProjectJournalMissing("Missing project journal")

        workspace.team.journal_for.side_effect = find_journal
        with self.assertRaisesRegex(ValueError, "Missing project journal"):
            self.plan("start", project=linked, host=["codex"])
        for lookup in (find_journal, lambda project: self.journal if project == primary else local_journal):
            workspace.team.journal_for.side_effect = lookup
            ((_, command),) = self.plan("start", thread=self.title, project=None, host=["codex"])
            self.assertEqual(shlex.split(command)[2], str(linked))
            self.assertIn(f"join Inbox thread {self.thread} in {shlex.quote(str(primary))}", shlex.split(command)[-1])
        with self.assertRaises(ValueError) as error:
            self.plan("start", thread="msg_missing", project=None, host=["codex"])
        self.assertIn(f"{linked} or its main checkout {primary}", str(error.exception))
        create = self.patch(workspace, "create_thread", return_value=("msg_created", primary))
        with contextlib.redirect_stdout(io.StringIO()):
            ((_, command),) = self.plan("start", thread="New worktree task", project=None, host=["codex"])
        create.assert_called_once_with("New worktree task", primary)
        self.assertEqual(shlex.split(command)[2], str(linked))

    def test_start_rejects_unknown_native_session_even_with_directory_override(self):
        sid = str(uuid4())
        with (
            patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.root)),
            self.assertRaisesRegex(ValueError, f"Cannot find a unique native claude session {sid}"),
        ):
            self.plan("start", session=[f"claude={sid}"], cwd=[f"claude={self.root}"])

    def test_ambiguous_title_requires_id(self):
        self.add_thread("msg_second", self.title)
        with self.assertRaisesRegex(ValueError, "Expected one Inbox thread"):
            self.plan("start", thread=self.title, host=["codex"])
        self.assertEqual(len(self.plan("start", thread="msg_second", host=["codex"])), 1)

    def test_start_creates_a_named_thread_without_inheriting_agent_identity(self):
        workspace.team.journal_for.side_effect = workspace.team.ProjectJournalMissing("No journal")
        canonical = self.root / "canonical project"
        canonical.mkdir()
        response = json.dumps({"thread_id": "msg_new", "new_thread": True, "project": {"root": str(canonical)}})
        run = self.patch(workspace.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, response, ""))
        title = "New plan"
        with (
            patch.dict(
                os.environ,
                CODEX_THREAD_ID="outer-codex",
                CLAUDE_CODE_SESSION_ID="outer-claude",
                ANTIGRAVITY_CONVERSATION_ID="outer-agy",
                PLANNOTATOR_DATA_DIR=str(self.root),
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            panes = self.plan("start", thread=title)
        self.assertEqual(len(panes), 3)
        self.assertTrue(
            all(
                f"join Inbox thread msg_new in {shlex.quote(str(canonical))}" in shlex.split(cmd)[-1]
                for _, cmd in panes
            )
        )
        self.assertIn("Created Inbox thread 'New plan' (msg_new)", output.getvalue())
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["plannotator", "inbox", "call", "send_message", "-"])
        options = run.call_args.kwargs
        self.assertTrue(set(workspace.team.HOSTS.values()).isdisjoint(options["env"]))
        self.assertEqual(options["env"]["PLANNOTATOR_DATA_DIR"], str(self.root))
        payload = json.loads(options["input"])
        self.assertEqual(
            (payload["subject"], payload["thread"], payload["project_path"]), (title, title, str(self.root))
        )
        prefix, key = payload["idempotency_key"].split("/")
        self.assertEqual(prefix, "workstream-start")
        self.assertEqual(UUID(key).version, 5)

    def test_start_posts_task_verbatim_before_agy_joins_and_has_a_stable_retry_key(self):
        send = self.patch(
            workspace, "send_launcher_message", return_value={"thread_id": self.thread, "message_id": "msg_task"}
        )
        task = "Compare the designs.\n\nInclude a table."
        with contextlib.redirect_stdout(io.StringIO()):
            ((_, command),) = self.plan("start", host=["agy"], task=task)
            self.plan("start", host=["agy"], task=task)
        payload = send.call_args.args[0]
        self.assertEqual(payload["body"], "To: agy\n\n" + task)
        self.assertEqual(payload["reply_to"], self.thread)
        legacy_key = uuid5(NAMESPACE_URL, json.dumps([self.thread, task]))
        self.assertEqual(payload["idempotency_key"], f"workstream-task/{legacy_key}")
        self.assertEqual(payload, send.call_args_list[0].args[0])
        self.assertIn("Inbox task msg_task addressed to agy.", shlex.split(command)[-1])
        self.assertNotIn(task, command)

    def test_start_targets_the_first_selected_host_if_agy_is_absent(self):
        send = self.patch(
            workspace, "send_launcher_message", return_value={"thread_id": self.thread, "message_id": "msg_task"}
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            claude, codex = self.plan("start", host=["claude", "codex"], task="Investigate")
            self.plan("start", host=["codex", "claude"], task="Investigate")
        first, second = (call.args[0] for call in send.call_args_list)
        self.assertEqual(first["body"], "To: claude\n\nInvestigate")
        self.assertEqual(second["body"], "To: codex\n\nInvestigate")
        self.assertNotEqual(first["idempotency_key"], second["idempotency_key"])
        self.assertIn("Inbox task msg_task addressed to claude.", shlex.split(claude[1])[-1])
        self.assertNotIn("msg_task", codex[1])
        self.assertIn(f"Sent task to claude in {self.thread}", output.getvalue())
        self.assertIn(f"Sent task to codex in {self.thread}", output.getvalue())

    def test_start_retry_keeps_the_task_with_the_first_host_after_a_partial_launch(self):
        self.patch(workspace.shutil, "which", side_effect=lambda host: None if host == "agy" else f"/bin/{host}")

        def post(payload):
            self.add_thread(
                "msg_task",
                self.title,
                thread_id=self.thread,
                reply_to=self.thread,
                body=payload["body"],
                idempotency_key=payload["idempotency_key"],
            )
            return {"thread_id": self.thread, "message_id": "msg_task"}

        send = self.patch(workspace, "send_launcher_message", side_effect=post)
        opened = []

        def dispatch(command, **kwargs):
            opened.append([b64decode(shlex.split(pane)[-1]).decode() for pane in command[5:]])
            if len(opened) == 1:
                self.register("codex", self.root)
                raise subprocess.CalledProcessError(1, command, stderr="Could not split iTerm window")

        self.patch(workspace.subprocess, "run", side_effect=dispatch)
        with (
            patch.object(
                sys, "argv", ["workstream", "start", self.thread, "--project", str(self.root), "--task", "Investigate"]
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit):
                workspace.main()
            workspace.main()

        send.assert_called_once()
        self.assertEqual(send.call_args.args[0]["body"], "To: codex\n\nInvestigate")
        self.assertEqual([len(panes) for panes in opened], [2, 1])
        self.assertIn("msg_task addressed to codex", opened[0][0])
        self.assertIn("/bin/claude", opened[1][0])
        self.assertNotIn("msg_task", opened[1][0])
        self.assertIn("Inbox task msg_task is already addressed to codex", output.getvalue())

    def test_start_ignores_similar_journal_posts_without_the_exact_launcher_assignment(self):
        body = "To: agy\n\nInvestigate"
        key = workspace.launcher_task_key(self.thread, "Investigate", "agy")
        for mid, reply, text, idempotency in (
            ("msg_wrong_body", self.thread, body + ".", key),
            ("msg_wrong_parent", "msg_reply", body, key),
            ("msg_wrong_key", self.thread, body, "workstream-task/other"),
        ):
            self.add_thread(
                mid, self.title, thread_id=self.thread, reply_to=reply, body=text, idempotency_key=idempotency
            )
        send = self.patch(
            workspace, "send_launcher_message", return_value={"thread_id": self.thread, "message_id": "msg_task"}
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan("start", host=["codex"], task="Investigate")
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0]["body"], "To: codex\n\nInvestigate")

    def test_start_only_targets_enabled_live_hosts_when_no_new_panes_open(self):
        self.register("codex")
        self.register("claude")
        agy = self.register("agy")
        (workspace.team.roster_dir(self.thread) / "agy" / agy / "enabled").unlink()
        self.patch(workspace, "is_session_live", side_effect=lambda reg: reg["host"] != "codex")
        send = self.patch(
            workspace, "send_launcher_message", return_value={"thread_id": self.thread, "message_id": "msg_task"}
        )
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.plan("start", task="Investigate"), [])
        self.assertEqual(send.call_args.args[0]["body"], "To: claude\n\nInvestigate")
        send.reset_mock()
        self.patch(workspace, "is_session_live", return_value=False)
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(ValueError, "needs a live or newly launched host"),
        ):
            self.plan("start", task="Investigate")
        send.assert_not_called()

    def test_start_previews_the_fallback_task_without_sending_or_creating_a_thread(self):
        send = self.patch(workspace, "send_launcher_message")
        create = self.patch(workspace, "create_thread")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            ((_, command),) = self.plan("start", thread="New plan", host=["codex"], task="Investigate", dry_run=True)
        self.assertIn("Would send task to codex in msg_NEWWORKSTREAM", output.getvalue())
        self.assertIn("Inbox task msg_NEWTASK addressed to codex.", shlex.split(command)[-1])
        create.assert_not_called()
        send.assert_not_called()

    def test_start_uses_an_explicit_agy_model_or_lets_the_account_choose(self):
        for choice, expected in [("example-model", "example-model"), ("default", None)]:
            with (
                self.subTest(choice=choice),
                patch.object(
                    sys,
                    "argv",
                    [
                        "workstream",
                        "start",
                        self.thread,
                        "--project",
                        str(self.root),
                        "--host",
                        "agy",
                        "--dry-run",
                        "--agy-model",
                        choice,
                    ],
                ),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                workspace.main()
                argv = shlex.split(output.getvalue().splitlines()[-1])
                actual = argv[argv.index("--model") + 1] if "--model" in argv else None
                self.assertEqual(actual, expected)

    def test_fresh_agy_join_can_read_a_task_posted_before_registration(self):
        agy_session = str(uuid4())
        self.patch(workspace.team, "transcript", return_value=self.root / "agy.jsonl")
        self.journal.write_text("")

        def send(payload):
            opener = "thread" in payload
            record = {
                "id": "msg_new" if opener else "msg_task",
                "thread_id": "msg_new",
                "thread_name": "New plan",
                "body": payload["body"],
                "author": {"kind": "agent"},
            }
            with self.journal.open("a") as stream:
                stream.write(json.dumps({"seq": 1 if opener else 2, "kind": "message", "record": record}) + "\n")
            return {
                "thread_id": "msg_new",
                "message_id": record["id"],
                "new_thread": opener,
                "project": {"root": str(self.root)},
            }

        self.patch(workspace, "send_launcher_message", side_effect=send)
        cli_args = ["msg_new", "--project", str(self.root), "--host", "agy", "--session", agy_session]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.plan("start", thread="New plan", host=["agy"], task="Investigate the failure")
            worktree = self.root / "worktree"
            worktree.mkdir()
            with (
                patch.object(sys, "argv", ["workstream-thread", "join", *cli_args]),
                patch.object(Path, "cwd", return_value=worktree),
            ):
                workspace.team.main()
            reg = workspace.team.roster_dir("msg_new") / "agy" / agy_session / "registration.json"
            self.assertEqual(json.loads(reg.read_text())["cwd"], str(worktree))
            with patch.object(sys, "argv", ["workstream-thread", "catch-up", *cli_args]):
                workspace.team.main()
        self.assertIn("Registered agy", output.getvalue())
        self.assertIn("To: agy\n\nInvestigate the failure", output.getvalue())

    def test_start_dry_run_previews_creation_and_never_creates_for_missing_id(self):
        create = self.patch(workspace, "create_thread")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            panes = self.plan("start", thread="New plan", host=["claude"], dry_run=True)
        self.assertIn("Would create Inbox thread 'New plan'", output.getvalue())
        self.assertEqual(len(panes), 1)
        self.assertIn("join Inbox thread msg_NEWWORKSTREAM", panes[0][1])
        with self.assertRaisesRegex(ValueError, "Expected one Inbox thread"):
            self.plan("start", thread="msg_missing")
        create.assert_not_called()

    def test_default_start_skips_registered_and_uninstalled_hosts(self):
        self.register("codex")
        workspace.shutil.which.side_effect = lambda host: f"/bin/{host}" if host != "agy" else None
        with contextlib.redirect_stderr(io.StringIO()) as output:
            panes = self.plan("start", thread="TEAM'S   MIGRATION")
        self.assertEqual([name for name, _ in panes], [f"{self.title} (claude)"])
        self.assertIn("codex is already registered. Use workstream resume", output.getvalue())
        workspace.shutil.which.side_effect = None
        workspace.shutil.which.return_value = None
        create = self.patch(workspace, "create_thread")
        with self.assertRaisesRegex(ValueError, "Install at least one"):
            self.plan("start", thread="New plan")
        create.assert_not_called()

    def test_live_session_is_skipped_on_launch_and_visible_in_dry_run(self):
        codex_id = self.register("codex", self.root)
        self.register("claude", self.root)
        workspace.is_session_live.side_effect = lambda reg: reg["host"] == "codex"
        messages = io.StringIO()
        with contextlib.redirect_stderr(messages):
            self.assertEqual([label for label, _ in self.plan("resume")], [f"{self.title} (claude)"])
        self.assertIn(f"{codex_id} is already active", messages.getvalue())
        self.assertEqual(len(self.plan("resume", dry_run=True)), 2)

    def test_resume_uses_the_first_existing_directory_after_explicit_override(self):
        native = self.root / "native"
        recorded = self.root / "recorded-worktree"
        native.mkdir()
        recorded.mkdir()
        sid = self.register("agy", recorded)
        member = workspace.team.roster_dir(self.thread) / "agy" / sid
        workspace.launch_directory.side_effect = None
        workspace.launch_directory.return_value = native

        for expected in (native, recorded, self.root, self.root):
            with self.subTest(expected=expected, native_exists=native.exists(), recorded_exists=recorded.exists()):
                ((_, command),) = self.plan("resume")
                self.assertEqual(shlex.split(command)[2], str(expected))
                if native.exists():
                    native.rmdir()
                elif recorded.exists():
                    recorded.rmdir()
                else:
                    reg_path = member / "registration.json"
                    reg_path.write_text(
                        json.dumps(json.loads(reg_path.read_text()) | {"project": str(self.root / "missing")})
                    )
        ((_, command),) = self.plan("resume", cwd=[f"agy={member}"])
        self.assertEqual(shlex.split(command)[2], str(member))
        with self.assertRaisesRegex(ValueError, "Supply --cwd agy=DIR"):
            self.plan("resume", cwd=[f"agy={native}"])

    def test_all_thread_commands_accept_an_omitted_thread_on_the_cli(self):
        sid = self.register("codex")
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        data_dir = self.root / "inbox/inbox.json"
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        record = {"thread_id": self.thread, "subject": self.title, "messages": []}
        read = self.patch(workspace.team, "read_window_decisions", return_value=record)
        monitor = self.patch(workspace, "monitor")
        self.patch(workspace.feedback, "setting", return_value="github")
        feedback = self.patch(workspace.feedback, "feedback")
        self.patch(Path, "cwd", return_value=self.root)

        for command, flags in (
            ("status", ["--plain"]),
            ("resume", ["--dry-run"]),
            ("pause", ["--dry-run"]),
            ("monitor", ["--samples", "1", "--project", str(alias)]),
            ("feedback", []),
            ("start", ["--dry-run"]),
        ):
            with (
                self.subTest(command=command),
                patch.object(sys, "argv", ["workstream", command, *flags]),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                workspace.main()
                if command in ("pause", "resume"):
                    self.assertIn(sid, output.getvalue())
                if command == "pause":
                    self.assertIn(self.thread, output.getvalue())
                elif command == "start":
                    self.assertIn(self.thread, output.getvalue())
                    self.assertNotIn("(codex)", output.getvalue())
        read.assert_called_once_with(data_dir, self.thread, self.root)
        monitor.assert_called_once_with(data_dir, self.thread, self.root, interval=60, samples=1)
        feedback.assert_called_once_with(self.thread, self.root, "", approval=None, target="github")

    def test_project_inference_lists_ambiguity_and_does_not_create_a_thread(self):
        self.journal.write_text("")
        self.add_thread("msg_closed", "Closed", resolved_at="2026-01-09T00:00:00Z")
        with self.assertRaisesRegex(ValueError, "Pass a thread name to start a new workstream"):
            self.plan("start", thread=None)
        with self.assertRaisesRegex(ValueError, "Run workstream list"):
            workspace.resolve_thread(None, self.root)
        self.add_thread(self.thread, self.title)
        self.register("agy")
        self.add_thread("msg_other", "Other", idempotency_key="workstream-start/fixture")
        self.add_thread("msg_stray", "Unrelated Inbox thread")
        with self.assertRaisesRegex(ValueError, r"Team's migration \(msg_first\).*Other \(msg_other\)"):
            workspace.resolve_thread(None, self.root)

    def test_omitted_thread_ignores_ordinary_inbox_threads(self):
        with self.assertRaisesRegex(ValueError, "Pass a thread name to start a new workstream"):
            self.plan("start", thread=None)
        self.add_thread("msg_launch", "Unjoined launch", idempotency_key="workstream-start/fixture")
        ((_, command),) = self.plan("start", thread=None, host=["agy"], dry_run=True)
        self.assertIn("join Inbox thread msg_launch", command)

    def test_omitted_thread_ignores_registration_from_another_inbox(self):
        self.register("agy")
        with (
            patch.object(workspace.team, "journal_for", side_effect=workspace.team.ProjectJournalMissing),
            patch.object(Path, "cwd", return_value=self.root),
        ):
            with self.assertRaisesRegex(ValueError, "Run workstream list"):
                self.plan("resume", thread=None, project=None)
            with self.assertRaisesRegex(ValueError, "Pass a thread name to start a new workstream"):
                self.plan("start", thread=None)

    def test_pause_uses_the_session_selected_by_uuid(self):
        self.register("claude")
        chosen = self.register("claude")
        self.patch(
            sys,
            "argv",
            ["workspace", "pause", self.title, "--project", str(self.root), "--session", f"claude={chosen}"],
        )
        run = self.patch(workspace.subprocess, "run")
        with contextlib.redirect_stdout(io.StringIO()):
            workspace.main()
        self.stall_pause.assert_called_once_with(self.thread, self.root)
        run.assert_called_once_with(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "plannotator_workstreams.team",
                "stop",
                self.thread,
                "--host",
                "claude",
                "--session",
                chosen,
            ],
            check=True,
        )

    def test_resuming_a_paused_session_restores_its_subscription(self):
        sid = self.register("agy", self.root)
        (workspace.team.roster_dir(self.thread) / "agy" / sid / "enabled").unlink()
        ((_, command),) = self.plan("resume")
        args = shlex.split(command)
        self.assertEqual(args[-3:-1], [sid, "--prompt-interactive"])
        self.assertIn(f"rejoin Inbox thread {self.thread}", args[-1])

    def test_list_shows_only_registered_threads_across_projects(self):
        self.register("codex")
        paused = self.register("claude")
        (workspace.team.roster_dir(self.thread) / "claude" / paused / "enabled").unlink()
        second_project = self.root / "another project"
        second_project.mkdir()
        self.add_thread("msg_second", "Another workstream", created_at="2026-01-05T00:00:00Z")
        self.register("agy", thread="msg_second", project=second_project)
        self.add_thread("msg_unjoined", "Unjoined discussion", created_at="2026-01-09T00:00:00Z")
        self.add_thread("msg_reply", self.title, thread_id=self.thread, created_at="2026-01-07T00:00:00Z")
        self.add_thread(
            "msg_malformed", "Another workstream", thread_id="msg_second", created_at="2028-11-30Z12:00:00Z"
        )
        self.patch(sys, "argv", ["workspace", "list"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            workspace.main()
        rows = output.getvalue().splitlines()
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[0].startswith("UPDATED (LOCAL)"))
        self.assertIn(self.title, rows[1])
        self.assertIn("claude (paused), codex", rows[1])
        self.assertIn(self.thread, rows[1])
        self.assertIn("Another workstream", rows[2])
        self.assertIn(str(second_project), rows[2])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            workspace.list_workstreams(second_project)
        self.assertIn("Another workstream", output.getvalue())
        self.assertNotIn(self.title, output.getvalue())

    def test_bare_command_lists_workstreams_when_either_stream_is_not_a_terminal(self):
        self.register("codex")
        browse = self.patch(workspace, "browse_workstreams")
        for stdin_tty, stdout_tty in ((False, False), (True, False), (False, True), (True, True)):
            with (
                self.subTest(stdin_tty=stdin_tty, stdout_tty=stdout_tty),
                patch.object(sys, "argv", ["workstream"]),
                patch.object(sys.stdin, "isatty", return_value=stdin_tty),
                contextlib.redirect_stdout(io.StringIO()) as output,
                patch.object(output, "isatty", return_value=stdout_tty),
            ):
                browse.reset_mock()
                workspace.main()
                if stdin_tty and stdout_tty:
                    browse.assert_called_once_with()
                    self.assertEqual(output.getvalue(), "")
                else:
                    browse.assert_not_called()
                    bare_output = output.getvalue()
                    output.seek(0)
                    output.truncate()
                    sys.argv.append("list")
                    workspace.main()
                    self.assertIn(self.thread, bare_output)
                    self.assertEqual(bare_output, output.getvalue())

    def test_module_entry_handles_closed_stdout_without_diagnostic(self):
        for flags, args in (([], ["--help"]), (["-u"], ["config", "get", "orchestration"])):
            with self.subTest(args=args):
                reader, writer = os.pipe()
                os.close(reader)
                with os.fdopen(writer, "wb") as closed_pipe:
                    result = subprocess.run(
                        [sys.executable, "-B", *flags, "-m", "plannotator_workstreams.workspace", *args],
                        stdout=closed_pipe,
                        stderr=subprocess.PIPE,
                        env=os.environ | {"XDG_STATE_HOME": str(self.root)},
                        timeout=10,
                    )
                self.assertEqual((result.returncode, result.stderr), (0, b""))

    def test_pause_and_resume_find_registered_thread_without_project(self):
        project = self.root / "another project"
        project.mkdir()
        sid = self.register("agy", self.root, project=project)
        (workspace.team.roster_dir(self.thread) / "agy" / sid / "enabled").unlink()
        self.patch(sys, "argv", ["workspace", "pause", self.title])
        run = self.patch(workspace.subprocess, "run")
        with contextlib.redirect_stdout(io.StringIO()):
            workspace.main()
        run.assert_called_once_with(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "plannotator_workstreams.team",
                "stop",
                self.thread,
                "--host",
                "agy",
                "--session",
                sid,
            ],
            check=True,
        )
        ((_, command),) = self.plan("resume", thread=self.title, project=None)
        self.assertIn(f"rejoin Inbox thread {self.thread} in {shlex.quote(str(project))}", shlex.split(command)[-1])

    def test_status_uses_the_registered_project_for_a_name_and_accepts_a_bare_id(self):
        project = self.root / "another project"
        project.mkdir()
        self.register("codex", self.root, project=project)
        args = ["workspace", "status", self.title]
        self.patch(sys, "argv", args)
        record = {"thread_id": self.thread, "subject": self.title, "messages": []}
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        read = self.patch(workspace.team, "read_window_decisions", return_value=record)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        read.assert_called_once_with(self.root / "inbox/inbox.json", self.thread, project)
        self.assertIn("No tracked topics or recorded decisions.", output.getvalue())

        args[2] = "msg_unregistered"
        with contextlib.redirect_stdout(io.StringIO()):
            workspace.main()
        read.assert_called_with(self.root / "inbox/inbox.json", "msg_unregistered", None)

    def test_status_shows_a_bounded_overview_and_can_show_one_record(self):
        author = {"kind": "agent", "name": "Antigravity"}
        record = {
            "thread_id": self.thread,
            "subject": self.title,
            "messages": [
                {
                    "id": "msg_question",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": author,
                    "questions": [
                        {
                            "key": "q-sent",
                            "prompt": "Which option?",
                            "state": "sent",
                            "context": "Option A avoids a second store.",
                            "choices": [{"label": "Option A"}, {"label": "Option B"}],
                            "why": "It is easier to maintain.",
                            "sent_reply_id": "msg_answer",
                            "answer": {"selected": ["Option A"], "note": "Use it for this stream."},
                        },
                        {
                            "key": "q-other",
                            "prompt": "Which renderer?",
                            "state": "open",
                            "context": "This is the renderer context.",
                        },
                    ],
                },
                {
                    "id": "msg_answer",
                    "created_at": "2026-11-28T01:30:00Z",
                    "author": {"kind": "person"},
                    "body": "Option A is my answer.",
                    "reply_to": "msg_question",
                },
                {
                    "id": "msg_outcome",
                    "created_at": "2026-11-28T02:00:00Z",
                    "author": author,
                    "reply_to": "msg_question",
                    "body": "decision: "
                    + "Use the Inbox " * 10
                    + "\n\nWhy: The reasoning is available in details. (msg_answer)",
                },
            ],
        }
        board, _ = workspace.status_projection(record, self.root, {})
        overview = workspace.render_decision_overview(record, board, board.entries, 80, workspace.observe(record))
        self.assertIn("UPDATED (LOCAL)", overview)
        self.assertNotIn("Option A", overview)
        self.assertNotIn("Which option?", overview)
        self.assertIn("…", overview)
        self.assertIn("Needs you 1", overview)
        self.assertIn("Recorded", overview)
        self.assertIn("Impl", overview)
        self.assertNotIn("Measure", overview)
        self.assertNotIn("The reasoning is available", overview)
        self.assertTrue(all(len(line) <= 80 for line in overview.splitlines()))

        args = ["workspace", "status", self.thread, "1"]
        self.patch(sys, "argv", args)
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        for item in ("1", "msg_outcome"):
            args[3] = item
            with contextlib.redirect_stdout(io.StringIO()) as output:
                workspace.main()
            self.assertTrue(output.getvalue().startswith("# Use the Inbox"))
            self.assertIn("Why: The reasoning is available in details.", output.getvalue())
            self.assertIn("`msg_outcome`", output.getvalue())
            self.assertIn("Option A is my answer.", output.getvalue())
            self.assertNotIn("## Your input", output.getvalue())
            self.assertNotIn("Which option?", output.getvalue())

    def test_status_plain_aliases_use_existing_overview_and_detail_with_interactive_terminal(self):
        record = {
            "thread_id": self.thread,
            "subject": self.title,
            "messages": [
                {
                    "id": "msg_decision",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": {"kind": "agent"},
                    "body": "decision: Keep the renderer stable",
                }
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        self.patch(sys.stdin, "isatty", return_value=True)
        browse = self.patch(workspace, "browse_workstreams")
        for flags, heading in (([], "Status for"), (["1"], "# Keep the renderer stable")):
            args = ["workstream", "status", self.thread, *flags]
            with (
                patch.dict(os.environ, TERM="dumb", COLUMNS="80"),
                patch.object(sys, "argv", args),
                contextlib.redirect_stdout(io.StringIO()) as expected,
            ):
                workspace.main()
            self.assertTrue(expected.getvalue().startswith(heading))
            with (
                patch.object(sys, "argv", args),
                contextlib.redirect_stdout(io.StringIO()) as interactive,
                patch.object(interactive, "isatty", return_value=True),
            ):
                workspace.main()
            browse.assert_called_once_with(self.thread, None, flags[0] if flags else None)
            browse.reset_mock()
            for flag in ("--plain", "--no-tui"):
                with (
                    self.subTest(item=flags, flag=flag),
                    patch.dict(os.environ, TERM="dumb", COLUMNS="80"),
                    patch.object(sys, "argv", [*args, flag]),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                    patch.object(output, "isatty", return_value=True),
                ):
                    workspace.main()
                self.assertEqual(output.getvalue(), expected.getvalue())
                browse.assert_not_called()

    def test_status_aim_prints_exact_current_projected_aim_without_native_observation(self):
        current = "Keep **decisions**  and [outcomes](https://example.com) visible " + "長い目的 " * 20 + "here."
        bodies = (
            "Aim: Old aim.",
            f"Aim: {current}\nSupersedes: msg_0\nReview date: 2026-12-06",
            "Aim: Stale competing update.\nSupersedes: msg_0\nReview date: 2026-12-07",
        )
        record = {
            "thread_id": self.thread,
            "messages": [
                {"id": f"msg_{i}", "body": body, "author": {"kind": "agent"}, "created_at": "2026-11-28T01:00:00Z"}
                for i, body in enumerate(bodies)
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        browse = self.patch(workspace, "browse_workstreams")
        observe = self.patch(workspace, "observe", wraps=workspace.observe)
        with (
            patch.object(sys, "argv", ["workstream", "status", self.thread, "--aim", "--plain"]),
            patch.object(sys.stdin, "isatty", return_value=True),
            contextlib.redirect_stdout(io.StringIO()) as output,
            patch.object(output, "isatty", return_value=True),
        ):
            workspace.main()
        observe.assert_not_called()
        browse.assert_not_called()
        self.assertEqual(output.getvalue(), current + "\n")
        with (
            patch.object(sys, "argv", ["workstream", "status", self.thread, "--json"]),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            workspace.main()
        self.assertEqual(json.loads(output.getvalue())["aim"], current)

    def test_status_aim_reports_absence_and_rejects_conflicting_modes(self):
        record = {"thread_id": self.thread, "messages": []}
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        read = self.patch(workspace.team, "read_window_decisions", return_value=record)
        args = ["workstream", "status", self.thread]
        for flags, exit_code, message in (
            ([*args, "--aim"], 1, f"No current aim recorded for {self.thread}."),
            ([*args, "1", "--aim"], 2, "--aim applies to status without an item"),
            ([*args, "--aim", "--json"], 2, "--aim applies to status without an item"),
            ([*args, "--aim", "--view", "you"], 2, "--aim applies to status without an item"),
            (["workstream", "list", "--aim"], 2, "Unknown option: --aim"),
            (["workstream", "list", "--no-tui"], 2, "Unknown option: --no-tui"),
        ):
            with (
                self.subTest(argv=flags),
                patch.object(sys, "argv", flags),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as error,
                self.assertRaises(SystemExit) as exc,
            ):
                workspace.main()
            self.assertEqual(exc.exception.code, exit_code)
            self.assertEqual(output.getvalue(), "")
            self.assertIn(message, error.getvalue())
        read.assert_called_once()

    def test_status_json_keeps_native_observation_with_v2_projection(self):
        record = {
            "thread_id": self.thread,
            "messages": [
                {
                    "id": "msg_fix",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": {"kind": "agent"},
                    "body": "T1: Repair startup — keep the pane responsive → FIX",
                }
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        self.patch(quota, "read_codex", side_effect=AssertionError("Codex provider called by status"))
        self.patch(quota, "read_agy", side_effect=AssertionError("agy provider called by status"))
        native = self.patch(
            workspace,
            "observe",
            return_value={
                "as_of": "2026-11-28T02:00:00Z",
                "state": "active",
                "sessions": [],
                "idle": "all_idle",
                "findings": [{"type": "all_idle", "source": "msg_fix"}],
            },
        )
        with (
            patch.object(sys, "argv", ["workspace", "status", self.thread, "1", "--json"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            workspace.main()
        self.assertEqual(native.call_args_list[0].kwargs, {"bounded_native": True, "data_dir": self.root})
        self.assertTrue(native.call_args.kwargs["inspect_native"])
        self.assertEqual(native.call_args.kwargs["now"].isoformat(), "2026-11-28T02:00:00+00:00")
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["version"], 2)
        self.assertNotIn("open", payload)
        self.assertEqual(payload["projection"]["through"], {"count": 1, "source": "msg_fix"})
        self.assertEqual(
            payload["projection"]["counts"], dict(you=0, doing=None, queued=None, done=0, owed=None, warnings=0)
        )
        self.assertTrue(all(not rows for rows in payload["projection"]["rows"].values()))
        self.assertEqual(
            [(row["row"], row["id"], row["stage"]) for row in payload["rows"]], [(1, "msg_fix/T1", "Captured")]
        )
        self.assertEqual(payload["observation"]["findings"][0]["source"], "msg_fix")
        self.assertEqual(payload["observation"]["quota"]["codex"]["reason"], "cache file missing")

    def test_status_reports_local_stall_and_native_authentication_diagnostics(self):
        at = "2026-11-28T01:00:00+00:00"
        degraded = {"first_at": at, "reason": "Inbox window unavailable"}
        auth = {"kind": "unauthorized", "at": at}
        record = {"thread_id": self.thread, "messages": []}
        observation = {
            "as_of": at,
            "idle": "unknown",
            "findings": [],
            "sessions": [
                {
                    "host": "codex",
                    "session": str(uuid4()),
                    "presence": "live",
                    "delivery_enabled": True,
                    "idle": "unknown",
                    "last_post": None,
                    "auth_failure": auth,
                    "watcher": "stopped",
                }
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        read = self.patch(workspace.team, "read_window_decisions", return_value=record)
        observe = self.patch(workspace, "observe", return_value=observation)
        local = self.patch(workspace.stall_supervisor, "degraded_status", return_value=degraded)
        args = ["workstream", "status", self.thread, "--project", str(self.root)]
        diagnostics = (
            f"Inbox sampling degraded since {at}",
            "Codex authentication failed. Sign in again in Codex.",
            "Codex push watcher stopped.",
        )
        error = "Could not refresh decisions for msg_first: Inbox returned HTTP 503"

        for failing in (False, True):
            read.side_effect = ValueError(error) if failing else None
            for mode in ("--plain", "--json"):
                with (
                    self.subTest(failing=failing, mode=mode),
                    patch.object(sys, "argv", [*args, mode]),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                    contextlib.redirect_stderr(io.StringIO()) as stderr,
                ):
                    observe.reset_mock()
                    if failing:
                        with self.assertRaises(SystemExit) as exc:
                            workspace.main()
                        self.assertEqual(exc.exception.code, 1)
                        self.assertIn(error, stderr.getvalue())
                        observe.assert_not_called()
                    else:
                        workspace.main()
                    if mode == "--json":
                        payload = json.loads(output.getvalue())
                        self.assertEqual(payload["observation"]["stall_supervisor"], degraded)
                        if failing:
                            self.assertEqual(payload["error"], error)
                            self.assertNotIn("projection", payload)
                            self.assertNotIn("sessions", payload["observation"])
                        else:
                            self.assertEqual(payload["observation"]["sessions"][0]["auth_failure"], auth)
                    elif failing:
                        self.assertIn(diagnostics[0], stderr.getvalue())
                    else:
                        for diagnostic in diagnostics:
                            self.assertIn(diagnostic, output.getvalue())
                    local.assert_called_with(self.thread, self.root)

        async def read_browser(app):
            async with app.run_test(size=(100, 24)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                status = app.screen.query_one("#index-status", Static)
                self.assertIn(diagnostics[0], str(status.content))
                self.assertIn(error, str(status.content))
                self.assertGreaterEqual(status.size.height, 3)
                read.side_effect = None
                app.request_refresh()
                await app.workers.wait_for_complete()
                await pilot.pause()
                summary = str(app.screen.query_one("#index-summary", Static).content)
                for diagnostic in diagnostics:
                    self.assertIn(diagnostic, summary)
                self.assertNotIn(error, str(status.content))

        with patch.object(
            DecisionBrowser, "run", autospec=True, side_effect=lambda app: asyncio.run(read_browser(app))
        ):
            workspace.browse_workstreams(self.thread, self.root)

    def test_each_status_selector_lists_exactly_the_rows_counted_in_the_header(self):
        sid = str(uuid4())
        author = {"kind": "agent", "host": "codex", "session": sid}
        records = [
            ("msg_capture", "T1: Work — Finish → FIX"),
            ("msg_ship", "Implements: msg_capture/T1\nShipped: Done.\nRef: commit c0ffee1\nReach: main"),
            ("msg_accept", "Handoff: review accept Review the candidate"),
            ("msg_invalid", "T1: Missing need separator → EXPLORE"),
            ("msg_bare", "Handoff: bare accept"),
            ("msg_question", "One more question"),
        ]
        messages = [
            {"id": mid, "thread_id": self.thread, "body": body, "author": author, "created_at": "2026-11-28T01:00:00Z"}
            for mid, body in records
        ]
        messages[-1]["questions"] = [{"key": "q-open", "prompt": "Works?", "state": "open"}]
        self.journal.write_text(
            "".join(
                json.dumps({"kind": "message", "seq": seq, "record": post}) + "\n"
                for seq, post in enumerate(messages, 1)
            )
        )
        record = {
            "thread_id": self.thread,
            "messages": messages,
            "project": {"root": str(self.root)},
            "_inbox_cursor": len(messages),
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        paused = {"type": "paused_owner", "host": "codex", "session": sid, "source": "msg_accept", "handoff": "review"}
        startup = {"type": "not_started", "host": "claude", "attempt": "launch"}
        full_only = {"type": "stopped_owing", "host": "codex", "session": sid, "source": "msg_accept"}
        observation = {
            "as_of": "2026-11-28T02:00:00Z",
            "state": "active",
            "idle": "unknown",
            "sessions": [],
            "findings": [paused, startup, paused],
        }
        self.patch(
            workspace,
            "observe",
            side_effect=lambda thread, inspect_native=False, **kwargs: (
                observation | {"findings": [full_only]} if inspect_native else observation
            ),
        )

        def status(*flags):
            with (
                patch.object(sys, "argv", ["workspace", "status", self.thread, *flags]),
                patch.object(sys.stdin, "isatty", return_value="--view" in flags),
                contextlib.redirect_stdout(io.StringIO()) as out,
                patch.object(out, "isatty", return_value="--view" in flags),
            ):
                workspace.main()
            return out.getvalue()

        counts = dict(you=1, doing=1, queued=0, done=1, owed=2, warnings=2)
        board = json.loads(status("--json"))
        self.assertIn("Needs you 1 · Doing 1 · Queued 0 (0 decide, 0 build) · Done 1", status())
        self.assertIn("Owed by agents 2 · Warnings 2", status())
        self.assertEqual(board["observation"]["findings"], [full_only])
        self.assertEqual(board["projection"]["counts"], counts)
        self.assertNotIn("msg_invalid/T1", [row["id"] for row in board["rows"]])
        for view, count in counts.items():
            with self.subTest(view=view):
                selected = json.loads(status("--view", view, "--json"))
                plain = status("--view", view)
                rows = board["projection"]["rows"][view]
                self.assertEqual(selected["version"], 2)
                self.assertEqual(selected["view"], view)
                self.assertEqual(selected["rows"], rows)
                self.assertEqual(selected["projection"]["through"], board["projection"]["through"])
                self.assertEqual(count, len(rows))
                self.assertEqual([line.partition("\t")[0] for line in plain.splitlines()], [row["id"] for row in rows])
                if view == "owed":
                    self.assertIn("Owner codex", plain)
                    self.assertIn("Attempt launch", plain)
                if view == "warnings":
                    self.assertIn("Name the promised result", plain)
                    self.assertIn("Unparsed topic capture", plain)

    def test_status_reports_unverified_queue_when_an_edited_claim_loses_its_journal(self):
        sid = self.register("codex")
        capture = {
            "id": self.thread,
            "thread_id": self.thread,
            "created_at": "2026-11-28T01:00:00Z",
            "author": {"kind": "agent", "session": sid},
            "body": "T1: Choice — Decide policy → CONSENT\nT2: Fix — Repair → FIX",
        }
        offer = capture | {"id": "msg_offer", "body": f"Offers: build {self.thread}/T2 — Hidden title"}
        decide = capture | {"id": "msg_decide", "body": f"Offers: review {self.thread}/T1 — Review choice"}
        claim = capture | {
            "id": "msg_claim",
            "body": "Claims: build msg_offer first",
            "idempotency_key": f"team/{sid}/first",
        }
        edited = claim | {"body": "Edited to ordinary discussion"}
        records = [capture, offer, decide, claim, edited]
        self.journal.write_text(
            "".join(
                json.dumps({"kind": "message", "seq": seq, "record": post}) + "\n"
                for seq, post in enumerate(records, 1)
            )
        )
        thread = {
            "thread_id": self.thread,
            "_inbox_cursor": len(records),
            "project": {"root": str(self.root)},
            "messages": [capture, decide, edited],
        }
        verified, cursor = workspace.status_projection(thread, self.root, {})
        self.assertEqual(cursor, len(records))
        self.assertEqual(verified.queue_counts, {"decide": 1, "build": 0})
        self.assertEqual(verified.doing.count, 1)
        self.assertEqual(verified.doing.rows[0].title, "Queue item build")
        self.assertEqual(verified.doing.rows[0].source_ids, (self.thread, "msg_offer", "msg_claim"))

        self.journal.unlink()
        thread["messages"] = [capture, edited]
        unverified, cursor = workspace.status_projection(thread, self.root, {})
        self.assertIsNone(cursor)
        self.assertEqual(unverified.queue_counts, {"decide": None, "build": None})
        self.assertIsNone(unverified.doing.count)
        self.assertEqual(unverified.doing.rows, ())

    def test_status_uses_cursor_bounded_capture_ordinals_in_json_and_plain(self):
        capture = {
            "id": "msg_first",
            "thread_id": self.thread,
            "created_at": "2026-11-28T01:00:00Z",
            "author": {"kind": "agent"},
            "body": "T1: Original capture — Need a first fix → FIX",
        }
        kept = capture | {
            "id": "msg_kept",
            "created_at": "2026-11-28T01:01:00Z",
            "body": "T1: Kept capture — Need a second fix → FIX",
        }
        edited = capture | {"body": "The first capture has been corrected."}
        removed = capture | {"id": "msg_removed", "body": "T1: Removed capture — Other need → FIX"}
        future = kept | {"body": "T1: Future edit — Changed need → FIX"}
        with_old_card = capture | {
            "questions": [{"key": "q-old", "prompt": "Old card no longer in the HTTP snapshot", "state": "open"}]
        }
        self.journal.write_text(
            "".join(
                json.dumps({"kind": "message", "seq": seq, "record": post}) + "\n"
                for seq, post in enumerate([with_old_card, kept, edited, removed, future], 1)
            )
        )
        record = {
            "thread_id": self.thread,
            "project": {"root": str(self.root)},
            "messages": [
                edited,
                kept | {"questions": [{"key": "q-test", "prompt": "Does this work?", "state": "picked"}]},
            ],
            "_inbox_cursor": 4,
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        for flags in ([], ["--json"]):
            with (
                self.subTest(flags=flags),
                patch.object(sys, "argv", ["workspace", "status", self.thread, "2", *flags]),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                workspace.main()
            if flags:
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["projection"]["journal_cursor"], 4)
                self.assertEqual(payload["projection"]["through"], {"count": 3, "source": "msg_first"})
                self.assertEqual([(row["row"], row["id"]) for row in payload["rows"]], [(2, "msg_kept/T1")])
                self.assertEqual(payload["projection"]["counts"]["you"], 1)
                self.assertEqual(
                    [(row["id"], row["ordinal"]) for row in payload["projection"]["rows"]["you"]],
                    [("msg_kept/q-test", 2)],
                )
            else:
                self.assertTrue(out.getvalue().startswith("# Kept capture"))

    def test_status_json_lists_person_cards_and_preserves_native_wait_evidence(self):
        linked = [
            {"key": "q-open", "prompt": "Linked open?", "state": "open"},
            {"key": "q-picked", "prompt": "Linked picked?", "state": "picked"},
        ]
        unlinked = [
            {"key": "q-open", "prompt": "Unlinked open?", "state": "open"},
            {"key": "q-closed", "prompt": "Unlinked closed?", "state": "closed"},
        ]
        record = {
            "thread_id": self.thread,
            "messages": [
                {
                    "id": "msg_fix",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": {"kind": "agent"},
                    "body": "T1: Repair startup — keep the pane responsive → EXPLORE",
                    "questions": linked,
                },
                {
                    "id": "msg_question",
                    "created_at": "2026-11-28T01:01:00Z",
                    "author": {"kind": "agent"},
                    "questions": unlinked,
                },
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        self.patch(sys, "argv", ["workspace", "status", self.thread, "--json"])
        for count, expected_blockers in (
            (3, [("msg_fix", "q-open"), ("msg_fix", "q-picked"), ("msg_question", "q-open")]),
            (1, [("msg_fix", "q-picked")]),
        ):
            with self.subTest(you_cards=count), contextlib.redirect_stdout(io.StringIO()) as out:
                workspace.main()
            payload = json.loads(out.getvalue())
            self.assertEqual(payload["projection"]["counts"]["you"], count)
            self.assertEqual(
                [(row["id"], row["source_ids"]) for row in payload["projection"]["rows"]["you"]],
                [(f"{source}/{key}", [source]) for source, key in expected_blockers],
            )
            observation = payload["observation"]
            self.assertTrue(observation["native_checked"])
            self.assertEqual(observation["state"], "waiting")
            self.assertEqual(observation["source"], "msg_fix")
            self.assertEqual(observation["basis"], "msg_fix/T1")
            self.assertEqual(
                observation["blockers"],
                [
                    {"reason": "waiting for person", "source": source, "question": key}
                    for source, key in expected_blockers
                ],
            )
            linked[0]["state"] = unlinked[0]["state"] = "skipped"

    def test_default_status_entry_points_show_native_work_and_fit_dumb_terminal(self):
        sid = self.register("codex")
        native = self.root / "native"
        log = native / "sessions" / "2026" / "11" / "28" / f"rollout-{sid}.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text(
            json.dumps(
                {"type": "session_meta", "timestamp": "2026-11-28T01:00:00Z", "payload": {"id": sid, "source": "cli"}}
            )
            + "\n"
            + json.dumps(
                {
                    "type": "event_msg",
                    "timestamp": "2026-11-28T01:09:00Z",
                    "payload": {"type": "task_started", "turn_id": "turn-one"},
                }
            )
            + "\n"
        )
        marker = native / "thread-writer-locks" / f"{sid}.lock"
        marker.parent.mkdir()
        member = workspace.team.roster_dir(self.thread) / "codex" / sid / "registration.json"
        member.write_text(json.dumps(json.loads(member.read_text()) | {"log": str(log)}))
        record = {
            "thread_id": self.thread,
            "subject": "長い題名" * 40,
            "messages": [
                {
                    "id": "msg_fix",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": {"kind": "agent", "host": "codex", "session": sid},
                    "body": "Aim: " + "長い目的 " * 40 + "\nT1: Repair startup — keep the pane responsive → FIX",
                    "questions": [{"key": "q-one", "prompt": "Is startup fixed?", "state": "open"}],
                },
                {
                    "id": "msg_other",
                    "created_at": "2026-11-28T01:09:00Z",
                    "author": {"kind": "agent", "host": "codex", "session": str(uuid4())},
                    "body": "FYI",
                },
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        self.patch(sys, "argv", ["workspace", "status", self.thread])
        observed = datetime(2026, 11, 28, 1, 10, tzinfo=UTC)
        quota.write_quota_cache(
            "codex",
            {
                "captured_at": observed.isoformat(),
                "windows": [
                    {
                        "id": "codex",
                        "window_minutes": 300,
                        "used_percent": 55,
                        "reset_at": (observed + timedelta(hours=2)).isoformat(),
                    }
                ],
            },
        )
        quota.write_quota_cache(
            "claude",
            {
                "captured_at": int(observed.timestamp()),
                "rate_limits": {
                    "five_hour": {
                        "used_percentage": 30,
                        "resets_at": int((observed + timedelta(hours=4, minutes=30)).timestamp()),
                    }
                },
            },
        )
        self.patch(quota, "read_codex", side_effect=AssertionError("Codex provider called by status"))
        self.patch(quota, "read_agy", side_effect=AssertionError("agy provider called by status"))
        host_line = "codex · live · working · Inbox quiet 10m"
        quota_line = "Quota · codex on pace · claude ahead · agy unknown"
        count_line = "Needs you 1 · Doing ? · Queued ? (? decide, ? build) · Done 0"
        owed_line = "Owed by agents ?"

        async def read_browser(app):
            async with app.run_test(size=(80, 24)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                content = app.screen.query_one("#index-summary", Static).content
                plain = str(content)
                self.assertIn(
                    ("codex on pace", "ansi_bright_green"),
                    [(plain[span.start : span.end], span.style) for span in content.spans],
                )
                self.assertIn(
                    ("claude ahead", "ansi_bright_yellow"),
                    [(plain[span.start : span.end], span.style) for span in content.spans],
                )
                return plain

        browser_output = []
        with marker.open("wb") as stream, workspace.team.lock(member.parent / "watch.lock"):
            fcntl.flock(stream, fcntl.LOCK_EX)
            with (
                patch.dict(os.environ, TERM="dumb", TTY_COMPATIBLE="1", COLUMNS="80"),
                patch("plannotator_workstreams.workstream_audit.datetime", wraps=datetime) as clock,
                patch.object(sqlite3, "connect", side_effect=AssertionError("native database opened")),
                patch.object(
                    DecisionBrowser,
                    "run",
                    autospec=True,
                    side_effect=lambda app: browser_output.append(asyncio.run(read_browser(app))),
                ),
            ):
                clock.now.return_value = observed
                for interactive in (False, True):
                    with self.subTest(interactive=interactive):
                        with (
                            contextlib.redirect_stdout(io.StringIO()) as out,
                            patch.object(sys.stdin, "isatty", return_value=interactive),
                            patch.object(out, "isatty", return_value=interactive),
                        ):
                            workspace.main()
                        if interactive:
                            self.assertEqual(browser_output, [f"{count_line}\n{owed_line}\n{host_line}\n{quota_line}"])
                        else:
                            lines = out.getvalue().splitlines()
                            self.assertTrue(lines[0].startswith("Status for 長い題名"))
                            self.assertTrue(lines[0].endswith("…"))
                            self.assertTrue(lines[1].startswith("Aim · 長い目的"))
                            self.assertTrue(lines[1].endswith("…"))
                            self.assertGreater(cell_len(lines[1]), 70)
                            self.assertEqual(lines[2], count_line)
                            self.assertEqual(lines[3], owed_line)
                            self.assertIn("working", lines[4])
                            self.assertEqual(lines[5], quota_line)
                            self.assertTrue(all(cell_len(line) <= 80 for line in lines))

    def test_status_orders_by_historical_activity_and_keeps_two_independent_columns(self):
        records = (
            ("msg_rule", "decision: Keep stable keys\nLive: Used in production.\nImplementation: none"),
            ("msg_fix", "T1: Prevent stale reads — restore correct queries → FIX"),
            ("msg_open", "T1: Explore index changes — reduce rebuild cost → EXPLORE"),
            ("msg_ship", "Implements: msg_fix/T1\nShipped: Fixed cache invalidation.\nRef: c0ffee1\nReach: branch"),
            ("msg_measure", "Topic: msg_fix/T1\nMeasured: working — Verified on the branch."),
        )
        messages = [
            {
                "id": mid,
                "created_at": f"2026-11-28T01:0{i}:00Z",
                "author": {"kind": "agent", "name": "Agent"},
                "body": body,
            }
            for i, (mid, body) in enumerate(records)
        ]
        thread = {"thread_id": self.thread, "messages": messages}
        entries = workspace.decision_rows(workspace.team.decision_entries(thread))
        self.assertEqual(
            [entry.title for entry in entries], ["Prevent stale reads", "Explore index changes", "Keep stable keys"]
        )
        projection = workspace.project_status(messages, None, None)
        snapshot = workspace.decision_snapshot(thread, projection)
        self.assertIn("Decision", snapshot.columns)
        self.assertEqual(snapshot.select_item("1"), "msg_rule")
        self.assertEqual(snapshot.select_item("2"), "msg_fix/T1")
        self.assertEqual(snapshot.select_item("msg_fix/T1"), "msg_fix/T1")
        first_row = next(iter(snapshot.rows.values())).plain
        self.assertTrue(first_row.startswith("2  "))
        self.assertNotIn("\n", first_row)
        self.assertEqual([value for value, _ in workspace.status_cells(entries[0])], ["—", "Done: branch"])
        self.assertEqual([value for value, _ in workspace.status_cells(entries[2])], ["Live", "None"])
        self.assertIn("## Historical measurements", snapshot.read_detail("msg_fix/T1")[4])
        self.assertNotIn("Measure", snapshot.columns)

    def test_decision_detail_includes_cited_posts_and_the_request_branch(self):
        def post(mid, parent, author, body):
            return {"id": mid, "reply_to": parent, "author": author, "body": body, "created_at": "2026-11-28T01:00:00Z"}

        person = {"kind": "person"}
        agent = {"kind": "agent", "name": "Claude Code"}
        record = {
            "thread_id": self.thread,
            "messages": [
                post(self.thread, None, person, "Overall workstream goal"),
                post("msg_unrelated", self.thread, person, "Another task"),
                post(
                    "msg_evidence",
                    self.thread,
                    agent,
                    "Earlier evidence\n\n# Source heading\n\n```md\n# Keep this code\n```",
                ),
                post("msg_request", self.thread, person, "Find the need"),
                post("msg_approach1", "msg_request", agent, "To: codex\n\nFirst approach"),
                post("msg_approach2", "msg_request", agent, "Second approach"),
                post(
                    "msg_feedback",
                    "msg_approach1",
                    person,
                    "# Feedback on your messages\n\nThe following feedback is on the text of your messages "
                    "in this thread, "
                    "one section per message.\n\n## Feedback on your message from 8:00 PM (msg_approach1)\n\n"
                    "I've reviewed this message and have 1 piece of feedback:\n\n"
                    "### 1. Feedback on: First approach\n"
                    "> Keep the source available.",
                ),
                post(
                    "msg_close",
                    "msg_approach1",
                    agent,
                    "decision: Use the first approach\nWhy: Evidence (`msg_evidence`).\n\n"
                    "Keep (msg_unknown) and `copy (msg_evidence)`.\n\n```md\nKeep (msg_evidence)\n```",
                ),
                post("msg_later", "msg_request", person, "Implements: msg_close\nPerson paste"),
                post("msg_indented", "msg_close", agent, "    Implements: msg_close\nIndented example"),
                post("msg_fenced", "msg_close", agent, "```md\nImplements: msg_close\nFenced example\n```"),
                post(
                    "msg_release",
                    self.thread,
                    agent,
                    "To: codex\n\nImplements: `msg_close`\n\nPublished the first approach.",
                ),
            ],
        }
        entries = workspace.team.decision_entries(record)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.print_decision_detail(record, entries, entries)
        report = output.getvalue()
        self.assertTrue(report.startswith("# Use the first approach\n"))
        self.assertIn("Implementation reported ·", report)
        self.assertIn("### Claude Code · `msg_approach2`", report)
        self.assertIn("Why: Evidence (`msg_evidence`).", report)
        self.assertIn("#### Source heading", report)
        self.assertIn("# Keep this code", report)
        for body in (
            "Earlier evidence",
            "Find the need",
            "First approach",
            "Second approach",
            "Published the first approach.",
        ):
            self.assertIn(body, report)
        for body in ("Overall workstream goal", "Another task", "Person paste", "Indented example", "Fenced example"):
            self.assertNotIn(body, report)
        ((_, body, discussion, sources),) = workspace.decision_detail_sections(record, entries, entries, human=True)
        self.assertIn("Why: Evidence.", body)
        self.assertIn("Keep (msg_unknown) and `copy (msg_evidence)`", body)
        self.assertIn("```md\nKeep (msg_evidence)\n```", body)
        self.assertEqual(
            [mid for _, _, mid in discussion],
            ["msg_feedback", "msg_approach2", "msg_approach1", "msg_request", "msg_evidence"],
        )
        sources_by_id = {mid: content for _, content, mid in discussion}
        self.assertEqual(sources_by_id["msg_approach1"], "First approach")
        feedback = sources_by_id["msg_feedback"]
        self.assertNotIn("Feedback on your message", feedback)
        self.assertIn("First approach", feedback)
        self.assertIn("> Keep the source available.", feedback)
        self.assertEqual(sources, [("Implementation report", "msg_release")])

    def test_live_topic_reader_keeps_native_questions_and_revision_aliases(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "topic-lifecycle.json").read_text())
        record = dict(fixture, messages=fixture["messages"][:7])

        def project(record):
            messages = record["messages"]
            boundary = workspace.AppendBoundary(len(messages), messages[-1]["id"])
            cards = workspace.CardSnapshot(boundary, {m["id"]: m["questions"] for m in messages if m.get("questions")})
            return workspace.project_status(messages, cards, None)

        first, second = "msg_capture/T1", "msg_capture/T2"
        snapshot = workspace.decision_snapshot(record, project(record))
        detail = snapshot.read_detail
        self.assertEqual(snapshot.title, "Decision history")
        self.assertIn(first, snapshot.rows)
        self.assertIn(second, snapshot.rows)
        self.assertEqual(snapshot.select_item("msg_question/q-visibility"), second)
        self.assertIn("## Your input", detail(second)[4])
        self.assertIn("A partial report may arrive early.", detail(second)[4])
        self.assertNotIn("Topic: msg_capture/T2", detail(second)[4])
        self.assertIn("Explicit attestation", detail(second)[4])
        self.assertNotIn("## Implementation", detail(second)[4])
        self.assertFalse(any(mid == "msg_tangent" for _, _, mid in detail(first)[5]))

        record = dict(fixture, messages=fixture["messages"][:12])
        entries = workspace.team.decision_entries(record)
        newer = workspace.decision_snapshot(record, project(record))
        detail = newer.read_detail
        self.assertTrue({first, second} <= newer.rows.keys())
        self.assertEqual(newer.select_item("msg_revise"), first)
        self.assertEqual(newer.select_item(first), first)
        self.assertEqual(
            [entry.topic.key for entry in workspace.match_decision_item(entries, "msg_joint")],
            ["msg_capture/T1", "msg_capture/T2"],
        )
        self.assertEqual(detail(first)[1], "Decision Recorded · Impl Reported (no ref)")
        self.assertIn("## Decision", detail(first)[4])
        self.assertIn("## Implementation", detail(first)[4])
        self.assertNotIn("## Historical measurements", detail(first)[4])
        self.assertIn("Shipped: The reader now shows short descriptions.", detail(first)[4])
        self.assertNotIn("Late release", detail(first)[4])
        self.assertIn("Decision Superseded", detail(second)[1])

    def test_list_hides_resolved_threads_by_default_but_all_includes_them(self):
        sid = self.register("claude", self.root)
        self.add_thread(self.thread, self.title, resolved_at="2026-11-28T00:00:00Z")
        open_thread = "msg_open"
        self.add_thread(open_thread, "Open thread")
        self.register("agy", thread=open_thread)

        self.patch(sys, "argv", ["workspace", "list"])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        self.assertIn(open_thread, output.getvalue())
        self.assertNotIn(self.thread, output.getvalue())

        sys.argv.append("--all")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        self.assertIn(open_thread, output.getvalue())
        self.assertIn(self.thread, output.getvalue())
        ((_, command),) = self.plan("resume", project=None)
        self.assertEqual(shlex.split(command)[-1], sid)

        self.add_thread(self.thread, self.title, resolved_at=None)
        sys.argv.remove("--all")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        self.assertIn(self.thread, output.getvalue())

    def test_resume_rejects_ambiguous_names_without_project(self):
        self.register("codex", self.root)
        project = self.root / "another project"
        project.mkdir()
        self.add_thread("msg_second", self.title)
        sid = self.register("agy", self.root, thread="msg_second", project=project)
        with self.assertRaisesRegex(ValueError, "Use a thread ID or --project"):
            self.plan("resume", thread=self.title, project=None)
        ((_, command),) = self.plan("resume", thread="msg_second", project=None)
        self.assertEqual(shlex.split(command)[-1], sid)
