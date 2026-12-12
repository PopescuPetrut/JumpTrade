"""One-terminal launch, live monitoring and replay for a standalone program."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Static

from pulse.core import Follower
from pulse.launch import Program, collector_command, log_tail, profile
from pulse.tui.app import PulseApp
from pulse.tui.model import Playback
from pulse.tui.style import BASE_CSS, MUTED, brand, control


class Browse(ModalScreen[Path | None]):
    """One folder at a time. Type to filter, then select by keyboard or mouse."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+up", "parent", "Parent folder", priority=True),
        Binding("up", "step(-1)", "Previous", priority=True),
        Binding("down", "step(1)", "Next", priority=True),
    ]

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.entries: list[Path] = []
        self.shown: list[Path] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="browser"):
            yield Static("Choose an executable", classes="heading")
            yield Static(id="location")
            yield Input(placeholder="Filter files and folders by name", id="filter")
            yield Static("Type to filter. Use ↑ ↓ to move and Enter to choose.", classes="muted")
            yield OptionList(markup=False)
            with Horizontal(classes="line"):
                yield Button("↑ Parent folder", id="parent", flat=True)
                yield Button("Esc  Cancel", id="cancel", flat=True)

    def on_mount(self) -> None:
        self.show_folder(self.path)

    def show_folder(self, path: Path) -> None:
        try:
            self.entries = sorted(
                (p for p in path.iterdir()
                 if p.is_dir() or (p.is_file() and os.access(p, os.X_OK))),
                key=lambda p: (not p.is_dir(), p.name.casefold()),
            )
        except OSError as error:
            self.notify(str(error), severity="error")
            return
        self.path = path
        self.query_one("#location", Static).update(Text(str(path)))
        search = self.query_one(Input)
        search.value = ""
        search.focus()
        self.filter_names("")

    def filter_names(self, query: str) -> None:
        self.shown = [p for p in self.entries if query.casefold() in p.name.casefold()]
        options = self.query_one(OptionList)
        options.clear_options()
        options.add_options([Text(f"▸ {p.name}/", style="#9eb5ff") if p.is_dir()
                             else Text(f"  {p.name}") for p in self.shown])
        options.highlighted = 0 if self.shown else None

    def on_input_changed(self, event: Input.Changed) -> None:
        self.filter_names(event.value)

    def action_step(self, delta: int) -> None:
        options = self.query_one(OptionList)
        if delta > 0:
            options.action_cursor_down()
        else:
            options.action_cursor_up()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.query_one(OptionList).action_select()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        choice = self.shown[event.option_index]
        if choice.is_dir():
            self.show_folder(choice)
        else:
            self.dismiss(choice)

    def action_parent(self) -> None:
        self.show_folder(self.path.parent)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "parent":
            self.action_parent()
        else:
            self.action_cancel()


