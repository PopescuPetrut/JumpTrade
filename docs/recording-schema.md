# PULSE recording contract v1

[Design](../REPORT.md#how-we-designed-pulse-and-used-ai) · [JSON Schema, draft 2020-12](pulse-v1.schema.json) · [Blocked fixture](fixtures/blocked/) · [Runnable fixture](fixtures/runnable/) · [Comparison](fixtures/comparison.json)

The schema defines wire keys, required fields and types. This document defines semantics. Every example under `docs/fixtures` is synthetic. Do not copy fixture output into submission results.

## Handoff

- Keep `observer PID` and `./run.sh <workload> <shm|unix|net> [consumer|producer]`. The original stdout and `results/<workload>-<ipc>-<role>.json` remain JSON Lines with the seven assignment keys, one object per sample. Preserve the existing bucket order. No events or log text in that stream.
- For recorded launches the runner starts `observer PID --wait-exec [--threshold-ns N]` on a stopped target. The private pipe starts with `READY` after attachment. Sample lines add `start_ns` and `elapsed_ns` to the seven grading fields. Full mode interleaves `slow_syscall` records with samples and ends with a private `stream_end` message carrying the two event counters. The unprivileged runner splits these streams, adds run ID and schema version, and publishes metadata atomically in `results/recordings/<run_id>/`. It replaces the seven-field grading file only after success.
- The interface commands are `pulse live DIR`, `pulse replay DIR`, `pulse compare A B`, `pulse check BASELINE_GROUP CANDIDATE_GROUP --metric max_syscall_ns --limit-percent 10` and `pulse web --results DIR`. A group is a directory containing one subdirectory per repeat. Basic grading files can be graphed alone with unknown coverage. Do not invent timing or replay detail for them.
- UTF-8. One complete object per JSONL line with a trailing newline. Live readers wait for incomplete lines. Reject an unterminated record on finalization. Ignore unknown optional keys in v1. Reject unsupported schema versions. Missing optional fields mean unavailable. Zero means measured zero.

| File in recording | Schema in `$defs` | Owner |
|---|---|---|
| Grading file outside the recording | grading_sample per line | A, runner |
| `metadata.json` | metadata | A, runner |
| `samples.jsonl` | sample per line | A, runner from collector pipe |
| `events.jsonl` | event per line, may be empty | A, runner from collector pipe when threshold enabled |
| `analysis.json` | analysis, source local | B, optional offline output |
| `ai-analysis.json` | analysis, source ai | B, optional annotation |
| `comparison.json` outside either recording | comparison per metric | B, optional check output |

## Capturing data for replay

Run from the repository root in WSL or the VM. The runner builds the binaries and prompts for sudo if needed. Only the observer needs tracing privileges.

```bash
./run.sh market-data shm consumer --threshold-ns 0
./run.sh io-intensive net consumer
./run.sh io-intensive net-iovec consumer
./run.sh market-data unix producer --basic
```

- Full mode is the default. It records individual events at or above 100,000 ns (100 µs) plus aggregate detail for all matched calls. An empty events file can be valid. A zero threshold records every matched call and is intended for short diagnostics. High event rates can affect timing or cause drops.
- Basic mode omits the event stream and optional detail. Full mode can include scheduler totals, per-event phases and page faults. Show missing fields as unavailable.
- The runner prints the unique recording path. Pass that directory to `python3 docs/validate.py --strict`. This checks scheduler time for known single-thread launches and reconciles event buckets at sample boundaries when no events were dropped. Repeated runs retain their recording directories but replace the grading file for the same workload, IPC and role. Keep official results from the course VM.

## Identity, completeness and time

`run_id` identifies one target run. The same PID can appear in many runs. Use workload and role names from run.sh, IPC shm, unix, net or net-iovec for the extra experiment. Set revision to the Git commit, environment to a stable VM/configuration label and kernel to the release. For regression runs include `input_id` (file digest or generated workload parameters) and `launch_delay_ns` (configured producer head start). Include `messages` only for verified completed updates. For I/O workloads the runner checks the count and ordered symbol and price of every line in the variant’s `updates.log` against `updates__10k.txt`. Use notes for load, CPU placement or errors.

- Publish `status=recording` while live. `capture=launch` means the target was held until attachment. `complete` requires observed exec and process exit, successful workloads, a final drain and nonempty contiguous samples. A successful `attach` or a timed launch ending before target exit finishes as `partial`. Both require `duration_ns` at finalization. Use `failed` for invalid launches, failed workloads or collection errors. Keep diagnostics in notes and exclude failed runs from comparisons. A complete lifetime can still have lost detail.
- `timestamp` is Unix seconds at sample end, for display only. All other times are integer nanoseconds. Both streams share a monotonic origin at workload exec (or attach for a running PID). Use relative offsets in recordings. Avoid absolute epoch nanoseconds in JavaScript. Order by monotonic offsets, even if wall time repeats.
- Samples begin at 0, with `elapsed_ns` between monotonic cutoffs. The last ends at `duration_ns` and can be shorter than a second. Sum counts before dividing by observed seconds. Charge each exit once in (start, end], including an exit at zero in the first sample. Replay downgrades event-based tail and budget calculations when a window endpoint disagrees with cumulative histogram counts. A call may start before that interval. Live events can arrive out of order.

## Samples and events

- The five histogram buckets have exclusive upper limits 10,000, 100,000, 1,000,000 and 10,000,000 ns, then no limit. Their sum equals `syscall_count`. Errors are matched negative returns. Unmatched exits and failed start inserts are separate diagnostics. A late attach can produce an unmatched exit. Launch mode excludes the initial exec return. A new worker’s zero-return `clone` or `clone3` has no corresponding entry in that worker. The parent owns the measured call.
- If present, `syscalls` partitions the matched calls and errors by Linux syscall name, with `nr_<number>` fallback. Totals and maxima are per interval. The native syscall table covers IDs 0–511. An out-of-range ID or a counter mismatch at an interval boundary causes omission of the affected optional breakdown and a note in metadata. Detailed events still report the syscall name or number.
- Optional `duration_bins` counts all matched calls, including fast ones. Key k represents durations (2^(k−1), 2^k] ns, except key 0 includes 0 and 1 ns. Omit empty bins. Sum equals the sample count. Merge by key numerically before computing percentiles.
- Optional `scheduler.cpu_time_ns` is cumulative CPU time summed across target threads since origin. Everything else in scheduler is per interval. CPU percent = 100 × CPU delta / elapsed_ns and may exceed 100. Round to two decimal places or finer. Blocked and runnable are disjoint thread times. Do not add syscall wall time to these totals.
- Optional `page_faults` (full mode) is per interval: `total` = `minor` + `major`, counted like the kernel's `min_flt`/`maj_flt` (a fault that returns to be retried counts once, on the retry; failed faults do not count; a fault is major if it did I/O or was retried). `in_syscall` counts faults taken while a syscall of the same thread was in progress (for example `copy_to_user` touching a fresh buffer). `duration_histogram_us` uses the syscall bucket edges (<10, <100, <1000, <10000, >=10000 µs) and measures from the first attempt to completion; `untimed` faults are counted but not in the histogram, so histogram sum + `untimed` = `total`.
- Set metadata `threshold_ns` when streaming matched calls with duration **≥ threshold**, including 0 for all calls. On finalization require `eligible_events` (independent count before ring reservation) and `dropped_events` (reservation failures), even if zero. The number of saved events plus drops must equal the eligible count. Without a threshold omit the file and both counters.
- Assign each event a unique integer ID per run. Use (run_id, id) for bookmarks. `ret` is the signed syscall result. Sort replay by (start_ns, id), without reindexing evidence references.
- If available, `phases` must sum to event duration. Unknown time is explicit. Missing phases mean no decomposition. A phase total doesn't encode switch order. Never draw a fabricated chronological sequence. Numbers in phase summaries describe that call only.

## Analysis rules shared by both interfaces

Use the matched calls in the selected window. For N = 0 show zero calls and no percentiles or violation percentage. Label live numbers provisional. Exact incident-based calculations require a reconciled event stream with zero drops. If any sample lacks fine bins, use the five mandatory buckets for the entire selection.

1. **Budgets.** A violation takes strictly longer than B. With lossless events and B ≥ threshold, count durations > B and sum duration − B over violations. Otherwise show bounds from the histogram or label unavailable. Never extrapolate missing incidents. A 100 µs call is captured at threshold 100 µs and meets a 100 µs budget.
2. **Tails.** For fraction p use nearest rank r = ceil(p × N). With M lossless events and r > N − M, the exact result is element r − (N − M) in ascending duration order, counting from 1. Otherwise report the containing histogram interval, including open ends. Never average sample percentiles. Flag N × (1 − p) < 1 as poorly sampled. Annotate incomplete capture, unmatched exits and event loss. Never claim that thresholded records alone represent all calls.
3. **Diagnosis.** Start by ranking measured phases. If a phase exceeds half of a call's duration, describe its dominance. Otherwise report mixed or insufficient evidence. For blocked fsync suggest investigating storage synchronization. For runnable delay suggest checking contention. These are hypotheses. Evidence entries are JSON pointers into a logical object with metadata, samples and events in file order. Array indices start at zero. Resolve each pointer before display.
4. **AI, optional.** Only on explicit user action, send selected, redacted measurements with original evidence paths, local findings and limitations. Exclude secrets, paths, identifiers and raw payloads. Validate against the analysis definition, verify evidence against the selected paths, label as AI and cache separately. Treat text as untrusted. AI cannot change measurements, local findings or regression verdicts. Offline replay must work.
5. **Comparisons.** An exploratory A/B can show a difference after changing one variable. For a regression verdict, require three or more independent runs per side. Match environment, kernel, workload, role, input_id, launch_delay_ns, IPC, observer mode and capture threshold. Hold revision fixed within each side. Missing controls, incomplete coverage, relevant loss, bounded-only metrics or zero baseline give `inconclusive` first. Otherwise compare medians for lower-is-better metrics. Delta percent = 100 × (candidate / baseline − 1). Fail only when the unrounded delta exceeds the limit. Use null for undefined values and give reasons. Planned exit codes are 0 pass, 1 regression, 2 inconclusive or invalid.

## Integration test

Run `python3 docs/validate.py` from the repository root with Python packages `jsonschema>=4` and `jsonpointer` installed. With no arguments it checks both fixtures and the example comparison structure. Pass finalized recording directories or seven-field grading files as arguments to check saved data. For example, `python3 docs/validate.py results/*.json` checks each grading file after collection. It cannot prove a process was actually observed or that all 18 combinations exist.

Both synthetic examples contain five calls, the same coarse histogram and one 12 ms fsync spanning the 1 s mark. Its largest phase changes from 11 ms blocked to 11 ms runnable. At a 100 µs budget each has one violation with 11.9 ms excess. The p99 is exactly 12 ms but poorly sampled. The comparison must be inconclusive.
