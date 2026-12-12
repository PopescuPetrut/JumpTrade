"""Local, deterministic diagnosis: turn numbers into findings with evidence.

Output follows the "analysis" definition in docs/pulse-v1.schema.json.
Every finding cites JSON pointers into the logical object
{"metadata": ..., "samples": [...], "events": [...]} in file order, so an
interface can show the exact values a conclusion rests on.

Findings describe what was measured and offer hypotheses plus a follow-up
experiment. They never claim a root cause the data cannot show: a long
syscall without phase data stays "unexplained".
"""

from __future__ import annotations

from typing import Any

from jsonpointer import resolve_pointer

from pulse.core.recording import Event, Recording
from pulse.core.stats import (
    Window,
    events_lossless,
    fmt_ns,
    slowest,
    tail,
    totals,
    window,
)

# Rule thresholds. Kept as named constants so the report can quote them.
MAX_EVENT_FINDINGS = 5  # slow calls explained one by one
DOMINANT_SHARE = 0.5  # a phase "dominates" above half of the call
WAIT_SHARE = 0.5  # share of calls >= 1 ms that marks a waiting process
STORM_RATE = 50_000  # calls per second
STORM_FAST_SHARE = 0.9  # share of calls < 10 us in a storm
ERROR_SHARE = 0.3  # share of failed calls worth reporting
MIN_CALLS = 100  # below this, rates and shares are not reported
CONTENTION_SHARE = 0.2  # runnable time / (cpu + blocked + runnable)
MAX_POINTERS = 3  # evidence samples cited per finding

SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
SYNC_CALLS = {"fsync", "fdatasync", "sync", "syncfs", "sync_file_range", "msync"}
SLEEP_CALLS = {"nanosleep", "clock_nanosleep", "clock_nanosleep_time64"}


def _finding(title, severity, evidence, explanation, alternatives, next_experiment):
    return {
        "title": title,
        "severity": severity,
        "evidence": evidence,
        "explanation": explanation,
        "alternatives": alternatives,
        "next_experiment": next_experiment,
    }


def _top_samples(win: Window, key) -> list[int]:
    """Absolute indices of the samples with the largest key(sample) > 0."""
    scored = [(key(s), win.first + j) for j, s in enumerate(win.samples)]
    scored = [(v, i) for v, i in scored if v > 0]
    scored.sort(key=lambda vi: (-vi[0], vi[1]))
    return sorted(i for _, i in scored[:MAX_POINTERS])


# --------------------------------------------------------------------------
# Per-call findings: where did a slow call's time go?
# --------------------------------------------------------------------------

_PHASE_TEXT = {
    "blocked": (
        "Blocked during {call}",
        ["Waiting for data or a message from another process",
         "Lock or futex contention",
         "Device or storage I/O"],
        "Repeat with the peer process sped up or slowed down and check whether "
        "the blocked time follows it.",
    ),
    "runnable": (
        "Ready and waiting for CPU during {call}",
        ["Competing runnable threads", "Restricted CPU affinity"],
        "Repeat with competing CPU load removed.",
    ),
    "running": (
        "Running in the kernel during {call}",
        ["Large data copy", "Expensive kernel work for this call"],
        "Repeat with a smaller request size and compare the duration.",
    ),
    "unknown": (
        "Undetermined time during {call}",
        ["Missing scheduler transitions"],
        "Repeat with scheduler correlation enabled and check for lost events.",
    ),
}


def _event_finding(rec: Recording, event: Event) -> dict[str, Any]:
    i = rec.event_index(event)
    call, dur = event.syscall, event.duration_ns
    base = f"/events/{i}"

    if event.phases is None:
        return _finding(
            f"Slow {call} without phase data", "info",
            [f"{base}/duration_ns"],
            f"The call took {fmt_ns(dur)}. A long syscall alone cannot tell "
            "you whether the thread was blocked, waiting for CPU or running.",
            ["Blocked on a resource", "Waiting for CPU", "Kernel work"],
            "Repeat in full mode so scheduler phases are recorded.")

    parts = {
        "running": event.phases.running_ns,
        "blocked": event.phases.blocked_ns,
        "runnable": event.phases.runnable_ns,
        "unknown": event.phases.unknown_ns,
    }
    name, value = max(parts.items(), key=lambda kv: kv[1])
    if dur == 0 or value / dur <= DOMINANT_SHARE:
        listed = ", ".join(f"{k} {fmt_ns(v)}" for k, v in parts.items() if v)
        return _finding(
            f"Mixed phases during {call}", "info",
            [f"{base}/duration_ns"] + [f"{base}/phases/{k}_ns" for k, v in parts.items() if v],
            f"No phase exceeds half of the {fmt_ns(dur)} call ({listed}). "
            "Totals do not show the order of transitions.",
            ["Several short waits of different kinds"],
            "Repeat to see whether one phase becomes dominant.")

    if name == "blocked" and call in SLEEP_CALLS:
        return _finding(
            "Timed sleep", "info",
            [f"{base}/syscall", f"{base}/duration_ns", f"{base}/phases/blocked_ns"],
            "The program requested a timer wait. Spending most of this call blocked "
            "is expected for a sleep.",
            ["Deliberate delay", "Retry backoff or rate limiting"],
            "Compare the measured time with the delay requested by the program. "
            "Check time waiting for CPU if it woke up late.")

    title, alternatives, experiment = _PHASE_TEXT[name]
    if name == "blocked" and call in SYNC_CALLS:
        alternatives = ["Filesystem contention", "Storage writeback"]
        experiment = "Compare a run with a different sync frequency."
    return _finding(
        title.format(call=call),
        "info" if name == "running" else "warning",
        [f"{base}/duration_ns", f"{base}/phases/{name}_ns"],
        f"The thread spent {fmt_ns(value)} of {fmt_ns(dur)} {name}.",
        alternatives, experiment)


