"""Cross-check finalized PULSE windows using the raw v1 wire objects."""

from bisect import bisect_left, bisect_right

BUCKET_LIMITS_NS = (10_000, 100_000, 1_000_000, 10_000_000)
SINGLE_THREAD = {"market-data", "cpu-intensive", "io-intensive",
                 "blocked-probe", "runnable-probe", "faults-probe", "cutoff-probe"}


def scheduler_mismatches(meta, samples):
    """One-based sample numbers. Only a single thread has one wall clock to split."""
    if meta["workload"] not in SINGLE_THREAD or meta["capture"] != "launch":
        return []
    previous = 0
    bad = []
    for i, sample in enumerate(samples, 1):
        sched = sample.get("scheduler")
        if sched is None:
            previous = None
            continue
        cpu = sched["cpu_time_ns"]
        if previous is not None:
            total = cpu - previous + sched["blocked_ns"] + sched["runnable_ns"]
            if total != sample["elapsed_ns"]:
                bad.append(i)
        previous = cpu
    return bad


def event_boundary_mismatches(meta, samples, events):
    """Return one-based ends where cumulative event and histogram counts disagree.

    An event ending at T belongs to the sample ending at T. Compare prefixes
    so an exit assigned one sample too early invalidates the shared endpoint
    but leaves a wider window spanning both samples usable.
    """
    threshold = meta.get("threshold_ns")
    if threshold is None or meta.get("dropped_events") != 0 or not samples:
        return set()
    ends = [s["start_ns"] + s["elapsed_ns"] for s in samples]
    counts = [[0] * 5 for _ in samples]
    bad = set()
    for event in events:
        duration = event["duration_ns"]
        index = bisect_left(ends, event["start_ns"] + duration)
        if duration < threshold or index == len(ends):
            bad.add(len(ends))
            continue
        counts[index][bisect_right(BUCKET_LIMITS_NS, duration)] += 1

    # In a partially covered bucket only an upper bound is known.
    first_full = bisect_left((0,) + BUCKET_LIMITS_NS, threshold)
    difference = [0] * 5
    for i, (sample, seen) in enumerate(zip(samples, counts, strict=True), 1):
        for bucket, total in enumerate(sample["syscall_duration_histogram"]):
            difference[bucket] += seen[bucket] - total
            if bucket >= first_full and difference[bucket]:
                bad.add(i)
            elif bucket < first_full and seen[bucket] > total:
                # The uncovered part can hide the direction of the error.
                bad.update(k for k in (i - 1, i) if 0 < k < len(ends))
                if difference[bucket] > 0:
                    bad.add(i)
    return bad
