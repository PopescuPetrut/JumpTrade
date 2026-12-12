"""Collector wire protocol shared by the standalone and paired launchers."""

import json
import os
import select
import time
from contextlib import nullcontext

GRADING_FIELDS = ("timestamp", "pid", "syscall_count", "syscall_errors",
                  "unmatched_exits", "start_failures", "syscall_duration_histogram")


def capture_results(root):
    """Keep the original results beside the ZIP's checksum manifest intact."""
    return root / ("run-results" if (root / "results.sha256").is_file() else "results")


def write_metadata(directory, metadata):
    pending = directory / "metadata.tmp"
    pending.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    pending.replace(directory / "metadata.json")


def check_children(children):
    for role, child in children.items():
        if child.poll() not in (0, None):
            raise RuntimeError(f"{role} exited with status {child.returncode}")


def stream_rows(pipe, children, deadline):
    """Read in chunks so a burst of events doesn't require one read per byte."""
    pending = b""
    while True:
        check_children(children)
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("workload timed out")
        if not select.select([pipe], [], [], 0.25)[0]:
            continue
        chunk = os.read(pipe.fileno(), 65536)
        if not chunk:
            if pending:
                raise RuntimeError("truncated observer record")
            return
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            yield json.loads(line)


def save_stream(rows, metadata, recording, *, write_grade=True):
    """Keep the seven grading fields separate from optional replay detail."""
    detailed = "threshold_ns" in metadata
    identity = {"schema_version": 1, "run_id": metadata["run_id"]}
    duration = event_count = omitted = no_scheduler = calls = last_event_end = 0
    ended = False
    with (
        (recording / "samples.jsonl").open("w", encoding="utf-8") as samples,
        (recording / "grading.tmp").open("w", encoding="utf-8") if write_grade
        else nullcontext() as grading,
        (recording / "events.jsonl").open("w", encoding="utf-8") if detailed
        else nullcontext() as events,
    ):
        for row in rows:
            if ended:
                raise RuntimeError("data after event stream ended")
            if detailed and row.get("event") == "stream_end":
                ended = True
                metadata.update(eligible_events=row["eligible_events"],
                                dropped_events=row["dropped_events"])
                if event_count + row["dropped_events"] != row["eligible_events"]:
                    raise RuntimeError("event count differs from collector totals")
                if row["eligible_events"] > calls or (
                    metadata["threshold_ns"] == 0 and row["eligible_events"] != calls
                ):
                    raise RuntimeError("event count inconsistent with matched calls")
                if last_event_end > duration:
                    raise RuntimeError("event exceeds the recorded lifetime")
                continue
            if row["pid"] != metadata["pid"]:
                raise RuntimeError("observer returned a different target PID")
            if "event" in row:
                if not detailed or row["event"] != "slow_syscall":
                    raise RuntimeError("unexpected event type")
                if (row["duration_ns"] < metadata["threshold_ns"]
                        or row["id"] != event_count + 1):
                    raise RuntimeError("invalid slow syscall event")
                last_event_end = max(last_event_end, row["start_ns"] + row["duration_ns"])
                print(json.dumps(row | identity), file=events)
                event_count += 1
                continue
            if row["start_ns"] != duration or row["elapsed_ns"] <= 0:
                raise RuntimeError("non-contiguous sample")
            if sum(row["syscall_duration_histogram"]) != row["syscall_count"]:
                raise RuntimeError("inconsistent syscall histogram")
            duration += row["elapsed_ns"]
            calls += row["syscall_count"]
            if not metadata["exec_seen"]:
                metadata["exec_seen"] = True
                write_metadata(recording, metadata)
            if detailed:
                events.flush()
                if "duration_bins" not in row or "syscalls" not in row:
                    omitted += 1
                if "scheduler" not in row:
                    no_scheduler += 1
            print(json.dumps(row | identity), file=samples, flush=True)
            if grading is not None:
                print(json.dumps({key: row[key] for key in GRADING_FIELDS}), file=grading)
    if detailed and not ended:
        raise RuntimeError("missing final event counters")
    notes = []
    if omitted:
        notes.append(f"Partial optional breakdown in {omitted} sample(s).")
    if no_scheduler:
        notes.append(f"Scheduler totals unavailable in {no_scheduler} sample(s): "
                     "ambiguous, untracked or inconsistent thread state.")
    if notes:
        metadata.setdefault("notes", []).extend(notes)
    return duration
