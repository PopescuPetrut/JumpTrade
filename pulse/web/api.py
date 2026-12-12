"""JSON views of recordings for the web interface.

Pure functions over pulse.core: every number shown in the browser is
computed here by the same code the CLI and TUI use. The browser only draws.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from pulse.core import Follower, Recording, RecordingError, load
from pulse.core import compare as cmp
from pulse.core.diagnose import analyze
from pulse.core.recording import BUCKET_LABELS
from pulse.core.stats import (
    Interval,
    fmt_ns,
    phase_totals,
    slowest,
    tail,
    totals,
    window,
)

RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
SLOWEST_LIMIT = 50
TAIL_POINTS = (0.5, 0.9, 0.99, 0.999)
GRID = (
    ("market-data", "cpu-intensive", "io-intensive"),
    ("shm", "unix", "net", "net-iovec"),
    ("producer", "consumer"),
)


class NotFound(LookupError):
    pass


# --------------------------------------------------------------------------
# Locating recordings
# --------------------------------------------------------------------------


class Library:
    """The recordings under one results directory.

    Followers are cached, so a live recording is read incrementally and a
    finished one is parsed once. Access is serialized: the HTTP server is
    threaded and Follower is not.
    """

    def __init__(self, results: str | Path, session_run: Path | None = None):
        self.results = Path(results).resolve()
        self.recordings = self.results / "recordings"
        self.roots = (self.recordings, self.results / "bonus")
        self.session_run = session_run
        self._followers: dict[str, Follower] = {}
        self._lock = threading.Lock()

    def path_of(self, run_id: str) -> Path:
        # The run id is a path component chosen by the client: accept only
        # the schema's character set, then confirm it names a real directory.
        if not RUN_ID.match(run_id):
            raise NotFound(run_id)
        # A graded recording always wins over a duplicate bonus copy.
        for root in self.roots:
            path = root / run_id
            if (path / "metadata.json").is_file() and not path.is_symlink():
                return path
        # A combined session exposes only its selected run from run-results/.
        path = self.session_run
        if (path and path.name == run_id and not path.is_symlink()
                and (path / "metadata.json").is_file()):
            return path
        raise NotFound(run_id)

    def recording(self, run_id: str) -> Recording:
        path = self.path_of(run_id)
        with self._lock:
            follower = self._followers.get(run_id)
            if follower is None:
                follower = self._followers[run_id] = Follower(path)
            try:
                return follower.poll()
            except RecordingError:
                # A broken read must not stick: try from scratch next time.
                self._followers.pop(run_id, None)
                raise

    def runs(self) -> list[dict[str, Any]]:
        rows = []
        ids = {file.parent.name for root in self.roots for file in root.glob("*/metadata.json")}
        if self.session_run:
            ids.add(self.session_run.name)
        for run_id in sorted(ids):
            try:
                path = self.path_of(run_id)
                meta = json.loads((path / "metadata.json").read_text(encoding="utf-8"))
            except (OSError, ValueError, NotFound):
                continue
            if not isinstance(meta, dict) or meta.get("run_id") != run_id:
                continue
            rows.append({
                "run_id": meta["run_id"],
                "workload": meta.get("workload"),
                "ipc": meta.get("ipc"),
                "role": meta.get("role"),
                "status": meta.get("status"),
                "mode": meta.get("mode"),
                "duration_ns": meta.get("duration_ns"),
                "environment": meta.get("environment"),
                "kernel": meta.get("kernel"),
                "graded": path.parent == self.recordings and self._graded(meta),
                "selected": path == self.session_run,
            })
        rows.sort(key=lambda r: (str(r["workload"]), str(r["ipc"]), str(r["role"]),
                                 not r["graded"], r["run_id"]))
        return rows

    def _graded(self, meta: dict[str, Any]) -> bool:
        """Whether results/<workload>-<ipc>-<role>.json came from this run."""
        label = f"{meta.get('workload')}-{meta.get('ipc')}-{meta.get('role')}"
        grading = self.results / f"{label}.json"
        if meta.get("status") != "complete" or not grading.is_file():
            return False
        # A PID can be reused between runs. Compare every grading row.
        fields = ("timestamp", "pid", "syscall_count", "syscall_errors",
                  "unmatched_exits", "start_failures", "syscall_duration_histogram")
        try:
            path = self.path_of(meta["run_id"]) / "samples.jsonl"
            rows = [json.loads(line) for line in grading.read_text().splitlines()]
            samples = [json.loads(line) for line in path.read_text().splitlines()]
            return bool(rows) and rows == [{k: s[k] for k in fields} for s in samples]
        except (OSError, ValueError, KeyError, TypeError, NotFound):
            return False

    def matrix(self) -> dict[str, Any]:
        """Totals of every grading file, for the overview grid."""
        cells = []
        for workload in GRID[0]:
            for ipc in GRID[1]:
                for role in GRID[2]:
                    path = self.results / f"{workload}-{ipc}-{role}.json"
                    if not path.is_file():
                        continue
                    try:
                        rec = load(path)
                    except RecordingError:
                        continue
                    tot = totals(window(rec))
                    cells.append({"workload": workload, "ipc": ipc, "role": role,
                                  "samples": len(rec.samples), "calls": tot.calls,
                                  "errors": tot.errors, "histogram": list(tot.histogram),
                                  # calls per interval: the cell's pulse trace
                                  "series": [x.syscall_count for x in rec.samples]})
        graded = {(r["workload"], r["ipc"], r["role"]): r["run_id"]
                  for r in self.runs() if r["graded"]}
        for cell in cells:
            cell["run_id"] = graded.get((cell["workload"], cell["ipc"], cell["role"]))
        return {"buckets": list(BUCKET_LABELS), "cells": cells}


# --------------------------------------------------------------------------
# Views
# --------------------------------------------------------------------------


def _interval(iv: Interval | None) -> dict[str, Any] | None:
    if iv is None:
        return None
    return {"low": iv.low, "high": iv.high, "text": str(iv)}


def _phases(p) -> dict[str, int] | None:
    if p is None:
        return None
    return {"running_ns": p.running_ns, "blocked_ns": p.blocked_ns,
            "runnable_ns": p.runnable_ns, "unknown_ns": p.unknown_ns}


def _event(rec: Recording, e) -> dict[str, Any]:
    return {"id": e.id, "index": rec.event_index(e), "tid": e.tid, "syscall": e.syscall,
            "start_ns": e.start_ns, "duration_ns": e.duration_ns, "ret": e.ret,
            "phases": _phases(e.phases), "context_switches": e.context_switches}


def _syscalls(win) -> dict[str, Any]:
    """Per-syscall totals, with coverage when some samples lack a breakdown."""
    merged: dict[str, list[int]] = {}
    covered = 0
    for s in win.samples:
        if s.syscalls is None:
            continue
        covered += s.syscall_count
        for row in s.syscalls:
            m = merged.setdefault(row.name, [0, 0, 0, 0])
            m[0] += row.count
            m[1] += row.errors
            m[2] += row.total_ns
            m[3] = max(m[3], row.max_ns)
    rows = [{"name": n, "count": c, "errors": e, "total_ns": t, "max_ns": mx}
            for n, (c, e, t, mx) in merged.items()]
    rows.sort(key=lambda r: (-r["total_ns"], r["name"]))
    return {"rows": rows, "covered_calls": covered}


def run_view(rec: Recording) -> dict[str, Any]:
    win = window(rec)
    tot = totals(win)
    sched = tot.scheduler
    pt = phase_totals(win.events)
    samples = []
    for i, s in enumerate(rec.samples):
        sc = None if i in rec.invalid_scheduler_samples else s.scheduler
        pf = s.page_faults
        samples.append({
            "i": i, "start_ns": s.start_ns, "elapsed_ns": s.elapsed_ns,
            "calls": s.syscall_count, "errors": s.syscall_errors,
            "histogram": list(s.histogram),
            "cpu_percent": sc.cpu_percent if sc else None,
            "blocked_ns": sc.blocked_ns if sc else None,
            "runnable_ns": sc.runnable_ns if sc else None,
            "context_switches": sc.context_switches if sc else None,
            "faults_minor": pf.minor if pf else None,
            "faults_major": pf.major if pf else None,
            "faults_in_syscall": pf.in_syscall if pf else None,
        })
    tails = []
    for p in TAIL_POINTS:
        t = tail(win, p, tot)
        tails.append({"p": p, "n": t.n, "exact_ns": t.exact_ns,
                      "interval": _interval(t.interval), "source": t.source,
                      "poorly_sampled": t.poorly_sampled, "text": str(t)})
    return {
        "run_id": rec.run_id,
        "kind": rec.kind,
        "metadata": rec.metadata,
        "live": rec.live,
        "issues": list(rec.issues),
        "buckets": list(BUCKET_LABELS),
        "totals": {
            "calls": tot.calls, "errors": tot.errors,
            "unmatched_exits": tot.unmatched_exits, "start_failures": tot.start_failures,
            "histogram": list(tot.histogram), "duration_ns": tot.duration_ns,
            "calls_per_s": tot.calls_per_s, "error_rate": tot.error_rate,
        },
        "scheduler": None if sched is None else {
            "cpu_ns": sched.cpu_ns, "blocked_ns": sched.blocked_ns,
            "runnable_ns": sched.runnable_ns, "context_switches": sched.context_switches,
            "migrations": sched.migrations,
        },
        "page_faults": None if tot.page_faults is None else {
            "total": tot.page_faults.total, "minor": tot.page_faults.minor,
            "major": tot.page_faults.major, "in_syscall": tot.page_faults.in_syscall,
            "untimed": tot.page_faults.untimed, "histogram": list(tot.page_faults.histogram),
        },
        "tail": tails,
        "samples": samples,
        "syscalls": _syscalls(win),
        "events_total": len(rec.events),
        "slowest": [_event(rec, e) for e in slowest(win, SLOWEST_LIMIT)],
        "phase_totals": {"calls": pt.calls, "without_phases": pt.without_phases,
                         "phases": _phases(pt.phases)},
        "analysis": analyze(rec, win),
    }


def compare_view(a: Recording, b: Recording) -> dict[str, Any]:
    rows = []
    for row in cmp.compare(a, b):
        unit = row.metric.unit
        rows.append({"metric": row.metric.name, "unit": unit,
                     "a": row.a.value, "b": row.b.value, "delta_percent": row.delta,
                     "a_text": _value_text(row.a.value, unit),
                     "b_text": _value_text(row.b.value, unit),
                     "a_reason": row.a.reason, "b_reason": row.b.reason})
    return {"a": a.run_id, "b": b.run_id, "rows": rows,
            "differences": cmp.differences(a, b),
            "histograms": {"a": list(totals(window(a)).histogram),
                           "b": list(totals(window(b)).histogram)},
            "buckets": list(BUCKET_LABELS)}


def _value_text(value, unit) -> str:
    if value is None:
        return "-"
    if unit == "ns":
        return fmt_ns(value)
    if isinstance(value, float):
        return f"{value:,.2f}"
    return f"{value:,}"
