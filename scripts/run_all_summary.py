"""Side-by-side table for ./run_all: the evaluator's fresh runs vs ours.

    python3 -B scripts/run_all_summary.py NEW_DIR REF_DIR LABEL...

Startup calls (loader, libc) can differ by a few between machines, so the
verdict looks at what the IPC mechanism must do per update:
  socket producer  100 sendto for 100 updates
  socket consumer  101 recvfrom (100 updates + EOF)
  shm              no per-update syscall: fewer calls than updates
and at the observer's own health counters and validator.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("timestamp", "pid", "syscall_count", "syscall_errors", "unmatched_exits",
          "start_failures", "syscall_duration_histogram")
UPDATES = 100


def load(results, label):
    """Grading rows and the complete recording they come from, or Nones."""
    path = results / f"{label}.json"
    if not path.is_file():
        return None, None
    rows = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    for rec in sorted((results / "recordings").glob(f"{label}-*")):
        if not rec.name[len(label) + 1:].isalnum():
            continue
        meta = json.loads((rec / "metadata.json").read_text())
        samples = [json.loads(x) for x in (rec / "samples.jsonl").read_text().splitlines()]
        if meta.get("status") == "complete" and \
                [{k: s[k] for k in FIELDS} for s in samples] == rows:
            return rows, rec
    return rows, None


def per_syscall(rec):
    counts = {}
    if rec is None:
        return counts
    for line in (rec / "samples.jsonl").read_text().splitlines():
        for row in json.loads(line).get("syscalls", []):
            counts[row["name"]] = counts.get(row["name"], 0) + row["count"]
    return counts


def expectation(label):
    if not label.startswith("market-data"):
        return None, "valid, no loss"
    if "-shm-" in label:
        return None, "0 per update"
    return ("sendto", "100 sendto") if label.endswith("producer") else ("recvfrom", "101 recvfrom")


def describe(rows, rec, key):
    if rows is None:
        return "missing", None
    calls = sum(r["syscall_count"] for r in rows)
    k = per_syscall(rec).get(key) if key else None
    return (f"{calls} calls" + (f", {k} {key}" if key else "")), (calls, k)


def schema_check_available():
    try:
        import jsonpointer  # noqa: F401
        import jsonschema  # noqa: F401
    except ImportError:
        return False
    return True


def main():
    schema = schema_check_available()
    new, ref, labels = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
    print(f"\n{'run':30} {'expected':14} {'yours':26} {'ours (submitted)':26} verdict")
    print("-" * 104)
    failed = 0
    for label in labels:
        key, expected = expectation(label)
        rows, rec = load(new, label)
        yours, (calls, k) = describe(rows, rec, key) if rows else ("missing", (None, None))
        ours, _ = describe(*load(ref, label), key)
        problems = []
        if rows is None or rec is None:
            problems.append("no complete run")
        else:
            health = sum(r["unmatched_exits"] + r["start_failures"] for r in rows)
            if health:
                problems.append(f"{health} unmatched/failed")
            if schema:
                valid = subprocess.run([sys.executable, "-B", str(ROOT / "docs/validate.py"),
                                        str(rec)], capture_output=True, text=True)
                if valid.returncode:
                    problems.append("validator")
            want = UPDATES if key == "sendto" else UPDATES + 1
            if key and k != want:
                problems.append(f"{k} {key}, want {want}")
            if not key and label.startswith("market-data") and calls >= UPDATES:
                problems.append("per-update syscalls in shm")
        verdict = "OK" if not problems else "CHECK: " + ", ".join(problems)
        failed += bool(problems)
        print(f"{label:30} {expected:14} {yours:26} {ours:26} {verdict}")
    print("-" * 104)
    print(f"{len(labels) - failed}/{len(labels)} OK. Startup calls may differ by a few between"
          " machines; the per-update counts may not.")
    if not schema:
        print("Schema validation skipped: python3-jsonschema / python3-jsonpointer not installed\n"
              "  (sudo apt install -y python3-jsonschema python3-jsonpointer). Other checks ran.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
