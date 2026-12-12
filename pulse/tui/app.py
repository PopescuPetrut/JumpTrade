"""PULSE terminal UI: `pulse replay PATH` and `pulse live DIR`.

Only formatting lives here. Every number comes from pulse.core, and the
navigation rules live in pulse.tui.model.Playback.

Keys: space pause/play, left/right seek (shift: 10 samples), home/end,
n/p next/previous incident, enter inspect, b budget, d compare, ? help, q quit.
"""

from __future__ import annotations

from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Click
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Static

from pulse.core import compare as cmp
from pulse.core import load
from pulse.core.diagnose import SLEEP_CALLS, explain_event, resolve_evidence
from pulse.core.recording import BUCKET_LABELS, Event, Recording, RecordingError, Sample
from pulse.core.stats import (
    NS_PER_S,
    budget,
    events_lossless,
    exit_ns,
    fmt_ns,
    tail,
    totals,
)
from pulse.core.units import parse_duration
from pulse.tui.model import Playback
from pulse.tui.style import BASE_CSS, BLUE, GOLD, MINT, MUTED, ROSE, brand, control, duration

PHASE_STYLE = {"running": MINT, "blocked": BLUE, "runnable": GOLD, "unknown": MUTED}
PHASES = ("running", "blocked", "runnable", "unknown")


def _bar(count: int, largest: int, width: int = 24) -> str:
    if not largest:
        return ""
    return "█" * max(1 if count else 0, round(width * count / largest))