class LaunchApp(App[Program | None]):
    TITLE = "PULSE"
    CSS = BASE_CSS + """
    #panel, #browser {
        width: 68; max-width: 98%; height: auto; max-height: 100%;
        padding: 1 3; background: #142232;
    }
    #browser { height: 90%; }
    #browser OptionList { height: 1fr; background: #101c2a; border: none; }
    #browser OptionList > .option-list--option-highlighted {
        color: #81edd6; background: #1b3d42;
    }
    #location { color: #a0b2c7; max-height: 2; }
    #browser .line { height: 1; margin-top: 1; }
    #browser Input, #browser OptionList { margin: 1 0; }
    #title { margin-bottom: 1; }
    #path-line { height: 3; align-vertical: middle; }
    #path { width: 1fr; }
    #browse { margin-left: 1; background: #27394b; color: #d3e2ef; }
    #browse { margin-top: 1; }
    #browse:hover { background: #355064; }
    #folder { height: 1; margin: 1 0; }
    #folder-name { width: 1fr; color: #a0b2c7; text-wrap: nowrap; text-overflow: ellipsis; }
    #folder-toggle { color: #61e1c4; }
    #cwd { margin-bottom: 1; }
    #message { height: auto; max-height: 3; color: #ff9999; }
    #start { height: 3; align-vertical: middle; }
    #run { height: 3; }
    #quit { margin: 1 0 0 2; }
    #hint { margin-top: 1; }
    #panel.short { padding: 0 2; }
    #panel.short #title, #panel.short #folder { margin-bottom: 0; }
    #panel.short #hint { margin-top: 0; }
    """
    BINDINGS = [
        Binding("f2", "browse", "Browse"),
        Binding("ctrl+r", "run_program", "Run"),
        Binding("ctrl+w", "folder", "Change folder"),
        Binding("escape", "quit", "Quit"),
    ]

    def __init__(self, previous: Program | None = None, error: str = ""):
        super().__init__()
        self.previous = previous
        self.error = error

    def compose(self) -> ComposeResult:
        prev = self.previous
        folder = str(prev.cwd if prev else Path.cwd())
        with VerticalScroll(id="panel"):
            yield Static(Text.assemble(brand(), ("    Profile a program", "bold")), id="title")
            yield Static("Executable")
            with Horizontal(id="path-line"):
                yield Input(str(prev.path) if prev else "", placeholder="/usr/bin/sleep", id="path")
                yield control("F2  Browse", "browse", id="browse")
            yield Static(Text.assemble("Arguments", ("   optional", MUTED)))
            yield Input(prev.arguments if prev else "", placeholder='e.g. 2 or --file "my data"',
                        id="arguments")
            with Horizontal(id="folder"):
                yield Static(id="folder-name")
                yield Button("Change", id="folder-toggle", flat=True)
            yield Input(folder, id="cwd")
            yield Static(Text(self.error), id="message")
            with Horizontal(id="start"):
                yield Button("▶  Start profiling   ↵", id="run", classes="primary", flat=True)
                yield Button("Esc  Quit", id="quit", flat=True)
            yield Static("Tab moves between fields. Use a program that needs no input.",
                         id="hint", classes="muted")

    def on_mount(self) -> None:
        self.query_one("#cwd").display = False
        self.query_one("#message").display = bool(self.error)
        self._folder_label()
        self.query_one("#path", Input).focus()

    def on_resize(self) -> None:
        if self.is_mounted:
            self.query_one("#panel").set_class(self.size.height < 22, "short")
            self.call_after_refresh(self._folder_label)

    def _show_error(self, error: Exception) -> None:
        label = self.query_one("#message", Static)
        label.update(Text(str(error)))
        label.display = True

    def _folder_label(self) -> None:
        path = self.query_one("#cwd", Input).value
        label = self.query_one("#folder-name", Static)
        if self.query_one("#cwd").display:
            label.update("Working directory")
        else:
            width = max(10, (label.size.width or 52) - 8)
            path = "…" + path[1 - width:] if len(path) > width else path
            label.update(Text(f"Run in  {path}", no_wrap=True, overflow="ellipsis"))

    def action_folder(self) -> None:
        field = self.query_one("#cwd", Input)
        field.display = not field.display
        self.query_one("#folder-toggle", Button).label = "Done" if field.display else "Change"
        self._folder_label()
        (field if field.display else self.query_one("#path", Input)).focus()

    def action_browse(self) -> None:
        def choose(path: Path | None) -> None:
            if path:
                self.query_one("#path", Input).value = str(path)
                self.query_one("#arguments", Input).focus()

        try:
            cwd = Path(self.query_one("#cwd", Input).value).expanduser().resolve()
            path = cwd / Path(self.query_one("#path", Input).value).expanduser()
            folder = path if path.is_dir() else path.parent
            self.push_screen(Browse(folder if folder.is_dir() else Path.cwd()), choose)
        except (OSError, RuntimeError) as error:
            self._show_error(error)

    def action_run_program(self) -> None:
        try:
            program = Program.parse(self.query_one("#path", Input).value,
                                    self.query_one("#arguments", Input).value,
                                    self.query_one("#cwd", Input).value)
        except (OSError, RuntimeError, ValueError) as error:
            self._show_error(error)
            return
        self.exit(program)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "cwd":
            self.action_folder()
        else:
            self.action_run_program()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "browse":
            self.action_browse()
        elif event.button.id == "folder-toggle":
            self.action_folder()
        elif event.button.id == "run":
            self.action_run_program()
        else:
            self.exit()


class Output(ModalScreen):
    BINDINGS = [Binding("escape,q,o", "dismiss", "Close")]

    def __init__(self, directory: Path):
        super().__init__()
        self.directory = directory

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog wide"):
            yield Static(Text(str(self.directory), style="bold cyan"))
            for name in ("stderr.log", "stdout.log", "observer.log"):
                yield Static(Text(f"\n{name}  ·  last 8 KiB", style="bold"))
                yield Static(Text(log_tail(self.directory / name) or "(empty)"))
            yield Static(Text("\nEsc to return", style="dim"))


class Stop(ModalScreen[bool]):
    BINDINGS = [Binding("y", "stop", "Stop"), Binding("escape,n", "keep", "Keep running")]

    def compose(self) -> ComposeResult:
        yield Vertical(Static("Stop this program and its process group?"),
                       Static("Y to terminate  ·  Esc to keep profiling"), classes="dialog")

    def action_stop(self) -> None:
        self.dismiss(True)

    def action_keep(self) -> None:
        self.dismiss(False)


class ProfileApp(PulseApp):
    """The existing stats screen, with controls for a program we started."""

    launched = True
    CSS = PulseApp.CSS
    BINDINGS = [Binding("o", "output", "Output")]

    def _render_status(self) -> None:
        if self.pb.follower is not None and self.pb.follower.finished:
            # Switch to ordinary replay without resetting the cursor or budget.
            self.pb.follower = None
            self.pb.follow = False
        super()._render_status()

    def action_output(self) -> None:
        self.push_screen(Output(self.pb.rec.path))

    def _leave(self, again: bool) -> None:
        if self.pb.rec.live:
            self.push_screen(Stop(), lambda stop: self.exit(again) if stop else None)
        else:
            self.exit(again)

    def action_back(self) -> None:
        if self.page == "overview":
            self._leave(True)
        else:
            super().action_back()

    async def action_quit(self) -> None:
        self._leave(False)


def launch() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Run pulse in a terminal to launch a program. See pulse --help.", file=sys.stderr)
        return 2
    previous, error = None, ""
    while program := LaunchApp(previous, error).run():
        previous, error = program, ""
        try:
            command = collector_command()
            with profile(program, command) as directory:
                playback = Playback.for_live(Follower(directory))
                again = ProfileApp(playback, tick_seconds=0.25).run()
            print(f"Saved recording: {directory}")
            if not again:
                break
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
            error = str(exc)
    return 0
