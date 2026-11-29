import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from textual.containers import VerticalScroll
from textual.widgets import Markdown, OptionList

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from decision_browser import DecisionBrowser, DiscussionSource, IndexScreen, ReaderScreen


def read_detail(index):
    return (
        f"Decision {index}", "Recorded", "Agent", "cyan", f"Decision body {index}",
        [("Reviewer · 10:11 · First source", f"Source {index}", f"msg_source{index}")],
        "Source msg_test",
    )


class DecisionBrowserTest(unittest.IsolatedAsyncioTestCase):
    async def test_index_reader_navigation_and_independent_source(self):
        labels = ["Recorded  Use the Inbox to keep provenance through " * 4, "Answered  Yes — Keep the native report?"]
        app = DecisionBrowser("Workstream", labels, read_detail, initial=1)
        async with app.run_test(size=(80, 24)) as pilot:
            self.assertIsInstance(app.screen, IndexScreen)
            self.assertEqual(app.screen.query_one(OptionList).highlighted, 1)
            await pilot.press("k", "enter")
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
        app = DecisionBrowser("Workstream", ["Recorded  First", "Recorded  Second"], read_detail,
                              initial=1, open_reader=True)
        async with app.run_test(size=(200, 48)) as pilot:
            self.assertIsInstance(app.screen, ReaderScreen)
            self.assertEqual(app.screen.query_one("#decision-body", Markdown).source, "Decision body 1")
            await pilot.click("#index")
            self.assertIsInstance(app.screen, IndexScreen)
            self.assertEqual(app.screen.query_one(OptionList).highlighted, 1)

    async def test_copy_selection_or_decision(self):
        app = DecisionBrowser("Workstream", ["Recorded  First"], read_detail, initial=0, open_reader=True)
        async with app.run_test(size=(80, 24)) as pilot:
            with patch("decision_browser.sys.platform", "darwin"), patch("decision_browser.subprocess.run") as pbcopy:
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
