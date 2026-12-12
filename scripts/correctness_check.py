"""Two correctness checks of the required observer, kept as evidence.

    python3 scripts/correctness_check.py            # both, prompts for sudo
    python3 scripts/correctness_check.py strace
    python3 scripts/correctness_check.py threads

strace   Records the market-data shm consumer with every call as an event
         (--threshold-ns 0), then runs the same binary under `strace -qq`
         and compares the two call sequences: name and errno, call by call.
         Output goes to results/bonus/strace/, never to the graded
         results/*.json files.
threads  TODO 4. `calib threads 90` starts 18,000 short threads, one at a
         time. Each one ends in exit(), a syscall that never returns, so
         without cleanup on thread exit its entry timestamp would stay in
         `syscall_start` (16,384 entries) and the map would fill up after
         16,384 threads: `start_failures` would then become non-zero. The
         same holds for the scheduler state (`sched_threads`, 16,384).
         Expect 0 start failures, 0 unmatched exits, 18,000 successful parent
         calls to clone/clone3, 18,001 getpid calls (including the launch
         banner) and scheduler totals in every sample. Output goes to
         results/bonus/threads/.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.compare_strace import recorded_calls, traced_calls  # noqa: E402
from scripts.run_workload import DELAY, capture, source_revision  # noqa: E402
from scripts.sched_check import CHECK_RESULTS, ROOT, load, record  # noqa: E402

OBSERVER = ROOT / "bazel-bin/observer/observer"
CALIB = ROOT / "bazel-bin/calibration/calib"
BONUS = CHECK_RESULTS / "bonus"
THREADS, MAP_ENTRIES = 18_000, 16_384


def validate(recording):
    run = subprocess.run([sys.executable, "-B", str(ROOT / "docs/validate.py"),
                          "--strict", str(recording)],
                         capture_output=True, text=True)
    print("  validator:", (run.stdout or run.stderr).strip())
    return [] if run.returncode == 0 else ["validator failed"]


def check_strace(sudo):
    out = BONUS / "strace"
    out.mkdir(parents=True, exist_ok=True)
    directory = ROOT / "market-data" / "shm"
    if Path("/dev/shm/shm-object-name").exists():
        return ["/dev/shm/shm-object-name exists: shm object in use or left over"]
    label = "market-data-shm-consumer"
    run_id = f"{label}-{uuid.uuid4().hex[:12]}"
    recording = out / run_id
    recording.mkdir()
    metadata = dict(
        schema_version=1, run_id=run_id, workload="market-data", ipc="shm", role="consumer",
        revision=source_revision(),
        environment=platform.node(), kernel=platform.release(), mode="full",
        capture="launch", status="recording", exec_seen=False, exit_seen=False,
        launch_delay_ns=int(DELAY * 1e9), threshold_ns=0,
        input_id="sha256-" + hashlib.sha256(
            (directory.parent / "updates.txt").read_bytes()).hexdigest(),
    )
    binaries = {name: ROOT / "bazel-bin/market-data" / f"md-shm-{name}"
                for name in ("producer", "consumer")}
    capture(binaries, directory, [*sudo, str(OBSERVER)], metadata, recording,
            out / "observer-grading.json")
    print(f"  recording: {recording.relative_to(ROOT)}"
          f" (events {metadata['eligible_events']}, dropped {metadata['dropped_events']})")
    problems = validate(recording)

    trace = out / "consumer.strace"
    subprocess.run([str(binaries["producer"])], cwd=directory, check=True,
                   stdout=subprocess.DEVNULL)
    subprocess.run(["strace", "-qq", "-o", str(trace), str(binaries["consumer"])],
                   cwd=directory, check=True, stdout=subprocess.DEVNULL)
    observed, traced = recorded_calls(recording), traced_calls(trace)
    lines = [f"{'#':>3}  {'observer (name, errno)':<28}{'strace (name, errno)':<28}"]
    mismatches = 0
    for i in range(max(len(observed), len(traced))):
        a = observed[i] if i < len(observed) else None
        b = traced[i] if i < len(traced) else None
        mismatches += a != b
        lines.append(f"{i + 1:>3}  {a!s:<28}{b!s:<28}{'' if a == b else 'DIFFERENT'}")
    lines.append(f"\n{len(observed)} observed, {len(traced)} traced, {mismatches} different")
    (out / "comparison.txt").write_text("\n".join(lines) + "\n")
    errors = [c for c in observed if c[1]]
    print(f"  observer {len(observed)} calls, strace {len(traced)} calls,"
          f" {mismatches} different; failed calls: {errors}")
    if mismatches or not observed:
        problems.append(f"{mismatches} calls differ (see {out / 'comparison.txt'})")
    return problems


def check_threads(sudo):
    recording = record("threads", sudo, argv=[str(CALIB), "threads", str(THREADS // 200)],
                       timeout=240)
    dest = BONUS / "threads" / recording.name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(recording, dest)
    return evaluate_threads(dest)


def evaluate_threads(dest):
    print(f"  recording: {dest.relative_to(ROOT)}")
    problems = validate(dest)
    samples, _ = load(dest)
    start_failures = sum(s["start_failures"] for s in samples)
    unmatched = sum(s["unmatched_exits"] for s in samples)
    getpid = sum(r["count"] for s in samples for r in s.get("syscalls", [])
                 if r["name"] == "getpid")
    parents = sum(r["count"] - r["errors"] for s in samples for r in s.get("syscalls", [])
                  if r["name"] in ("clone", "clone3"))
    without_sched = [i for i, s in enumerate(samples, 1) if "scheduler" not in s]
    detailed = sum("syscalls" in s for s in samples)
    print(f"  {len(samples)} samples, {sum(s['syscall_count'] for s in samples)} calls,"
          f" getpid {getpid}, successful clones {parents} (threads {THREADS},"
          f" map size {MAP_ENTRIES})")
    print(f"  start_failures {start_failures}, unmatched_exits {unmatched},"
          f" samples without scheduler totals {without_sched or 'none'}")
    print(f"  {detailed} samples with per-syscall breakdown")
    if THREADS <= MAP_ENTRIES:
        problems.append("not enough threads to overflow an uncleaned map")
    if start_failures:
        problems.append(f"{start_failures} start failures: entries leaked")
    if unmatched:
        problems.append(f"{unmatched} unmatched exits")
    if detailed != len(samples):
        problems.append("incomplete breakdown: cannot verify clone and getpid counts")
    if parents != THREADS:
        problems.append(f"successful parent clone calls {parents} != {THREADS}")
    expected = THREADS + 1  # calib prints its own PID once before the loop
    if getpid != expected:
        problems.append(f"getpid {getpid} != {expected}")
    if without_sched:
        problems.append(f"scheduler totals missing in samples {without_sched}")
    return problems


def main():
    checks = {"strace": check_strace, "threads": check_threads}
    names = sys.argv[1:] or list(checks)
    if any(n not in checks for n in names):
        sys.exit(f"usage: {sys.argv[0]} [{'|'.join(checks)}]...")
    subprocess.run(["bazel", "build", "//..."], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    (CHECK_RESULTS / "checks").mkdir(parents=True, exist_ok=True)
    sudo = []
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        sudo = ["sudo", "-n"]
    failed = False
    for name in names:
        print(f"\n== {name} ==")
        problems = checks[name](sudo)
        for p in problems:
            print(f"  FAIL: {p}")
        print("  PASS" if not problems else "  FAILED")
        failed |= bool(problems)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
