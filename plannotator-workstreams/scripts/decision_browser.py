"""Interactive, read-only view of a Workstreams decision snapshot."""

import subprocess
import sys

from rich.markup import escape
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import Screen
from textual.widgets import Button, Collapsible, Footer, Markdown, OptionList, Static


class DecisionIndex(OptionList):
    BINDINGS = [
        Binding("down,j", "cursor_down", "Down", key_display="↓/j"),
        Binding("up,k", "cursor_up", "Up", key_display="↑/k"),
        Binding("enter", "select", "Open"),
    ]


class IndexScreen(Screen):
    def compose(self) -> ComposeResult:
        yield Static(self.app.thread_title, classes="thread-title", markup=False)
        yield Static("Decisions", classes="screen-title", markup=False)
        yield DecisionIndex(*self.app.index_rows, id="decisions", markup=False)
        yield Footer()

    def on_mount(self):
        choices = self.query_one(OptionList)
        choices.highlighted = self.app.initial
        choices.focus()
        self.call_after_refresh(choices.scroll_to_highlight)

    @on(OptionList.OptionSelected, "#decisions")
    def open_row(self, event):
        self.app.push_screen(ReaderScreen(event.option_index))


class DiscussionSource(Collapsible):
    def __init__(self, title, body, message_id):
        self.source_markdown = body
        super().__init__(
            Markdown(classes="source-body"),
            Static(message_id, classes="muted", markup=False),
            title=escape(title),
            classes="discussion-source",
        )

    @on(Collapsible.Expanded)
    async def load_source(self):
        content = self.query_one(Markdown)
        if content.source != self.source_markdown:
            await content.update(self.source_markdown)


class ReaderScreen(Screen):
    BINDINGS = [
        Binding("escape,backspace", "index", "All decisions", key_display="Esc"),
        Binding("left_square_bracket,p", "previous_decision", "Previous", key_display="[/p"),
        Binding("right_square_bracket,n", "next_decision", "Next", key_display="]/n"),
        Binding("d", "discussion", "Discussion"),
        Binding("c", "copy_decision", "Copy"),
        Binding("j", "scroll_down", "Scroll down", show=False),
        Binding("k", "scroll_up", "Scroll up", show=False),
    ]

    def __init__(self, index):
        super().__init__()
        self.index = index

    def compose(self) -> ComposeResult:
        with Vertical(id="reader-toolbar"):
            with Vertical(id="reader-toolbar-content"):
                yield Static(self.app.thread_title, classes="thread-title", markup=False)
                with Horizontal(id="reader-actions"):
                    yield Button("All decisions", id="index", compact=True)
                    yield Button("Previous", id="previous", compact=True)
                    yield Button("Next", id="next", compact=True)
        with VerticalScroll(id="reader-scroll"):
            yield Vertical(id="reader-card")
        yield Footer()

    async def on_mount(self):
        await self.show_decision()

    async def show_decision(self):
        title, status, metadata, color, body, discussion, sources = self.app.read_detail(self.index)
        card = self.query_one("#reader-card")
        await card.remove_children()
        content = [
            Static(title, id="outcome", markup=False),
            Static(Content.assemble((status, color), f" · {metadata} · {self.index + 1} of {len(self.app.index_rows)}"),
                   classes="muted", markup=False),
            Markdown(body, id="decision-body"),
        ]
        if discussion:
            content.append(Static(f"Linked discussion · {len(discussion)} sources", classes="section-title", markup=False))
            content.extend(DiscussionSource(label, detail, mid) for label, detail, mid in discussion)
        if sources:
            content.append(Static(sources, id="sources", classes="muted", markup=False))
        await card.mount(*content)
        self.query_one("#previous", Button).disabled = self.index == 0
        self.query_one("#next", Button).disabled = self.index == len(self.app.index_rows) - 1
        reader = self.query_one(VerticalScroll)
        reader.focus()
        self.call_after_refresh(reader.scroll_home, animate=False, immediate=True)

    @on(Button.Pressed, "#index")
    def action_index(self):
        choices = self.app.screen_stack[-2].query_one(OptionList)
        choices.highlighted = self.index
        self.app.pop_screen()
        choices.focus()
        self.app.call_after_refresh(choices.scroll_to_highlight)

    @on(Button.Pressed, "#previous")
    async def action_previous_decision(self):
        if self.index > 0:
            self.index -= 1
            await self.show_decision()

    @on(Button.Pressed, "#next")
    async def action_next_decision(self):
        if self.index < len(self.app.index_rows) - 1:
            self.index += 1
            await self.show_decision()

    def action_discussion(self):
        sections = list(self.query(DiscussionSource))
        if not sections:
            return
        target = next((section for section in sections if section.has_focus_within), sections[0])
        target.collapsed = not target.collapsed
        target.scroll_visible(animate=False, top=True)

    def action_copy_decision(self):
        selection = self.get_selected_text()
        if selection:
            self.app.copy_to_clipboard(selection)
            return
        title, status, metadata, _, body, _, sources = self.app.read_detail(self.index)
        sections = [f"# {title}", f"{status} · {metadata}", body]
        for source in self.query(DiscussionSource):
            if not source.collapsed:
                sections.append(source.source_markdown)
        if sources:
            sections.append(sources)
        self.app.copy_to_clipboard("\n\n".join(sections))

    def action_scroll_down(self):
        self.query_one(VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self):
        self.query_one(VerticalScroll).scroll_up(animate=False)


