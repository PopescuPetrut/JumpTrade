"""Verify scheduler phases on a live kernel with a target of known behaviour.

    python3 scripts/sched_check.py            # both cases, prompts for sudo
    python3 scripts/sched_check.py blocked

Launches schedprobe/probe through the same stopped-target protocol as
run.sh, records it in full mode, validates the recording and checks that
the phases say what the probe did:

  blocked   a 2.5 s sleep is >= 95% blocked, spans two sample boundaries,
            and a later 2.2 s compute loop shows as CPU time (no syscalls)
  runnable  1 ms sleeps on a CPU shared with three busy processes spend a
            large share runnable, and interval runnable time is non-zero

Recordings go to results/checks/, away from the graded results.
"""

import json
import os
import platform
import select
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_workload import ROOT, save_stream, stream_rows, write_metadata  # noqa: E402

PROBE = ROOT / "bazel-bin/schedprobe/probe"
OBSERVER = ROOT / "bazel-bin/observer/observer"
THRESHOLD_NS = 1_000_000  # 1 ms: the probe's interesting calls are longer


def start_stopped(argv):
    child = subprocess.Popen(["/bin/sh", "-c", 'kill -STOP $$; exec "$@"', "launcher", *argv],
                             stdout=subprocess.DEVNULL)
    _, status = os.waitpid(child.pid, os.WUNTRACED)
    if not os.WIFSTOPPED(status):
        raise RuntimeError("probe exited before synchronization")
    return child


def record(mode, sudo, args=(), argv=None, timeout=60):
    run_id = f"{mode}-check-{uuid.uuid4().hex[:8]}"
    recording = ROOT / "results" / "checks" / run_id
    recording.mkdir(parents=True)
    probe = start_stopped(argv or [str(PROBE), mode, *args])
    meta = dict(
        schema_version=1, run_id=run_id, workload=f"{mode}-probe", ipc="none", role="other",
        pid=probe.pid, revision=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        environment=platform.node(), kernel=platform.release(), mode="full",
        capture="launch", status="recording", exec_seen=False, exit_seen=False,
        threshold_ns=THRESHOLD_NS, notes=[f"scripts/{Path(sys.argv[0]).name} {mode}"],
    )
    write_metadata(recording, meta)
    command = [*sudo, str(OBSERVER), str(probe.pid), "--wait-exec",
               "--threshold-ns", str(THRESHOLD_NS)]
    observer = subprocess.Popen(command, stdout=subprocess.PIPE, bufsize=0)
    try:
        pipe = observer.stdout
        if not select.select([pipe], [], [], 15)[0] or pipe.readline() != b"READY\n":
            raise RuntimeError("observer failed to confirm attachment (see stderr above)")
        probe.send_signal(signal.SIGCONT)
        duration = save_stream(stream_rows(pipe, {"probe": probe}, time.monotonic() + timeout),
                               meta, recording)
        if observer.wait(timeout=5) != 0 or probe.wait(timeout=5) != 0:
            raise RuntimeError("observer or probe failed")
        meta.update(exit_seen=True, duration_ns=duration, status="complete")
    except BaseException as error:
        meta.update(status="failed", notes=[str(error) or "interrupted"])
        raise
    finally:
        for proc in (probe, observer):
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        write_metadata(recording, meta)
        (recording / "grading.tmp").unlink(missing_ok=True)
    return recording


def load(recording):
    read = lambda name: [json.loads(x) for x in (recording / name).read_text().splitlines()]  # noqa: E731
    return read("samples.jsonl"), read("events.jsonl")


def share(event, phase):
    return event["phases"][f"{phase}_ns"] / event["duration_ns"]


def check_blocked(samples, events):
    problems = []
    sleeps = [e for e in events if "sleep" in e["syscall"] and e["duration_ns"] >= 2_400_000_000]
    if len(sleeps) != 1:
        return [f"expected one >= 2.4 s sleep event, found {len(sleeps)}"]
    (sleep,) = sleeps
    if "phases" not in sleep:
        return ["the 2.5 s sleep has no phases"]
    print(f"  {sleep['syscall']} {sleep['duration_ns'] / 1e9:.3f} s: "
          + ", ".join(f"{k[:-3]} {v / 1e6:.3f} ms" for k, v in sleep["phases"].items())
          + f", switch-outs {sleep['context_switches']}")
    if share(sleep, "blocked") < 0.95:
        problems.append(f"blocked share {share(sleep, 'blocked'):.1%} < 95%")
    end = sleep["start_ns"] + sleep["duration_ns"]
    crossed = sum(1 for s in samples if sleep["start_ns"] < s["start_ns"] < end)
    if crossed < 2:
        problems.append(f"sleep crossed {crossed} sample boundaries, expected 2")
    busy = [s["scheduler"]["cpu_percent"] for s in samples
            if "scheduler" in s and s["start_ns"] >= end and s["elapsed_ns"] >= 500_000_000]
    print(f"  cpu_percent in compute samples: {busy}")
    if not busy or max(busy) < 80:
        problems.append("no compute sample reached 80% CPU")
    return problems


def check_runnable(samples, events):
    sleeps = [e for e in events if "sleep" in e["syscall"] and "phases" in e]
    if len(sleeps) < 20:
        return [f"only {len(sleeps)} short sleeps with phases (need >= 20)"]
    total = sum(e["duration_ns"] for e in sleeps)
    phases = {p: sum(e["phases"][f"{p}_ns"] for e in sleeps)
              for p in ("running", "blocked", "runnable", "unknown")}
    print(f"  {len(sleeps)} sleeps, {total / 1e6:.1f} ms total: "
          + ", ".join(f"{p} {v / total:.1%}" for p, v in phases.items()))
    interval_runnable = sum(s["scheduler"]["runnable_ns"] for s in samples if "scheduler" in s)
    print(f"  interval runnable time: {interval_runnable / 1e6:.1f} ms")
    problems = []
    if phases["runnable"] / total < 0.3:
        problems.append(f"runnable share {phases['runnable'] / total:.1%} < 30%")
    if interval_runnable == 0:
        problems.append("no runnable time in interval totals")
    return problems


def main():
    modes = sys.argv[1:] or ["blocked", "runnable"]
    subprocess.run(["bazel", "build", "//observer:observer", "//schedprobe:probe"],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    sudo = []
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        sudo = ["sudo", "-n"]
    failed = False
    for mode in modes:
        print(f"\n== {mode} ==")
        recording = record(mode, sudo)
        print(f"  recording: {recording.relative_to(ROOT)}")
        valid = subprocess.run([sys.executable, "-B", str(ROOT / "docs/validate.py"),
                                str(recording)], capture_output=True, text=True)
        print("  validator:", (valid.stdout or valid.stderr).strip())
        samples, events = load(recording)
        with_sched = sum("scheduler" in s for s in samples)
        print(f"  samples {len(samples)} (with scheduler {with_sched}), events {len(events)}"
              f" (with phases {sum('phases' in e for e in events)})")
        problems = [] if valid.returncode == 0 else ["validator failed"]
        problems += (check_blocked if mode == "blocked" else check_runnable)(samples, events)
        for p in problems:
            print(f"  FAIL: {p}")
        print("  PASS" if not problems else "  FAILED")
        failed |= bool(problems)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