# --------------------------------------------------------------------------
# Whole-window findings
# --------------------------------------------------------------------------


def _quality_findings(win: Window) -> list[dict[str, Any]]:
    rec, out = win.recording, []
    meta = rec.metadata or {}
    if meta.get("dropped_events"):
        out.append(_finding(
            "Slow-call events were lost", "warning", ["/metadata/dropped_events"],
            f"{meta['dropped_events']} event(s) could not be saved. Exact tails "
            "and budget excess are unavailable; only histogram bounds remain.",
            ["Ring buffer too small", "Threshold too low for the call rate"],
            "Repeat with a higher threshold or a larger ring buffer."))
    failed = _top_samples(win, lambda s: s.start_failures)
    if failed:
        total = sum(s.start_failures for s in win.samples)
        out.append(_finding(
            "Syscall entries could not be stored", "warning",
            [f"/samples/{i}/start_failures" for i in failed],
            f"{total} entry timestamp(s) were not stored, so those calls are "
            "missing from the histogram.",
            ["Entry map full", "Very many threads inside syscalls at once"],
            "Repeat with a larger entry map and check that failures reach zero."))
    unmatched = _top_samples(win, lambda s: s.unmatched_exits)
    if unmatched:
        total = sum(s.unmatched_exits for s in win.samples)
        out.append(_finding(
            "Exits without a recorded entry", "info",
            [f"/samples/{i}/unmatched_exits" for i in unmatched],
            f"{total} exit(s) had no matching entry and were not timed.",
            ["Calls already in progress when the observer attached",
             "Exec boundary at launch"],
            "Use launch capture so the observer attaches before the first call."))
    return out


