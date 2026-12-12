"""Statistics over a window of a recording: totals, tails and budgets.

Rules come from docs/recording-schema.md, "Analysis rules shared by both
interfaces". The two ideas that run through this file:

* Exact vs bounded. The five-bucket histogram covers every call but only
  says "between 1 and 10 ms". Slow-call events give exact durations, but
  only for calls >= threshold, and only when none were dropped. Each result
  says which kind it is; a bound is never presented as an exact value.

* One window, one rule. A call is charged to the sample in which its exit
  was counted, so a window is a contiguous range of samples and the events
  whose exit falls inside it.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from pulse.core.recording import BUCKET_LIMITS_NS, Event, Phases, Recording, SyscallStat

NS_PER_S = 1_000_000_000


# --------------------------------------------------------------------------
# Duration intervals (histogram bins)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Interval:
    """Range of durations in ns. high=None means no upper limit."""
    low: int
    high: int | None
    low_inclusive: bool
    high_inclusive: bool

    def surely_above(self, budget: int) -> bool:
        """Every duration in the interval is > budget."""
        return self.low > budget or (self.low == budget and not self.low_inclusive)

    def maybe_above(self, budget: int) -> bool:
        """Some duration in the interval could be > budget."""
        return self.high is None or self.high > budget + (0 if self.high_inclusive else 1)

    def __str__(self) -> str:
        left = "[" if self.low_inclusive else "("
        right = "]" if self.high_inclusive else ")"
        high = "inf" if self.high is None else fmt_ns(self.high)
        return f"{left}{fmt_ns(self.low)}, {high}{right}"


def coarse_interval(index: int) -> Interval:
    """The mandatory buckets: [0,10us) [10us,100us) ... [10ms, inf)."""
    bounds = (0,) + BUCKET_LIMITS_NS
    high = BUCKET_LIMITS_NS[index] if index < len(BUCKET_LIMITS_NS) else None
    return Interval(bounds[index], high, True, False)


def fine_interval(key: int) -> Interval:
    """duration_bins key k is (2^(k-1), 2^k] ns; key 0 is [0, 1]."""
    if key == 0:
        return Interval(0, 1, True, True)
    return Interval(2 ** (key - 1), 2 ** key, False, True)


def fmt_ns(ns: float) -> str:
    """Human-readable duration, for interval labels and the interfaces."""
    for unit, size in (("s", 1e9), ("ms", 1e6), ("us", 1e3)):
        if abs(ns) >= size:
            return f"{ns / size:g}{unit}"
    return f"{ns:g}ns"


# --------------------------------------------------------------------------
# Window selection
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Window:
    recording: Recording
    first: int  # sample index, inclusive
    stop: int  # sample index, exclusive

    @property
    def samples(self):
        return self.recording.samples[self.first:self.stop]

    @property
    def start_ns(self) -> int | None:
        s = self.samples
        return s[0].start_ns if s and s[0].start_ns is not None else None

    @property
    def end_ns(self) -> int | None:
        s = self.samples
        if not s or s[-1].start_ns is None:
            return None
        return s[-1].start_ns + s[-1].elapsed_ns

    @property
    def events(self) -> list[Event]:
        """Events whose exit was counted in this window, in replay order."""
        start, end = self.start_ns, self.end_ns
        if start is None or end is None:
            return []
        # A snapshot at time T includes exits up to T: interval (start, end].
        # The very first sample also owns an exit at exactly 0.
        lower_closed = self.first == 0
        return [e for e in self.recording.events
                if (start < exit_ns(e) or (lower_closed and exit_ns(e) == start))
                and exit_ns(e) <= end]


def window(rec: Recording, first: int = 0, stop: int | None = None) -> Window:
    count = len(rec.samples)
    stop = count if stop is None else stop
    if not 0 <= first <= stop <= count:
        raise ValueError(f"bad window [{first}, {stop}) for {count} samples")
    return Window(rec, first, stop)


def exit_ns(event: Event) -> int:
    return event.start_ns + event.duration_ns


def events_lossless(rec: Recording) -> bool:
    """True when every call >= threshold was saved: exact tails are allowed."""
    meta = rec.metadata
    if not meta or "threshold_ns" not in meta or meta["status"] not in ("complete", "partial"):
        return False
    return (meta.get("dropped_events") == 0
            and len(rec.events) == meta.get("eligible_events")
            and len(rec.samples) not in rec.uncertain_boundaries)


def window_lossless(win: Window) -> bool:
    bad = win.recording.uncertain_boundaries
    return events_lossless(win.recording) and win.first not in bad and win.stop not in bad


# --------------------------------------------------------------------------
# Totals
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SchedulerTotals:
    cpu_ns: int | None  # CPU time used in the window, None if not derivable
    blocked_ns: int
    runnable_ns: int
    context_switches: int
    migrations: int | None


@dataclass(frozen=True)
class FaultTotals:
    total: int
    minor: int
    major: int
    in_syscall: int
    untimed: int
    histogram: tuple[int, ...]


@dataclass(frozen=True)
class Totals:
    calls: int
    errors: int
    unmatched_exits: int
    start_failures: int
    histogram: tuple[int, ...]
    duration_ns: int | None  # observed time; None for grading files
    fine_bins: dict[int, int] | None  # None unless every sample has them
    syscalls: tuple[SyscallStat, ...] | None  # None unless every sample has them
    scheduler: SchedulerTotals | None  # None unless every sample has it
    page_faults: FaultTotals | None = None  # None unless every sample has them

    @property
    def calls_per_s(self) -> float | None:
        # Sum counts first, then divide by observed time (contract rule).
        if not self.duration_ns:
            return None
        return self.calls * NS_PER_S / self.duration_ns

    @property
    def error_rate(self) -> float | None:
        return self.errors / self.calls if self.calls else None


def totals(win: Window) -> Totals:
    samples = win.samples
    hist = [0] * 5
    for s in samples:
        for i, v in enumerate(s.histogram):
            hist[i] += v

    timed = samples and all(s.elapsed_ns is not None for s in samples)
    return Totals(
        calls=sum(s.syscall_count for s in samples),
        errors=sum(s.syscall_errors for s in samples),
        unmatched_exits=sum(s.unmatched_exits for s in samples),
        start_failures=sum(s.start_failures for s in samples),
        histogram=tuple(hist),
        duration_ns=sum(s.elapsed_ns for s in samples) if timed else None,
        fine_bins=_merge_bins(samples),
        syscalls=_merge_syscalls(samples),
        scheduler=_merge_scheduler(win),
        page_faults=_merge_faults(samples),
    )


def _merge_faults(samples) -> FaultTotals | None:
    if not samples or any(s.page_faults is None for s in samples):
        return None
    f = [s.page_faults for s in samples]
    return FaultTotals(
        total=sum(x.total for x in f),
        minor=sum(x.minor for x in f),
        major=sum(x.major for x in f),
        in_syscall=sum(x.in_syscall for x in f),
        untimed=sum(x.untimed for x in f),
        histogram=tuple(map(sum, zip(*(x.duration_histogram_us for x in f), strict=True))),
    )


def _merge_bins(samples) -> dict[int, int] | None:
    if not samples or any(s.duration_bins is None for s in samples):
        return None  # partial fine data would bias percentiles: use coarse
    merged: dict[int, int] = {}
    for s in samples:
        for k, v in s.duration_bins.items():
            merged[k] = merged.get(k, 0) + v
    return dict(sorted(merged.items()))


def _merge_syscalls(samples) -> tuple[SyscallStat, ...] | None:
    if not samples or any(s.syscalls is None for s in samples):
        return None
    merged: dict[str, list[int]] = {}
    for s in samples:
        for row in s.syscalls:
            m = merged.setdefault(row.name, [0, 0, 0, 0])
            m[0] += row.count
            m[1] += row.errors
            m[2] += row.total_ns
            m[3] = max(m[3], row.max_ns)  # interval maxima: max of maxima is valid
    rows = (SyscallStat(n, *v) for n, v in merged.items())
    return tuple(sorted(rows, key=lambda r: (-r.total_ns, r.name)))


def _merge_scheduler(win: Window) -> SchedulerTotals | None:
    samples = win.samples
    if not samples or any(s.scheduler is None for s in samples):
        return None
    # cpu_time_ns is cumulative: the window's CPU time is last minus the value
    # just before the window (0 at origin).
    all_samples = win.recording.samples
    before = 0
    if win.first > 0:
        prev = all_samples[win.first - 1].scheduler
        before = prev.cpu_time_ns if prev else None
    last = samples[-1].scheduler.cpu_time_ns
    cpu = None if before is None else last - before
    blocked = sum(s.scheduler.blocked_ns for s in samples)
    runnable = sum(s.scheduler.runnable_ns for s in samples)
    # Historical single-thread errors can cancel across a wider selection.
    invalid = win.recording.invalid_scheduler_samples
    if invalid and not invalid.isdisjoint(range(win.first, win.stop)):
        if cpu is None or cpu + blocked + runnable != sum(s.elapsed_ns for s in samples):
            return None
    migrations = [s.scheduler.migrations for s in samples]
    return SchedulerTotals(
        cpu_ns=cpu,
        blocked_ns=blocked,
        runnable_ns=runnable,
        context_switches=sum(s.scheduler.context_switches for s in samples),
        migrations=None if None in migrations else sum(migrations),
    )


# --------------------------------------------------------------------------
# Tails (percentiles)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Tail:
    p: float
    n: int
    rank: int | None  # nearest rank, 1-based; None when n == 0
    exact_ns: int | None  # set only when an exact value is known
    interval: Interval | None  # containing bin when only bounds are known
    source: str  # "events", "fine_bins", "histogram" or "none"
    poorly_sampled: bool

    def __str__(self) -> str:
        if self.n == 0:
            return f"p{self.p * 100:g}: no calls"
        value = fmt_ns(self.exact_ns) if self.exact_ns is not None else str(self.interval)
        flag = " (poorly sampled)" if self.poorly_sampled else ""
        return f"p{self.p * 100:g} = {value}{flag}"


def tail(win: Window, p: float, tot: Totals | None = None) -> Tail:
    if not 0 < p <= 1:
        raise ValueError("p must be in (0, 1]")
    tot = tot or totals(win)
    n = tot.calls
    if n == 0:
        return Tail(p, 0, None, None, None, "none", False)

    rank = math.ceil(p * n)
    # Guard against float error such as 0.99 * 100 = 98.99999...
    if math.isclose(p * n, round(p * n)):
        rank = max(1, round(p * n))
    poorly = n * (1 - p) < 1

    # Exact: with M lossless events, the top M calls are known one by one.
    if window_lossless(win):
        durations = sorted(e.duration_ns for e in win.events)
        m = len(durations)
        if rank > n - m:
            return Tail(p, n, rank, durations[rank - (n - m) - 1], None, "events", poorly)

    # Bounded: find the bin that holds the rank-th call.
    if tot.fine_bins is not None:
        bins = [(fine_interval(k), c) for k, c in tot.fine_bins.items()]
        source = "fine_bins"
    else:
        bins = [(coarse_interval(i), c) for i, c in enumerate(tot.histogram)]
        source = "histogram"
    seen = 0
    for interval, count in bins:
        seen += count
        if seen >= rank:
            return Tail(p, n, rank, None, interval, source, poorly)
    raise AssertionError("histogram sum differs from call count")


# --------------------------------------------------------------------------
# Latency budgets
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class BudgetResult:
    budget_ns: int
    n: int
    exact: bool
    violations: int | None  # exact count
    excess_ns: int | None  # sum of (duration - budget) over violations
    violations_min: int  # bounds; equal to violations when exact
    violations_max: int
    worst: tuple[Event, ...]  # violating events, slowest first (exact only)

    @property
    def percent(self) -> float | None:
        if self.n == 0 or self.violations is None:
            return None
        return 100 * self.violations / self.n


def budget(win: Window, budget_ns: int, tot: Totals | None = None) -> BudgetResult:
    """A violation takes strictly longer than the budget."""
    tot = tot or totals(win)
    n = tot.calls
    meta = win.recording.metadata or {}
    threshold = meta.get("threshold_ns")

    if window_lossless(win) and threshold is not None and budget_ns >= threshold:
        over = sorted((e for e in win.events if e.duration_ns > budget_ns),
                      key=lambda e: (-e.duration_ns, e.id))
        count = len(over)
        return BudgetResult(budget_ns, n, True, count,
                            sum(e.duration_ns - budget_ns for e in over),
                            count, count, tuple(over))

    if tot.fine_bins is not None:
        bins = [(fine_interval(k), c) for k, c in tot.fine_bins.items()]
    else:
        bins = [(coarse_interval(i), c) for i, c in enumerate(tot.histogram)]
    low = sum(c for iv, c in bins if iv.surely_above(budget_ns))
    high = sum(c for iv, c in bins if iv.maybe_above(budget_ns))
    exact = low == high
    return BudgetResult(budget_ns, n, exact, low if exact else None, None,
                        low, high, ())


# --------------------------------------------------------------------------
# Slow calls and phases
# --------------------------------------------------------------------------


def slowest(win: Window, k: int = 10) -> list[Event]:
    """Slowest saved events. Only calls >= threshold are ever saved."""
    return sorted(win.events, key=lambda e: (-e.duration_ns, e.id))[:k]


@dataclass(frozen=True)
class PhaseTotals:
    calls: int  # events that carried a phase decomposition
    without_phases: int
    phases: Phases | None

    def dominant(self) -> tuple[str, float] | None:
        """Largest measured phase and its share, if it exceeds half."""
        if not self.phases:
            return None
        parts = {
            "running": self.phases.running_ns,
            "blocked": self.phases.blocked_ns,
            "runnable": self.phases.runnable_ns,
            "unknown": self.phases.unknown_ns,
        }
        total = sum(parts.values())
        if not total:
            return None
        name, value = max(parts.items(), key=lambda kv: kv[1])
        share = value / total
        return (name, share) if share > 0.5 else None


def phase_totals(events: Iterable[Event]) -> PhaseTotals:
    """Sum phases over events. Totals only: no ordering is implied."""
    events = list(events)
    with_phases = [e.phases for e in events if e.phases is not None]
    missing = len(events) - len(with_phases)
    if not with_phases:
        return PhaseTotals(0, missing, None)
    return PhaseTotals(len(with_phases), missing, Phases(
        running_ns=sum(p.running_ns for p in with_phases),
        blocked_ns=sum(p.blocked_ns for p in with_phases),
        runnable_ns=sum(p.runnable_ns for p in with_phases),
        unknown_ns=sum(p.unknown_ns for p in with_phases),
    ))