class DecisionBrowser(App):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("q", "quit", "Quit")]
    CSS = """
    .thread-title { height: auto; padding: 0 2; color: $text-muted; }
    .screen-title, .section-title { height: auto; text-style: bold; }
    .screen-title { padding: 0 2; }
    #decisions {
        width: 1fr; height: 1fr; padding: 0 1; border: none;
        text-wrap: nowrap; text-overflow: ellipsis;
    }
    #decisions > .option-list--option-hover { background: transparent; }
    #reader-toolbar { height: auto; align-horizontal: center; }
    #reader-toolbar-content { width: 1fr; max-width: 92; height: auto; }
    #reader-actions { height: auto; padding: 0 2; }
    #reader-actions Button { margin: 0 1 0 0; min-width: 9; }
    #reader-scroll { height: 1fr; align-horizontal: center; }
    #reader-card { width: 1fr; max-width: 92; height: auto; padding: 1 2; }
    #outcome { height: auto; text-style: bold; }
    .muted { height: auto; color: $text-muted; }
    #decision-body, #sources, .section-title { margin-top: 1; }
    Markdown { padding: 0; }
    MarkdownH1, MarkdownH2, MarkdownH3, MarkdownH4, MarkdownH5, MarkdownH6 {
        text-style: none; color: $text-muted; padding: 0; margin: 1 0 0 0; text-align: left;
    }
    MarkdownBlock > .code_inline { color: $text-muted; background: transparent; }
    MarkdownFence { overflow-x: auto; }
    MarkdownFence > Label { width: 1fr; }
    .discussion-source { padding: 0; border: none; }
    CollapsibleTitle { text-wrap: nowrap; text-overflow: ellipsis; }
    """

    def __init__(self, thread_title, index_rows, read_detail, initial, *, open_reader=False):
        super().__init__()
        self.thread_title = thread_title
        self.index_rows = index_rows
        self.read_detail = read_detail
        self.initial = initial
        self.open_reader = open_reader

    def copy_to_clipboard(self, text):
        if sys.platform == "darwin":
            # iTerm2 can block clipboard writes sent over the terminal (OSC 52).
            try:
                subprocess.run(
                    ["/usr/bin/pbcopy"], input=text, encoding="utf-8", check=True, timeout=2,
                )
            except (OSError, subprocess.SubprocessError):
                self.notify("Could not copy to the clipboard.", severity="error")
            else:
                self.notify("Copied to clipboard.")
            return
        super().copy_to_clipboard(text)

    async def on_mount(self):
        await self.push_screen(IndexScreen())
        if self.open_reader:
            await self.push_screen(ReaderScreen(self.initial))
