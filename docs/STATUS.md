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

## Measured (complete)

All 18 required runs plus the 2 `net-iovec` runs are complete, with no losses:
- market-data and cpu-intensive come from `petrut-laptop` (kernel 7.0.0-44);
- io-intensive comes from `racheta` (WSL2 6.6.87).

`scripts/campaign_check.py` passes. It now finds the recording behind each grading file by
content, not by file time, because a git checkout resets file times.

[REPORT.md](../REPORT.md) answers the three questions and documents the bonus features and
experiments A and C.

Left, optional:
- bonus experiment B, observer overhead;
- the web interface and the LLM layer.
