"""Acceptance checks from docs/README.md, plus the edge cases of each rule."""

import json
import shutil
from pathlib import Path

import pytest

from pulse.core import load
from pulse.core.stats import (
    budget,
    coarse_interval,
    fine_interval,
    phase_totals,
    slowest,
    tail,
    totals,
    window,
)

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"
MS = 1_000_000
US = 1_000


@pytest.fixture(params=["blocked", "runnable"])
def rec(request):
    return load(FIXTURES / request.param)


# ---- acceptance table (both fixtures) -------------------------------------

def test_recording_length(rec):
    t = totals(window(rec))
    assert t.duration_ns == 1_050 * MS  # 1.05 s including the final 50 ms sample
    assert rec.samples[-1].elapsed_ns == 50 * MS


def test_matched_calls(rec):
    t = totals(window(rec))
    assert t.calls == 5
    assert t.histogram == (4, 0, 0, 0, 1)
    assert t.calls_per_s == pytest.approx(5 / 1.05)


def test_slow_call_charged_to_second_sample(rec):
    assert window(rec, 0, 1).events == []
    (event,) = window(rec, 1, 2).events
    assert event.syscall == "fsync"
    assert (event.start_ns, event.start_ns + event.duration_ns) == (995 * MS, 1_007 * MS)


def test_budget_100us(rec):
    b = budget(window(rec), 100 * US)
    assert b.exact and b.violations == 1 and b.n == 5
    assert b.excess_ns == 11_900 * US
    assert b.percent == 20
    assert b.worst[0].syscall == "fsync"


def test_budget_equal_to_duration_meets_it(rec):
    b = budget(window(rec), 12 * MS)
    assert b.exact and b.violations == 0 and b.excess_ns == 0


def test_p99_exact_but_poorly_sampled(rec):
    t = tail(window(rec), 0.99)
    assert t.exact_ns == 12 * MS and t.source == "events"
    assert t.poorly_sampled  # 5 * 0.01 < 1


# ---- phases: the demo question --------------------------------------------

def test_phases_tell_the_fixtures_apart():
    blocked = phase_totals(load(FIXTURES / "blocked").events)
    runnable = phase_totals(load(FIXTURES / "runnable").events)
    assert blocked.dominant() == ("blocked", pytest.approx(11 / 12))
    assert runnable.dominant() == ("runnable", pytest.approx(11 / 12))


def test_mixed_phases_have_no_dominant(rec):
    pt = phase_totals([])
    assert pt.phases is None and pt.dominant() is None


# ---- rules beyond the acceptance table ------------------------------------

def test_p50_falls_back_to_bounds(rec):
    # Rank 3 of 5 is not among the saved events: only its bin is known.
    t = tail(window(rec), 0.5)
    assert t.exact_ns is None and t.source == "fine_bins"
    assert t.interval == fine_interval(11)  # (1024, 2048] ns
    assert not t.poorly_sampled


def test_empty_window_has_no_percentiles(rec):
    w = window(rec, 1, 1)
    assert totals(w).calls == 0
    assert tail(w, 0.99).rank is None
    assert budget(w, 100 * US).percent is None


def test_dropped_events_give_bounds_only(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    meta = json.loads((copy / "metadata.json").read_text())
    meta.update(eligible_events=2, dropped_events=1)
    (copy / "metadata.json").write_text(json.dumps(meta))
    w = window(load(copy))
    b = budget(w, 100 * US)
    # The count is still certain from the bins, but the excess is not.
    assert b.violations == 1 and b.excess_ns is None
    t = tail(w, 0.99)
    assert t.exact_ns is None and t.source == "fine_bins"


def test_coarse_buckets_when_fine_bins_missing(tmp_path):
    path = tmp_path / "g.json"
    row = {"timestamp": 1, "pid": 7, "syscall_count": 10, "syscall_errors": 0,
           "unmatched_exits": 0, "start_failures": 0,
           "syscall_duration_histogram": [5, 3, 1, 1, 0]}
    path.write_text(json.dumps(row) + "\n")
    w = window(load(path))
    assert totals(w).duration_ns is None and totals(w).calls_per_s is None
    t = tail(w, 0.9)  # rank 9: cumulative 5, 8, 9 -> third bucket
    assert t.interval == coarse_interval(2) and t.source == "histogram"
    # A call in [1ms, 10ms) might be exactly 1ms, which meets a 1ms budget.
    b = budget(w, 1 * MS)
    assert (b.violations_min, b.violations_max) == (0, 1)
    b = budget(w, 999_999)
    assert b.exact and b.violations == 1


def test_syscall_breakdown_merges_samples(rec):
    rows = {r.name: r for r in totals(window(rec)).syscalls}
    assert rows["write"].count == 3 and rows["fsync"].max_ns == 12 * MS
    assert totals(window(rec)).syscalls[0].name == "fsync"  # most total time first


def test_cpu_time_is_a_delta(rec):
    sched = totals(window(rec, 1, 2)).scheduler
    assert sched.cpu_ns == 1_038_500_000 - 995_500_000


def test_slowest(rec):
    assert [e.syscall for e in slowest(window(rec))] == ["fsync"]
