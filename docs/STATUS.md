# Status after the handoff (2026-12-12)

This file supersedes the implementation checklist in [the original handoff](AGENT_HANDOFF.md).
The [report](../REPORT.md) covers the development data. The remaining submission step
is to run the matrix on the Ubuntu 26.04 course VM from one clean revision.

## Verification

Run the following from the repository root with the Python dependencies installed.
The first three checks run without tracing privileges.

```bash
bazel test //observer:sched_test
python3 -B docs/validate.py --strict
python3 -B scripts/campaign_check.py --iovec
python3 -B scripts/sched_check.py blocked cutoff runnable
python3 -B scripts/correctness_check.py threads
```

On WSL2 6.6.87 the revised collector passed the blocked and runnable probes.
The cutoff probe captured 1,095 exits and 1,095 events in 100 samples over
one second. Every sample had scheduler totals and passed strict validation.
The probe deliberately stops recording before target exit, so it remains partial.

The thread probe created 18,000 workers in sequence. Both WSL2 runs captured
18,000 successful parent `clone3` calls and 18,001 `getpid` calls including
the program banner. Before the child-return fix, `threads-check-3f09f295`
reported 18,000 unmatched exits. After the fix, `threads-check-d24fef1c`
reported zero unmatched exits, zero start failures and scheduler coverage
in all 50 samples. Both diagnostics are under `results/bonus/threads/`.
The probe tests cumulative cleanup across TID lifetimes. It does not create
18,000 simultaneous threads.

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
  - Thread exits close the last span once. Process totals survive TID removal.
  - The collector waits for outstanding writers before reading the closed bank.
- `schedprobe/probe` and `scripts/sched_check.py` give a live check with
  known behaviour. Both cases passed on kernel 7.0.0-44:
  - **blocked:** a sleep of 2.500 s produced 2500.105 ms blocked, and the
    compute loop ran at ~99.95% CPU.
  - **runnable:** at nice 19 on a CPU shared with three spinning
    processes, the original combined sleeps were 67.8% runnable including warm-up.

### Campaign tooling (handoff section 9)

- `scripts/campaign.sh [workload...]`:
  - runs smoke, then the serial matrix, plus `io-intensive net-iovec`;
  - validates each run;
  - writes logs, provenance and copies of `updates.log` to
    `results/campaign/<time>/`.
- `scripts/campaign_check.py` checks that all 18 grading files exist and
  that each matches a complete recording by content and identity.
- `scripts/report_tables.py` generates every table for REPORT.md from the
  recordings matching the grading files. The output goes to `results/report-tables.md`.
- The `-dirty` revision flag now ignores `results/`, so replacing a tracked
  grading file no longer marks later runs dirty.

### PULSE analysis side (`pulse/`, run with `uv run pulse ...`)

The package provides:
- recording reader;
- stats;
- diagnosis;
- compare and regression check;
- Textual TUI;
- a [local web dashboard](WEB.md) including the dedicated fault recording in `results/bonus/`.

See [PROGRES-pulse-core.md](PROGRES-pulse-core.md) and [TUI.md](TUI.md).

`uv run pulse analyze results/recordings/<run>` works on the new real
recordings. For example, it reports the TCP producer's `accept` as 500.69
of 500.71 ms blocked, which is the 500 ms launcher delay.

## Development recordings and VM campaign

The 18 required runs and two `net-iovec` runs have matching grading files and zero
reported drops. They span two machines. The older collector also misplaced some
interval boundaries. The checker warns on these historical recordings, and
`--strict` rejects them. See [the audit in the report](../REPORT.md#interval-accuracy-of-the-archived-campaign).

On the course VM, `scripts/campaign.sh` runs all 20 cases and replaces the
corresponding grading files on success. Each recording has its own directory.
The campaign keeps `runs.jsonl`, provenance, console output and a verified I/O log
per role in `results/campaign/<timestamp>/`. To recheck that campaign, set `stamp` to its directory name and run

```bash
python3 -B scripts/campaign_check.py --strict --iovec --manifest "results/campaign/$stamp/runs.jsonl"
python3 -B scripts/report_tables.py > results/report-tables.md
```

For a subset, pass the same workloads to the checker with `--workloads`.
Regenerate the narrative from the new tables before submission. The saved
overhead benchmark predates the TGID prefilter and interval changes. Rerun
`python3 -B scripts/overhead_check.py` on the same VM and revision.
