"""Check saved PULSE v1 recordings. Defaults to the synthetic UI fixtures."""

import argparse
import json
import math
import sys
from bisect import bisect_left, bisect_right
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError
from jsonpointer import resolve_pointer, JsonPointerException


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from pulse.core.quality import (  # noqa: E402
    BUCKET_LIMITS_NS as BUCKET_LIMITS, event_boundary_mismatches, scheduler_mismatches,
)

SCHEMA = json.loads((ROOT / "pulse-v1.schema.json").read_text(encoding="utf-8"))
Draft202012Validator.check_schema(SCHEMA)


def check(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=None)
def validator(kind):
    return Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": f"#/$defs/{kind}"})


def invalid_number(value):
    raise ValueError(f"invalid JSON number {value}")


def parse(text, kind):
    value = json.loads(text, parse_constant=invalid_number)
    validator(kind).validate(value)
    return value


def lines(path, kind):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            check(line.endswith("\n"), f"{path}:{number} missing newline")
            try:
                yield parse(line, kind)
            except (ValueError, ValidationError) as error:
                raise ValueError(f"{path}:{number} {error}") from error


def check_histogram(sample):
    count = sample["syscall_count"]
    check(sum(sample["syscall_duration_histogram"]) == count, "histogram count")
    check(sample["syscall_errors"] <= count, "too many errors")


def check_events(meta, events, histogram):
    threshold = meta["threshold_ns"]
    eligible = meta["eligible_events"]
    losses = meta["dropped_events"]
    check(len(events) + losses == eligible, "event count differs from collector totals")
    check(len({e["id"] for e in events}) == len(events), "duplicate event ID")
    # A threshold inside a bucket may select any subset of that bucket.
    first_full = bisect_left((0,) + BUCKET_LIMITS, threshold)
    first_possible = bisect_right(BUCKET_LIMITS, threshold)
    check(sum(histogram[first_full:]) <= eligible <= sum(histogram[first_possible:]),
          "threshold count outside histogram")
    remaining = histogram.copy()
    for event in events:
        duration = event["duration_ns"]
        check(duration >= threshold, "event below capture threshold")
        check(event["start_ns"] + duration <= meta["duration_ns"], "event beyond recording")
        index = bisect_right(BUCKET_LIMITS, duration)
        remaining[index] -= 1
        check(remaining[index] >= 0, "event outside histogram")
        if "phases" in event:
            keys = ("running_ns", "blocked_ns", "runnable_ns", "unknown_ns")
            check(sum(event["phases"][key] for key in keys) == duration, "phase total")


def validate(directory, *, strict=False, quiet=False):
    meta = parse((directory / "metadata.json").read_text(encoding="utf-8"), "metadata")
    samples = list(lines(directory / "samples.jsonl", "sample"))
    check(meta["status"] in ("complete", "partial"), "expected a finalized recording")
    check(samples, "no samples")
    event_path = directory / "events.jsonl"
    enabled = "threshold_ns" in meta
    check(enabled == event_path.exists(), "event file and threshold must agree")
    events = list(lines(event_path, "event")) if enabled else []
    for row in samples + events:
        check(row["run_id"] == meta["run_id"] and row["pid"] == meta["pid"],
              "run or process mismatch")

    end = calls = 0
    histogram = [0] * 5
    previous_cpu = 0
    last_cpu = 0
    for sample in samples:
        check(sample["start_ns"] == end, "gap or overlap in samples")
        end += sample["elapsed_ns"]
        count = sample["syscall_count"]
        calls += count
        check_histogram(sample)
        for i, value in enumerate(sample["syscall_duration_histogram"]):
            histogram[i] += value
        if "scheduler" in sample:
            sched = sample["scheduler"]
            cpu = sched["cpu_time_ns"]
            check(cpu >= last_cpu, "CPU time decreased")
            if previous_cpu is not None:
                percent = 100 * (cpu - previous_cpu) / sample["elapsed_ns"]
                check(math.isclose(sched["cpu_percent"], percent, abs_tol=0.01),
                      "CPU percent differs from CPU delta")
            last_cpu = previous_cpu = cpu
        else:
            previous_cpu = None
        if "page_faults" in sample:
            faults = sample["page_faults"]
            check(faults["total"] == faults["minor"] + faults["major"], "fault total")
            check(sum(faults["duration_histogram_us"]) + faults["untimed"] == faults["total"],
                  "fault histogram count")
            check(faults["in_syscall"] <= faults["total"], "faults in syscalls")
        if "duration_bins" in sample:
            check(sum(sample["duration_bins"].values()) == count, "fine histogram count")
        if "syscalls" in sample:
            rows = sample["syscalls"]
            check(len({row["name"] for row in rows}) == len(rows), "duplicate syscall")
            check(sum(row["count"] for row in rows) == count, "syscall breakdown")
            check(sum(row["errors"] for row in rows) == sample["syscall_errors"],
                  "error breakdown")
            for row in rows:
                check(row["errors"] <= row["count"], "syscall error count")
                check(row["max_ns"] <= row["total_ns"] <= row["count"] * row["max_ns"],
                      "inconsistent syscall durations")
    check(end == meta.get("duration_ns"), "sample coverage differs from duration")
    if enabled:
        check_events(meta, events, histogram)

    issues = []
    bad = scheduler_mismatches(meta, samples)
    if bad:
        issues.append(f"scheduler time differs from elapsed in {len(bad)} samples {bad}")
    boundaries = event_boundary_mismatches(meta, samples, events)
    if boundaries:
        issues.append(f"event histogram mismatch at sample ends {sorted(boundaries)}")
    if issues:
        message = f"{directory}: " + ", ".join(issues)
        if strict:
            raise ValueError(message)
        print(f"WARNING: {message}", file=sys.stderr)

    recording = {"metadata": meta, "samples": samples, "events": events}
    for name, source in (("analysis.json", "local"), ("ai-analysis.json", "ai")):
        path = directory / name
        if not path.exists():
            continue
        report = parse(path.read_text(encoding="utf-8"), "analysis")
        check(report["run_id"] == meta["run_id"] and report["source"] == source,
              "analysis identity mismatch")
        for finding in report["findings"]:
            for pointer in finding["evidence"]:
                resolve_pointer(recording, pointer)
    if not quiet:
        print(f"{directory}: OK (calls={calls}, detailed events={len(events)})")
    return recording


def validate_grading(path):
    samples = list(lines(path, "grading_sample"))
    check(samples, "empty grading file")
    for sample in samples:
        check(sample["pid"] == samples[0]["pid"], "mixed PIDs in grading file")
        check_histogram(sample)
    print(f"{path}: OK (samples={len(samples)}, lifetime coverage unknown)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true",
                        help="fail on inconsistent scheduler or event windows")
    parser.add_argument("paths", type=Path, nargs="*")
    args = parser.parse_args()
    fixtures = ROOT / "fixtures"
    try:
        if args.paths:
            for path in args.paths:
                if path.is_file():
                    validate_grading(path)
                else:
                    validate(path, strict=args.strict)
        else:
            for name in ("blocked", "runnable"):
                validate(fixtures / name, strict=args.strict)
            parse((fixtures / "comparison.json").read_text(encoding="utf-8"), "comparison")
            print("comparison: OK")
    except (ValueError, OSError, ValidationError, JsonPointerException) as error:
        sys.exit(f"Invalid recording: {error}")
