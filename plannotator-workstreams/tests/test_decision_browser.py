import asyncio
import subprocess
import sys
import unittest
from dataclasses import replace
from threading import Event
from unittest.mock import patch

from textual.containers import VerticalScroll
from textual.widgets import Button, Markdown, OptionList, Static

from plannotator_workstreams import workspace
from plannotator_workstreams.decision_browser import (
    AimScreen,
    DecisionBrowser,
    DecisionSnapshot,
    DiscussionSource,
    IndexScreen,
    ReaderScreen,
    ResumeScreen,
    WorkstreamsScreen,
)


def read_detail(key):
    index = int(key.removeprefix("msg_"))
    return (
        f"Decision {index}",
        "Recorded",
        "Agent",
        "cyan",
        f"Decision body {index}",
        [("Reviewer · 10:11 · First source", f"Source {index}", f"msg_source{index}")],
        "Source msg_test",
    )


def snapshot(labels):
    def select_item(item):
        return f"msg_{int(item) - 1}" if item.isdecimal() else item

    return DecisionSnapshot(
        "Workstream", {f"msg_{i}": label for i, label in enumerate(labels)}, read_detail, select_item
    )


class DecisionBrowserTest(unittest.IsolatedAsyncioTestCase):
    def test_late_refresh_ignores_unmounted_index(self):
        app = DecisionBrowser("Workstream", lambda: None)
        index = IndexScreen()
        app.index_screen = index
        app.apply_snapshot(snapshot([]), index)
        self.assertIsNone(app.snapshot)

    async def test_unified_index_header_keeps_topics_visible_and_selected(self):
        decision = replace(snapshot(["First", "Second"]), columns="Updated  Topic", aim="Aim · " + "long aim " * 20)
        lines = (
            "Needs you 2 · Doing 0 · Queued 0 (0 decide, 0 build) · Done 1",
            "Owed by agents 1",
            "codex live · " + "long host detail " * 10,
            "claude idle · agy offline",
        )
        app = DecisionBrowser("Workstream", lambda: replace(decision, summary=lines))
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            index = app.screen
            await pilot.press("down")
            self.assertIs(app.screen, index)
            summary = index.query_one("#index-summary", Static)
            columns = index.query_one("#index-columns", Static)
            choices = index.query_one(OptionList)
            for width in (80, 120):
                await pilot.resize_terminal(width, 24)
                await pilot.pause()
                self.assertEqual(str(summary.content), "\n".join(lines))
                self.assertEqual(summary.size.height, 4)
                self.assertEqual(columns.region.y - index.query_one("#index-title").region.y, 6)
                self.assertGreater(choices.size.height, 2)
                self.assertEqual(choices.highlighted, 1)
                self.assertIn("…", summary.render_line(2).text)
                self.assertIn("Owed by agents", summary.render_line(1).text)

            lines = (lines[0], *lines[2:])
            await pilot.press("r")
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(summary.size.height, 3)
            self.assertEqual(choices.highlighted, 1)

    async def test_hub_retraces_navigation_and_keeps_selection_by_thread_id(self):
        first = ("2026-11-30 09:10", "Same title", "/project/first", "agy (paused)", "msg_first")
        second = ("2026-11-30 09:05", "Same title", "/project/second", "codex", "msg_second")
        streams = [first, second]
        opened = []

        def thread_loader(thread, project):
            opened.append((thread, project))
            return lambda: snapshot(["Recorded choice"])

        app = DecisionBrowser("Workstreams", None, load_workstreams=lambda: list(streams), thread_loader=thread_loader)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            hub = app.screen
            self.assertIsInstance(hub, WorkstreamsScreen)
            options = hub.query_one(OptionList)
            self.assertEqual(options.option_count, 2)
            await pilot.press("down")
            streams.reverse()
            await pilot.press("r")
            await pilot.pause()
            self.assertEqual(options.highlighted, 0)
            await pilot.press("enter")
            await pilot.pause()
            self.assertEqual(opened, [("msg_second", "/project/second")])
            self.assertIsInstance(app.screen, IndexScreen)
            await pilot.press("enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, ReaderScreen)
            await pilot.press("escape", "escape")
            await pilot.pause()
            self.assertIs(app.screen, hub)
            self.assertEqual(options.highlighted, 0)

    async def test_hub_actions_run_once_on_highlighted_row_and_refresh(self):
        first = ("2026-11-30 09:10", "Same title", "/project/first", "agy", "msg_first")
        second = ("2026-11-30 09:05", "Same title", "/project/second", "codex", "msg_second")
        streams = [first, second]
        started = Event()
        release = Event()

        def run(command, **kwargs):
            if command[5] == "pause":
                started.set()
                if not release.wait(10):
                    raise AssertionError("Pause was not released")
                streams[:] = [(*second[:3], "codex (paused)", second[4]), first]
                return subprocess.CompletedProcess(command, 0, "Paused codex", "")
            return subprocess.CompletedProcess(command, 0, "", "codex is already active")

        app = DecisionBrowser(
            "Workstreams",
            None,
            load_workstreams=lambda: list(streams),
            thread_loader=lambda *_: lambda: snapshot(["A"]),
        )
        prefix = [sys.executable, "-I", "-B", "-m", "plannotator_workstreams.workspace"]
        target = ["msg_second", "--project", "/project/second"]
        with (
            patch("plannotator_workstreams.decision_browser.subprocess.run", side_effect=run) as dispatch,
            patch.object(app, "notify") as notify,
        ):
            async with app.run_test(size=(80, 24)) as pilot:
                await app.workers.wait_for_complete()
                hub = app.screen
                choices = hub.query_one(OptionList)
                try:
                    await pilot.press("down", "p")
                    self.assertTrue(await asyncio.to_thread(started.wait, 3))
                    notify.assert_called_once_with("Running…", title="Pause · Same title", markup=False)
                    await pilot.press("p", "u", "r")
                    self.assertEqual(dispatch.call_count, 1)
                    self.assertIs(app.screen, hub)
                finally:
                    release.set()
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(dispatch.call_args.args[0], [*prefix, "pause", *target])
                self.assertEqual(dispatch.call_args.kwargs["stdin"], subprocess.DEVNULL)
                self.assertEqual(choices.highlighted, 0)
                self.assertIn("codex (paused)", str(choices.highlighted_option.prompt))
                self.assertEqual(notify.call_args.args[0], "Paused codex")

                await pilot.press("u")
                dialog = app.screen
                self.assertIsInstance(dialog, ResumeScreen)
                self.assertIn("/project/second\nmsg_second", str(dialog.query_one(Static).content))
                self.assertEqual(dialog.focused.id, "cancel")
                self.assertEqual(dispatch.call_count, 1)
                await pilot.press("enter")
                self.assertIs(app.screen, hub)
                self.assertEqual(dispatch.call_count, 1)
                await pilot.press("u", "escape")
                self.assertIs(app.screen, hub)
                self.assertEqual(dispatch.call_count, 1)

                await pilot.press("u")
                choices.highlighted = 1
                await pilot.press("tab")
                self.assertIs(app.screen.focused, app.screen.query_one("#resume", Button))
                await pilot.press("enter")
                await app.workers.wait_for_complete()
                self.assertEqual(dispatch.call_args.args[0], [*prefix, "resume", *target])
                self.assertEqual(dispatch.call_args.kwargs["stdin"], subprocess.DEVNULL)
                self.assertEqual(notify.call_args.args[0], "codex is already active")
                self.assertEqual(notify.call_args.kwargs["severity"], "warning")

                await pilot.press("enter")
                await app.workers.wait_for_complete()
                self.assertIsInstance(app.screen, IndexScreen)
                await pilot.press("p", "u", "enter")
                self.assertIsInstance(app.screen, ReaderScreen)
                await pilot.press("p", "u")
                self.assertEqual(dispatch.call_count, 2)

    async def test_hub_actions_require_selection_and_show_cli_failures(self):
        streams = []
        app = DecisionBrowser("Workstreams", None, load_workstreams=lambda: list(streams))
        failure = "Choose a registered codex --session codex=UUID from ['first', 'second']"
        with (
            patch(
                "plannotator_workstreams.decision_browser.subprocess.run",
                return_value=subprocess.CompletedProcess([], 1, "", failure),
            ) as dispatch,
            patch.object(app, "notify") as notify,
        ):
            async with app.run_test(size=(80, 24)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.press("p", "u")
                dispatch.assert_not_called()

                streams.append(("—", "Registered stream", "/project", "codex", "msg_stream"))
                await pilot.press("r")
                await app.workers.wait_for_complete()
                await pilot.press("u", "tab", "enter")
                await app.workers.wait_for_complete()
                dispatch.assert_called_once()
                notify.assert_called_with(failure, title="Resume · Registered stream", severity="error", markup=False)

    async def test_hub_actions_show_timeout_and_spawn_error(self):
        streams = [("—", "Registered stream", "/project", "codex", "msg_stream")]
        app = DecisionBrowser("Workstreams", None, load_workstreams=lambda: streams)
        with (
            patch(
                "plannotator_workstreams.decision_browser.subprocess.run",
                side_effect=[subprocess.TimeoutExpired([], 60), OSError("could not spawn command")],
            ) as dispatch,
            patch.object(app, "notify") as notify,
        ):
            async with app.run_test(size=(80, 24)) as pilot:
                await app.workers.wait_for_complete()
                hub = app.screen
                await pilot.press("u", "tab", "enter")
                await app.workers.wait_for_complete()
                self.assertEqual(dispatch.call_args.kwargs["timeout"], 60)
                notify.assert_called_with(
                    "Timed out after 60 seconds. Check delivery state and iTerm2 panes before retrying.",
                    title="Resume · Registered stream",
                    severity="error",
                    markup=False,
                )
                await pilot.press("r", "p")
                await app.workers.wait_for_complete()
                self.assertIs(app.screen, hub)
                self.assertEqual(dispatch.call_count, 2)
                notify.assert_called_with(
                    "could not spawn command", title="Pause · Registered stream", severity="error", markup=False
                )

    async def test_grouped_index_keeps_lane_only_keys_and_follows_selection_across_closure(self):
        def post(mid, body):
            return {"id": mid, "created_at": "2026-12-01T00:00:00Z", "author": {"kind": "agent"}, "body": body}

        messages = [
            post("msg_open", "T1: Same title — Open need → FIX"),
            post("msg_done", "decision: Same title\nImplementation: none"),
            post("msg_question", "Native question for the person"),
            post("msg_bad", "T1: Missing need separator → EXPLORE"),
        ]

        def load():
            boundary = workspace.AppendBoundary(len(messages), messages[-1]["id"])
            cards = workspace.CardSnapshot(
                boundary, {"msg_question": [{"key": "q-name", "state": "open", "prompt": "Same title"}]}
            )
            projection = workspace.project_status(messages, cards, None)
            thread = {"thread_id": "msg_stream", "messages": messages}
            return workspace.decision_snapshot(thread, projection)

        app = DecisionBrowser("Workstream", load)
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            index = app.screen
            options = index.query_one(OptionList)
            question = "question:msg_question/q-name"
            topic = "msg_open/T1"
            self.assertEqual(index.selected_key, question)
            self.assertEqual(
                [option.prompt.plain for option in options.options if option.disabled],
                ["Needs you 1", "Warnings 1  ▸", "Active topics and decisions", "Done 1  ▸"],
            )
            warning = "rejected_record:msg_bad/Unparsed topic capture"
            self.assertNotIn("msg_done", app.keys)
            self.assertNotIn(warning, app.keys)
            await pilot.press("g", "enter")
            self.assertEqual(app.screen.key, question)
            self.assertIn("Native question awaits input", app.screen.query_one(Markdown).source)
            await pilot.press("escape")
            self.assertNotIn(warning, app.keys)
            self.assertIn("msg_done", app.keys)
            await pilot.press("w", "g", "j")
            self.assertEqual(index.selected_key, warning)
            await pilot.press("w")
            self.assertEqual(index.selected_key, question)
            self.assertNotIn(warning, app.keys)
            await pilot.press("w", "j")
            self.assertEqual(index.selected_key, warning)
            await pilot.press("enter", "n", "escape")
            self.assertEqual(index.selected_key, topic)

            messages.append(post("msg_ship", "Implements: msg_open/T1\nShipped: Finished the repair."))
            app.request_refresh()
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(index.selected_key, topic)
            self.assertIn("msg_done", app.keys)
            await pilot.press("h")
            self.assertNotIn(topic, app.keys)
            self.assertEqual(index.selected_key, question)
            await pilot.press("h", "g")
            self.assertEqual(index.selected_key, question)

        app = DecisionBrowser("Workstream", load, "2")
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertEqual(app.screen.key, "msg_done")
            await pilot.press("escape")
            self.assertEqual(app.screen.selected_key, "msg_done")

    async def test_hub_keeps_showing_workstreams_when_no_thread_loader_is_available(self):
        stream = ("2026-11-30 09:10", "Workstream", "/project", "codex", "msg_first")
        app = DecisionBrowser("Workstreams", None, load_workstreams=lambda: [stream])
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            hub = app.screen
            self.assertEqual(hub.query_one(OptionList).option_count, 1)
            with patch.object(app, "notify") as notify:
                await pilot.press("enter")
                await pilot.pause()
                notify.assert_called_once_with("Workstream details are unavailable", severity="warning")
            self.assertIs(app.screen, hub)

    async def test_host_status_updates_without_refreshing_open_reader(self):
        decision = replace(snapshot(["Recorded choice"]), columns="Status")
        summary = ("State · Active", "codex live, 0m ago")
        app = DecisionBrowser("Workstream", lambda: replace(decision, summary=summary))
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            index = app.screen
            self.assertEqual(str(index.query_one("#index-summary", Static).content), "\n".join(summary))
            await pilot.press("enter")
            reader = app.screen
            self.assertIsInstance(reader, ReaderScreen)
            with patch.object(reader, "refresh_decision", wraps=reader.refresh_decision) as refresh:
                summary = ("State · Active", "codex offline, 1m ago")
                app.request_refresh()
                await app.workers.wait_for_complete()
                await pilot.pause()
                refresh.assert_not_called()
            self.assertEqual(str(index.query_one("#index-summary", Static).content), "\n".join(summary))

    async def test_long_aim_can_be_opened_without_moving_the_selection(self):
        aim = "Aim · " + "See the work and steer it without interruptions. " * 60 + "End of aim."
        app = DecisionBrowser("Workstream", lambda: replace(snapshot(["One", "Two"]), columns="Status", aim=aim))
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            await pilot.press("down")
            index = app.screen
            self.assertEqual(index.query_one("#index-aim").size.height, 1)
            await pilot.press("a")
            self.assertIsInstance(app.screen, AimScreen)
            self.assertEqual(app.screen.query_one("#aim-dialog Static", Static).content, aim)
            self.assertGreater(app.screen.query_one(VerticalScroll).max_scroll_y, 0)
            app.request_refresh()
            await app.workers.wait_for_complete()
            await pilot.press("escape")
            self.assertIs(app.screen, index)
            self.assertEqual(index.query_one(OptionList).highlighted, 1)

    async def test_index_reader_navigation_and_independent_source(self):
        labels = ["Recorded  Use the Inbox to keep provenance through " * 4, "Answered  Yes — Keep the native report?"]
        app = DecisionBrowser("Workstream", lambda: snapshot(labels))
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIsInstance(app.screen, IndexScreen)
            self.assertEqual(app.screen.query_one(OptionList).highlighted, 0)
            await pilot.press("enter")
            self.assertIsInstance(app.screen, ReaderScreen)
            self.assertEqual(app.screen.query_one("#decision-body", Markdown).source, "Decision body 0")
            self.assertIsInstance(app.focused, VerticalScroll)

            await pilot.press("d")
            source = app.screen.query_one(DiscussionSource)
            self.assertFalse(source.collapsed)
            self.assertEqual(source.query_one(Markdown).source, "Source 0")
            await pilot.press("n")
            self.assertEqual(app.screen.query_one("#decision-body", Markdown).source, "Decision body 1")
            self.assertTrue(app.screen.query_one(DiscussionSource).collapsed)
            await pilot.press("left_square_bracket")
            self.assertEqual(app.screen.query_one("#decision-body", Markdown).source, "Decision body 0")
            await pilot.press("escape")
            self.assertIsInstance(app.screen, IndexScreen)
            self.assertEqual(app.screen.query_one(OptionList).highlighted, 0)
            await pilot.press("q")

    async def test_item_opens_reader_and_returns_to_index(self):
        app = DecisionBrowser("Workstream", lambda: snapshot(["Decided  First", "Decided  Second"]), "msg_1")
        async with app.run_test(size=(200, 48)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            self.assertIsInstance(app.screen, ReaderScreen)
            self.assertEqual(app.screen.query_one("#decision-body", Markdown).source, "Decision body 1")
            await pilot.click("#index")
            self.assertIsInstance(app.screen, IndexScreen)
            self.assertEqual(app.screen.query_one(OptionList).highlighted, 1)

    async def test_copy_selection_or_decision(self):
        app = DecisionBrowser("Workstream", lambda: snapshot(["Decided  First"]), "1")
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            with (
                patch("plannotator_workstreams.decision_browser.sys.platform", "darwin"),
                patch("plannotator_workstreams.decision_browser.subprocess.run") as pbcopy,
            ):
                await pilot.press("c")
                clipboard = pbcopy.call_args.kwargs["input"]
                self.assertIn("# Decision 0", clipboard)
                self.assertIn("Decision body 0", clipboard)
                self.assertNotIn("Source 0", clipboard)

                await pilot.press("d", "c")
                self.assertIn("Source 0", pbcopy.call_args.kwargs["input"])

                await pilot.mouse_down("#outcome", offset=(0, 0))
                await pilot.hover("#outcome", offset=(7, 0))
                await pilot.mouse_up("#outcome", offset=(7, 0))
                await pilot.press("ctrl+c")
                self.assertEqual(pbcopy.call_args.kwargs["input"], "Decision")

    async def test_live_refresh_preserves_index_and_open_reader(self):
        first = "msg_first"
        question = "msg_question/q-key"
        new = "msg_new"
        rows = {}
        updated = False
        offline = False
        stable_snapshot = None

        def load():
            if offline:
                raise ValueError("Offline")
            if stable_snapshot is not None:
                return stable_snapshot
            body = "New implementation report" if updated else "Original decision body"

            def detail(index):
                return (
                    "First decision",
                    "Shipped" if updated else "Decided",
                    "Agent",
                    "cyan",
                    "\n\n".join([body] * 35),
                    [("Reviewer · Discussion", "Discussion source content", "msg_source")],
                    "Source msg_first",
                )

            return DecisionSnapshot("Workstream", dict(rows), detail, lambda item: item)

        async def refresh(app, pilot):
            app.request_refresh()
            await app.workers.wait_for_complete()
            await pilot.pause()

        app = DecisionBrowser("Workstream", load)
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            index = app.screen
            choices = index.query_one(OptionList)
            self.assertEqual(choices.option_count, 0)
            rows.update({first: "Decided First", question: "Open Question"})
            await refresh(app, pilot)
            self.assertEqual(choices.highlighted, 0)
            self.assertEqual(choices.option_count, 2)
            await pilot.press("enter", "d")
            reader = app.screen
            source = reader.query_one(DiscussionSource)
            scroll = reader.query_one(VerticalScroll)
            source.query_one("CollapsibleTitle").focus(scroll_visible=False)
            await pilot.pause()
            await pilot.mouse_down(source.query_one("MarkdownParagraph"), offset=(0, 0))
            updated = True
            await refresh(app, pilot)
            self.assertIn("Original decision body", reader.query_one("#decision-body", Markdown).source)
            await pilot.hover(source.query_one("MarkdownParagraph"), offset=(10, 0))
            await pilot.mouse_up(source.query_one("MarkdownParagraph"), offset=(10, 0))
            selection = reader.get_selected_text()
            self.assertEqual(selection, "Discussion ")
            position = scroll.scroll_y
            self.assertGreater(position, 0)
            focus = app.focused

            rows.clear()
            rows.update({new: "Decided New", question: "Decided Next", first: "Shipped First"})
            await refresh(app, pilot)
            self.assertEqual(reader.key, first)
            self.assertEqual(reader.get_selected_text(), selection)
            self.assertIs(app.focused, focus)
            self.assertEqual(scroll.scroll_y, position)
            self.assertFalse(source.collapsed)
            self.assertIn("clear selection to refresh", reader.query_one("#reader-status", Static).content)
            self.assertEqual(choices.highlighted, 2)
            self.assertEqual(choices.option_count, 3)
            self.assertEqual(choices.get_option_at_index(2).prompt, "Shipped First")
            self.assertEqual(reader.query_one("#ordinal", Static).content, "3 of 3")

            offline = True
            await refresh(app, pilot)
            self.assertEqual(reader.query_one("#reader-status", Static).content, "Refresh unavailable")
            self.assertFalse(source.collapsed)
            offline = False
            await refresh(app, pilot)
            await pilot.press("r")
            self.assertIn("Original decision body", reader.query_one("#decision-body", Markdown).source)
            stable_snapshot = app.snapshot
            source.query_one("CollapsibleTitle").focus(scroll_visible=False)
            await pilot.pause()
            reader.clear_selection()
            await refresh(app, pilot)
            self.assertIn("New implementation report", reader.query_one("#decision-body", Markdown).source)
            self.assertFalse(reader.query_one(DiscussionSource).collapsed)
            self.assertIs(app.focused, reader.query_one("CollapsibleTitle"))
            self.assertEqual(scroll.scroll_y, position)
            self.assertEqual(reader.query_one("#reader-status", Static).content, "")

            stable_snapshot = None
            updated = False
            await refresh(app, pilot)
            self.assertIn("Original decision body", reader.query_one("#decision-body", Markdown).source)
