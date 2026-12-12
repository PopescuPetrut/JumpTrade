"""Print the measured tables for REPORT.md from the recordings behind results/*.json.

    python3 -B scripts/report_tables.py > results/report-tables.md

Every number in the report comes from here, so the tables can be
regenerated after a new campaign instead of being copied by hand.
"""

from collections import Counter, defaultdict
from itertools import product
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.campaign_check import matching_recording, read_grading  # noqa: E402

WORKLOADS = ("market-data", "cpu-intensive", "io-intensive")
IPCS = ("shm", "unix", "net")
ROLES = ("producer", "consumer")
BUCKETS = ("<10us", "10-100us", "100us-1ms", "1-10ms", ">=10ms")


def newest(label):
    """The recording behind results/<label>.json (see campaign_check)."""
    rows = read_grading(label)
    return matching_recording(label, rows) if rows else (None, None)


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def summarize(label):
    path, meta = newest(label)
    if path is None:
        return None
    samples = read_jsonl(path / "samples.jsonl")
    events = read_jsonl(path / "events.jsonl") if "threshold_ns" in meta else []
    hist = [sum(s["syscall_duration_histogram"][i] for s in samples) for i in range(5)]
    calls = Counter()
    time_ns = Counter()
    for s in samples:
        for sc in s.get("syscalls", []):
            calls[sc["name"]] += sc["count"]
            time_ns[sc["name"]] += sc["total_ns"]
    sched = [s["scheduler"] for s in samples if "scheduler" in s]
    complete = len(sched) == len(samples)
    phases = Counter()
    for e in events:
        for k, v in e.get("phases", {}).items():
            phases[k] += v
    return dict(
        label=label, run_id=meta["run_id"], meta=meta, samples=len(samples),
        duration_ns=meta.get("duration_ns", 0),
        calls=sum(s["syscall_count"] for s in samples),
        errors=sum(s["syscall_errors"] for s in samples),
        unmatched=sum(s["unmatched_exits"] for s in samples),
        start_failures=sum(s["start_failures"] for s in samples),
        hist=hist, by_name=calls, breakdown_calls=sum(calls.values()), time_by_name=time_ns,
        sched_samples=len(sched),
        cpu_ns=sched[-1]["cpu_time_ns"] if complete else None,
        blocked_ns=sum(x["blocked_ns"] for x in sched) if complete else None,
        runnable_ns=sum(x["runnable_ns"] for x in sched) if complete else None,
        switches=sum(x["context_switches"] for x in sched) if complete else None,
        migrations=(sum(x["migrations"] for x in sched)
                    if complete and all("migrations" in x for x in sched) else None),
        events=events, event_phases=phases,
    )


def ms(ns):
    return "-" if ns is None else f"{ns / 1e6:.1f}"


