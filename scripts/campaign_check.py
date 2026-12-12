"""Check the 18 graded cases and their source recordings.

Use --strict for a single campaign. Historical mixed-host data and inconsistent
sample boundaries produce warnings by default. Missing files always fail.
"""

import argparse
import json
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from docs.validate import (  # noqa: E402
    JsonPointerException,
    ValidationError,
    check,
    check_histogram,
    lines,
    validate,
)
from scripts.run_workload import (  # noqa: E402
    GRADING_FIELDS,
    PREFIXES,
    manifest_entry,
    update_count,
)

RESULTS = ROOT / "results"


def candidates(label, results=None):
    """Recording directories for exactly this label, with their metadata."""
    for path in sorted(((results or RESULTS) / "recordings").glob(f"{label}-*")):
        if not path.name[len(label) + 1:].isalnum():
            continue
        try:
            meta = json.loads((path / "metadata.json").read_text())
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict):
            yield path, meta


def matching_recording(label, rows, run_id=None, results=None):
    """Match the content and identity. File timestamps change at checkout."""
    for path, meta in candidates(label, results):
        if run_id is not None and path.name != run_id:
            continue
        if meta.get("status") != "complete" or path.name != meta.get("run_id"):
            continue
        if label != f"{meta.get('workload')}-{meta.get('ipc')}-{meta.get('role')}":
            continue
        try:
            samples = [json.loads(line) for line in
                       (path / "samples.jsonl").read_text().splitlines()]
            projected = [{k: s[k] for k in GRADING_FIELDS} for s in samples]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if projected == rows:
            return path, meta
    return None, None


def read_grading(label, results=None):
    path = (results or RESULTS) / f"{label}.json"
    if not path.is_file() or not path.stat().st_size:
        return None
    rows = list(lines(path, "grading_sample"))
    for row in rows:
        check_histogram(row)
        check(row["pid"] == rows[0]["pid"], "mixed PIDs in grading file")
    return rows


def read_manifest(path, labels):
    entries = {}
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        check(isinstance(entry, dict) and isinstance(entry.get("run_id"), str),
              "invalid campaign entry")
        label = entry.get("label")
        check(isinstance(label, str) and label in labels, f"unexpected case {label}")
        check(label not in entries, f"duplicate case {label}")
        entries[label] = entry
    missing = set(labels) - entries.keys()
    check(not missing, f"missing cases {sorted(missing)}")
    return entries


def check_run(label, strict=False, entry=None, archive=None):
    results = RESULTS
    if archive and archive.parent.name == "campaign":
        # campaign.sh keeps the manifest in <active output>/campaign/<stamp>/.
        results = archive.parent.parent
    rows = read_grading(label, results)
    check(rows, "missing or empty grading file")
    path, meta = matching_recording(label, rows, entry["run_id"] if entry else None, results)
    check(path, "no complete recording matches the grading file and run identity")
    validate(path, strict=strict, quiet=True)
    check(meta["exec_seen"] and meta["exit_seen"], "incomplete launch coverage")
    check(all(not r["unmatched_exits"] and not r["start_failures"] for r in rows),
          "unpaired syscalls")
    check((meta["mode"] == "full") == ("threshold_ns" in meta), "mode and threshold disagree")
    check(not meta.get("dropped_events"), "dropped events")
    if entry:
        check(entry == manifest_entry(label, meta), "manifest differs from recording")
        if meta["workload"] == "io-intensive":
            count = update_count(ROOT / "io-intensive/updates__10k.txt",
                                 archive / f"{label}.updates.log")
            check(count == meta.get("messages"), "verified update count differs from metadata")
    return rows, meta


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--manifest", type=Path, help="exact runs.jsonl from campaign.sh")
    parser.add_argument("--workloads", nargs="+", choices=PREFIXES, default=list(PREFIXES))
    parser.add_argument("--iovec", action="store_true", help="include both extra I/O TCP runs")
    args = parser.parse_args(argv)
    roles = ("producer", "consumer")
    labels = ["-".join(case) for case in product(args.workloads, ("shm", "unix", "net"), roles)]
    if args.iovec and "io-intensive" in args.workloads:
        labels += [f"io-intensive-net-iovec-{role}" for role in roles]
    entries = {}
    if args.manifest:
        try:
            entries = read_manifest(args.manifest, labels)
        except (OSError, ValueError) as error:
            sys.exit(f"Invalid manifest: {error}")
    problems = []
    sources = set()
    print(f"{'run':38} {'samples':>7} {'calls':>9} {'errors':>7}  host / revision")
    for label in labels:
        try:
            rows, meta = check_run(label, args.strict, entries.get(label),
                                   args.manifest.parent if args.manifest else None)
        except (OSError, ValueError, ValidationError, JsonPointerException) as error:
            problems.append(f"{label}: {error}")
            continue
        sources.add(tuple(meta.get(k) for k in ("revision", "environment", "kernel",
                                                "mode", "threshold_ns", "launch_delay_ns")))
        calls = sum(r["syscall_count"] for r in rows)
        errors = sum(r["syscall_errors"] for r in rows)
        print(f"{label:38} {len(rows):7} {calls:9} {errors:7}  "
              f"{meta['environment']} / {meta['revision'][:12]}")
    if len(sources) > 1:
        message = "mixed revisions, hosts, kernels or collection settings"
        if args.strict:
            problems.append(message)
        else:
            print(f"WARNING: {message}", file=sys.stderr)
    for problem in problems:
        print("PROBLEM:", problem)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
