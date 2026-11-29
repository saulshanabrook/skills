import sys
from pathlib import Path
import unittest

from textual.widgets import Collapsible, Markdown, OptionList

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from decision_browser import DecisionBrowser


class DecisionBrowserTest(unittest.IsolatedAsyncioTestCase):
    async def test_preselect_navigate_and_expand_discussion(self):
        def read_detail(index):
            return "Recorded", "Agent", "cyan", f"Decision {index}", f"Source {index}", "Source msg_test"

        app = DecisionBrowser("Workstream", ["First", "Second"], read_detail, initial=1)
        async with app.run_test(size=(80, 24)) as pilot:
            choices = app.query_one(OptionList)
            body = app.query_one("#decision-body", Markdown)
            discussion = app.query_one(Collapsible)
            self.assertEqual((choices.highlighted, body.source), (1, "Decision 1"))
            await pilot.press("k")
            self.assertEqual((choices.highlighted, body.source), (0, "Decision 0"))
            await pilot.press("down", "tab", "tab", "enter")
            self.assertFalse(discussion.collapsed)
            self.assertEqual(app.query_one("#discussion-body", Markdown).source, "Source 1")
            await pilot.press("k")
            self.assertTrue(discussion.collapsed)
            self.assertEqual(body.source, "Decision 0")
            await pilot.press("j", "q")
