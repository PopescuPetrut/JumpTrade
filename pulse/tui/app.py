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
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Input, Sparkline, Static

from pulse.core import compare as cmp
from pulse.core import load
from pulse.core.diagnose import explain_event, resolve_evidence
from pulse.core.recording import BUCKET_LABELS, Event, Recording, RecordingError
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

PHASE_STYLE = {"running": "green", "blocked": "red", "runnable": "yellow", "unknown": "grey50"}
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
            ("space", "pause or play (live: pause the view, collection continues)"),
            ("← →", "seek one sample   (shift: ten samples)"),
            ("home end", "first / last sample"),
            ("n p", "next / previous incident (call over budget)"),
            ("enter", "inspect the selected call"),
            ("b", "set the latency budget"),
            ("d", "compare with another recording"),
            ("?", "this help"),
            ("q", "quit"),
        ):
            keys.add_row(Text(key, style="bold cyan"), what)
        yield Vertical(Static(Text("Keys", style="bold")), Static(keys),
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
    """Enter on an incident: duration, phase split and the local finding."""
    BINDINGS = [Binding("escape,enter,q", "dismiss", "Close")]

    def __init__(self, rec: Recording, event: Event, budget_ns: int):
        super().__init__()
        self.rec, self.event, self.budget_ns = rec, event, budget_ns

    def compose(self) -> ComposeResult:
        e = self.event
        head = Table.grid(padding=(0, 2))
        for k, v in (
            ("call", f"{e.syscall}  (event #{e.id}, tid {e.tid})"),
            ("start → exit", f"{fmt_ns(e.start_ns)} → {fmt_ns(exit_ns(e))}"),
            ("duration", fmt_ns(e.duration_ns)),
            ("over budget", f"{fmt_ns(e.duration_ns - self.budget_ns)} "
                            f"(budget {fmt_ns(self.budget_ns)})"
             if e.duration_ns > self.budget_ns else "no"),
            ("return", f"{e.ret}" + ("  (error)" if e.ret < 0 else "")),
            ("switches", "n/a" if e.context_switches is None else str(e.context_switches)),
        ):
            head.add_row(Text(k, style="bold"), v)

        phases = Text()
        parts = _phases(e)
        if parts is None:
            phases.append("No phase data: a long call alone cannot show what it waited on.",
                          style="italic")
        else:
            for name, value in parts.items():
                share = value / e.duration_ns if e.duration_ns else 0
                phases.append(f"{name:<9}", style="bold")
                phases.append("█" * round(40 * share), style=PHASE_STYLE[name])
                phases.append(f" {fmt_ns(value)} ({100 * share:.0f}%)\n")
            phases.append("Totals only: the order of transitions is not recorded.",
                          style="dim italic")

        finding = explain_event(self.rec, e)
        body = Text()
        body.append(f"{finding['title']}  ", style="bold")
        body.append(f"[{finding['severity']}]\n",
                    style="yellow" if finding["severity"] == "warning" else "cyan")
        body.append(finding["explanation"] + "\n\n")
        body.append("Possible causes: ", style="bold")
        body.append(", ".join(finding["alternatives"]) + "\n")
        body.append("Next experiment: ", style="bold")
        body.append(finding["next_experiment"] + "\n\n")
        body.append("Evidence\n", style="bold")
        for pointer in finding["evidence"]:
            value = resolve_evidence(self.rec, pointer)
            body.append(f"  {pointer} = {value}\n", style="dim")

        yield VerticalScroll(Static(Text("Call detail", style="bold underline")),
                             Static(head), Static(""), Static(phases), Static(""),
                             Static(body), Static(Text("esc to close", style="dim")),
                             classes="dialog wide")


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


class PulseApp(App):
    TITLE = "PULSE"
    CSS = """
    Screen { layout: vertical; }
    #status { height: 2; padding: 0 1; background: $boost; }
    #main { height: 1fr; }
    #left { width: 46; padding: 0 1; }
    #right { width: 1fr; padding: 0 1; }
    #rate { height: 3; margin: 1 0 0 0; }
    #incidents { height: 1fr; }
    #notes { height: auto; max-height: 6; padding: 0 1; color: $warning; }
    .dialog { width: 72; height: auto; max-height: 90%; padding: 1 2;
              background: $panel; border: round $accent; }
    .wide { width: 100; }
    Help, AskText, CallDetail, CompareView { align: center middle; }
    """
    BINDINGS = [
        Binding("space", "toggle", "Play/Pause"),
        Binding("left", "seek(-1)", "◀", show=False),
        Binding("right", "seek(1)", "▶", show=False),
        Binding("shift+left", "seek(-10)", show=False),
        Binding("shift+right", "seek(10)", show=False),
        Binding("home", "home", show=False),
        Binding("end", "end", show=False),
        Binding("n", "jump(1)", "Next incident"),
        Binding("p", "jump(-1)", "Prev incident"),
        Binding("enter", "inspect", "Inspect"),
        Binding("b", "set_budget", "Budget"),
        Binding("d", "compare", "Compare"),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, playback: Playback, compare_path: str | None = None,
                 tick_seconds: float = 1.0):
        super().__init__()
        self.pb = playback
        self.compare_path = compare_path
        self.tick_seconds = tick_seconds
        self._table_key: tuple | None = None
        self._error: str | None = None

    # ---- layout ----------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Static(id="status")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield Static(id="interval")
                yield Static(id="cumulative")
                yield Static(Text("calls/s per sample", style="dim"))
                yield Sparkline([], id="rate")
            with Vertical(id="right"):
                yield Static(id="incidents-title")
                table = DataTable(id="incidents", cursor_type="row", zebra_stripes=True)
                table.add_columns("#", "exit at", "syscall", "duration", "over by", "mostly")
                yield table
        yield Static(id="notes")
        yield Footer()

    def on_mount(self) -> None:
        self.set_interval(self.tick_seconds, self._tick)
        self.refresh_view()

    def _tick(self) -> None:
        try:
            if self.pb.tick():
                self.refresh_view()
        except RecordingError as error:
            # Stop following a broken stream but keep what was read.
            self._error = str(error)
            self.pb.follower = None
            self.refresh_view()

    # ---- rendering ---------------------------------------------------------

    def refresh_view(self) -> None:
        self._render_status()
        self._render_interval()
        self._render_cumulative()
        self._render_rate()
        self._render_incidents()
        self._render_notes()

    def _render_status(self) -> None:
        pb, rec = self.pb, self.pb.rec
        meta = rec.metadata or {}
        line1 = Text()
        line1.append(" PULSE ", style="bold reverse")
        line1.append(f" {rec.run_id} ", style="bold")
        if meta:
            line1.append(f" {meta['workload']}/{meta['ipc']}/{meta['role']} "
                         f"pid {meta['pid']}  ")
            status_style = {"complete": "green", "recording": "cyan",
                            "partial": "yellow", "failed": "red"}[meta["status"]]
            line1.append(f"{meta['status']}", style=f"bold {status_style}")
            line1.append(f" · {meta['capture']}")
        else:
            line1.append(" grading file · no timing or events", style="yellow")

        line2 = Text(" ")
        if pb.live and pb.follower.finished:
            line2.append("■ CAPTURE FINISHED", style="bold")
            line2.append(" (browse with arrows, n/p)", style="dim")
        elif pb.live:
            if pb.follow:
                line2.append("● LIVE", style="bold green")
            else:
                line2.append("⏸ VIEW PAUSED", style="bold yellow")
                line2.append(" (collection continues)", style="dim")
        elif pb.follower is None and meta.get("status") == "recording":
            line2.append("■ stopped following", style="bold red")
        else:
            line2.append("▶ PLAYING" if pb.playing else "⏸ paused",
                         style="bold green" if pb.playing else "bold")
        if pb.cursor < 0:
            line2.append("   waiting for the first sample")
        else:
            line2.append(f"   sample {pb.cursor + 1}/{pb.count}")
            if pb.time_ns is not None:
                line2.append(f"   t = {fmt_ns(pb.time_ns)}")
                if meta.get("duration_ns"):
                    line2.append(f" of {fmt_ns(meta['duration_ns'])}")
        if pb.behind:
            line2.append(f"   +{pb.behind} newer sample(s)", style="cyan")
        line2.append(f"   budget {fmt_ns(pb.budget_ns)}", style="magenta")
        self.query_one("#status", Static).update(Text.assemble(line1, "\n", line2))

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
        text.append("This interval", style="bold underline")
        if s.elapsed_ns is not None:
            text.append(f"  {fmt_ns(s.start_ns)} – {fmt_ns(s.start_ns + s.elapsed_ns)}",
                        style="dim")
        text.append("\n")
        text.append(f"calls {tot.calls:,}   errors {tot.errors:,}\n")
        largest = max(tot.histogram)
        for label, count in zip(BUCKET_LABELS, tot.histogram, strict=True):
            text.append(f"{label:>7} {count:>9,} ")
            text.append(_bar(count, largest), style="cyan")
            text.append("\n")
        self.query_one("#interval", Static).update(text)

    def _render_cumulative(self) -> None:
        pb = self.pb
        text = Text("\n")
        text.append("Up to this point", style="bold underline")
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
        for p in (0.5, 0.95, 0.99, 0.999):
            t = tail(win, p, tot)
            text.append(f"{t}\n", style="bold" if t.exact_ns is not None else "")
        b = budget(win, pb.budget_ns, tot)
        if b.n:
            if b.violations is not None:
                pct = f" ({b.percent:.2f}%)"
                exc = f", excess {fmt_ns(b.excess_ns)}" if b.excess_ns is not None else ""
                text.append(f"over budget: {b.violations:,}/{b.n:,}{pct}{exc}\n",
                            style="magenta")
            else:
                text.append(f"over budget: {b.violations_min:,}–{b.violations_max:,} "
                            f"of {b.n:,} (bounds)\n", style="magenta")
        if tot.scheduler:
            sc = tot.scheduler
            cpu = fmt_ns(sc.cpu_ns) if sc.cpu_ns is not None else "n/a"
            text.append(f"cpu {cpu}  blocked {fmt_ns(sc.blocked_ns)}  "
                        f"runnable {fmt_ns(sc.runnable_ns)}\n", style="dim")
        self.query_one("#cumulative", Static).update(text)

    def _render_rate(self) -> None:
        pb = self.pb
        values = []
        for s in pb.rec.samples[:pb.cursor + 1]:
            if s.elapsed_ns:
                values.append(s.syscall_count * NS_PER_S / s.elapsed_ns)
            else:
                values.append(float(s.syscall_count))
        self.query_one("#rate", Sparkline).data = values

    def _render_incidents(self) -> None:
        pb = self.pb
        incidents = pb.incidents()
        title = Text()
        title.append(f"Incidents: calls over {fmt_ns(pb.budget_ns)}", style="bold underline")
        if not pb.rec.has_timing:
            title.append("   no event detail in a grading file", style="dim")
        else:
            title.append(f"   {len(incidents)} shown of "
                         f"{len(pb.incidents(visible_only=False))} recorded", style="dim")
        self.query_one("#incidents-title", Static).update(title)

        key = (pb.budget_ns, tuple(e.id for e in incidents))
        if key == self._table_key:
            return
        self._table_key = key
        table = self.query_one("#incidents", DataTable)
        selected = self.selected_event()
        table.clear()
        for e in incidents:
            mostly = _dominant(e)
            table.add_row(
                str(e.id), fmt_ns(exit_ns(e)), e.syscall, fmt_ns(e.duration_ns),
                fmt_ns(e.duration_ns - pb.budget_ns),
                Text(mostly, style=PHASE_STYLE.get(mostly, "")),
                key=str(e.id))
        if selected is not None and selected in incidents:
            table.move_cursor(row=incidents.index(selected))
        elif incidents:
            table.move_cursor(row=len(incidents) - 1)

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
        text = Text("\n".join(f"! {n}" for n in notes)) if notes else Text("")
        self.query_one("#notes", Static).update(text)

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

    def action_seek(self, delta: int) -> None:
        self.pb.seek(delta)
        self.refresh_view()

    def action_home(self) -> None:
        self.pb.home()
        self.refresh_view()

    def action_end(self) -> None:
        self.pb.end()
        self.refresh_view()

    def action_jump(self, direction: int) -> None:
        target = self.pb.jump(direction, self.selected_event())
        if target is None:
            self.notify("No incidents over the current budget.", severity="warning")
            return
        self.refresh_view()
        incidents = self.pb.incidents()
        if target in incidents:
            self.query_one("#incidents", DataTable).move_cursor(row=incidents.index(target))

    def on_data_table_row_selected(self, message: DataTable.RowSelected) -> None:
        # Enter on the focused table arrives here, not as the app binding.
        message.stop()
        self.action_inspect()

    def action_inspect(self) -> None:
        event = self.selected_event()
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
