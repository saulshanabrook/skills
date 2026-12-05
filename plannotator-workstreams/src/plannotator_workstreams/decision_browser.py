"""Interactive Workstreams Hub and decision browser."""

import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from rich.markup import escape
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Button, Collapsible, Footer, Markdown, OptionList, Static
from textual.widgets.option_list import Option
from textual.worker import Worker

from .workstream_model import TEXTUAL_STAGE_STYLES

type DiscussionSection = tuple[str, str, str]
type DecisionDetail = tuple[str, str, str, str, str, list[DiscussionSection], str]
type SnapshotLoader = Callable[[], DecisionSnapshot | None]
type WorkstreamListRow = tuple[str, str, str, str, str]
type WorkstreamKey = tuple[str, str]


class DecisionRefreshError(ValueError):
    """A failed snapshot refresh with context to display in the browser."""


@dataclass(frozen=True)
class IndexSection:
    label: str
    keys: tuple[str, ...]
    style: str = ""
    toggle: Literal["done", "warnings"] | None = None


@dataclass(frozen=True)
class DecisionSnapshot:
    title: str
    rows: Mapping[str, Content | str]
    read_detail: Callable[[str], DecisionDetail]
    select_item: Callable[[str], str | None]
    columns: str = ""
    aim: str = ""
    summary: tuple[Content | str, ...] = ()
    sections: tuple[IndexSection, ...] = ()


class DecisionIndex(OptionList):
    BINDINGS = [
        Binding("down,j", "cursor_down", "Down", key_display="↓/j"),
        Binding("up,k", "cursor_up", "Up", key_display="↑/k"),
        Binding("enter", "select", "Open"),
    ]

    def update_rows(
        self, previous: Mapping[WorkstreamKey, Content | str], rows: Mapping[WorkstreamKey, Content | str]
    ) -> None:
        old_keys = list(previous)
        new_keys = list(rows)
        prefix = 0
        for old, new in zip(old_keys, new_keys, strict=False):
            if old != new:
                break
            if previous[old] != rows[new]:
                self.replace_option_prompt_at_index(prefix, rows[new])
            prefix += 1
        if prefix == len(old_keys) == len(new_keys):
            return

        highlighted = self.highlighted
        selected = old_keys[highlighted] if highlighted is not None and highlighted < len(old_keys) else None
        scroll = self.scroll_y
        for index in range(len(old_keys) - 1, prefix - 1, -1):
            self.remove_option_at_index(index)
        self.add_options(Option(rows[key]) for key in new_keys[prefix:])
        if selected in rows:
            # The mapping only contains workstream keys, so a matching selection is present.
            self.highlighted = new_keys.index(selected)  # ty: ignore[invalid-argument-type]
            self.call_after_refresh(self.scroll_to, y=scroll, animate=False, immediate=True)
        else:
            first = next(iter(rows), None)
            self.highlighted = new_keys.index(first) if first is not None else None
            if first is not None:
                self.call_after_refresh(self.scroll_to_highlight)