def _behaviour_findings(win: Window) -> list[dict[str, Any]]:
    tot = totals(win)
    out: list[dict[str, Any]] = []
    if tot.calls < MIN_CALLS:
        return out

    waiting = tot.histogram[3] + tot.histogram[4]
    if waiting / tot.calls > WAIT_SHARE:
        idx = _top_samples(win, lambda s: s.histogram[3] + s.histogram[4])
        out.append(_finding(
            "Mostly waiting inside syscalls", "info",
            [f"/samples/{i}/syscall_duration_histogram/{b}" for i in idx for b in (3, 4)],
            f"{waiting} of {tot.calls} calls ({100 * waiting / tot.calls:.0f}%) "
            "took 1 ms or more. The process spends its time waiting, not computing.",
            ["Blocking reads on an idle peer", "Sleeps or timed waits",
             "Lock contention"],
            "Profile the peer process at the same time and compare their timelines."))

    rate = tot.calls_per_s
    fast = tot.histogram[0] / tot.calls
    if rate is not None and rate > STORM_RATE and fast > STORM_FAST_SHARE:
        idx = _top_samples(win, lambda s: s.syscall_count)
        out.append(_finding(
            "High rate of very short syscalls", "info",
            [f"/samples/{i}/syscall_count" for i in idx],
            f"{rate:,.0f} calls/s with {100 * fast:.0f}% under 10 us. Per-call "
            "overhead may dominate the useful work.",
            ["One syscall per small message", "Busy polling"],
            "Batch messages (larger writes or vectored I/O) and compare calls per message."))

    if tot.errors / tot.calls > ERROR_SHARE:
        idx = _top_samples(win, lambda s: s.syscall_errors)
        evidence = [f"/samples/{i}/syscall_errors" for i in idx]
        culprit = ""
        if tot.syscalls:
            worst = max(tot.syscalls, key=lambda r: r.errors)
            if worst.errors:
                culprit = f" Most failures come from {worst.name} ({worst.errors})."
                for i in idx:
                    rows = win.recording.samples[i].syscalls or ()
                    for j, row in enumerate(rows):
                        if row.name == worst.name:
                            evidence.append(f"/samples/{i}/syscalls/{j}/errors")
        out.append(_finding(
            "Many syscalls fail", "info", evidence,
            f"{tot.errors} of {tot.calls} calls ({100 * tot.errors / tot.calls:.0f}%) "
            f"returned an error.{culprit} Some errors, such as EAGAIN on a "
            "non-blocking socket, are part of normal polling.",
            ["Non-blocking polling (EAGAIN)", "Missing files or bad arguments"],
            "Record the per-syscall breakdown, or compare with strace -c, to see "
            "which calls fail and with which error."))

    sched = tot.scheduler
    if sched and sched.cpu_ns is not None:
        busy = sched.cpu_ns + sched.blocked_ns + sched.runnable_ns
        if busy and sched.runnable_ns / busy > CONTENTION_SHARE:
            idx = _top_samples(win, lambda s: s.scheduler.runnable_ns)
            out.append(_finding(
                "Threads often wait for a CPU", "warning",
                [f"/samples/{i}/scheduler/runnable_ns" for i in idx],
                f"Runnable time was {fmt_ns(sched.runnable_ns)}, "
                f"{100 * sched.runnable_ns / busy:.0f}% of running, blocked and "
                "runnable time combined.",
                ["Other processes competing for CPU", "More threads than CPUs",
                 "Restricted CPU affinity"],
                "Repeat on an idle machine or with pinned CPUs and compare runnable time."))
    return out


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def _summary(win: Window, slow: list[Event]) -> str:
    rec = win.recording
    tot = totals(win)
    if slow:
        threshold = (rec.metadata or {}).get("threshold_ns", 0)
        n = len(win.events)
        head = (f"{n} call{'s' if n != 1 else ''} took at least {fmt_ns(threshold)}."
                if threshold else f"{n} call(s) were recorded individually.")
        top = slow[0]
        if top.phases:
            parts = {"running": top.phases.running_ns, "blocked": top.phases.blocked_ns,
                     "runnable": top.phases.runnable_ns, "unknown": top.phases.unknown_ns}
            phase = max(parts, key=parts.get)
            return (f"{head} The slowest, {top.syscall} at {fmt_ns(top.duration_ns)}, "
                    f"was mostly {phase}.")
        return f"{head} The slowest was {top.syscall} at {fmt_ns(top.duration_ns)}."
    if tot.calls == 0:
        return "No completed syscalls in the selected window."
    rate = f" ({tot.calls_per_s:,.0f}/s)" if tot.calls_per_s is not None else ""
    return f"{tot.calls} calls{rate}; {tail(win, 0.99, tot)}."


def analyze(rec: Recording, win: Window | None = None) -> dict[str, Any]:
    """Build an analysis object (source "local") for a window of a recording."""
    win = win or window(rec)
    slow = slowest(win, MAX_EVENT_FINDINGS)
    findings = [_event_finding(rec, e) for e in slow]
    findings += _quality_findings(win)
    findings += _behaviour_findings(win)
    # Stable sort: severity first, rule order within a severity.
    findings.sort(key=lambda f: SEVERITY_ORDER[f["severity"]])

    tot = totals(win)
    limitations = list(rec.issues)
    if tot.calls < MIN_CALLS:
        limitations.append(f"Only {tot.calls} calls observed; rates and shares are not reported.")
    if any(e.phases for e in slow):
        limitations.append("Phase totals do not show the order of state transitions.")
    if win.events and not events_lossless(rec):
        limitations.append("Some slow calls may be missing from the event stream.")
    if len(win.events) > MAX_EVENT_FINDINGS:
        limitations.append(f"Only the {MAX_EVENT_FINDINGS} slowest of "
                           f"{len(win.events)} recorded calls are explained.")
    if len(win.samples) != len(rec.samples):
        limitations.append(f"Window covers samples {win.first}-{win.stop - 1} "
                           f"of {len(rec.samples)}.")

    return {
        "schema_version": 1,
        "run_id": rec.run_id,
        "source": "local",
        "summary": _summary(win, slow),
        "findings": findings,
        "limitations": limitations,
    }


# --------------------------------------------------------------------------
# Helpers for interfaces
# --------------------------------------------------------------------------


def explain_event(rec: Recording, event: Event) -> dict[str, Any]:
    """The finding for one recorded call, as analyze() would report it."""
    return _event_finding(rec, event)


def logical_document(rec: Recording) -> dict[str, Any]:
    """The object evidence pointers refer to: metadata, samples, events."""
    return {k: rec.raw[k] for k in ("metadata", "samples", "events") if k in rec.raw}


def resolve_evidence(rec: Recording, pointer: str) -> Any:
    """Value behind an evidence pointer. Raises if the pointer is dangling."""
    return resolve_pointer(logical_document(rec), pointer)
