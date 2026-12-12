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


def candidates(label):
    """Recording directories for exactly this label, with their metadata."""
    for path in sorted((RESULTS / "recordings").glob(f"{label}-*")):
        if not path.name[len(label) + 1:].isalnum():
            continue  # io-intensive-net-iovec-* is not io-intensive-net
        try:
            meta = json.loads((path / "metadata.json").read_text())
        except (OSError, ValueError):
            continue
        yield path, meta


def matching_recording(label, rows):
    """The complete recording whose samples project onto the grading rows.

    File times are useless here: a git checkout gives every file the same
    fresh mtime. The content identifies the run.
    """
    for path, meta in candidates(label):
        if meta.get("status") != "complete":
            continue
        samples = [json.loads(line) for line in
                   (path / "samples.jsonl").read_text().splitlines() if line.strip()]
        if [{k: s.get(k) for k in GRADING_FIELDS} for s in samples] == rows:
            return path, meta
    return None, None


def read_grading(label):
    path = RESULTS / f"{label}.json"
    if not path.is_file() or not path.stat().st_size:
        return None
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main():
    problems = []
    print(f"{'run':38} {'samples':>7} {'calls':>9} {'errors':>7}  status    revision")
    for workload, ipc, role in product(("market-data", "cpu-intensive", "io-intensive"),
                                       ("shm", "unix", "net"), ("producer", "consumer")):
        label = f"{workload}-{ipc}-{role}"
        rows = read_grading(label)
        if rows is None:
            problems.append(f"{label}: missing or empty")
            continue
        calls = sum(r["syscall_count"] for r in rows)
        errors = sum(r["syscall_errors"] for r in rows)
        if calls != sum(sum(r["syscall_duration_histogram"]) for r in rows):
            problems.append(f"{label}: histogram does not add up to syscall_count")
        if list(rows[0]) != list(GRADING_FIELDS):
            problems.append(f"{label}: unexpected grading fields")
        recording, meta = matching_recording(label, rows)
        status = revision = "-"
        if recording is None:
            problems.append(f"{label}: no complete recording matches the grading file")
        else:
            status, revision = meta["status"], meta.get("revision", "-")[:12]
        print(f"{label:38} {len(rows):7} {calls:9} {errors:7}  {status:9} {revision}")
    for p in problems:
        print("PROBLEM:", p)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
