"""`pulse` command line. Thin layer: all numbers come from pulse.core.

    pulse             choose an executable and open live stats
    pulse replay PATH [--budget 100us] [--compare OTHER]
    pulse live DIR    [--budget 100us] [--compare OTHER]
    pulse summary PATH [--budget 100us] [--from N --to M]
    pulse analyze PATH [--output FILE]
    pulse compare A B
    pulse check BASELINE CANDIDATE --metric max_syscall_ns --limit-percent 10
    pulse web [--results results] [--port 8000]

PATH is a recording directory or a seven-field grading file.
Exit codes: 0 ok/pass, 1 regression, 2 inconclusive or invalid input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pulse.core import RecordingError, load, units
from pulse.core import compare as cmp
from pulse.core.diagnose import analyze
from pulse.core.recording import BUCKET_LABELS
from pulse.core.stats import budget, fmt_ns, phase_totals, slowest, tail, totals, window

EXIT_INVALID = 2
def parse_duration(text: str) -> int:
    """argparse type for durations; the parsing lives in pulse.core.units."""
    try:
        return units.parse_duration(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


# --------------------------------------------------------------------------
# summary
# --------------------------------------------------------------------------


def _bar(count: int, largest: int, width: int = 30) -> str:
    if not largest:
        return ""
    return "#" * max(1 if count else 0, round(width * count / largest))


def cmd_summary(args) -> int:
    rec = load(args.path)
    win = window(rec, args.first, args.stop)
    tot = totals(win)
    meta = rec.metadata or {}

    print(f"Run       {rec.run_id}  ({rec.kind}"
          + (f", {meta['status']}, {meta['capture']}" if meta else "") + ")")
    if meta:
        print(f"Target    {meta['workload']} / {meta['ipc']} / {meta['role']}  pid {meta['pid']}")
    span = f"samples {win.first}-{win.stop - 1} of {len(rec.samples)}"
    if tot.duration_ns is not None:
        span += f", {fmt_ns(tot.duration_ns)} observed"
    print(f"Window    {span}")
    rate = f"  ({tot.calls_per_s:,.0f}/s)" if tot.calls_per_s is not None else ""
    print(f"Calls     {tot.calls:,}{rate}")
    err = f" ({100 * tot.error_rate:.1f}%)" if tot.error_rate is not None else ""
    print(f"Errors    {tot.errors:,}{err}")
    print(f"Unmatched {tot.unmatched_exits}   start failures {tot.start_failures}")

    print("\nDuration histogram")
    largest = max(tot.histogram)
    for label, count in zip(BUCKET_LABELS, tot.histogram, strict=True):
        print(f"  {label:>7} {count:>12,}  {_bar(count, largest)}")

    print("\nTail")
    for p in (0.5, 0.95, 0.99, 0.999):
        t = tail(win, p, tot)
        src = f"  [{t.source}]" if t.n else ""
        print(f"  {t}{src}")

    if args.budget is not None:
        b = budget(win, args.budget, tot)
        print(f"\nBudget {fmt_ns(args.budget)}")
        if b.n == 0:
            print("  no calls")
        elif b.violations is not None:
            pct = f" ({b.percent:.2f}%)" if b.percent is not None else ""
            excess = f", excess {fmt_ns(b.excess_ns)}" if b.excess_ns is not None else \
                ", excess unavailable (no exact events)"
            print(f"  {b.violations:,} of {b.n:,} calls over budget{pct}{excess}")
        else:
            print(f"  between {b.violations_min:,} and {b.violations_max:,} of "
                  f"{b.n:,} calls over budget (histogram bounds only)")

    if tot.syscalls:
        print("\nSyscalls (by total time)")
        for r in tot.syscalls[:10]:
            print(f"  {r.name:<16} {r.count:>10,} calls  {r.errors:>8,} err  "
                  f"total {fmt_ns(r.total_ns):>9}  max {fmt_ns(r.max_ns):>9}")

    if tot.scheduler:
        s = tot.scheduler
        cpu = fmt_ns(s.cpu_ns) if s.cpu_ns is not None else "n/a"
        print(f"\nScheduler cpu {cpu}  blocked {fmt_ns(s.blocked_ns)}  "
              f"runnable {fmt_ns(s.runnable_ns)}  switches {s.context_switches:,}")

    slow = slowest(win, 5)
    if slow:
        print("\nSlowest recorded calls")
        for e in slow:
            phases = ""
            if e.phases:
                p = e.phases
                phases = (f"  run {fmt_ns(p.running_ns)} / blocked {fmt_ns(p.blocked_ns)}"
                          f" / runnable {fmt_ns(p.runnable_ns)} / unknown {fmt_ns(p.unknown_ns)}")
            print(f"  #{e.id:<5} {e.syscall:<12} {fmt_ns(e.duration_ns):>9}  "
                  f"tid {e.tid}  at {fmt_ns(e.start_ns)}{phases}")
        pt = phase_totals(win.events)
        dom = pt.dominant()
        if dom:
            print(f"  Recorded calls were mostly {dom[0]} ({100 * dom[1]:.0f}%).")

    if rec.issues:
        print("\nNotes")
        for issue in rec.issues:
            print(f"  ! {issue}")
    return 0


# --------------------------------------------------------------------------
# analyze, compare, check
# --------------------------------------------------------------------------


def cmd_analyze(args) -> int:
    rec = load(args.path)
    result = analyze(rec, window(rec, args.first, args.stop))
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        print(f"wrote {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def _fmt_value(value, unit) -> str:
    if value is None:
        return "n/a"
    if unit == "ns":
        return fmt_ns(value)
    if isinstance(value, float) and not value.is_integer():
        return f"{value:,.2f}"
    return f"{value:,.0f}"


def cmd_compare(args) -> int:
    a, b = load(args.a), load(args.b)
    print(f"A = {a.run_id}\nB = {b.run_id}\n")
    print(f"{'metric':<20}{'A':>14}{'B':>14}{'change':>10}")
    for row in cmp.compare(a, b):
        delta = f"{row.delta:+.1f}%" if row.delta is not None else "n/a"
        print(f"{row.metric.name:<20}{_fmt_value(row.a.value, row.metric.unit):>14}"
              f"{_fmt_value(row.b.value, row.metric.unit):>14}{delta:>10}")
    diffs = cmp.differences(a, b)
    if diffs:
        print("\nAlso different between the runs:")
        for d in diffs:
            print(f"  {d}")
    print("\nExploratory comparison of single runs: no regression verdict.")
    return 0


def cmd_check(args) -> int:
    result = cmp.check(cmp.load_group(args.baseline), cmp.load_group(args.candidate),
                       args.metric, args.limit_percent)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return cmp.exit_code(result)


# --------------------------------------------------------------------------


def _run_tui(playback, args) -> int:
    from pulse.tui.app import PulseApp  # Textual loads only for the UI commands

    PulseApp(playback, compare_path=args.compare).run()
    return 0


def cmd_replay(args) -> int:
    from pulse.tui.model import Playback

    return _run_tui(Playback.for_replay(load(args.path), args.budget), args)


def cmd_live(args) -> int:
    from pulse.core.recording import Follower
    from pulse.tui.model import Playback

    if not Path(args.path).is_dir():
        raise RecordingError(f"{args.path}: live mode needs a recording directory")
    return _run_tui(Playback.for_live(Follower(args.path), args.budget), args)


def cmd_web(args) -> int:
    from pulse.web.server import serve

    if not Path(args.results).is_dir():
        raise RecordingError(f"{args.results}: no such results directory")
    return serve(args.results, args.host, args.port)


def cmd_launch(args) -> int:
    from pulse.tui.launcher import launch

    return launch()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pulse", description="Run pulse without arguments to profile an executable.")
    parser.set_defaults(func=cmd_launch)
    sub = parser.add_subparsers(dest="command")

    def window_args(p):
        p.add_argument("--from", dest="first", type=int, default=0,
                       help="first sample index (default 0)")
        p.add_argument("--to", dest="stop", type=int, default=None,
                       help="stop before this sample index (default: end)")

    p = sub.add_parser("summary", help="totals, histogram, tails, budget")
    p.add_argument("path")
    p.add_argument("--budget", type=parse_duration, help="latency budget, e.g. 100us")
    window_args(p)
    p.set_defaults(func=cmd_summary)

    for name, func, help_text in (
            ("replay", cmd_replay, "terminal UI over a saved recording"),
            ("live", cmd_live, "terminal UI following a recording as it is written")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("path")
        p.add_argument("--budget", type=parse_duration,
                       help="latency budget (default: capture threshold, else 100us)")
        p.add_argument("--compare", help="second recording for the d key")
        p.set_defaults(func=func)

    p = sub.add_parser("analyze", help="local diagnosis as analysis JSON")
    p.add_argument("path")
    p.add_argument("-o", "--output", help="write to a file instead of stdout")
    window_args(p)
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("compare", help="exploratory A/B of two runs")
    p.add_argument("a")
    p.add_argument("b")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("check", help="regression verdict over repeated runs")
    p.add_argument("baseline", help="recording or directory of recordings")
    p.add_argument("candidate", help="recording or directory of recordings")
    p.add_argument("--metric", default="max_syscall_ns", choices=sorted(cmp.METRICS))
    p.add_argument("--limit-percent", type=float, default=10.0)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("web", help="local web interface over a results directory")
    p.add_argument("--results", default="results", help="directory with recordings/")
    p.add_argument("--host", default="127.0.0.1",
                   help="bind address (default: this machine only)")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_web)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (RecordingError, ValueError) as error:
        print(f"pulse: {error}", file=sys.stderr)
        return EXIT_INVALID


if __name__ == "__main__":
    sys.exit(main())
