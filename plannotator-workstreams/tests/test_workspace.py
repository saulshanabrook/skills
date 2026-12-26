import argparse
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
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from plannotator_workstreams import native_session, workspace
from plannotator_workstreams import workstream_quota as quota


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
        self.inbox_check = self.patch(workspace.onboarding, "require_inbox")
        self.dsh_issues = self.patch(workspace.onboarding, "dsh_issues", return_value=[])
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
            agy_model=workspace.DEFAULT_AGY_MODEL,
        )
        return workspace.launch_plan(argparse.Namespace(action=action, **(options | kwargs)))

    def test_launch_commands_do_not_check_or_install_updates(self):
        self.register("codex")
        launch = self.patch(workspace, "launch_panes")
        self.patch(workspace, "open_start_inbox")
        process = self.patch(subprocess, "Popen", side_effect=AssertionError("unexpected subprocess"))
        for command in ("start", "resume"):
            with patch.object(sys, "argv", ["workstream", command, self.thread, "--project", str(self.root)]):
                workspace.main()
        self.assertEqual(launch.call_count, 2)
        process.assert_not_called()

    def test_inbox_check_precedes_live_start_only(self):
        self.inbox_check.side_effect = ValueError("Missing Inbox")
        selected = self.thread, self.title, {}, self.root
        with patch.object(workspace, "selected_members", return_value=selected) as select:
            with self.assertRaisesRegex(ValueError, "Missing Inbox"):
                self.plan("start")
            select.assert_not_called()
            self.plan("start", dry_run=True)
            self.plan("resume")
        self.inbox_check.assert_called_once_with()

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

    def test_interactive_start_opens_agent_panes_and_the_matching_inbox_thread(self):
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
        agent, inbox = run.call_args_list
        self.assertEqual(agent.args[0][2], workspace.ITERM)
        agent_script = b64decode(shlex.split(agent.args[0][5])[-1]).decode()
        self.assertIn(f"PLANNOTATOR_DATA_DIR={shlex.quote(isolated)}", agent_script)
        self.assertIn(f"XDG_STATE_HOME={shlex.quote(os.environ['XDG_STATE_HOME'])}", agent_script)
        self.assertNotIn("never-forward", agent_script)
        self.assertEqual(inbox.args[0], ["plannotator", "inbox", "--open", self.thread])
        self.assertEqual(inbox.kwargs["env"]["PLANNOTATOR_INBOX_CONNECT"], "0")
        self.assertNotIn(f"workstream status {self.thread}", output.getvalue())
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
                workspace.open_start_inbox(self.thread)
                self.assertNotIn(f"workstream status {self.thread}", output.getvalue())
                self.assertIn(f"plannotator inbox --open {self.thread}", output.getvalue())
        run.assert_not_called()

    def test_resume_missing_registered_folder(self):
        missing = self.root / "moved"
        self.register("codex", self.root, project=missing)
        with (
            patch.object(sys, "argv", ["workstream", "resume", self.thread]),
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as raised,
        ):
            workspace.main()
        self.assertEqual(raised.exception.code, 1)
        self.assertIn(str(missing), err.getvalue())
        self.assertIn("Moving a project is not supported yet", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.stall_start.assert_not_called()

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
        commands = [(label, shlex.split(cmd)) for label, cmd in plan]
        codex, _, agy = [args for _, args in commands]
        self.assertIn(f"workstream-thread start {self.thread} --host codex", codex.pop())
        self.assertIn(f"workstream-thread start {self.thread} --host agy", agy.pop())
        self.assertEqual(agy.pop(), "--prompt-interactive")
        self.assertEqual(
            commands,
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
                        "--name",
                        self.title,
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
        self.assertEqual(shlex.split(cmd)[-2], chosen)

    def test_new_agents_receive_join_prompt_and_bypass_permissions(self):
        alias = self.root / "project alias"
        alias.symlink_to(self.root)
        hosts = ["codex", "claude", "agy"]
        plan = self.plan("start", host=hosts, project=alias)
        for host, (name, cmd) in zip(hosts, plan, strict=True):
            self.assertEqual(name, f"{self.title} ({host})")
            args = shlex.split(cmd)[4:]
            self.assertEqual(args[0], f"/bin/{host}")
            if host == "codex":
                self.assertEqual(args[1:-1], ["--sandbox", "danger-full-access", "--ask-for-approval", "never"])
            else:
                self.assertIn("--dangerously-skip-permissions", args)
            if host == "claude":
                self.assertEqual(args[args.index("--effort") + 1], "medium")
                self.assertEqual(args[args.index("--model") + 1], "sonnet")
                self.assertEqual(args[args.index("--name") + 1], self.title)
                self.assertEqual(
                    args[args.index("--settings") + 1], '{"preferredNotifChannel":"notifications_disabled"}'
                )
            elif host == "agy":
                self.assertEqual(args[args.index("--model") + 1], "gemini-4-neon-high")
                self.assertNotIn("--effort", args)
            self.assertTrue(args[-1].endswith(f"The Inbox thread name is {self.title}."))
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
                    self.assertEqual(
                        args[5:-2], ["resume", "--sandbox", "danger-full-access", "--ask-for-approval", "never"]
                    )
                elif sid == claude_id:
                    self.assertEqual(
                        args[5:-2],
                        [
                            "--dangerously-skip-permissions",
                            "--name",
                            self.title,
                            "--settings",
                            '{"preferredNotifChannel":"notifications_disabled"}',
                            "--resume",
                        ],
                    )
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
                DSH_SESSION_ID="outer-dsh",
                PLANNOTATOR_DATA_DIR=str(self.root),
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            panes = self.plan("start", thread=title)
        self.assertEqual(len(panes), 4)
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
        self.patch(
            workspace.shutil, "which", side_effect=lambda host: None if host in ("agy", "dsh") else f"/bin/{host}"
        )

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
        key = workspace.team.launcher_task_key(self.thread, "Investigate", "agy")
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
        self.register("dsh")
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
        workspace.shutil.which.side_effect = lambda host: f"/bin/{host}" if host not in ("agy", "dsh") else None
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

    def test_dsh_overlay_is_launch_local_and_resume_does_not_reenable_paused_delivery(self):
        roster = workspace.team.roster_dir(self.thread)
        overlay = roster / "dsh.patch.yml"
        panes = self.plan("start", dry_run=True)
        self.assertFalse(overlay.exists())
        self.assertEqual(
            [name for name, _ in panes], [f"{self.title} ({h})" for h in ("codex", "claude", "agy", "dsh")]
        )
        args = shlex.split(panes[-1][1])
        self.assertEqual(args[-6:-1], ["/bin/dsh", "--profile", "dsh-tui", "--patch", str(overlay)])
        self.assertIn(f"WORKSTREAM_DSH_THREAD={self.thread}", args)
        self.assertIn("DSH_TUI_BACKEND=dsh", args)
        self.assertIn("DSH_TUI_BACKEND_HANDOFF=dsh", args)
        self.assertIn("PLANNOTATOR_INBOX_TOOL=1", args)
        self.assertIn("DSH_PERMISSION_MODE=danger-full-access", args)
        self.assertIn("WORKSTREAM_DSH_CLI=/bin/workstream-thread", args)
        self.assertIn("--host dsh", args[-1])
        self.assertIn("'Hello: registered and subscribed'", args[-1])

        self.patch(workspace, "open_start_inbox")
        launch = self.patch(workspace, "launch_panes")
        with patch.object(
            sys, "argv", ["workstream", "start", self.thread, "--project", str(self.root), "--host", "dsh"]
        ):
            workspace.main()
        self.assertEqual(launch.call_args.args[3], [panes[-1]])
        self.assertIn(json.dumps(str(Path(workspace.__file__).with_name("dsh.cjs").resolve())), overlay.read_text())
        self.assertNotIn("__DSH_ADAPTER__", overlay.read_text())

        sid = self.register("dsh", self.root)
        enabled = roster / "dsh" / sid / "enabled"
        enabled.unlink()
        with contextlib.redirect_stderr(io.StringIO()) as output:
            ((_, command),) = self.plan("resume")
        self.assertIn("remains paused", output.getvalue())
        self.assertIn(f"workstream-thread join {self.thread} --host dsh --project {self.root}", output.getvalue())
        self.assertEqual(shlex.split(command)[-2:], ["--resume", sid])
        self.assertIn(f"WORKSTREAM_DSH_SESSION={sid}", command)
        self.assertFalse(enabled.exists())

    def test_unready_dsh_skips_default_launch_but_explicit_selection_fails(self):
        self.dsh_issues.return_value = ["select luminal/deepseek-slow"]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.plan("start"), self.plan("start", host=["codex", "claude", "agy"]))
        self.assertEqual(err.getvalue().splitlines(), ["Skipping dsh. Please select luminal/deepseek-slow."])
        with self.assertRaisesRegex(ValueError, "Cannot launch dsh.*luminal"):
            self.plan("start", host=["codex", "dsh"])
        self.register("codex", self.root)
        sid = self.register("dsh", self.root)
        self.dsh_issues.return_value = ["install dsh or add it to PATH"]
        workspace.shutil.which.side_effect = lambda host: None if host == "dsh" else f"/bin/{host}"
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.plan("resume"), self.plan("resume", host=["codex"]))
        self.assertIn("Skipping dsh. Please install dsh", err.getvalue())
        with self.assertRaisesRegex(ValueError, "Cannot launch dsh.*PATH"):
            self.plan("resume", session=[f"dsh={sid}"])
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.pause_command(self.thread, options=workspace.PaneOptions(project=self.root, dry_run=True))
        self.assertIn(f"--host dsh --session {sid}", output.getvalue())

    def test_dsh_absent_is_silent_and_resume_uses_only_the_registered_roster(self):
        workspace.shutil.which.side_effect = lambda host: None if host == "dsh" else f"/bin/{host}"
        hosts = ["codex", "claude", "agy"]
        with contextlib.redirect_stderr(io.StringIO()) as output:
            self.assertEqual(self.plan("start"), self.plan("start", host=hosts))
        self.assertEqual(output.getvalue(), "")
        for host in hosts:
            self.register(host, self.root)
        workspace.shutil.which.side_effect = lambda host: f"/bin/{host}"
        self.assertEqual(self.plan("resume"), self.plan("resume", host=hosts))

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
            ("status", []),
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
        feedback.assert_called_once_with(self.thread, self.root, "", approval=None, target="github", attach=())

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
        with contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        self.assertIn("Direct Plannotator replies can still wake an open pane", output.getvalue())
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

    def test_resume_repairs_only_the_selected_enabled_push_watcher_in_its_pane(self):
        def plan(host, sid):
            return shlex.split(self.plan("resume", session=[f"{host}={sid}"], dry_run=True)[0][1])

        for host in ("codex", "agy", "claude"):
            sid = self.register(host, self.root)
            member = workspace.team.roster_dir(self.thread) / host / sid
            cursor = member / "cursor.json"
            cursor.write_text('{"offset": 412, "pending": {"token": "prior"}}')
            paused = self.register(host, self.root)
            paused_enabled = member.parent / paused / "enabled"
            paused_enabled.unlink()

            with self.subTest(host=host):
                stopped = plan(host, sid)
                with (member / "watch.lock").open("a+") as guard:
                    fcntl.flock(guard, fcntl.LOCK_EX)
                    running = plan(host, sid)
                    if host == "agy":
                        workspace.team.save(member / "watcher.json", {"pid": os.getpid(), "ls_address": "127.0.0.1:1"})
                        with patch.object(workspace.team.socket, "create_connection", side_effect=OSError):
                            self.assertEqual(plan(host, sid), stopped)
                self.assertEqual(stopped, running)
                if host == "claude":
                    self.assertEqual(running[-1], sid)
                else:
                    self.assertIn(f"{workspace.team.HOSTS[host]} equals {sid}", stopped[-1])
                    self.assertIn(f"workstream-thread start {self.thread} --host {host}", stopped[-1])
                    self.assertIn("saved cursor", stopped[-1])
                self.assertFalse(paused_enabled.exists())
                self.assertEqual(cursor.read_text(), '{"offset": 412, "pending": {"token": "prior"}}')
        self.stall_start.assert_not_called()

    def test_active_resume_prints_reconnect_commands_without_enabling_or_launching(self):
        workspace.is_session_live.return_value = True
        for host in workspace.team.HOSTS:
            sid = self.register(host, self.root)
            enabled = workspace.team.roster_dir(self.thread) / host / sid / "enabled"
            for state in ("running", "stopped", "stale", "paused"):
                with (
                    self.subTest(host=host, state=state),
                    patch.object(workspace.team, "watcher_status", return_value=state),
                    contextlib.redirect_stderr(io.StringIO()) as stderr,
                ):
                    if state == "paused":
                        enabled.unlink()
                    self.assertEqual(self.plan("resume", host=[host]), [])
                    self.assertEqual(enabled.exists(), state != "paused")
                    text = stderr.getvalue()
                    self.assertIn(f"{sid} is already active", text)
                    if state == "running" or (host in ("claude", "dsh") and state != "paused"):
                        self.assertNotIn("workstream-thread", text)
                        continue
                    self.assertIn(f"{workspace.team.HOSTS[host]} equals {sid}", text)
                    self.assertIn("then run the footer's command to save each page", text)
                    self.assertNotIn("--mark-read", text)
                    commands = shlex.split(text.splitlines()[-1])
                    self.assertEqual("join" in commands, state == "paused")
                    self.assertEqual("start" in commands, host in ("codex", "agy"))
                    self.assertEqual(
                        commands[-6:], ["catch-up", self.thread, "--host", host, "--project", str(self.root)]
                    )

    def test_list_reports_any_live_enabled_session_and_distinguishes_uncertain_presence(self):
        self.register("codex")
        live = self.register("codex")
        self.register("agy")
        paused = self.register("agy")
        (workspace.team.roster_dir(self.thread) / "agy" / paused / "enabled").unlink()
        self.register("claude")

        def presence(reg):
            if reg["host"] == "claude":
                raise PermissionError
            return reg["session"] in {live, paused}

        workspace.is_session_live.side_effect = presence
        self.assertEqual(workspace.workstream_list_rows()[0][3], "agy (offline), claude (unknown), codex (live)")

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
        self.assertIn("claude (paused), codex (offline)", rows[1])
        self.assertIn(self.thread, rows[1])
        self.assertIn("Another workstream", rows[2])
        self.assertIn(str(second_project), rows[2])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            workspace.list_workstreams(second_project)
        self.assertIn("Another workstream", output.getvalue())
        self.assertNotIn(self.title, output.getvalue())

    def test_bare_command_lists_workstreams_in_all_terminal_modes(self):
        self.register("codex")
        for stdin_tty, stdout_tty in ((False, False), (True, False), (False, True), (True, True)):
            with (
                self.subTest(stdin_tty=stdin_tty, stdout_tty=stdout_tty),
                patch.object(sys, "argv", ["workstream"]),
                patch.object(sys.stdin, "isatty", return_value=stdin_tty),
                contextlib.redirect_stdout(io.StringIO()) as output,
                patch.object(output, "isatty", return_value=stdout_tty),
            ):
                workspace.main()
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
        self.assertIn("Open questions 0 · Owed 0", output.getvalue())

        args[2] = "msg_unregistered"
        with contextlib.redirect_stdout(io.StringIO()):
            workspace.main()
        read.assert_called_with(self.root / "inbox/inbox.json", "msg_unregistered", None)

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
        observe = self.patch(workspace, "observe", wraps=workspace.observe)
        with (
            patch.object(sys, "argv", ["workstream", "status", self.thread, "--aim"]),
            patch.object(sys.stdin, "isatty", return_value=True),
            contextlib.redirect_stdout(io.StringIO()) as output,
            patch.object(output, "isatty", return_value=True),
        ):
            workspace.main()
        observe.assert_not_called()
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
            ([*args, "--aim", "--json"], 2, "--aim cannot be used with --json"),
            ([*args, "--aim", "--view", "you"], 2, "Unknown option: --view"),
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

    def test_status_json_keeps_native_observation_in_v3_diagnostic(self):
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
            patch.object(sys, "argv", ["workspace", "status", self.thread, "--json"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            workspace.main()
        self.assertEqual(
            native.call_args.kwargs, {"inspect_native": True, "bounded_native": False, "data_dir": self.root}
        )
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["version"], 3)
        self.assertEqual(payload["through"], {"count": 1, "source": "msg_fix"})
        self.assertEqual(payload["card_coverage"], "verified")
        self.assertEqual(payload["owed"], [])
        self.assertNotIn("projection", payload)
        self.assertEqual([(row["id"], row["stage"]) for row in payload["topics"]], [("msg_fix/T1", "Captured")])
        self.assertEqual(payload["observation"]["findings"][0]["source"], "msg_fix")
        self.assertEqual(payload["observation"]["quota"]["codex"]["reason"], "cache file missing")

    def test_status_renders_the_same_open_handoff_as_v3_json(self):
        session = str(uuid4())
        record = {
            "thread_id": self.thread,
            "messages": [
                {
                    "id": "msg_accept",
                    "created_at": "2026-11-28T01:00:00Z",
                    "author": {"kind": "agent", "host": "claude", "session": session},
                    "body": "Handoff: review accept Read the candidate",
                }
            ],
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        self.patch(
            workspace,
            "observe",
            return_value={
                "as_of": "2026-11-28T02:30:00Z",
                "idle": "all_idle",
                "sessions": [
                    {"host": "claude", "session": session, "presence": "live", "delivery_enabled": True, "idle": "idle"}
                ],
            },
        )
        args = ["workspace", "status", self.thread]
        with patch.object(sys, "argv", [*args, "--json"]), contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["version"], 3)
        (row,) = payload["handoffs"]
        self.assertEqual(row["id"], "review")
        self.assertEqual(row["owner"], {"host": "claude", "session": session})
        self.assertEqual(row["acceptance_source"], "msg_accept")
        self.assertEqual(row["age_seconds"], 5400)
        self.assertEqual(row["observed_state"], "idle")
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(io.StringIO()) as output:
            workspace.main()
        self.assertIn("Open handoff · review · claude · 1.5h · idle", output.getvalue())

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
                    "auth_current": True,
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
            for mode in ([], ["--json"]):
                with (
                    self.subTest(failing=failing, mode=mode),
                    patch.object(sys, "argv", [*args, *mode]),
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
                    if mode:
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

    def test_status_shows_three_recent_person_lines_in_first_append_order(self):
        person = {
            "thread_id": self.thread,
            "author": {"kind": "person", "name": "Sam"},
            "created_at": "2026-11-28T01:00:00Z",
        }
        first = person | {"id": self.thread, "body": "Old context"}
        second = person | {"id": "msg_second", "body": "Original"}
        agent = person | {"id": "msg_agent", "author": {"kind": "agent"}, "body": "Update"}
        third = person | {"id": "msg_third", "body": "Check this", "reply_to": agent["id"]}
        fourth = person | {"id": "msg_fourth", "body": "First line\n" + "é" * 200}
        edited = second | {"body": "Revised"}
        supervisor = person | {"id": "msg_stall", "idempotency_key": workspace.team.STALL_KEY_PREFIX + "test"}
        future = person | {"id": "msg_future", "body": "After the window"}
        appends = [first, second, agent, third, fourth, edited, supervisor, future]
        self.journal.write_text(
            "".join(
                json.dumps({"kind": "message", "seq": seq, "record": post}) + "\n"
                for seq, post in enumerate(appends, 11)
            )
        )
        record = {
            "thread_id": self.thread,
            "project": {"root": str(self.root)},
            "messages": [first, edited, agent, third, fourth, supervisor],
            "_inbox_cursor": 17,
        }
        self.patch(workspace.subprocess, "check_output", return_value=f"{self.root}\n")
        self.patch(workspace.team, "read_window_decisions", return_value=record)
        for verified in (True, False):
            if not verified:
                record.pop("_inbox_cursor")
            expected = [
                workspace.team.compact_history_row(seq if verified else "?", post)
                for seq, post in [(12, edited), (14, third), (15, fourth)]
            ]
            for flags in ([], ["--json"]):
                with (
                    self.subTest(verified=verified, flags=flags),
                    patch.object(sys, "argv", ["workstream", "status", self.thread, *flags]),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                ):
                    workspace.main()
                if flags:
                    self.assertEqual(json.loads(output.getvalue())["recent_person_posts"], expected)
                else:
                    lines = output.getvalue().splitlines()
                    self.assertEqual([line for line in lines if line.startswith("[")], expected)

    def test_status_uses_cursor_bounded_edits_and_native_questions(self):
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
                patch.object(sys, "argv", ["workspace", "status", self.thread, *flags]),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                workspace.main()
            if flags:
                payload = json.loads(out.getvalue())
                self.assertEqual(payload["journal_cursor"], 4)
                self.assertEqual(payload["through"], {"count": 3, "source": "msg_first"})
                self.assertEqual([row["id"] for row in payload["topics"]], ["msg_kept/T1"])
                self.assertEqual(
                    [(row["id"], row["topic"]) for row in payload["open_questions"]],
                    [("msg_kept/q-test", "msg_kept/T1")],
                )
            else:
                self.assertIn("Kept capture", out.getvalue())
                self.assertNotIn("Future edit", out.getvalue())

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
            self.assertEqual(len(payload["open_questions"]), count)
            self.assertEqual(
                [row["id"] for row in payload["open_questions"]],
                [f"{source}/{key}" for source, key in expected_blockers],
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
        self.assertEqual(shlex.split(command)[-3], sid)
