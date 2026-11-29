"""Interactive, read-only view of a Workstreams decision snapshot."""

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Collapsible, Footer, Markdown, OptionList, Static


class DecisionBrowser(App):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("j", "next_decision", "Next"),
        Binding("k", "previous_decision", "Previous"),
        Binding("q", "quit", "Quit"),
    ]
    CSS = """
    #workstream { height: auto; padding: 0 1; text-style: bold; }
    #panes { height: 1fr; }
    #decisions { width: 1fr; height: 1fr; min-width: 16; max-width: 48; }
    #detail { width: 2fr; height: 1fr; padding: 0 1; }
    #outcome { height: auto; text-style: bold; }
    #metadata, #sources { height: auto; color: $text-muted; }
    #decision-body, #discussion { max-width: 96; }
    #decision-body { margin-top: 1; }
    Markdown { padding: 0; }
    """

    def __init__(self, thread_title, labels, read_detail, initial):
        super().__init__()
        self.thread_title = thread_title
        self.labels = labels
        self.read_detail = read_detail
        self.initial = initial
        self.current = None
        self.discussion = ""

    def compose(self) -> ComposeResult:
        yield Static(self.thread_title, id="workstream", markup=False)
        with Horizontal(id="panes"):
            yield OptionList(*(Text.assemble((f"{row}  ", "dim"), title, no_wrap=True, overflow="ellipsis")
                               for row, title in enumerate(self.labels, 1)), id="decisions")
            with VerticalScroll(id="detail"):
                yield Static(id="outcome", markup=False)
                yield Static(id="metadata", markup=False)
                yield Markdown(id="decision-body")
                yield Collapsible(Markdown(id="discussion-body"), title="Linked discussion", id="discussion")
                yield Static(id="sources", markup=False)
        yield Footer()

    async def on_mount(self):
        choices = self.query_one(OptionList)
        choices.highlighted = self.initial
        choices.focus()
        choices.scroll_to_highlight()
        await self.show_decision(self.initial)

    @on(OptionList.OptionHighlighted, "#decisions")
    async def show_highlighted(self, event):
        if event.option_index == event.option_list.highlighted:
            await self.show_decision(event.option_index)

    @on(Collapsible.Expanded, "#discussion")
    async def load_discussion(self):
        await self.query_one("#discussion-body", Markdown).update(self.discussion)

    async def show_decision(self, index):
        if index == self.current:
            return
        self.current = index
        status, metadata, color, body, discussion, sources = self.read_detail(index)
        self.discussion = discussion
        disclosure = self.query_one("#discussion", Collapsible)
        disclosure.collapsed = True
        disclosure.display = bool(discussion)
        self.query_one("#outcome", Static).update(self.labels[index])
        self.query_one("#metadata", Static).update(Text.assemble(
            (status, color), f" · {metadata} · {index + 1} of {len(self.labels)}",
        ))
        await self.query_one("#decision-body", Markdown).update(body)
        self.query_one("#sources", Static).update(sources)
        self.query_one("#detail", VerticalScroll).scroll_home(animate=False, immediate=True)

    def action_next_decision(self):
        self.query_one(OptionList).action_cursor_down()

    def action_previous_decision(self):
        self.query_one(OptionList).action_cursor_up()
