"""A/B exploration and repeat-based regression checks.

Two different questions, kept apart on purpose:

* compare(a, b): "what changed between these two runs?" Exploratory, one
  run per side, every available metric, no verdict.
* check(baseline, candidate, metric, limit): "did this metric regress?"
  Needs >= 3 independent runs per side with matching controls. Returns a
  "comparison" object (docs/pulse-v1.schema.json) with pass, fail or
  inconclusive, and the reasons.

All metrics here are lower-is-better. A metric that is only known as a
histogram bound is "unavailable" for comparison, never guessed.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from pulse.core.recording import Recording, RecordingError, load
from pulse.core.stats import events_lossless, tail, totals, window

# Controls that must match across every run of a regression check.
CONTROLS = ("environment", "kernel", "workload", "role", "input_id",
            "launch_delay_ns", "ipc", "mode", "threshold_ns")
REQUIRED_CONTROLS = ("input_id", "launch_delay_ns")  # optional in metadata
MIN_REPEATS = 3

EXIT_PASS, EXIT_REGRESSION, EXIT_INCONCLUSIVE = 0, 1, 2


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Value:
    value: float | None
    reason: str | None = None  # why the value is unavailable


@dataclass(frozen=True)
class Metric:
    name: str
    unit: str
    compute: Callable[[Recording], Value]
    needs_events: bool = False


def _calls(rec):
    return Value(totals(window(rec)).calls)


def _calls_per_s(rec):
    v = totals(window(rec)).calls_per_s
    return Value(v) if v is not None else Value(None, "no timing (grading file)")


def _calls_per_message(rec):
    messages = (rec.metadata or {}).get("messages")
    if not messages:
        return Value(None, "metadata has no verified message count")
    return Value(totals(window(rec)).calls / messages)


def _errors(rec):
    return Value(totals(window(rec)).errors)


def _max_syscall(rec):
    tot = totals(window(rec))
    if tot.calls == 0:
        return Value(None, "no calls")
    # Interval maxima from the per-syscall breakdown are exact.
    if tot.syscalls is not None:
        return Value(max(r.max_ns for r in tot.syscalls))
    # Lossless events hold the slowest calls exactly, if any reached the threshold.
    if events_lossless(rec) and rec.events:
        return Value(max(e.duration_ns for e in rec.events))
    return Value(None, "maximum known only as a histogram bound")


def _p99(rec):
    t = tail(window(rec), 0.99)
    if t.n == 0:
        return Value(None, "no calls")
    if t.exact_ns is None:
        return Value(None, f"p99 known only as the bound {t.interval}")
    return Value(t.exact_ns)


def _sched(field):
    def compute(rec):
        sched = totals(window(rec)).scheduler
        if sched is None:
            return Value(None, "no scheduler data")
        value = getattr(sched, field)
        return Value(value) if value is not None else Value(None, f"no {field}")
    return compute


METRICS: dict[str, Metric] = {m.name: m for m in (
    Metric("calls", "calls", _calls),
    Metric("calls_per_s", "calls/s", _calls_per_s),
    Metric("calls_per_message", "calls/message", _calls_per_message),
    Metric("errors", "calls", _errors),
    Metric("max_syscall_ns", "ns", _max_syscall, needs_events=True),
    Metric("p99_syscall_ns", "ns", _p99, needs_events=True),
    Metric("cpu_ns", "ns", _sched("cpu_ns")),
    Metric("blocked_ns", "ns", _sched("blocked_ns")),
    Metric("runnable_ns", "ns", _sched("runnable_ns")),
    Metric("context_switches", "switches", _sched("context_switches")),
)}


def exceeds_limit(baseline: float, candidate: float, limit_percent: float) -> bool:
    """candidate / baseline - 1 > limit / 100, in exact arithmetic.

    Floats would turn an exact +10% (11 vs 10) into 10.000000000000009%
    and fail a run that sits exactly on a 10% limit.
    """
    base = Fraction(baseline)
    return Fraction(candidate) / base - 1 > Fraction(str(limit_percent)) / 100


def delta_percent(baseline: float | None, candidate: float | None) -> float | None:
    """100 * (candidate / baseline - 1); None when undefined."""
    if baseline is None or candidate is None or baseline == 0:
        return None
    return 100 * (candidate / baseline - 1)


# --------------------------------------------------------------------------
# Exploratory A/B
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    metric: Metric
    a: Value
    b: Value

    @property
    def delta(self) -> float | None:
        return delta_percent(self.a.value, self.b.value)


def compare(a: Recording, b: Recording) -> list[Row]:
    """Every metric available on at least one side, A first."""
    rows = []
    for metric in METRICS.values():
        row = Row(metric, metric.compute(a), metric.compute(b))
        if row.a.value is not None or row.b.value is not None:
            rows.append(row)
    return rows


def differences(a: Recording, b: Recording) -> list[str]:
    """Controls that differ between two runs: what else changed."""
    ma, mb = a.metadata or {}, b.metadata or {}
    return [f"{k}: {ma.get(k, '-')} vs {mb.get(k, '-')}"
            for k in CONTROLS + ("revision",) if ma.get(k) != mb.get(k)]


# --------------------------------------------------------------------------
# Regression check
# --------------------------------------------------------------------------


def load_group(path: str | Path) -> list[Recording]:
    """A group is a recording directory, or a directory of recordings."""
    path = Path(path)
    if (path / "metadata.json").exists():
        return [load(path)]
    if not path.is_dir():
        raise RecordingError(f"{path}: not a recording or a group directory")
    runs = [load(p) for p in sorted(path.iterdir()) if (p / "metadata.json").exists()]
    if not runs:
        raise RecordingError(f"{path}: no recordings inside")
    return runs


def _median(values: list[float | None]) -> float | None:
    if not values or any(v is None for v in values):
        return None
    return statistics.median(values)


def check(baseline: list[Recording], candidate: list[Recording],
          metric_name: str, limit_percent: float) -> dict[str, Any]:
    """Regression verdict for one lower-is-better metric."""
    if metric_name not in METRICS:
        raise ValueError(f"unknown metric {metric_name}; choose from {', '.join(METRICS)}")
    if limit_percent < 0:
        raise ValueError("limit_percent must be >= 0")
    metric = METRICS[metric_name]
    reasons: list[str] = []

    ids_a = [r.run_id for r in baseline]
    ids_b = [r.run_id for r in candidate]
    if len(set(ids_a + ids_b)) != len(ids_a) + len(ids_b):
        raise ValueError("the same run_id appears more than once")

    # 1. Repeats.
    for side, runs in (("baseline", baseline), ("candidate", candidate)):
        if len(runs) < MIN_REPEATS:
            reasons.append(f"{side} has {len(runs)} run(s); a verdict needs "
                           f"at least {MIN_REPEATS} per side.")

    everything = baseline + candidate
    # 2. Coverage.
    for rec in everything:
        status = rec.metadata["status"] if rec.metadata else "grading file"
        if status != "complete":
            reasons.append(f"{rec.run_id} is {status}, not a complete capture.")

    # 3. Controls.
    metas = [r.metadata or {} for r in everything]
    for key in REQUIRED_CONTROLS:
        missing = [r.run_id for r, m in zip(everything, metas, strict=True) if key not in m]
        if missing:
            reasons.append(f"Missing control {key} in {', '.join(missing)}.")
    for key in CONTROLS:
        seen = {repr(m.get(key)) for m in metas}  # absent counts as a value
        if len(seen) > 1:
            reasons.append(f"Control {key} differs across runs.")
    for side, runs in (("baseline", baseline), ("candidate", candidate)):
        revisions = {(r.metadata or {}).get("revision") for r in runs}
        if len(revisions) > 1:
            reasons.append(f"Revision differs within the {side}.")

    # 4. Loss relevant to the metric.
    if metric.needs_events:
        for rec in everything:
            dropped = (rec.metadata or {}).get("dropped_events")
            if dropped:
                reasons.append(f"{rec.run_id} dropped {dropped} event(s).")

    # 5. Values.
    values_a = [metric.compute(r) for r in baseline]
    values_b = [metric.compute(r) for r in candidate]
    for rec, v in zip(everything, values_a + values_b, strict=True):
        if v.value is None:
            reasons.append(f"{metric_name} unavailable for {rec.run_id}: {v.reason}.")
    med_a = _median([v.value for v in values_a])
    med_b = _median([v.value for v in values_b])
    if med_a == 0:
        reasons.append("Baseline median is zero; a percentage change is undefined.")
    delta = delta_percent(med_a, med_b)

    if reasons:
        verdict = "inconclusive"
    elif exceeds_limit(med_a, med_b, limit_percent):  # unrounded, exact
        verdict = "fail"
        reasons.append(f"Median {metric_name} rose {delta:.2f}%, above the "
                       f"{limit_percent:g}% limit.")
    else:
        verdict = "pass"
        reasons.append(f"Median {metric_name} changed {delta:.2f}%, within the "
                       f"{limit_percent:g}% limit.")

    return {
        "schema_version": 1,
        "baseline": ids_a,
        "candidate": ids_b,
        "metric": metric_name,
        "unit": metric.unit,
        "limit_percent": limit_percent,
        "baseline_median": med_a,
        "candidate_median": med_b,
        "delta_percent": delta,
        "verdict": verdict,
        "reasons": reasons,
    }


def exit_code(result: dict[str, Any]) -> int:
    return {"pass": EXIT_PASS, "fail": EXIT_REGRESSION}.get(result["verdict"],
                                                            EXIT_INCONCLUSIVE)