def _metric(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "ns":
        return fmt_ns(value)
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _phases(event: Event) -> dict[str, int] | None:
    if event.phases is None:
        return None
    return {name: getattr(event.phases, f"{name}_ns") for name in PHASES}


def _dominant(event: Event) -> str:
    parts = _phases(event)
    if not parts or not event.duration_ns:
        return "no phases"
    name, value = max(parts.items(), key=lambda kv: kv[1])
    return name if value / event.duration_ns > 0.5 else "mixed"


# --------------------------------------------------------------------------
# Modal screens
# --------------------------------------------------------------------------


class Help(ModalScreen):
    BINDINGS = [Binding("escape,q,question_mark", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        keys = Table.grid(padding=(0, 2))
        for key, what in (
            ("1  2  3", "overview, slow calls, timeline"),
            ("space", "pause or play the view while collection continues"),
            ("← →", "seek one sample   (shift: ten samples)"),
            ("home end", "first / last sample"),
            ("n p", "next / previous incident (call over budget)"),
            ("↑ ↓", "select a call in the list"),
            ("enter", "inspect the slowest or selected call"),
            ("e", "show evidence while inspecting a call"),
            ("b", "set the latency budget"),
            ("d", "compare with another recording"),
            ("i", "recording details and data quality"),
            ("?", "this help"),
            ("q", "quit"),
        ):
            keys.add_row(Text(key, style="bold cyan"), what)
        if self.app.launched:
            keys.add_row(Text("o", style="bold cyan"), "view program output and observer logs")
            keys.add_row(Text("esc", style="bold cyan"), "return to the program launcher")
        yield VerticalScroll(Static(Text("Keys", style="bold")), Static(keys),
                       Static(Text("esc to close", style="dim")), classes="dialog")


class AskText(ModalScreen[str | None]):
    """One-line input; returns the text or None on escape."""
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, title: str, value: str = "", placeholder: str = ""):
        super().__init__()
        self._title, self._value, self._placeholder = title, value, placeholder

    def compose(self) -> ComposeResult:
        yield Vertical(Static(Text(self._title, style="bold")),
                       Input(self._value, placeholder=self._placeholder),
                       Static(Text("enter to apply, esc to cancel", style="dim")),
                       classes="dialog")

    def on_input_submitted(self, message: Input.Submitted) -> None:
        self.dismiss(message.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class CallDetail(ModalScreen):
    """Keep the explanation visible first. Evidence is available on demand."""
    BINDINGS = [
        Binding("escape,enter,q", "dismiss", "Back"),
        Binding("e", "evidence", "Evidence"),
    ]

    def __init__(self, rec: Recording, event: Event, budget_ns: int):
        super().__init__()
        self.rec, self.event, self.budget_ns = rec, event, budget_ns

    def compose(self) -> ComposeResult:
        e = self.event
        finding = explain_event(self.rec, e)
        heading = Text(f"{e.syscall}    {duration(e.duration_ns)}", style="bold")
        if e.duration_ns > self.budget_ns:
            heading.append(f"    {duration(e.duration_ns - self.budget_ns)} over budget",
                           style=GOLD)
        else:
            heading.append("    Within budget", style=MINT)
        if e.ret < 0:
            heading.append(f"    Error {e.ret}", style=ROSE)

        summary = Text()
        parts = _phases(e)
        if parts:
            labels = ("On CPU", "Blocked", "Waiting for CPU", "Unclassified")
            for label, (name, value) in zip(labels, parts.items(), strict=True):
                if not value and name == "unknown":
                    continue
                share = value / e.duration_ns if e.duration_ns else 0
                bar = "━" * round(18 * share)
                summary.append(f"{label:<17}", style=MUTED)
                summary.append(f"{bar:<18}", style=PHASE_STYLE[name])
                summary.append(f" {duration(value):>12}\n")
        summary.append(f"\n{finding['title']}\n", style=f"bold {MINT}")
        summary.append(finding["explanation"])
        summary.append("\n\nWhat to check next\n", style=f"bold {MINT}")
        summary.append(finding["next_experiment"])

        evidence = Text()
        for label, value in (
            ("Event", f"#{e.id}   PID {e.pid}   Thread {e.tid}"),
            ("Start → exit", f"{e.start_ns:,} → {exit_ns(e):,} ns"),
            ("Duration", f"{e.duration_ns:,} ns   (budget {self.budget_ns:,} ns)"),
            ("Return value", e.ret),
            ("Switches", "unavailable" if e.context_switches is None else e.context_switches),
        ):
            evidence.append(f"{label:<16}", style=MUTED)
            evidence.append(f"{value}\n")
        if parts:
            evidence.append("Phase totals do not show the order of transitions.\n", style=MUTED)
        evidence.append("\nPossible explanations\n", style=f"bold {MINT}")
        evidence.append(", ".join(finding["alternatives"]))
        evidence.append("\n\nRecorded values", style=f"bold {MINT}")
        for pointer in finding["evidence"]:
            evidence.append(f"\n{pointer} = {resolve_evidence(self.rec, pointer)}")

        with VerticalScroll(classes="dialog wide"):
            yield Static(heading)
            yield Static(summary, id="diagnosis")
            yield Static(evidence, id="evidence")
            with Horizontal(id="detail-actions"):
                for label, key in (("E  Evidence", "evidence-toggle"), ("Esc  Back", "close-call")):
                    button = Button(label, id=key, flat=True)
                    button.can_focus = False
                    yield button

    def on_mount(self) -> None:
        self.query_one("#evidence").display = False

    def action_evidence(self) -> None:
        evidence = self.query_one("#evidence")
        evidence.display = not evidence.display
        self.query_one("#diagnosis").display = not evidence.display
        label = "E  Diagnosis" if evidence.display else "E  Evidence"
        self.query_one("#evidence-toggle", Button).label = label
        self.query_one(VerticalScroll).scroll_home(animate=False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "evidence-toggle":
            self.action_evidence()
        else:
            self.dismiss()


class CompareView(ModalScreen):
    BINDINGS = [Binding("escape,q", "dismiss", "Close")]

    def __init__(self, a: Recording, b: Recording):
        super().__init__()
        self.a, self.b = a, b

    def compose(self) -> ComposeResult:
        table = Table(title=f"A = {self.a.run_id}    B = {self.b.run_id}", expand=True)
        table.add_column("metric")
        table.add_column("A", justify="right")
        table.add_column("B", justify="right")
        table.add_column("change", justify="right")
        for row in cmp.compare(self.a, self.b):
            unit = row.metric.unit
            delta = row.delta
            style = "" if delta is None or delta == 0 else ("red" if delta > 0 else "green")
            table.add_row(row.metric.name, _metric(row.a.value, unit),
                          _metric(row.b.value, unit),
                          Text("n/a" if delta is None else f"{delta:+.1f}%", style=style))
        notes = Text()
        diffs = cmp.differences(self.a, self.b)
        if diffs:
            notes.append("Also different: " + "; ".join(diffs) + "\n", style="yellow")
        notes.append("Exploratory, single runs: no regression verdict. "
                     "Lower is better for every metric.", style="dim")
        yield VerticalScroll(Static(table), Static(notes),
                             Static(Text("esc to close", style="dim")), classes="dialog wide")


# --------------------------------------------------------------------------
# Main screen
# --------------------------------------------------------------------------


class RecordingInfo(ModalScreen):
    BINDINGS = [Binding("escape,q,i", "dismiss", "Close")]

    def compose(self) -> ComposeResult:
        rec = self.app.pb.rec
        meta = rec.metadata or {}
        with VerticalScroll(classes="dialog wide"):
            yield Static(Text("Recording details", style=f"bold {MINT}"))
            yield Static(Text(str(rec.path)))
            rows = Table.grid(padding=(0, 2))
            for key in ("run_id", "pid", "status", "capture", "exit_code", "environment",
                        "kernel", "revision", "threshold_ns", "eligible_events", "dropped_events"):
                if key in meta:
                    rows.add_row(Text(key.replace("_", " "), style=MUTED), Text(str(meta[key])))
            yield Static(rows)
            for note in self.app.notes:
                yield Static(Text(note, style=GOLD))
            yield Static("Esc  Back", classes="muted")


def _activity(sample: Sample) -> float:
    if sample.elapsed_ns:
        return sample.syscall_count * NS_PER_S / sample.elapsed_ns
    return float(sample.syscall_count)


class SampleTrack(Static):
    """Keep the replay cursor and call activity on the same sample axis."""

    def __init__(self, playback: Playback):
        super().__init__(id="track")
        self.pb = playback

    def render(self) -> Text:
        width = self.size.width
        pb = self.pb
        if not width or pb.cursor < 0:
            return Text("─" * width, style=MUTED)

        # Reserve space for every sample. Read only the visible prefix, keeping
        # the peak in each column when the recording is wider than the terminal.
        completed = pb.cursor + 1
        filled = width if pb.at_end else max(1, min(width - 1, round(width * completed / pb.count)))
        line = Text("━" * (filled - 1) + "●", style=MINT)
        line.append("─" * (width - filled), style="#415970")
        peaks = [0.0] * filled
        for i, sample in enumerate(pb.rec.samples[:completed]):
            rate = _activity(sample)
            first = min(filled - 1, round(i * width / pb.count))
            end = min(filled, round((i + 1) * width / pb.count))
            for x in range(first, max(first + 1, end)):
                peaks[x] = max(peaks[x], rate)

        top = max(peaks) or 1
        levels = "▁▂▃▄▅▆▇█"
        line.append("\n")
        line.append("".join(levels[round(7 * v / top)] if v else "·" for v in peaks), style=BLUE)
        return line

    def on_click(self, event: Click) -> None:
        if self.pb.count and self.size.width:
            index = int((event.x + 0.5) * self.pb.count / self.size.width)
            if event.x == 0:
                index = 0
            elif event.x == self.size.width - 1:
                index = self.pb.count - 1
            self.app.action_seek(index - self.pb.cursor)


class PulseApp(App):
    TITLE = "PULSE"
    launched = False
    CSS = BASE_CSS + """
    #diagnosis, #evidence { margin-top: 1; }
    #detail-actions { height: 1; margin-top: 1; }
    #evidence-toggle { width: 16; background: #233d50; margin-right: 1; }
    #back { width: 17; }
    #play { width: 17; }
    #workspace { width: 100%; max-width: 104; height: 100%; max-height: 36; padding: 0 2; }
    #status { height: 3; content-align: left middle; }
    #tabs { height: 2; }
    #tabs Button { margin-right: 1; padding: 0 2; }
    #nav-output { color: #b7c8dc; }
    #overview, #calls, #timeline { height: 1fr; }
    #metrics { height: auto; margin: 1 1 0 1; }
    #balance { height: auto; margin: 2 1 0 1; }
    #feature { height: auto; margin: 2 0 0 0; background: #152537; padding: 1 2; }
    #actions { height: 1; margin-top: 1; }
    #actions Button { margin-right: 1; }
    #incidents { height: 1fr; background: #0c141f; }
    #incidents-title { margin: 1 1; }
    #incidents > .datatable--header { background: #192b3d; color: #b6cadd; }
    #incidents > .datatable--cursor { background: #21514e; color: #effffa; }
    #incidents > .datatable--even-row { background: #101e2c; }
    #calls-actions, #transport { height: 1; margin: 1 0; }
    #empty { margin: 2 1; color: #a0b2c7; }
    #position { height: 2; margin: 0 1; }
    #axis { width: auto; min-width: 17; margin-right: 1; color: #a0b2c7; }
    #track { width: 1fr; height: 2; pointer: pointer; }
    #readout { width: 12; text-align: right; margin-left: 1; }
    #split { height: auto; layout: horizontal; margin-top: 1; }
    #split.narrow { layout: vertical; }
    #interval, #cumulative { padding: 0 1; width: 1fr; height: auto; }
    #notes { height: auto; max-height: 2; color: #f4c27e; padding: 0 1; }
    #notes:hover { background: #192b3d; }
    #session { height: 1; padding: 0 1; color: #a0b2c7; text-wrap: nowrap; }
    #footer { height: 2; align-vertical: middle; }
    #footer Button { margin-right: 1; }
    #footer-spacer { width: 1fr; }
    #workspace.small { padding: 0 1; }
    .small #tabs Button { padding: 0 1; margin-right: 0; }
    .small #balance, .small #feature { margin-top: 1; }
    .small #footer Button, .small #calls-actions Button { margin-right: 0; }
    .small #footer Button { padding: 0; }
    .small #back { width: 15; }
    #workspace.short #status { height: 1; }
    #workspace.short #tabs, #workspace.short #footer { height: 1; }
    #workspace.short #metrics { margin-top: 0; }
    #workspace.short #feature, #workspace.short #balance { margin-top: 1; }
    DataTable { scrollbar-size: 1 1; }
    VerticalScroll { scrollbar-size: 1 1; }
    """
    BINDINGS = [
        Binding("1", "page('overview')", "Overview"),
        Binding("2", "page('calls')", "Slow calls"),
        Binding("3", "page('timeline')", "Timeline"),
        Binding("escape", "back", "Back"),
        Binding("space", "toggle", "Play/Pause"),
        Binding("left", "seek(-1)", "Previous sample"),
        Binding("right", "seek(1)", "Next sample"),
        Binding("up", "scroll(-1)", "Scroll up"),
        Binding("down", "scroll(1)", "Scroll down"),
        Binding("shift+left", "seek(-10)", "Back ten"),
        Binding("shift+right", "seek(10)", "Forward ten"),
        Binding("home", "home", "First sample"),
        Binding("end", "end", "Last sample"),
        Binding("n", "jump(1)", "Next incident"),
        Binding("p", "jump(-1)", "Previous incident"),
        Binding("enter", "inspect", "Inspect"),
        Binding("b", "set_budget", "Budget"),
        Binding("d", "compare", "Compare"),
        Binding("i", "info", "Recording details"),
        Binding("question_mark,f1", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, playback: Playback, compare_path: str | None = None,
                 tick_seconds: float = 1.0, *, session: str = ""):
        super().__init__()
        self.pb = playback
        self.compare_path = compare_path
        self.tick_seconds = tick_seconds
        self.session = session
        self._table_key: tuple | None = None
        self._error: str | None = None
        self.page = "overview"
        self.featured: Event | None = None
        self.notes: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="workspace"):
            yield Static(id="status")
            with Horizontal(id="tabs"):
                yield control("1  Overview", "page('overview')", id="nav-overview")
                yield control("2  Slow calls", "page('calls')", id="nav-calls")
                yield control("3  Timeline", "page('timeline')", id="nav-timeline")
                if self.launched:
                    yield control("O  Output", "output", id="nav-output")
            with VerticalScroll(id="overview", can_focus=False):
                yield Static(id="metrics")
                yield Static(id="balance")
                with Vertical(id="feature"):
                    yield Static(id="selection")
                    with Horizontal(id="actions"):
                        yield control("Enter  Inspect call", "inspect", id="inspect", primary=True)
                        yield control("All slow calls →", "page('calls')", id="see-calls")
            with Vertical(id="calls"):
                yield Static(id="incidents-title")
                yield DataTable(id="incidents", cursor_type="row", zebra_stripes=True)
                yield Static(id="empty")
                with Horizontal(id="calls-actions"):
                    yield control("Enter  Inspect", "inspect", primary=True, id="inspect-row")
                    yield control("P  Previous", "jump(-1)", id="previous-call")
                    yield control("N  Next", "jump(1)", id="next-call")
                    yield control("B  Budget", "set_budget")
            with VerticalScroll(id="timeline", can_focus=False):
                with Horizontal(id="transport"):
                    yield control("←  Earlier", "seek(-1)")
                    yield control("Space  Play", "toggle", id="play", primary=True)
                    yield control("→  Later", "seek(1)")
                with Horizontal(id="position"):
                    yield Static(id="axis")
                    yield SampleTrack(self.pb)
                    yield Static(id="readout")
                with Vertical(id="split"):
                    yield Static(id="interval")
                    yield Static(id="cumulative")
            yield Static(id="notes")
            if self.session:
                yield Static(Text(self.session), id="session")
            with Horizontal(id="footer"):
                yield control("Esc  New run", "back", id="back")
                yield control("D  Compare", "compare")
                yield control("I  Details", "info")
                yield Static(id="footer-spacer")
                yield control("?  Help", "help")
                yield control("Q  Quit", "quit")

    def on_mount(self) -> None:
        self.set_interval(self.tick_seconds, self._tick)
        self.action_page("overview")

    def action_page(self, page: str) -> None:
        self.page = page
        for name in ("overview", "calls", "timeline"):
            self.query_one("#" + name).display = name == page
            self.query_one("#nav-" + name).set_class(name == page, "active")
        back = self.query_one("#back", Button)
        back.display = page != "overview" or self.launched
        back.label = "Esc  Overview" if page != "overview" else "Esc  New run"
        table = self.query_one(DataTable)
        table.can_focus = page == "calls"
        self.refresh_view()
        if page == "calls" and table.row_count:
            table.focus()
        else:
            self.set_focus(None)

    def action_back(self) -> None:
        if self.page != "overview":
            self.action_page("overview")

    def _tick(self) -> None:
        try:
            if self.pb.tick():
                self.refresh_view()
        except RecordingError as error:
            self._error = str(error)
            self.pb.follower = None
            self.refresh_view()

    def on_resize(self) -> None:
        if self.is_mounted:
            self.call_after_refresh(self.refresh_view)

    def refresh_view(self) -> None:
        workspace = self.query_one("#workspace")
        workspace.set_class(self.size.width < 76, "small")
        workspace.set_class(self.size.height < 23, "short")
        self.query_one("#split").set_class(self.size.width < 74, "narrow")
        self._render_status()
        if self.page == "overview":
            self._render_overview()
        elif self.page == "timeline":
            self._render_interval()
            self._render_cumulative()
            self._render_rate()
        else:
            self._render_incidents()
        self._render_notes()

    def _render_status(self) -> None:
        pb, rec = self.pb, self.pb.rec
        meta = rec.metadata or {}
        title = meta.get("workload", rec.run_id)
        if meta.get("role") == "other":
            title = title.removeprefix("exec-")
        elif meta:
            title += f" / {meta['ipc']} / {meta['role']}"
        state, color = meta.get("status", "grading file"), MINT
        if self._error:
            state, color = "Stopped", ROSE
        elif pb.live and pb.follower.finished:
            state = "CAPTURE FINISHED"
        elif pb.live:
            state = "LIVE" if pb.follow else "VIEW PAUSED"
            if pb.behind:
                state += f"  +{pb.behind} newer"
        elif state in ("partial", "failed", "grading file", "recording"):
            color = ROSE if state == "failed" else GOLD
        elif pb.playing:
            state = "Playing"
        elif not pb.at_end:
            state = "Paused"

        line = brand()
        name = Text(title, style="bold")
        name.truncate(max(12, min(40, self.size.width - 44)), overflow="ellipsis")
        line.append("   ").append(name).append("   ")
        line.append(f"● {state}", style=color)
        if pb.cursor < 0:
            line.append("   waiting for the first sample", style=MUTED)
        elif self.page != "timeline" and (pb.live or not pb.at_end):
            line.append(f"   sample {pb.cursor + 1}/{pb.count}", style=MUTED)
        suffix = f"budget {fmt_ns(pb.budget_ns)}"
        width = self.query_one("#status").size.width or self.size.width - 4
        if line.cell_len + len(suffix) + 2 <= width:
            line.append(suffix.rjust(width - line.cell_len), style=MUTED)
        line.truncate(width, overflow="ellipsis")
        self.query_one("#status", Static).update(line)

    def _render_overview(self) -> None:
        win = self.pb.view
        tot = totals(win)
        b = budget(win, self.pb.budget_ns, tot)
        self.featured = max(win.events, key=lambda e: e.duration_ns, default=None)
        width = min(96, self.size.width - 6)
        count = "—" if not b.n else (f"{b.violations:,}" if b.violations is not None
                                    else f"{b.violations_min:,}–{b.violations_max:,}")
        metrics = Table.grid(expand=True)
        for _ in range(3):
            metrics.add_column(ratio=1)
        metrics.add_row(*(Text(label, style=MUTED) for label in (
            "Elapsed", "System calls", f"Over {fmt_ns(b.budget_ns)}")))
        metrics.add_row(Text(duration(tot.duration_ns), style="bold"),
                        Text(f"{tot.calls:,}", style="bold"),
                        Text(count, style="bold"))
        self.query_one("#metrics", Static).update(metrics)

        sched = tot.scheduler
        balance = Text()
        if sched and sched.cpu_ns is not None:
            pieces = [(sched.cpu_ns, "On CPU", MINT), (sched.blocked_ns, "Blocked", BLUE),
                      (sched.runnable_ns, "Waiting for CPU", GOLD)]
            total = sum(value for value, _, _ in pieces)
            if total:
                balance.append("Thread time\n", style="bold")
                at = 0
                for value, _, color in pieces:
                    end = at + value
                    cells = round(width * end / total) - round(width * at / total)
                    balance.append("━" * max(0, cells), style=color)
                    at = end
                balance.append("\n")
                for i, (value, label, color) in enumerate(pieces):
                    if i:
                        balance.append("   " if width >= 70 else "\n")
                    balance.append("● ", style=color)
                    balance.append(label + " ", style=MUTED)
                    balance.append(duration(value))
        self.query_one("#balance", Static).display = bool(balance)
        self.query_one("#balance", Static).update(balance)

        event = self.featured
        line = Text()
        if event:
            line.append("Slowest recorded call\n", style=MUTED)
            line.append(event.syscall, style="bold")
            line.append(f"    {duration(event.duration_ns)}", style="bold")
            if event.phases:
                parts = _phases(event)
                phase = max(parts, key=parts.get)
                what = {"blocked": "blocked", "running": "on CPU",
                        "runnable": "waiting for CPU", "unknown": "unclassified"}[phase]
                line.append(f"    {duration(parts[phase])} {what}", style=PHASE_STYLE[phase])
            if event.syscall in SLEEP_CALLS:
                line.append("\nThis call requested a timed sleep.", style=MUTED)
        elif self.pb.cursor < 0:
            line.append("Collecting the first interval…", style=MUTED)
        elif tot.syscalls:
            row = tot.syscalls[0]
            line.append("Most total syscall time\n", style=MUTED)
            line.append(row.name, style="bold")
            line.append(f"    {duration(row.total_ns)} across {row.count:,} calls")
        else:
            line.append("No individual calls recorded. Explore the interval totals.")
        self.query_one("#selection", Static).update(line)
        primary = self.query_one("#inspect", Button)
        primary.label = "Enter  Inspect call" if event else "Enter  View timeline"
        primary.disabled = self.pb.cursor < 0
        self.query_one("#see-calls").display = bool(event and event.duration_ns > b.budget_ns)

    def _render_interval(self) -> None:
        win = self.pb.interval
        text = Text()
        if win is None:
            text.append("Interval\n", style="bold underline")
            text.append("no samples yet\n", style="dim")
            self.query_one("#interval", Static).update(text)
            return
        s = win.samples[0]
        tot = totals(win)
        text.append("This interval", style=f"bold {MINT}")
        if s.elapsed_ns is not None:
            text.append(f"  {fmt_ns(s.start_ns)} – {fmt_ns(s.start_ns + s.elapsed_ns)}",
                        style="dim")
        text.append("\n")
        text.append(f"calls {tot.calls:,}   errors {tot.errors:,}\n")
        largest = max(tot.histogram)
        for label, count in zip(BUCKET_LABELS, tot.histogram, strict=True):
            text.append(f"{label:>7} {count:>9,} ")
            text.append(_bar(count, largest, 14 if self.size.width < 96 else 20), style=BLUE)
            text.append("\n")
        self.query_one("#interval", Static).update(text)

    def _render_cumulative(self) -> None:
        pb = self.pb
        text = Text()
        text.append("Up to this point", style=f"bold {MINT}")
        if pb.rec.live:
            text.append("  provisional", style="italic yellow")
        text.append("\n")
        if pb.cursor < 0:
            self.query_one("#cumulative", Static).update(text)
            return
        win = pb.view
        tot = totals(win)
        rate = f"  {tot.calls_per_s:,.0f}/s" if tot.calls_per_s is not None else ""
        text.append(f"calls {tot.calls:,}{rate}\n")
        if tot.calls:
            text.append(f"errors {tot.errors:,} ({100 * tot.error_rate:.1f}%)\n")
        sparse = False
        if tot.calls:
            for p in (0.5, 0.95, 0.99, 0.999):
                t = tail(win, p, tot)
                text.append(f"{'p' + format(p * 100, 'g'):<7}", style=MUTED)
                if t.exact_ns is not None:
                    text.append(fmt_ns(t.exact_ns), style="bold")
                else:
                    text.append(str(t.interval))
                if t.poorly_sampled:
                    sparse = True
                    text.append(" *", style=GOLD)
                text.append("\n")
        if sparse:
            text.append("* Poorly sampled\n", style=GOLD)
        b = budget(win, pb.budget_ns, tot)
        if b.n:
            if b.violations is not None:
                text.append(f"Over budget  {b.violations:,} ({b.percent:.2f}%)", style=GOLD)
                if b.excess_ns is not None:
                    text.append(f"\nExcess       {fmt_ns(b.excess_ns)}", style=GOLD)
            else:
                text.append(f"Over budget  {b.violations_min:,}–{b.violations_max:,} "
                            "(bounds)", style=GOLD)
        self.query_one("#cumulative", Static).update(text)

    def _render_rate(self) -> None:
        pb = self.pb
        live = pb.live and not pb.follower.finished
        label = "Pause" if pb.playing else "Play"
        if live:
            label = "Pause" if pb.follow else "Resume"
        self.query_one("#play", Button).label = "Space  " + label
        pos = f"Sample {pb.cursor + 1} of {pb.count}" if pb.count else "Waiting"
        unit = "Calls / second" if pb.rec.has_timing else "Calls / sample"
        self.query_one("#axis", Static).update(f"{pos}\n{unit}")
        value = "—"
        if pb.cursor >= 0:
            sample = pb.rec.samples[pb.cursor]
            value = (f"{_activity(sample):,.1f}" if sample.elapsed_ns
                     else f"{sample.syscall_count:,}")
        self.query_one("#readout", Static).update(f"{duration(pb.time_ns)}\n{value}")
        self.query_one(SampleTrack).refresh()

    def _render_incidents(self) -> None:
        pb = self.pb
        incidents = pb.incidents()
        noun = "call" if len(incidents) == 1 else "calls"
        title = Text(f"{len(incidents):,} recorded {noun} over {fmt_ns(pb.budget_ns)}",
                     style="bold")
        if len(incidents) > 1:
            title.append("    ↑ ↓  select a call", style=MUTED)
        self.query_one("#incidents-title", Static).update(title)
        table = self.query_one("#incidents", DataTable)
        table.display = bool(incidents)
        self.query_one("#empty").display = not incidents
        self.query_one("#inspect-row").display = bool(incidents)
        multiple = len(pb.incidents(visible_only=False)) > 1
        self.query_one("#previous-call").display = multiple
        self.query_one("#next-call").display = multiple
        if not incidents:
            meta = pb.rec.metadata or {}
            if "threshold_ns" not in meta:
                empty = "Individual calls are unavailable for this recording."
            elif pb.cursor < 0:
                empty = "Waiting for the first sample…"
            elif pb.budget_ns < meta["threshold_ns"]:
                empty = f"Only calls lasting at least {fmt_ns(meta['threshold_ns'])} were recorded."
            else:
                empty = "No recorded calls exceed this budget in the visible samples."
            self.query_one("#empty", Static).update(empty)
        width = self.size.width
        columns = 2 if width < 70 else 4 if width < 96 else 6
        key = (columns, pb.budget_ns, tuple(e.id for e in incidents))
        if key == self._table_key:
            return
        rebuild = self._table_key is None or self._table_key[0] != columns
        self._table_key = key
        selected = self.selected_event()
        table.clear(columns=rebuild)
        if rebuild:
            labels = ("System call", "Duration", "Mostly", "Exit time", "Over by", "ID")
            table.add_columns(*labels[:columns])
        for e in incidents:
            row = [e.syscall, fmt_ns(e.duration_ns)]
            if columns >= 4:
                mostly = _dominant(e)
                row.extend([Text(mostly, style=PHASE_STYLE.get(mostly, "")), fmt_ns(exit_ns(e))])
            if columns == 6:
                row.extend([fmt_ns(e.duration_ns - pb.budget_ns), str(e.id)])
            table.add_row(*row, key=str(e.id))
        if selected is not None and selected in incidents:
            table.move_cursor(row=incidents.index(selected))
        elif incidents:
            slowest = max(range(len(incidents)), key=lambda i: incidents[i].duration_ns)
            table.move_cursor(row=slowest)
        if self.page == "calls" and incidents and not self.focused:
            table.focus()

    def _render_notes(self) -> None:
        rec = self.pb.rec
        notes = list(rec.issues)
        meta = rec.metadata or {}
        if rec.has_timing:
            missing = []
            samples = rec.samples
            if samples and any(s.scheduler is None for s in samples):
                missing.append("scheduler phases")
            if samples and any(s.syscalls is None for s in samples):
                missing.append("per-syscall breakdown")
            if samples and any(s.duration_bins is None for s in samples):
                missing.append("fine histogram")
            if "threshold_ns" not in meta:
                missing.append("slow-call events")
            elif not events_lossless(rec) and meta["status"] != "recording":
                missing.append("exact tail (events incomplete)")
            if missing:
                notes.append("Unavailable: " + ", ".join(missing) + ".")
        if self._error:
            notes.append(f"Stopped following: {self._error}")
        notes.extend(meta.get("notes", []))
        self.notes = notes
        banner = self.query_one("#notes", Static)
        if self._error:
            message = f"Stopped following: {self._error}"
        elif meta.get("status") == "failed" and meta.get("notes"):
            message = meta["notes"][0]
        elif notes:
            message = notes[0]
        else:
            message = ""
        if len(notes) > 1:
            message += "   ·   I for details"
        banner.display = bool(message)
        banner.update(Text(message))

    def action_info(self) -> None:
        self.push_screen(RecordingInfo())

    # ---- selection -----------------------------------------------------------

    def selected_event(self) -> Event | None:
        table = self.query_one("#incidents", DataTable)
        if not table.row_count:
            return None
        row = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        for e in self.pb.rec.events:
            if str(e.id) == row:
                return e
        return None

    # ---- actions ---------------------------------------------------------

    def action_toggle(self) -> None:
        self.pb.toggle()
        self.refresh_view()

    def action_scroll(self, delta: int) -> None:
        if self.page != "calls":
            pane = self.query_one("#" + self.page, VerticalScroll)
            pane.scroll_relative(y=delta, animate=False)

    def action_seek(self, delta: int) -> None:
        self.pb.seek(delta)
        self.action_page("timeline")

    def action_home(self) -> None:
        self.pb.home()
        self.action_page("timeline")

    def action_end(self) -> None:
        self.pb.end()
        self.action_page("timeline")

    def action_jump(self, direction: int) -> None:
        selected = self.selected_event() if self.page == "calls" else None
        target = self.pb.jump(direction, selected)
        if target is None:
            self.notify("No incidents over the current budget.", severity="warning")
            return
        self.action_page("calls")
        incidents = self.pb.incidents()
        if target in incidents:
            self.query_one("#incidents", DataTable).move_cursor(row=incidents.index(target))

    def on_data_table_row_selected(self, message: DataTable.RowSelected) -> None:
        # Enter on the focused table arrives here, not as the app binding.
        message.stop()
        self.action_inspect()

    def action_inspect(self) -> None:
        if self.page == "timeline":
            self.action_page("overview")
            return
        event = self.featured if self.page == "overview" else self.selected_event()
        if event is None and self.page == "overview":
            self.action_page("timeline")
            return
        if event is None:
            self.notify("No call selected.", severity="warning")
            return
        self.push_screen(CallDetail(self.pb.rec, event, self.pb.budget_ns))

    def action_set_budget(self) -> None:
        def apply(value: str | None) -> None:
            if value is None:
                return
            try:
                self.pb.budget_ns = parse_duration(value)
            except ValueError as error:
                self.notify(str(error), severity="error")
                return
            self.refresh_view()
        self.push_screen(AskText("Latency budget", fmt_ns(self.pb.budget_ns),
                                 "e.g. 100us, 1ms, 12ms"), apply)

    def action_compare(self) -> None:
        def open_compare(path: str | None) -> None:
            if not path:
                return
            try:
                other = load(path)
            except RecordingError as error:
                self.notify(str(error), severity="error")
                return
            self.compare_path = path
            self.push_screen(CompareView(self.pb.rec, other))
        if self.compare_path:
            open_compare(self.compare_path)
        else:
            self.push_screen(AskText("Compare with (recording dir or grading file)", "",
                                     "results/recordings/<run_id>"), open_compare)

    def action_help(self) -> None:
        self.push_screen(Help())