class AimScreen(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Back", key_display="Esc")]

    def __init__(self, aim: str) -> None:
        super().__init__()
        self.aim = aim

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="aim-dialog"):
            yield Static(self.aim, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(VerticalScroll).focus()


class ResumeScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "dismiss(False)", "Cancel", key_display="Esc")]

    def __init__(self, name: str, root: str, thread: str) -> None:
        super().__init__()
        self.target = f"{name}\n{root}\n{thread}"

    def compose(self) -> ComposeResult:
        with Vertical(id="resume-dialog"):
            yield Static(f"Resume registered sessions in iTerm2?\n\n{self.target}", markup=False)
            with Horizontal():
                yield Button("Cancel", id="cancel")
                yield Button("Resume", id="resume", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#cancel", Button).focus()

    @on(Button.Pressed)
    def choose(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "resume")


class IndexScreen(Screen):
    app: DecisionBrowser
    BINDINGS = [
        Binding("a", "show_aim", "Full aim"),
        Binding("g", "toggle_grouping", "Group/recent"),
        Binding("h", "toggle_section('done')", "History"),
        Binding("w", "toggle_section('warnings')", "Warnings"),
        Binding("r", "refresh_status", "Refresh"),
        Binding("escape", "back", "Workstreams", key_display="Esc"),
    ]

    def compose(self) -> ComposeResult:
        yield Static(Content.assemble((self.app.thread_title, "bold")), classes="thread-title", id="index-title")
        aim = Static("", id="index-aim", markup=False)
        aim.display = False
        yield aim
        summary = Static("", id="index-summary", classes="live-status", markup=False)
        summary.display = False
        yield summary
        yield Static("Loading status…", id="index-status", classes="live-status", markup=False)
        yield Static("", id="index-columns", markup=False)
        yield DecisionIndex(id="decisions", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action == "show_aim":
            return self.query_one("#index-aim", Static).display
        if action == "back":
            return self.app.load_workstreams is not None
        if action == "toggle_section":
            name = parameters[0]
            return bool(
                (self.app.grouped or name == "warnings")
                and self.app.snapshot
                and any(section.toggle == name for section in self.app.snapshot.sections)
            )
        return super().check_action(action, parameters)

    def action_show_aim(self) -> None:
        aim = self.query_one("#index-aim", Static)
        if aim.display:
            self.app.push_screen(AimScreen(str(aim.content)))

    def action_refresh_status(self) -> None:
        self.app.request_refresh()

    def action_toggle_grouping(self) -> None:
        self.app.grouped = not self.app.grouped
        self.show_rows(self.selected_key)
        self.refresh_bindings()

    def action_toggle_section(self, name: str) -> None:
        selected = self.selected_key
        if name in self.app.expanded_sections:
            self.app.expanded_sections.remove(name)
            if self.app.snapshot and any(
                section.toggle == name and selected in section.keys for section in self.app.snapshot.sections
            ):
                selected = None
        else:
            self.app.expanded_sections.add(name)
        self.show_rows(selected)

    @property
    def selected_key(self) -> str | None:
        option = self.query_one(DecisionIndex).highlighted_option
        return option.id if option is not None and not option.disabled else None

    def show_rows(self, selected: str | None) -> None:
        snapshot = self.app.snapshot
        if snapshot is None:
            return
        options = []
        keys = []
        for section in snapshot.sections:
            if section.toggle and selected in section.keys and (self.app.grouped or section.toggle == "warnings"):
                self.app.expanded_sections.add(section.toggle)
        if self.app.grouped and snapshot.sections:
            for section in snapshot.sections:
                expanded = not section.toggle or section.toggle in self.app.expanded_sections
                suffix = ("  ▾" if expanded else "  ▸") if section.toggle else ""
                heading = Content.styled(section.label + suffix, f"bold {section.style}".strip())
                options.append(Option(heading, disabled=True))
                if expanded:
                    keys.extend(section.keys)
                    options.extend(Option(snapshot.rows[key], id=key) for key in section.keys)
        else:
            hidden = (
                {key for section in snapshot.sections if section.toggle == "warnings" for key in section.keys}
                if "warnings" not in self.app.expanded_sections
                else set()
            )
            keys.extend(key for key in snapshot.rows if key not in hidden)
            options.extend(Option(snapshot.rows[key], id=key) for key in keys)
        self.app.keys = keys
        choices = self.query_one(DecisionIndex)
        if choices.option_count == len(options) and all(
            choices.get_option_at_index(i).id == option.id for i, option in enumerate(options)
        ):
            for index, option in enumerate(options):
                if choices.get_option_at_index(index).prompt != option.prompt:
                    choices.replace_option_prompt_at_index(index, option.prompt)
        else:
            choices.set_options(options)
        self.highlight_key(selected if selected in keys else next(iter(keys), None))

    def highlight_key(self, key: str | None) -> None:
        choices = self.query_one(DecisionIndex)
        highlighted = choices.get_option_index(key) if key is not None else None
        if highlighted != choices.highlighted:
            choices.highlighted = highlighted
            choices.call_after_refresh(choices.scroll_to_highlight)

    def action_back(self) -> None:
        if self.app.load_workstreams is not None:
            self.app.close_thread()

    @on(OptionList.OptionSelected, "#decisions")
    def open_row(self, event: OptionList.OptionSelected) -> None:
        key = event.option.id
        if key in self.app.keys:
            self.app.push_screen(ReaderScreen(key))


class WorkstreamsScreen(Screen):
    app: DecisionBrowser
    BINDINGS = [
        Binding("r", "refresh_workstreams", "Refresh"),
        Binding("p", "manage_workstream('pause')", "Pause"),
        Binding("u", "manage_workstream('resume')", "Resume"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.streams: dict[WorkstreamKey, str] = {}
        self.rows: dict[WorkstreamKey, Content] = {}
        self.worker: Worker[None] | None = None
        self.action_worker: Worker[None] | None = None

    def compose(self) -> ComposeResult:
        yield Static("Workstreams", classes="screen-title", markup=False)
        yield Static("Loading workstreams…", id="hub-status", classes="live-status", markup=False)
        yield DecisionIndex(id="workstreams", markup=False)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DecisionIndex).focus()

    def action_refresh_workstreams(self) -> None:
        if self.worker is None or self.worker.is_finished:
            self.worker = self.fetch_workstreams()

    def action_manage_workstream(self, action: str) -> None:
        if self.action_worker is not None and not self.action_worker.is_finished:
            return
        highlighted = self.query_one(DecisionIndex).highlighted
        if highlighted is None or not 0 <= highlighted < len(self.rows):
            self.app.notify("No workstream selected.", severity="warning")
            return
        root, thread = list(self.rows)[highlighted]
        name = self.streams[(root, thread)]
        title = f"{action.capitalize()} · {name}"

        def dispatch(confirmed: bool | None) -> None:
            if confirmed:
                self.app.notify("Running…", title=title, markup=False)
                self.action_worker = self.run_workstream_action(action, root, thread, title)

        if action == "resume":
            self.app.push_screen(ResumeScreen(name, root, thread), dispatch)
        else:
            dispatch(True)

    @work(thread=True)
    def run_workstream_action(self, action: str, root: str, thread: str, title: str) -> None:
        command = [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "plannotator_workstreams.workspace",
            action,
            thread,
            "--project",
            root,
        ]
        try:
            result = subprocess.run(
                command, stdin=subprocess.DEVNULL, text=True, errors="replace", capture_output=True, timeout=60
            )
        except subprocess.TimeoutExpired as exc:
            self.app.notify(
                f"Timed out after {exc.timeout:g} seconds. Check delivery state and iTerm2 panes before retrying.",
                title=title,
                severity="error",
                markup=False,
            )
        except OSError as exc:
            self.app.notify(str(exc), title=title, severity="error", markup=False)
        else:
            warnings = result.stderr.strip()
            if result.returncode:
                message = warnings or result.stdout.strip() or f"Command exited with status {result.returncode}."
                self.app.notify(message, title=title, severity="error", markup=False)
            elif warnings:
                self.app.notify(warnings, title=title, severity="warning", markup=False)
            else:
                message = result.stdout.strip() if action == "pause" else "Resume command completed."
                self.app.notify(message or "Pause command completed.", title=title, markup=False)
        self.app.call_from_thread(self.action_refresh_workstreams)

    @work(thread=True)
    def fetch_workstreams(self) -> None:
        load_workstreams = self.app.load_workstreams
        try:
            streams = load_workstreams() if load_workstreams is not None else None
        except OSError, KeyError, TypeError, ValueError:
            streams = None
        self.app.call_from_thread(self.show_workstreams, streams)

    def show_workstreams(self, streams: Sequence[WorkstreamListRow] | None) -> None:
        status = self.query_one("#hub-status", Static)
        if streams is None:
            status.update("Refresh unavailable")
            return
        previous = self.rows
        self.streams = {(root, thread): title for updated, title, root, hosts, thread in streams}
        self.rows = {
            (root, thread): Content.assemble(
                (title, "bold"),
                (f"\n{updated} · {Path(root).name or root} · {hosts}", "dim"),
            )
            for updated, title, root, hosts, thread in streams
        }
        status.update("Newest Inbox post first · local time · joined hosts" if streams else "No registered workstreams")
        self.query_one(DecisionIndex).update_rows(previous, self.rows)

    @on(OptionList.OptionSelected, "#workstreams")
    async def open_workstream(self, event: OptionList.OptionSelected) -> None:
        thread_loader = self.app.thread_loader
        if thread_loader is None:
            self.app.notify("Workstream details are unavailable", severity="warning")
            return
        root, thread = list(self.rows)[event.option_index]
        await self.app.open_thread(self.streams[(root, thread)], thread_loader(thread, root))


class DiscussionSource(Collapsible):
    def __init__(self, title: str, body: str, message_id: str) -> None:
        self.message_id = message_id
        self.source_markdown = body
        super().__init__(
            Markdown(classes="source-body"),
            Static(message_id, classes="muted", markup=False),
            title=escape(title),
            classes="discussion-source",
        )

    @on(Collapsible.Expanded)
    async def load_source(self) -> None:
        content = self.query_one(Markdown)
        if content.source != self.source_markdown:
            await content.update(self.source_markdown)


class ReaderScreen(Screen):
    app: DecisionBrowser
    BINDINGS = [
        Binding("escape,backspace", "index", "Back to status", key_display="Esc"),
        Binding("left_square_bracket,p", "previous_decision", "Previous", key_display="[/p"),
        Binding("right_square_bracket,n", "next_decision", "Next", key_display="]/n"),
        Binding("d", "discussion", "Discussion"),
        Binding("c", "copy_decision", "Copy"),
        Binding("r", "reload_decision", "Update", show=False),
        Binding("j", "scroll_down", "Scroll down", show=False),
        Binding("k", "scroll_up", "Scroll up", show=False),
    ]

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key
        self.detail: DecisionDetail | None = None
        self.refresh_pending = False

    @property
    def index(self) -> int | None:
        return self.app.keys.index(self.key) if self.key in self.app.keys else None

    def compose(self) -> ComposeResult:
        with Vertical(id="reader-toolbar"), Vertical(id="reader-toolbar-content"):
            yield Static(Content.assemble((self.app.thread_title, "bold")), classes="thread-title")
            with Horizontal(id="reader-actions"):
                yield Button("Back to status", id="index", compact=True)
                yield Button("Previous", id="previous", compact=True)
                yield Button("Next", id="next", compact=True)
            yield Static("", id="reader-status", classes="live-status", markup=False)
        with VerticalScroll(id="reader-scroll"):
            yield Vertical(id="reader-card")
        yield Footer()

    async def on_mount(self) -> None:
        await self.show_decision()

    def update_status(self) -> None:
        # A background refresh can reach the reader while its card is being replaced.
        ordinal = next(self.query("#ordinal").results(Static), None)
        if ordinal is None:
            return
        status = self.app.refresh_status
        index = self.index
        self.refresh_pending = False
        if index is None:
            status = status or "Decision is no longer in the index"
        elif not status and self.detail != self.app.read_detail(self.key):
            self.refresh_pending = True
            status = "Update available · clear selection to refresh"
        self.query_one("#reader-status", Static).update(status)
        ordinal.update(f"{index + 1} of {len(self.app.keys)}" if index is not None else "")
        self.query_one("#previous", Button).disabled = index is None or index == 0
        self.query_one("#next", Button).disabled = index is None or index == len(self.app.keys) - 1

    async def refresh_decision(self) -> None:
        if not self.is_current or self.detail is None:
            return
        index = self.index
        if (
            not self.app.refresh_status
            and index is not None
            and not self.selections
            and self._mouse_down_offset is None
            and self.detail != self.app.read_detail(self.key)
        ):
            await self.show_decision(preserve_position=True)
        else:
            self.update_status()

    async def show_decision(self, *, preserve_position: bool = False) -> None:
        index = self.index
        if index is None:
            return
        self.detail = self.app.read_detail(self.key)
        title, status, metadata, stage, body, discussion, sources = self.detail
        color = TEXTUAL_STAGE_STYLES.get(stage, "")
        card = self.query_one("#reader-card")
        reader = self.query_one(VerticalScroll)
        scroll = reader.scroll_y
        expanded = set()
        focused_source = None
        if preserve_position:
            for source in self.query(DiscussionSource):
                if not source.collapsed:
                    expanded.add(source.message_id)
                if source.has_focus_within:
                    focused_source = source.message_id
        await card.remove_children()
        content: list[Widget] = [
            Static(title, id="outcome", markup=False),
            Static(Content.assemble((status, color), f" · {metadata}"), classes="muted", markup=False),
            Static("", id="ordinal", classes="muted", markup=False),
            Markdown(body, id="decision-body"),
        ]
        if discussion:
            content.append(Static(f"Sources · {len(discussion)} sources", classes="section-title", markup=False))
            content.extend(DiscussionSource(label, detail, mid) for label, detail, mid in discussion)
        if sources:
            content.append(Static(sources, id="sources", classes="muted", markup=False))
        await card.mount(*content)
        for source in self.query(DiscussionSource):
            if source.message_id in expanded:
                source.collapsed = False
                await source.load_source()
            if source.message_id == focused_source:
                source.query_one("CollapsibleTitle").focus(scroll_visible=False)
        if not preserve_position:
            reader.focus()
        self.call_after_refresh(reader.scroll_to, y=scroll if preserve_position else 0, animate=False, immediate=True)
        self.update_status()

    @on(Button.Pressed, "#index")
    def action_index(self) -> None:
        index = self.app.index_screen
        assert index is not None
        if self.key in self.app.keys:
            index.highlight_key(self.key)
        choices = index.query_one(OptionList)
        self.app.pop_screen()
        choices.focus(scroll_visible=False)

    @on(Button.Pressed, "#previous")
    async def action_previous_decision(self) -> None:
        index = self.index
        if index is not None and index > 0:
            self.key = self.app.keys[index - 1]
            await self.show_decision()

    @on(Button.Pressed, "#next")
    async def action_next_decision(self) -> None:
        index = self.index
        if index is not None and index < len(self.app.keys) - 1:
            self.key = self.app.keys[index + 1]
            await self.show_decision()

    async def action_reload_decision(self) -> None:
        self.app.request_refresh()
        if not self.selections and self._mouse_down_offset is None and self.index is not None:
            await self.show_decision(preserve_position=True)

    def action_discussion(self) -> None:
        sections = list(self.query(DiscussionSource))
        if not sections:
            return
        target = next((section for section in sections if section.has_focus_within), sections[0])
        target.collapsed = not target.collapsed
        target.scroll_visible(animate=False, top=True)

    def action_copy_decision(self) -> None:
        selection = self.get_selected_text()
        if selection:
            self.app.copy_to_clipboard(selection)
            return
        if self.detail is None:
            return
        title, status, metadata, _, body, _, sources = self.detail
        sections = [f"# {title}", f"{status} · {metadata}", body]
        for source in self.query(DiscussionSource):
            if not source.collapsed:
                sections.append(source.source_markdown)
        if sources:
            sections.append(sources)
        self.app.copy_to_clipboard("\n\n".join(sections))

    def action_scroll_down(self) -> None:
        self.query_one(VerticalScroll).scroll_down(animate=False)

    def action_scroll_up(self) -> None:
        self.query_one(VerticalScroll).scroll_up(animate=False)


class DecisionBrowser(App):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("q", "quit", "Quit")]
    CSS = """
    .live-status { height: 1; padding: 0 2; color: $text-muted; }
    .thread-title { height: auto; padding: 0 2; }
    .screen-title, .section-title { height: auto; text-style: bold; }
    .screen-title { padding: 0 2; }
    #index-summary { height: auto; text-wrap: nowrap; text-overflow: ellipsis; }
    #index-status, #reader-status { height: auto; text-wrap: nowrap; text-overflow: ellipsis; }
    #index-title { height: 1; text-wrap: nowrap; text-overflow: ellipsis; }
    #index-aim { height: 1; padding: 0 2; color: $text-muted; text-wrap: nowrap; text-overflow: ellipsis; }
    AimScreen, ResumeScreen { align: center middle; }
    #aim-dialog { width: 1fr; max-width: 92; height: auto; max-height: 80%; padding: 1 2; background: $panel; }
    #resume-dialog { width: 1fr; max-width: 72; height: auto; padding: 1 2; background: $panel; }
    #resume-dialog Horizontal { height: auto; margin-top: 1; }
    #resume-dialog Button { margin-right: 1; }
    #index-columns { height: 1; padding: 0 1; color: $text-muted; text-wrap: nowrap; text-overflow: ellipsis; }
    #decisions, #workstreams {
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

    def __init__(
        self,
        thread_title: str,
        load_snapshot: SnapshotLoader | None,
        item: str | None = None,
        *,
        load_workstreams: Callable[[], Sequence[WorkstreamListRow] | None] | None = None,
        thread_loader: Callable[[str, str], SnapshotLoader] | None = None,
    ) -> None:
        super().__init__()
        self.thread_title = thread_title
        self.load_snapshot = load_snapshot
        self.load_workstreams = load_workstreams
        self.thread_loader = thread_loader
        self.index_screen: IndexScreen | None = None
        self.item = item
        self.keys: list[str] = []
        self.grouped = True
        self.expanded_sections: set[str] = set()
        self.refresh_status = ""
        self.refresh_worker: Worker[None] | None = None
        self.snapshot: DecisionSnapshot | None = None

    async def open_thread(self, title: str, loader: SnapshotLoader | None) -> None:
        self.thread_title = title
        self.load_snapshot = loader
        self.keys = []
        self.grouped = True
        self.expanded_sections.clear()
        self.refresh_status = ""
        self.refresh_worker = None
        self.snapshot = None
        self.index_screen = IndexScreen()
        await self.push_screen(self.index_screen)
        self.request_refresh()

    def close_thread(self) -> None:
        self.index_screen = None
        self.pop_screen()
        self.refresh_visible()

    def refresh_visible(self) -> None:
        if isinstance(self.screen, WorkstreamsScreen):
            self.screen.action_refresh_workstreams()
        else:
            self.request_refresh()

    def request_refresh(self) -> None:
        if self.index_screen is not None and (self.refresh_worker is None or self.refresh_worker.is_finished):
            self.refresh_worker = self.fetch_snapshot(self.index_screen, self.load_snapshot)

    @work(thread=True)
    def fetch_snapshot(self, index_screen: IndexScreen, load_snapshot: SnapshotLoader | None) -> None:
        error = ""
        try:
            # A missing loader follows the same unavailable path as a failed load.
            snapshot = load_snapshot()  # ty: ignore[not-callable]
        except DecisionRefreshError as exc:
            snapshot = None
            error = str(exc)
        except OSError, AttributeError, KeyError, TypeError, ValueError:
            snapshot = None
        self.call_from_thread(self.apply_snapshot, snapshot, index_screen, error)

    def apply_snapshot(
        self, snapshot: DecisionSnapshot | None, target: IndexScreen | None = None, error: str = ""
    ) -> None:
        index_screen = self.index_screen
        if (
            index_screen is None
            or not index_screen.query("#index-columns")
            or (target is not None and target is not index_screen)
        ):
            return
        previous_status = self.refresh_status
        changed = snapshot is not None and snapshot is not self.snapshot
        previous = self.snapshot
        decision_changed = snapshot is not None and (
            previous is None or snapshot.read_detail is not previous.read_detail
        )
        if snapshot is None:
            self.refresh_status = f"Refresh unavailable\n{error}" if error else "Refresh unavailable"
        else:
            self.refresh_status = "" if snapshot.rows else "No status records"
        reader = self.screen
        if isinstance(reader, ReaderScreen) and (
            decision_changed or previous_status != self.refresh_status or reader.refresh_pending
        ):
            # Serialize refresh with navigation on the reader's message queue.
            reader.call_later(reader.refresh_decision)
        if not changed and previous_status == self.refresh_status:
            return
        if changed and snapshot is not None:
            self.snapshot = snapshot
            self.thread_title = snapshot.title
            index_screen.query_one("#index-columns", Static).update(snapshot.columns)
            aim = index_screen.query_one("#index-aim", Static)
            aim.update(snapshot.aim)
            aim.display = bool(snapshot.aim)
            summary = index_screen.query_one("#index-summary", Static)
            summary.update(Content("\n").join(snapshot.summary))
            summary.display = bool(snapshot.summary)
            index_screen.refresh_bindings()
            if (
                decision_changed
                or previous is None
                or snapshot.rows != previous.rows
                or snapshot.sections != previous.sections
            ):
                selected = reader.key if isinstance(reader, ReaderScreen) else index_screen.selected_key
                index_screen.show_rows(selected)
            for screen in self.screen_stack[1:]:
                title = next(iter(screen.query(".thread-title").results(Static)), None)
                if title is not None and str(title.content) != self.thread_title:
                    title.update(Content.assemble((self.thread_title, "bold")))
        status = index_screen.query_one("#index-status", Static)
        status.update(self.refresh_status)
        status.display = bool(self.refresh_status)
        if self.screen is index_screen and snapshot is not None and self.item is not None:
            item, self.item = self.item, None
            selected = snapshot.select_item(item)
            if selected is not None:
                index_screen.show_rows(selected)
                self.push_screen(ReaderScreen(selected))
            else:
                self.notify(f"No decision record matches {item!r}.", severity="warning")

    def read_detail(self, key: str) -> DecisionDetail:
        assert self.snapshot is not None
        return self.snapshot.read_detail(key)

    def copy_to_clipboard(self, text: str) -> None:
        if sys.platform == "darwin":
            # iTerm2 can block clipboard writes sent over the terminal (OSC 52).
            try:
                subprocess.run(
                    ["/usr/bin/pbcopy"],
                    input=text,
                    encoding="utf-8",
                    check=True,
                    timeout=2,
                )
            except OSError, subprocess.SubprocessError:
                self.notify("Could not copy to the clipboard.", severity="error")
            else:
                self.notify("Copied to clipboard.")
            return
        super().copy_to_clipboard(text)

    async def on_mount(self) -> None:
        if self.load_workstreams is None:
            await self.open_thread(self.thread_title, self.load_snapshot)
        else:
            await self.push_screen(WorkstreamsScreen())
        self.refresh_visible()
        self.set_interval(2, self.refresh_visible)
