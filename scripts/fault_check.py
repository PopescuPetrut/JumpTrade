"""Verify page fault counting and the observer's CLI options on a live kernel.

    python3 scripts/fault_check.py          # prompts for sudo

faults   Records `probe faults DIR` in full mode. The probe touches 20000
         anonymous pages (minor faults), reads 1000 pages of an evicted file
         with readahead off (major faults), then read()s into 256 untouched
         pages (faults inside a syscall). The observer's counts must show
         each phase, and match the probe's own getrusage() counters up to
         the few faults the launcher shell takes before exec.
options  Attaches to a sleeping process with --interval-ms 250
         --duration-s 2 --output FILE: exactly 8 samples in FILE, nothing
         on stdout, exit 0 after about 2 s.

Recordings go to results/checks/, away from the graded results.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.sched_check import CHECK_RESULTS, OBSERVER, ROOT, load, record  # noqa: E402

ANON, FILE, BUFFER = 20000, 1000, 256
SHELL_SLACK = 500  # minor faults of /bin/sh before it execs the probe


def check_faults(sudo):
    work = Path(tempfile.mkdtemp(prefix="faults-", dir=CHECK_RESULTS / "checks"))
    recording = record("faults", sudo, [str(work)])
    print(f"  recording: {recording.relative_to(ROOT)}")
    valid = subprocess.run([sys.executable, "-B", str(ROOT / "docs/validate.py"), "--strict",
                            str(recording)], capture_output=True, text=True)
    print("  validator:", (valid.stdout or valid.stderr).strip())
    problems = [] if valid.returncode == 0 else ["validator failed"]
    samples, _ = load(recording)
    if not all("page_faults" in s for s in samples):
        return problems + ["samples without page_faults (fault hooks unavailable?)"]
    for s in samples:
        f = s["page_faults"]
        print(f"  t={s['start_ns'] / 1e9:5.2f}s calls {s['syscall_count']:4}  minor {f['minor']:6}"
              f"  major {f['major']:5}  in_syscall {f['in_syscall']:4}"
              f"  hist_us {f['duration_histogram_us']}  untimed {f['untimed']}")
    total = {k: sum(s["page_faults"][k] for s in samples) for k in ("minor", "major", "in_syscall")}
    rusage = json.loads((work / "rusage.json").read_text())
    print(f"  observer minor {total['minor']} major {total['major']}"
          f" | probe getrusage minflt {rusage['minflt']} majflt {rusage['majflt']}")
    by_minor = max(samples, key=lambda s: s["page_faults"]["minor"])
    by_major = max(samples, key=lambda s: s["page_faults"]["major"])
    if by_minor["page_faults"]["minor"] < ANON:
        problems.append(f"no sample with >= {ANON} minor faults")
    if by_major["page_faults"]["major"] < FILE:
        problems.append(f"no sample with >= {FILE} major faults")
    if by_minor is by_major:
        problems.append("anonymous and file phases landed in the same sample")
    if total["in_syscall"] < BUFFER:
        problems.append(f"in_syscall {total['in_syscall']} < {BUFFER}")
    gap = rusage["minflt"] - total["minor"]
    if not 0 <= gap <= SHELL_SLACK:
        problems.append(f"minor differs from getrusage by {gap} (allowed 0..{SHELL_SLACK})")
    if not 0 <= rusage["majflt"] - total["major"] <= 5:
        problems.append("major differs from getrusage")
    for name in ("rusage.json",):
        (work / name).unlink(missing_ok=True)
    work.rmdir()
    return problems


def check_options(sudo):
    out = CHECK_RESULTS / "checks" / f"options-{os.getpid()}.jsonl"
    target = subprocess.Popen(["sleep", "4"])
    try:
        began = time.monotonic()
        run = subprocess.run([*sudo, str(OBSERVER), str(target.pid), "--interval-ms", "250",
                              "--duration-s", "2", "--output", str(out)],
                             capture_output=True, text=True, timeout=10)
        took = time.monotonic() - began
    finally:
        target.kill()
        target.wait()
    rows = [json.loads(x) for x in out.read_text().splitlines()] if out.exists() else []
    print(f"  exit {run.returncode} after {took:.2f} s, {len(rows)} samples in {out.name},"
          f" stdout {len(run.stdout)} bytes")
    problems = []
    if run.returncode != 0:
        problems.append(f"exit {run.returncode}: {run.stderr.strip()}")
    if len(rows) != 8:
        problems.append(f"{len(rows)} samples, expected 8")
    if run.stdout:
        problems.append("samples leaked to stdout")
    if not 1.9 <= took <= 3.0:
        problems.append(f"ran {took:.2f} s, expected about 2")
    if rows and any(r["pid"] != target.pid for r in rows):
        problems.append("wrong pid in samples")
    out.unlink(missing_ok=True)
    return problems


def main():
    subprocess.run(["bazel", "build", "//observer:observer", "//schedprobe:probe"],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    (CHECK_RESULTS / "checks").mkdir(parents=True, exist_ok=True)
    sudo = []
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        sudo = ["sudo", "-n"]
    failed = False
    for name, check in (("faults", check_faults), ("options", check_options)):
        print(f"\n== {name} ==")
        problems = check(sudo)
        for p in problems:
            print(f"  FAIL: {p}")
        print("  PASS" if not problems else "  FAILED")
        failed |= bool(problems)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
