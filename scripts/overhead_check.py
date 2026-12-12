"""Measure what the observer costs the process it watches, and everyone else.

    python3 scripts/overhead_check.py            # prompts for sudo
    python3 scripts/overhead_check.py --rounds 7

`probe loop N OUT` makes N empty syscalls (getpid) and times them with the
vDSO clock, so the timing itself adds no syscalls. Configurations run
interleaved (A B C D E A B C D E ...), so drift in machine state hits all
of them alike:

  none        no observer (baseline)
  basic       observer on the probe, basic mode (the TODO 1-6 programs)
  full        observer on the probe, full mode, threshold 100 us as in the
              campaign: per-syscall detail, scheduler and page fault hooks
  full-every  full mode with threshold 0: every call also goes through the
              ring buffer as an event (the cost of slow-call events)
  full-other  observer in full mode on a different, idle process: what the
              system-wide scheduler and fault hooks cost a process that is
              not observed

Overhead per call = median(config) - median(none). Observer output goes to
/dev/null (--output), so terminal or disk speed is not part of the result.
Writes results/bonus/overhead.json (or --name).
"""

import argparse
import json
import os
import platform
import select
import signal
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_workload import source_revision  # noqa: E402
from scripts.sched_check import CHECK_RESULTS, OBSERVER, PROBE, ROOT, start_stopped  # noqa: E402

CALLS = 3_000_000
THRESHOLD_NS = 100_000
CONFIGS = ("none", "basic", "full", "full-every", "full-other")


def attach(sudo, pid, threshold):
    command = [*sudo, str(OBSERVER), str(pid), "--wait-exec", "--output", "/dev/null"]
    if threshold is not None:
        command += ["--threshold-ns", str(threshold)]
    observer = subprocess.Popen(command, stdout=subprocess.PIPE, bufsize=0)
    if not select.select([observer.stdout], [], [], 15)[0] or \
            observer.stdout.readline() != b"READY\n":
        observer.kill()
        observer.wait()
        raise RuntimeError("observer failed to confirm attachment")
    return observer


def run_once(config, sudo, work):
    out = work / f"{config}.json"
    out.unlink(missing_ok=True)
    probe = start_stopped([str(PROBE), "loop", str(CALLS), str(out)])
    observer = other = None
    try:
        if config in ("basic", "full", "full-every"):
            threshold = {"basic": None, "full": THRESHOLD_NS, "full-every": 0}[config]
            observer = attach(sudo, probe.pid, threshold)
        elif config == "full-other":
            other = start_stopped(["sleep", "120"])
            observer = attach(sudo, other.pid, THRESHOLD_NS)
            other.send_signal(signal.SIGCONT)
        probe.send_signal(signal.SIGCONT)
        if probe.wait(timeout=120) != 0:
            raise RuntimeError(f"probe failed under {config}")
        result = json.loads(out.read_text())
    finally:
        for proc in (probe, other):
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
        if observer:
            try:
                status = observer.wait(timeout=10)
            except subprocess.TimeoutExpired:
                observer.kill()
                status = observer.wait()
            if status != 0:
                raise RuntimeError(f"observer exited {status} under {config}")
    return result["ns"] / result["calls"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--name", default="overhead.json",
                        help="file name under results/bonus/ (default overhead.json)")
    args = parser.parse_args()
    rounds = args.rounds
    if rounds < 1:
        parser.error("--rounds must be positive")
    subprocess.run(["bazel", "build", "//observer:observer", "//schedprobe:probe"],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    sudo = []
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        sudo = ["sudo", "-n"]
    samples = {c: [] for c in CONFIGS}
    with tempfile.TemporaryDirectory() as tmp:
        for r in range(rounds):
            for config in CONFIGS:
                samples[config].append(run_once(config, sudo, Path(tmp)))
            print(f"round {r + 1}/{rounds}: "
                  + "  ".join(f"{c} {samples[c][-1]:.1f}" for c in CONFIGS) + "  ns/call")
    base = statistics.median(samples["none"])
    print(f"\n{'config':<12}{'median ns/call':>16}{'min..max':>18}"
          f"{'added ns/call':>15}{'slowdown':>10}")
    summary = {}
    for c in CONFIGS:
        med = statistics.median(samples[c])
        summary[c] = {
            "median_ns_per_call": round(med, 1),
            "added_ns_per_call": round(med - base, 1),
            "slowdown": round(med / base, 3),
            "runs_ns_per_call": [round(x, 1) for x in samples[c]],
        }
        print(f"{c:<12}{med:>16.1f}{min(samples[c]):>9.1f}..{max(samples[c]):<8.1f}"
              f"{med - base:>15.1f}{med / base:>9.2f}x")
    report = {
        "calls_per_run": CALLS, "rounds": rounds, "threshold_ns": THRESHOLD_NS,
        "environment": platform.node(), "kernel": platform.release(),
        "revision": source_revision(),
        "configs": summary,
    }
    path = CHECK_RESULTS / "bonus" / args.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nwritten {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
