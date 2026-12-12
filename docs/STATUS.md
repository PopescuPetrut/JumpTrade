# Status after the handoff (2026-12-12)

Continues [AGENT_HANDOFF.md](AGENT_HANDOFF.md). Read that first; this file
only lists what changed since and what is left.

## Done

### Scheduler correlation (handoff section 7): implemented and verified on a real kernel

- `observer/sched_account.h`: per-thread phase accounting (running, runnable,
  blocked, unknown). The BPF program and the rootless test include the same
  code.
- `observer/sched_test.c`: 12 cases from the section 8 table.
  Run it with `bazel test //observer:sched_test`.
- `observer.bpf.c`: `tp_btf` hooks for `sched_switch`, `sched_wakeup`,
  `sched_wakeup_new` and `sched_migrate_task`.
  - Threads are matched on `task->tgid`, which equals the kernel TGID
    learned at exec.
  - The hooks load **only in full mode**. Basic mode, attach mode and the
    7 grading fields are unchanged.
- Events carry `phases` and `context_switches`. The kernel publishes them
  only when the parts add up exactly to `duration_ns`.
- Samples carry `scheduler`:
  - `cpu_time_ns` is cumulative; the other fields are per interval.
  - Open spans are cut at the sample boundary.
  - Exited threads move their totals to `sched_exited`.
  - Torn or racing reads are retried (see `observer/sched.c`).
- `schedprobe/probe` and `scripts/sched_check.py` give a live check with
  known behaviour. Both cases passed on kernel 7.0.0-44:
  - **blocked:** a sleep of 2.500 s produced 2500.105 ms blocked, and the
    compute loop ran at ~99.95% CPU.
  - **runnable:** at nice 19 on a CPU shared with three spinning
    processes, the sleeps were 67.8% runnable.

### Campaign tooling (handoff section 9)

- `scripts/campaign.sh [workload...]`:
  - runs smoke, then the serial matrix, plus `io-intensive net-iovec`;
  - validates each run;
  - writes logs, provenance and copies of `updates.log` to
    `results/campaign/<time>/`.
- `scripts/campaign_check.py` checks that all 18 grading files exist and
  that each matches its newest **complete** recording.
- `scripts/report_tables.py` generates every table for REPORT.md from the
  newest complete recordings. The output goes to `results/report-tables.md`.
- The `-dirty` revision flag now ignores `results/`, so replacing a tracked
  grading file no longer marks later runs dirty.

### PULSE analysis side (`pulse/`, run with `uv run pulse ...`)

The package provides:
- recording reader;
- stats;
- diagnosis;
- compare and regression check;
- Textual TUI;
- 82 tests.

See [PROGRES-pulse-core.md](PROGRES-pulse-core.md) and [TUI.md](TUI.md).

`uv run pulse analyze results/recordings/<run>` works on the new real
recordings. For example, it reports the TCP producer's `accept` as 500.69
of 500.71 ms blocked, which is the 500 ms launcher delay.

## Measured so far (laptop, not the course VM)

12 of 18 runs are complete and valid: all of market-data and all of
cpu-intensive. For I/O, only `io-intensive shm consumer` is complete
(`88bc2b6cdade`).

The other 5 required I/O runs and the 2 `net-iovec` runs are **missing**.

## Open problem: I/O runs on a slow disk

The I/O consumers `fsync` after every one of the 10,000 updates.

On this laptop, the repo is on a rotating SATA HDD where one `fsync` takes
about 50 ms. That makes a run take ~740 s, but `run_workload.py` stops a
run at `TIMEOUT = 600` s. The failed runs `0ab7eba7a534` and
`61069b88ad9e` show this; they are kept as evidence.

On the NVMe `/home`, `fsync` takes about 7 ms:
- the shm consumer finished in 66 s;
- the shm producer `bbae98d420b4` was paced correctly by the consumer
  (~324 `futex` waits per second) but was interrupted by hand after 32 s.
  It was not broken.

To finish the I/O runs, do one of the following:
- run from a checkout on a fast disk (or on the course VM):
  `scripts/campaign.sh io-intensive`, then `python3 -B scripts/campaign_check.py`;
- or raise `TIMEOUT` in `scripts/run_workload.py` and be patient on the HDD.

Then:
- `python3 -B scripts/report_tables.py > results/report-tables.md`;
- write `REPORT.md`, answering the three questions from handoff section 10.

## Facts already visible in the data, for REPORT.md

- **market-data shm:** 44 calls for the producer and 39 for the consumer,
  all of them setup (`mmap`, `openat`, ...). There are 0 calls per update.
  The producer lives 0.4 ms and exits before the consumer starts (handoff
  section 4).
- **market-data unix/net:**
  - the producer makes 100 `sendto`, one per update;
  - the consumer makes 101 `recvfrom`: 100 updates plus EOF;
  - the producer's lifetime of ~501 ms is mostly one `accept`, blocked for
    500.7 ms while waiting for the delayed consumer.
- **cpu-intensive unix:**
  - 10 `writev` and 10 `readv`, matching 10,000 values in groups of 1,024;
  - the consumer's single `readv` is blocked for 11.12 s because the
    producer computes everything before sending;
  - the consumer's lifetime is 23.4 s.
- **cpu-intensive net:** 10,000 `sendto` and 10,001 `recvfrom`. The consumer
  overlaps its computation with the producer: 1.2 ms blocked and a
  lifetime of 12.3 s.
- **cpu-intensive shm:** 39 calls in 90–100 s at ~100% CPU. The consumer
  polls, and its switch-outs are preemptions (0 blocked).
- **io-intensive shm consumer, NVMe:**
  - 10,000 `fsync`;
  - the slow buckets are populated by `fsync`;
  - on the HDD, the same calls took about 50 ms each.