def pct(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "-"


def top(counter, n=4):
    return ", ".join(f"{name} {count}" for name, count in counter.most_common(n))


def main():
    runs = {}
    for w, i, r in product(WORKLOADS, IPCS, ROLES):
        runs[(w, i, r)] = summarize(f"{w}-{i}-{r}")
    for r in ROLES:
        runs[("io-intensive", "net-iovec", r)] = summarize(f"io-intensive-net-iovec-{r}")
    missing = [f"{w}-{i}-{r}" for (w, i, r), s in runs.items() if s is None]

    groups = defaultdict(list)
    by_workload = defaultdict(set)
    for run in runs.values():
        if run:
            meta = run["meta"]
            key = tuple(meta.get(k) for k in ("environment", "kernel", "revision",
                                               "mode", "threshold_ns"))
            groups[key].append(run)
            by_workload[meta["workload"]].add(key)
    print("### Recording sources\n")
    print("| workload or run | runs | host | kernel | revision | mode | threshold ns |")
    print("|---|---:|---|---|---|---|---:|")
    for (host, kernel, rev, mode, threshold), group in groups.items():
        labels = {}
        for run in group:
            workload = run["meta"]["workload"]
            labels[workload if len(by_workload[workload]) == 1 else run["label"]] = None
        short = rev[:12] + ("-dirty" if rev.endswith("-dirty") else "")
        print(f"| {', '.join(labels)} | {len(group)} | `{host}` | `{kernel}` | `{short}` | "
              f"{mode} | {threshold if threshold is not None else '-'} |")
    print()
    if missing:
        print("Missing runs: " + ", ".join(missing) + "\n")

    print("### Totals per run\n")
    print("| workload | ipc | role | lifetime ms | samples | calls | errors | "
          "most frequent syscalls |")
    print("|---|---|---|---:|---:|---:|---:|---|")
    for (w, i, r), s in runs.items():
        if s:
            print(f"| {w} | {i} | {r} | {ms(s['duration_ns'])} | {s['samples']} | "
                  f"{s['calls']} | {s['errors']} | {top(s['by_name'])} |")

    print("\nPer-syscall names can undercount when the optional breakdown is absent. "
          "The coverage table uses all matched calls as its denominator.\n")
    print("| run | calls | calls with a per-syscall breakdown |")
    print("|---|---:|---:|")
    for (w, i, r), s in runs.items():
        if s and s["breakdown_calls"] != s["calls"]:
            print(f"| {w} {i} {r} | {s['calls']} | {s['breakdown_calls']} "
                  f"({pct(s['breakdown_calls'], s['calls'])}) |")

    print("\n### Duration histogram (count, share of calls)\n")
    print("| run | " + " | ".join(BUCKETS) + " |")
    print("|---|" + "---:|" * 5)
    for (w, i, r), s in runs.items():
        if s:
            cells = [f"{c} ({pct(c, s['calls'])})" for c in s["hist"]]
            print(f"| {w} {i} {r} | " + " | ".join(cells) + " |")

    print("\n### Scheduler totals (whole lifetime)\n")
    print("| run | samples with scheduler | cpu ms | cpu % of lifetime | blocked ms | runnable ms | "
          "switch-outs | migrations |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for (w, i, r), s in runs.items():
        if not s:
            continue
        coverage = f"{s['sched_samples']}/{s['samples']}"
        if s["cpu_ns"] is None:
            print(f"| {w} {i} {r} | {coverage} | - | - | - | - | - | - |")
        else:
            migrations = s["migrations"] if s["migrations"] is not None else "-"
            print(f"| {w} {i} {r} | {coverage} | {ms(s['cpu_ns'])} | {pct(s['cpu_ns'], s['duration_ns'])} | "
                  f"{ms(s['blocked_ns'])} | {ms(s['runnable_ns'])} | {s['switches']} | "
                  f"{migrations} |")

    print("\n### Slowest call per run (from slow_syscall events)\n")
    print("| run | syscall | start ms | duration ms | running | blocked | runnable | unknown |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for (w, i, r), s in runs.items():
        if not s or not s["events"]:
            continue
        e = max(s["events"], key=lambda e: e["duration_ns"])
        p = e.get("phases")
        cells = ([ms(p[k]) for k in ("running_ns", "blocked_ns", "runnable_ns", "unknown_ns")]
                 if p else ["-"] * 4)
        print(f"| {w} {i} {r} | {e['syscall']} | {ms(e['start_ns'])} | {ms(e['duration_ns'])} | "
              + " | ".join(cells) + " |")

    print("\n### Where syscall time went (top 3 by total time)\n")
    print("| run | syscall: count, total ms |")
    print("|---|---|")
    for (w, i, r), s in runs.items():
        if s:
            cells = "; ".join(f"{n}: {s['by_name'][n]}, {ms(t)}"
                              for n, t in s["time_by_name"].most_common(3))
            print(f"| {w} {i} {r} | {cells} |")

    print("\n### Health\n")
    print("| run | run id | unmatched exits | start failures | eligible events | dropped |")
    print("|---|---|---:|---:|---:|---:|")
    for (w, i, r), s in runs.items():
        if s:
            m = s["meta"]
            print(f"| {w} {i} {r} | `{s['run_id']}` | {s['unmatched']} | {s['start_failures']} "
                  f"| {m.get('eligible_events', '-')} | {m.get('dropped_events', '-')} |")
    sys.exit(1 if missing else 0)


if __name__ == "__main__":
    main()
