"""Check that all 18 grading files exist, are consistent and are fresh.

    python3 -B scripts/campaign_check.py

For each file: samples, calls, histogram, and the newest recording with the
same label (status, mode, revision, environment). Fails on a missing file, a
histogram mismatch, or a grading file that differs from its newest recording.
"""

from itertools import product
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.run_workload import GRADING_FIELDS  # noqa: E402

RESULTS = ROOT / "results"


def newest_recording(label):
    found = [p for p in (RESULTS / "recordings").glob(f"{label}-*")
             if p.name[len(label) + 1:].isalnum() and (p / "metadata.json").is_file()]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


def main():
    problems = []
    print(f"{'run':38} {'samples':>7} {'calls':>9} {'errors':>7}  status    revision")
    for workload, ipc, role in product(("market-data", "cpu-intensive", "io-intensive"),
                                       ("shm", "unix", "net"), ("producer", "consumer")):
        label = f"{workload}-{ipc}-{role}"
        path = RESULTS / f"{label}.json"
        if not path.is_file() or not path.stat().st_size:
            problems.append(f"{label}: missing or empty")
            continue
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        calls = sum(r["syscall_count"] for r in rows)
        errors = sum(r["syscall_errors"] for r in rows)
        if calls != sum(sum(r["syscall_duration_histogram"]) for r in rows):
            problems.append(f"{label}: histogram does not add up to syscall_count")
        recording = newest_recording(label)
        status = revision = "-"
        if recording is None:
            problems.append(f"{label}: no recording directory")
        else:
            meta = json.loads((recording / "metadata.json").read_text())
            status, revision = meta.get("status", "-"), meta.get("revision", "-")[:12]
            samples = [json.loads(line) for line in
                       (recording / "samples.jsonl").read_text().splitlines()]
            projected = [{k: s.get(k) for k in rows[0]} for s in samples]
            if status != "complete":
                problems.append(f"{label}: newest recording status {status}")
            if projected != rows:
                problems.append(f"{label}: grading file is not the newest recording "
                                f"({recording.name})")
            if list(rows[0]) != list(GRADING_FIELDS):
                problems.append(f"{label}: unexpected grading fields")
        print(f"{label:38} {len(rows):7} {calls:9} {errors:7}  {status:9} {revision}")
    for p in problems:
        print("PROBLEM:", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
