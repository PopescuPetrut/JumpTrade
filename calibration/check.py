#!/usr/bin/env python3
"""Compare observer output for `calib` (histogram mode) with expected values.

Usage: python3 calibration/check.py results/calib.json
"""
import json
import sys

LABELS = ["<10us", "<100us", "<1ms", "<10ms", ">=10ms"]
# Per ~1 s round; must match the constants in calib.c.
EXPECTED = {
    "<10us": 10000 + 1000,
    "<100us": 100,
    "<1ms": 50,
    "<10ms": 20,
    ">=10ms": 1,
    "errors": 1000,
}


def main(path):
    samples = [json.loads(line) for line in open(path) if line.strip()]
    # The first sample can hold a partial round; the last may be cut short.
    steady = samples[1:-1] if len(samples) > 3 else samples
    if not steady:
        sys.exit("no samples")

    n = len(steady)
    hist = [sum(s["syscall_duration_histogram"][i] for s in steady) / n
            for i in range(len(LABELS))]
    measured = dict(zip(LABELS, hist))
    measured["errors"] = sum(s["syscall_errors"] for s in steady) / n

    print(f"{n} steady samples (average per second)\n")
    print(f"{'':10}{'expected':>10}{'measured':>12}")
    for key, exp in EXPECTED.items():
        print(f"{key:10}{exp:>10}{measured[key]:>12.1f}")

    print(f"\nunmatched_exits total: {sum(s['unmatched_exits'] for s in samples)}"
          " (a few in the first sample is normal)")
    print(f"start_failures total:  {sum(s['start_failures'] for s in samples)}"
          " (must be 0)")
    print("\nBuckets 0 and errors should match within ~1%. Buckets 1-4 can"
          " shift by one bucket under load (sleeps overshoot), but the"
          " total of buckets 1-4 should be close to 171.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "results/calib.json")
