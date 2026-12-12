# REPORT: eBPF Market Data Observer (team PULSE)

## Inspect the submitted measurements

Extract the full ZIP, open a terminal beside this report and run

```bash
bash run.sh
```

The script compiles the observer and workloads on the machine running the test. It starts a market-data producer and consumer over a UNIX socket and traces the producer. Only the observer needs sudo. Both dashboards open together. Press **Enter** to inspect the producer’s `accept` wait, **Esc** to return and **D** to compare with the submitted run. The web address stays visible in the terminal. In the browser, choose **Overview** and then **io-intensive / net / consumer** to inspect the `fsync` calls from Q3. **Q** on the main terminal screen stops both dashboards.

**For offline review**, `bash run.sh --replay` opens both dashboards on the saved CPU-intensive UNIX consumer. Inspect its 11.12 s `readv` wait or press **D** to compare with TCP. The [README](README.md#open-pulse-from-the-zip) lists the supported Python versions and build prerequisites.

The ZIP preserves all measurement artifacts in `results/`, including diagnostic runs and unsuccessful attempts. The web overview links each grading file to its matching completed recording. Fresh captures go to `run-results/`. Verify the submitted files with `sha256sum --quiet -c results.sha256`.

**For a full comparison**, run `./run_all` with Bazel installed. It checks prerequisites, builds, runs the scheduler test, then measures all 20 configurations in about seven minutes on an SSD. Its table compares each new run with the submitted one. The dashboards open on those fresh runs. Choose `--quick` for six market-data runs, `--no-cpu` for 14 runs or `--no-ui` to stop after the table. Measurements go to `run_all-results/`.

## What we built

We built a C/eBPF/libbpf observer that attaches to one process and reports, every second, what that process asks of the kernel. It counts system calls, their duration histogram and errors (the required part, TODO 1–6). On request it also reports, per interval:
- a breakdown by syscall;
- every slow call as an individual event;
- **where the time went**: running on a CPU, waiting for a CPU, or blocked;
- page faults.

The tables cover all 18 required configurations and two additional TCP runs. [Measurement setup](#setup-and-caveats) identifies the kernel and revision behind each group. The [reproduction commands](#how-to-run) explain how to repeat the checks.

## How we designed PULSE and used AI (LLMs)

The two of us made the architecture decisions, divided the work and coordinated integration. One of us focused on the C/eBPF collector and experiments, the other on analysis and the terminal and web interfaces. We agreed on a JSON recording format early so we could develop both sides in parallel and check them against the same examples.

Our starting question was what an engineer could learn from a 12 ms system call. The histogram shows how often a delay occurs. To tell whether the thread was blocked, waiting for CPU time or running in the kernel, we needed scheduler data for that individual call. We kept the seven required grading fields intact and stored the additional evidence separately. A shared analysis library lets both dashboards replay the same measurements.

We used OpenAI Codex and Anthropic Claude Code. We first asked the assistants to explain the starter code, tracepoints and design tradeoffs. We decided how to key the maps, where to set time zero and which bonus features to prioritize. The assistants implemented code against our interfaces, drafted tests, interpreted verifier errors and helped edit the report. A written handoff recorded which checks still needed a live kernel when we switched machines. We ran the workloads, reviewed the evidence and decided which changes to keep. Two checks shaped the implementation.

- **Short workloads.** A nearly empty trace could mean the observer attached too late or that the program mostly used shared memory. We made the target wait until the observer confirmed attachment, then checked launch coverage and compared the calls against `strace`. Shared-memory loads and stores still produce no syscall event. This distinction matters for Q2.
- **Thread exits.** The [first stress run](results/bonus/threads/threads-check-3f09f295/samples.jsonl) reported 18,000 unmatched exits for 18,000 new threads. We checked the two returns from a successful clone and narrowed the exception to the new worker’s zero return without a matching entry. The [repeat run](results/bonus/threads/threads-check-d24fef1c/samples.jsonl) kept all 18,000 parent calls and reduced unmatched exits to zero. Checking both counts guarded against hiding legitimate calls.

We also checked the assistants’ suggestions against the evidence. A draft included an example PID and timestamp that did not match the saved run, so we used the actual output line. We replaced heartbeat-shaped plots with linear charts and measured the prefilter before reporting its effect in B6. We chose local diagnostic rules so readers can follow each finding back to a measurement. A suggested cause still needs a follow-up experiment.

## Results at a glance

- **Collector health.** All 18 required runs plus 2 extra ones (`net-iovec`) completed with **0 dropped events, 0 unmatched exits and 0 start failures**.
- **Calibrated against ground truth.** On a workload with known syscalls per second, the observer reported **10,998 of 11,000** fast calls in the `<10us` bucket and **1,000 of 1,000** errors, averaged over 64 steady seconds.
- **Q1.** The CPU-intensive TCP producer sends 10,000 values with 10,042 syscalls. The UNIX producer batches with `writev` and makes 53. Shared memory uses ordinary loads and stores for updates, though synchronization may require syscalls.
- **Q2, shm avoids the kernel for data but not for waiting.** A slow consumer makes the shm producer do **19,830 `futex` calls** and leaves it **blocked for 19.26 s of its 19.9 s** lifetime.
- **Q3.** About 33.2% of I/O consumer calls take 1–10 ms. In the TCP consumer, 9,993 of those 9,994 calls are `fsync`. CPU-intensive consumers have 77–99.8% of calls under 10 µs.
- **Scheduler probe.** The original 2.5 s sleep spent 2500.105 ms blocked. The original contention check included a 100 ms warm-up. The revised check reports the 100 timed sleeps separately.
- **Page faults match the kernel's own counters.** The observer counted **1,001 major** faults, and the process's own `getrusage()` reported 1,001.
- **Observer overhead.** On revision `1d23145`, the median added cost per `getpid` was 398 ns in basic mode and 439 ns in full mode. The TGID prefilter reduced the measured cost for other processes from 205 ns to 136 ns per call (34%). The interval accounting changed later.

## Grading map

| Part (points) | What we deliver | Where | Evidence |
|---|---|---|---|
| Syscall observer, TODO 1–6 (50) | Duration buckets, per-thread entry timestamps, histogram and errors, cleanup on thread exit, per-CPU map summing and interval deltas | `observer/observer.bpf.c`, `observer/main.c` | [The observer](#the-observer-todo-16) · [Why the numbers can be trusted](#why-the-numbers-can-be-trusted) |
| Results | 18 grading files from `run.sh` + 2 runs of the starter's `net-iovec` variant | `results/*.json` | `scripts/campaign_check.py` matches each file to a complete recording |
| Analysis, `REPORT.md` (30) | Q1, Q2, Q3 answered with measured numbers and the mechanism behind them | [Q1](#q1-which-ipc-mechanism-makes-the-most-system-calls-and-why) · [Q2](#q2-why-does-shm-behave-differently-from-the-sockets) · [Q3](#q3-how-does-the-histogram-change-between-cpu-intensive-and-io-intensive) | Tables generated by `scripts/report_tables.py` |
| Submission | Code, this report, results kept apart from `run.sh` output, and a script that compiles and runs everything | [Submission layout](#submission-layout) | `python3 scripts/package.py` and `make zip` |
| Code quality (10) | Small single-purpose modules, a rootless unit test of the BPF logic, a schema and validator for every output, Python regression tests | [Code quality](#code-quality) | `bazel test //observer:sched_test`, `uv run pytest` |
| Bonus (up to 30) | 12 items from the official list implemented and verified, 1 partly, plus 2 experiments that explain slowdowns with kernel metrics | [Bonus coverage](#bonus-coverage) | One verification per feature, below |

## Submission layout

**Where to start reading.** The kernel hooks and maps are in `observer/observer.bpf.c`. The user-space loop in `observer/main.c` reads closed counter banks and computes interval deltas. The Python runner in `scripts/run_workload.py` uses `pulse/build.py` and `pulse/stream.py` for compilation and capture. The dashboard libraries are optional for a named workload.

**How to run.** From the archive root, use `bash run.sh` for an interactive capture or `./run_all` for the whole matrix. Neither requires Git. Without a checkout the runner uses the archive’s `REVISION` file when present and otherwise fingerprints the sources. See [How to run](#how-to-run).

```console
./build_and_run.sh                       # build, unit test, all 18 runs + net-iovec (asks for sudo once)
./run.sh market-data shm consumer        # or a single run, as in the assignment
```

| Path in the archive | Contents |
|---|---|
| `REPORT.md` | This report |
| `observer/` | The observer: `observer.bpf.c` (kernel side), `main.c` (options, loop, output), `detail.c`, `sched.c`, `sched_account.h`, `sched_test.c` |
| `run.sh`, `start.py` | A quick capture and both dashboards, saved replay, or a named workload |
| `run_all` | Machine checks, compilation, tests, fresh runs and side-by-side verdicts under `run_all-results/` |
| `build_and_run.sh` | Full campaign with per-run logs and manifest validation when schema dependencies are installed |
| `results/` | 18 required grading files, two `net-iovec` runs, recordings, bonus evidence, campaign logs and `report-tables.md` |
| `results.sha256` | Checksums of the submitted files. The packaged runners detect this file and send new measurements to a separate directory. |
| `scripts/` | The runner, campaign, live checks and report-table generator |
| `pulse/`, `tests/` | Analysis tools, launchers, dashboards and regression tests |
| `calibration/`, `schedprobe/` | Test programs with known behaviour, used by the checks |
| `docs/` | Recording schema and validator, tool documentation |
| `Makefile` | `make build`, `make test`, `make run`, `make zip` (committed source archive) |

## The observer (TODO 1–6)

```text
 target process                        kernel                                    user space
 ──────────────                        ──────                                    ──────────
 syscall enter ──► raw_syscalls/sys_enter ─┐
 syscall exit  ──► raw_syscalls/sys_exit  ─┼─► per-CPU `stats` map ──(every 1 s)──► main.c: sum CPUs,
 thread exit   ──► sched_process_exit     ─┘   `syscall_start` hash                 subtract previous,
                                                                                    print one JSON line
 full mode only:
 context switch, wakeup, migration ──► tp_btf sched_* ──► per-thread phase clocks ──► "scheduler" object
 page fault ──► fentry/fexit handle_mm_fault ──► fault counters ──────────────────► "page_faults" object
 call ≥ threshold ──────────────────────────────► ring buffer ────────────────────► slow_syscall events
```

| TODO | What we did | Why it is correct |
|---|---|---|
| 1. duration → bucket | `duration_bucket()`: `<10us`, `<100us`, `<1ms`, `<10ms`, `>=10ms` in ns | The calibration table shows the measured counts and deviations near bucket boundaries |
| 2. entry timestamp | `bpf_ktime_get_ns()` stored in the `syscall_start` hash, keyed by TGID+TID (64 bit) | The key is per **thread** and the map is shared by all CPUs, so a thread that leaves on another CPU still finds its start. If the map is full, `start_failures` is incremented instead of silently losing the call |
| 3. exit → duration, histogram, errors | Look up and delete the start, add to the bucket, count `ret < 0` as an error. Missing entries increment `unmatched_exits` except for the initial exec return and a new worker’s zero-return `clone` or `clone3` | 1,000/1,000 calibration errors were reported. The single unmatched exit in calibration is in the first sample, consistent with a call that was already running when the observer attached |
| 4. thread exit cleanup | `sched_process_exit` deletes the thread's pending start (and its scheduler and fault state) | Each worker ends in a non-returning `exit()`. Both versions handled 18,000 threads with a 16,384-entry map and zero start failures |
| 5. sample difference | Two cumulative banks per CPU alternate on monotonic deadlines. The reader adds their latest closed snapshots and subtracts the previous total. | An exit at the cutoff belongs to the closing interval. Later exits go to the other bank. |
| 6. per-CPU sum | Each writer increments a per-CPU guard before taking its timestamp and decrements it on completion. | After the cutoff, the reader waits for every CPU to finish outstanding updates and copies the closed bank again. |

**Design decisions beyond the TODOs:**
- **PID namespaces.** The target is matched with `bpf_get_ns_current_pid_tgid` against the namespace of the shell. The PID typed by the user is therefore correct inside containers and WSL2, where kernel PIDs differ. `/proc/self/ns/pid` is read only to identify that namespace; no metric comes from `/proc`.
- **No missed start-up.** In `run.sh` mode (`--wait-exec`), the target is created stopped, the observer attaches and prints `READY`, and only then does the target `exec`. The `exec` is time zero. Its own syscall return is skipped, because its entry happened before capture.
- **An exact end.** A `pidfd` wakes the observer when the process exits. The last, partial sample ends at the exit timestamp recorded in the kernel, so samples cover the lifetime with no gap or overlap. The validator checks this.
- **A clean output contract.** Grading files contain exactly the 7 required fields. Everything else goes into a separate recording, described by a JSON Schema (`docs/pulse-v1.schema.json`).

**Expected output, as produced** (`results/market-data-shm-consumer.json`):
```json
{"timestamp": 1797075981, "pid": 59494, "syscall_count": 39, "syscall_errors": 2, "unmatched_exits": 0, "start_failures": 0, "syscall_duration_histogram": [35, 4, 0, 0, 0]}
```

## Why the numbers can be trusted

Each layer was checked against an independent reference, not only against itself:

| Check | Reference | Result |
|---|---|---|
| Histogram and errors (`calibration/`, `results/calib.json`) | A workload that makes a known number of calls per second: 10,000 `getpid`, 1,000 failing `openat`, sleeps of 50 µs, 300 µs and 3 ms, and one long sleep | Per second, expected vs measured: `<10us` 11,000 vs **10,998**, `<100us` 100 vs 102, `<1ms` 50 vs **50**, `<10ms` 20 vs **20**, `>=10ms` 1 vs **1**, errors 1,000 vs **1,000** |
| Syscall sequence (`scripts/correctness_check.py strace`) | The same binary under `strace -qq` | **39 of 39** calls identical in order, name and errno, including the two expected failures (`access` of `/etc/ld.so.preload`: `ENOENT`; `ioctl` on stdout redirected to `/dev/null`: `ENOTTY`). The side-by-side list is in `results/bonus/strace/comparison.txt`. `compare_strace.py` also rejects a missing call, a changed errno and a truncated trace |
| Thread cleanup on the laptop, revision `9be44f8` | [18,000 threads](results/bonus/threads/threads-check-e8207140/metadata.json) against maps of 16,384 entries | All 46 samples had scheduler and per-syscall data. The older collector counted one unmatched child return per thread and zero start failures. |
| Scheduler phases (`scripts/sched_check.py`) | A probe with known behaviour | A 2.5 s sleep was 2500.105 ms blocked. Compute was 99.95% CPU. The original contention measurement was 67.8% runnable including warm-up |
| Thread cleanup (`scripts/correctness_check.py threads`, WSL2) | Create and join 18,000 workers sequentially with a 16,384-entry start map | The revised observer captured all 18,000 parent `clone3` calls and 18,001 `getpid` calls including the banner. Zero unmatched exits or start failures. All 50 samples included scheduler totals. |
| Scheduler logic, rootless (`bazel test //observer:sched_test`) | 12 hand-computed transition cases, using the same header as the BPF program | PASSED |
| Page faults (`scripts/fault_check.py`) | The kernel's `getrusage()` counters of the probe | 1,001 major vs **1,001**. Minor: 21,310 vs 21,378, where the 68 extra belong to the launcher shell before `exec` |
| Completeness of every run | `eligible_events`, `dropped_events`, `unmatched_exits`, `start_failures` | 0 dropped events, 0 unmatched exits and 0 start failures in all 20 runs |
| Internal consistency (`docs/validate.py`) | Sample coverage, histogram counts, phase sums, optional breakdowns | Whole-run checks pass for the 20 selected recordings. The stricter window checks below detect historical timing discrepancies. |
| Grading files ↔ recordings (`scripts/campaign_check.py --iovec`) | Compare all seven fields in every sample with a complete recording | All 20 projections match. The runs span two environments and revisions. |

## Setup and caveats

| runs | machine | kernel | revision |
|---|---|---|---|
| market-data, cpu-intensive (12) | laptop `petrut-laptop`, 12 CPUs | 7.0.0-44-generic (Ubuntu 24.04) | `91f7624` |
| io-intensive + net-iovec (8) | `racheta`, 12 CPUs | 6.6.87.2-microsoft-standard-WSL2 | `8cd8534` |

The setup has these properties:

- **Hardware.** Neither machine is the course VM, and absolute times depend on the hardware, especially for `fsync`.
  - Comparisons between IPC mechanisms (Q1, Q2, E1) are made within one workload, so on one machine.
  - **Q3 compares cpu-intensive (laptop) with io-intensive (`racheta`, WSL2), so it crosses machines.** Its conclusions rest on counts, bucket shares and the blocked share of the lifetime, which follow from what the programs do. The absolute `fsync` times do not carry over: the same consumer took 20.5 s on `racheta` and 65.3 s on the laptop's NVMe (Q3).
- **Code revision.** The current collector adds page faults, command-line options and a TGID prefilter. It also changes interval boundaries and the handling of child returns from clone. The seven grading fields retain the same format. `./build_and_run.sh` collects a new campaign with the current code.
- **Collector.** Every run used the observer in full mode (threshold 100 µs), launched by `run.sh`.
- **Launch.** The target starts stopped, the observer attaches, and the program then `exec`s. The exec is time zero, so nothing is missed at startup.
- **Separate executions.** The producer and consumer of a pair were measured in **separate** executions. Their timelines are not joined.
- **Start delay.** `run.sh` starts the consumer **500 ms after** the producer. A producer that needs a consumer therefore waits about 500 ms. We separate that wait from the cost of transferring updates.
- **Stream coverage.** Across 20 runs the collector reported zero dropped events, unmatched exits and start failures. Those counters alone cannot verify sample boundaries.
- **Breakdown coverage.** In two I/O consumer runs, a few samples omitted the *optional* per-syscall breakdown. Its counts disagreed with the mandatory totals, which happens because the maps are not read atomically. Per-syscall names therefore cover 90% (shm) and 70% (unix) of those runs' calls. `syscall_count` and the histograms are always complete.

### Interval accuracy of the archived campaign

In 43 of 362 required samples, the CPU delta plus blocked and runnable time differs from elapsed time for these single-threaded programs. Including both extra TCP runs gives 58 of 384. The differences cancel over each lifetime. In `io-intensive-unix-consumer-7bdf30bc94ce`, event 5531 ends 48 ns after sample 11. The two histograms count 505 and 506 eligible calls in samples 11 and 12, while the timestamps give 504 and 507. Replay uses histogram bounds for windows touching that disputed endpoint. A window covering both samples still reconciles.

The revised collector assigns exits and scheduler transitions to the same monotonic intervals. It closes each thread's last span once on exit. Run `python3 -B scripts/sched_check.py blocked cutoff runnable` to test the interval logic on a live kernel. The one-second cutoff check on WSL2 reconciled all 1,095 exits and events across 100 samples. The historical workload recordings remain unchanged. The new campaign script runs strict validation against the exact run IDs in its manifest.

## Measured totals

Lifetime is measured from exec to exit. Inputs: market-data has 100 updates, cpu-intensive has 10,000 values (50,000 for shm) and io-intensive has 10,000 updates.

| workload | ipc | role | lifetime | calls | most frequent syscalls |
|---|---|---|---:|---:|---|
| market-data | shm | producer | 0.4 ms | 44 | mmap 9, close 4, fstat 4, openat 4 |
| market-data | shm | consumer | 0.4 ms | 39 | mmap 9, close 3, fstat 3, mprotect 3 |
| market-data | unix | producer | 501.4 ms | 148 | **sendto 100**, mmap 8, close 5 |
| market-data | unix | consumer | 0.7 ms | 138 | **recvfrom 101**, mmap 8, close 3 |
| market-data | net | producer | 501.7 ms | 147 | **sendto 100**, mmap 8, close 5 |
| market-data | net | consumer | 0.9 ms | 138 | **recvfrom 101**, mmap 8, close 3 |
| cpu-intensive | shm | producer | 90.3 s | 39 | mmap 9, close 3, fstat 3 |
| cpu-intensive | shm | consumer | 101.7 s | 39 | mmap 9, close 3, fstat 3 |
| cpu-intensive | unix | producer | 11.6 s | 53 | **writev 10**, mmap 8, close 4 |
| cpu-intensive | unix | consumer | 23.4 s | 47 | **readv 10**, mmap 8, close 3 |
| cpu-intensive | net | producer | 11.7 s | 10,042 | **sendto 10,000** |
| cpu-intensive | net | consumer | 12.3 s | 10,038 | **recvfrom 10,001** |
| io-intensive | shm | producer | 19.9 s | 19,962 | **futex 19,830**, write 66, read 26 |
| io-intensive | shm | consumer | 20.5 s | 30,072 | write, fsync, futex (≈ 1 each per update) |
| io-intensive | unix | producer | 19.4 s | 10,136 | **sendto 10,000**, write 66, read 26 |
| io-intensive | unix | consumer | 20.0 s | 30,106 | write, recvfrom, fsync (≈ 1 each per update) |
| io-intensive | net | producer | 0.56 s | 10,135 | **sendto 10,000**, write 66, read 26 |
| io-intensive | net | consumer | 19.8 s | 30,108 | write 10,066, recvfrom 10,003, fsync 10,001 |
| *io-intensive* | *net-iovec* | *producer* | *0.51 s* | *292* | *writev 157*, write 66, read 26 |
| *io-intensive* | *net-iovec* | *consumer* | *20.7 s* | *20,266* | *write 10,066, fsync 10,001, readv 161* |

The last two rows are the starter's `net-iovec` variant (`io-intensive/net-sock-iovec`), used in experiment E1.

## Q1. Which IPC mechanism makes the most system calls, and why?

**The answer depends on the workload and role.** Unbatched sockets make the most calls in market-data. In io-intensive the shm producer makes 19,962 calls versus 10,135 for TCP because of synchronization.

- **One update, one kernel entry.** With sockets, every message crosses the kernel:
  - market-data: 100 updates give 100 `sendto` and 101 `recvfrom`. The 101st `recvfrom` returns 0, which is the EOF.
  - cpu-intensive TCP: 10,000 values give 10,000 `sendto` and 10,001 `recvfrom`.

  Market-data socket runs have 138–148 calls, against 39–44 for shm. Other calls include loader and libc setup, output and cleanup.
- **Batching changes the count, not the mechanism.** The cpu-intensive UNIX producer computes all values first and then sends them with `writev` in groups of 1,024. That gives **10** `writev` for 10,000 values (⌈10,000/1,024⌉ = 10), and the consumer does 10 `readv`. The same work over TCP, sent one value at a time, costs 10,042 calls. The difference comes from how the program groups data, not from UNIX vs TCP.
- **Shared memory transfers data with ordinary loads and stores,** so it needs no per-update syscall. This is explained in Q2.
- **I/O consumers** make about 30,000 calls in each of the three required variants. They write the log and call `fsync` for every update. Sockets receive data through `recvfrom`. The shm consumer reads the shared buffer and uses `futex` for synchronization.
- **Two smaller effects show up in the counts:**
  - 66 `write` calls in the I/O programs come from buffered `printf` progress lines;
  - the 26 `read` calls come from `fgets` reading the input file through a buffer.

## Q2. Why does `shm` behave differently from the sockets?

**Setup versus steady state.**

- **The market-data shm consumer makes 39 calls.** They include mapping the shared object, libc startup, output and cleanup. After `mmap`, a memory load can read an update without a syscall. A syscall trace therefore cannot count those transfers.
- **The shm producer can finish before the consumer starts.** The market-data shm producer lives only **0.4 ms**:
  - it reads 100 updates into a buffer of 100 slots;
  - it checks for a full buffer *before* each insert, so it never has to wait;
  - it sets `finished` and exits, long before the consumer starts 500 ms later.

  The consumer then reads the shared object that the producer left behind. Our launch protocol (exec = time zero) shows that the short lifetime is real and not a late attach.
- **Socket producers have to meet their peer.** The market-data TCP and UNIX producers live ~501 ms. Their `accept` lasts **500.7 ms**, of which **500.7 ms is blocked**, according to our scheduler phases. That is the launcher delay, not transfer cost. The 100 `sendto` calls that follow take 0.1–0.4 ms in total.
- **When the two sides wait for each other, shm enters the kernel through `futex`.** In io-intensive, the consumer is slow because of the `fsync` after every update. The shm producer then fills its 100 slots and blocks in `pthread_cond_wait`. The mutex and condition variable are process-shared, so they live in the shared memory.

  The result is **19,830 `futex` calls (≈ 2 per update)**:
  - 9,888 fall in the 1–10 ms bucket. Their timing is consistent with backpressure from the consumer. The initial roughly 503 ms wait also includes the intentional startup delay.
  - the producer is **blocked for 19.26 s of its 19.9 s** lifetime.

  Shared memory avoids the kernel for the *data*. It does not avoid it for the *waiting*.
- **Sockets wait too, but the kernel's buffers decide when.** With the same slow consumer, the io-intensive producers behave differently by transport:
  - **UNIX.** The producer lives **19.4 s** and is blocked for **19.37 s**. It has **48 calls ≥ 10 ms**: 47 `sendto` and one `accept`. Its 10,000 `sendto` calls take **18.9 s** in total, so it blocks on back-pressure, sending only as fast as the consumer can `fsync`.
  - **TCP.** The same 10,000 `sendto` calls take **0.03 s**, with a single call ≥ 10 ms (the `accept`). The producer exits after **0.56 s**.

  The likely reason is the kernel's send-buffer accounting. A UNIX stream socket charges each queued message with its buffer overhead, so a few hundred small messages fill the send buffer. TCP coalesces small writes into segments, and 10,000 short updates fit in its buffers. This explanation is not measured directly; the measured part is where each producer waits and for how long.
- **Without contention there is no kernel wait at all.** The cpu-intensive shm consumer polls the shared counters:
  - 39 syscalls in 101.7 s;
  - 100% CPU;
  - 599 switch-outs with 0 ms blocked and 8.6 ms runnable. A switch-out while ready can also result from yielding.

## Q3. How does the histogram change between `cpu-intensive` and `io-intensive`?

Bucket counts, with each bucket's share of calls in parentheses:

| run | <10 µs | <100 µs | <1 ms | <10 ms | ≥10 ms | CPU % of lifetime | blocked |
|---|---:|---:|---:|---:|---:|---:|---:|
| cpu net consumer | 10,018 (99.8%) | 19 (0.2%) | 0 | 1 | 0 | 100.0% | 1.2 ms |
| cpu unix consumer | 36 (76.6%) | 10 (21.3%) | 0 | 0 | 1 | 52.5% | 11.12 s |
| cpu shm consumer | 37 (94.9%) | 2 (5.1%) | 0 | 0 | 0 | 100.0% | 0 |
| io net consumer | 9,835 (32.7%) | 10,155 (33.7%) | 117 (0.4%) | **9,994 (33.2%)** | 7 | 9.1% | 17.84 s |
| io unix consumer | 7,482 (24.9%) | 12,537 (41.6%) | 87 (0.3%) | **9,991 (33.2%)** | 9 | 9.0% | 18.03 s |
| io shm consumer | 127 (0.4%) | 19,840 (66.0%) | 105 (0.3%) | **9,986 (33.2%)** | 14 | 10.0% | 18.28 s |

**CPU-intensive consumers spend 52.5–100% of their lifetime on CPU.** Much of the computation takes place in user space. The UNIX consumer also spends substantial time waiting for its peer. The only slow call is a wait for the peer:
- the UNIX consumer has one `readv` of **11.12 s**, 11.12 s of it blocked, because the producer computes *all* values before sending any;
- the UNIX consumer therefore lives 23.4 s, but its TCP counterpart lives only 12.3 s, because the TCP producer sends each value as soon as it is computed and the consumer computes in parallel (only 1.2 ms blocked).

That is a pipelining effect, measured with the scheduler phases.

**In io-intensive, `fsync` dominates the 1–10 ms bucket.** In the TCP consumer it accounts for 9,993 of 9,994 calls in this range. The remaining call is `connect`.
- Each consumer does 10,001 `fsync` (`SYNC_INTERVAL` = 1, plus a final one), and about 9,990 calls land in `<10 ms`.
- The per-syscall breakdown agrees. In the TCP consumer, `fsync` takes 18.67 s of syscall time and `write` 0.50 s, while `recvfrom` (10,003 calls) takes only 0.07 s.
- The process is on CPU only ~9% of the time and **blocked 18 s of 20 s**.
- The slow events show the block directly. The slowest `fsync` (event #9420 in the shm consumer) lasted 73.47 ms: 73.36 ms blocked, 0.10 ms running, 0.02 ms runnable.

The event data associate much of the long wait with persistence. A histogram alone cannot identify which resource caused a thread to block.

**Storage and environment matter.** The interrupted laptop run `io-intensive-shm-consumer-0ab7eba7a534` saved 5,750 `fsync` events with median 49.26 ms and mean 69.91 ms. At that mean, 10,000 calls alone would take about 699 s, beyond the 600 s timeout. This extrapolation assumes the remaining calls resemble the observed ones. Two completed shm consumer runs lasted 65.3 s (laptop, `…-88bc2b6cdade`, 30,007 calls) and 20.5 s (`racheta`, 30,072 calls). These runs do not isolate storage from other host differences.

## Bonus coverage

Status of every item in the official bonus list. "Done" means implemented, verified and documented below.

| Official bonus item | Status | Section |
|---|---|---|
| CPU time and CPU utilization | Done | [B1](#b1-scheduler-correlation-cpu-time-blocked-vs-runnable-context-switches-migrations) |
| Context switches and CPU migrations | Done | B1 |
| Runnable delay (waiting for a CPU) | Done | B1 |
| Off-CPU time, split into runnable vs blocked | Done; also per slow call, adding up exactly | B1 |
| Page faults (minor / major) | Done, with in-syscall faults and handling-time histogram | [B3](#b3-page-faults-minor-major-in-syscall-handling-time) |
| Per-syscall breakdown | Done | [B2](#b2-per-syscall-breakdown-and-slow-call-events) |
| Ring buffer for individual events | Done, with loss accounting | B2 |
| Latency alerts with evidence: which syscall, how long, was the thread waiting for a CPU | Done: threshold events carry tid, return value and phases; `pulse analyze` turns them into findings | B2, [B5](#b5-pulse-analysis-tools-uv-run-pulse-), [E2](#e2-experiment-explaining-a-slow-call) |
| Top N slowest syscalls | Partly: the slowest calls above the threshold, over a whole run or a chosen window (`pulse summary`, TUI, web), not a fixed per-interval list from the observer | B5 |
| Command-line options: interval, output file, duration | Done | [B4](#b4-observer-command-line-options) |
| Script that plots the results | Done: a web UI and a terminal UI over the recordings; the CLI and terminal UI also read the `results/*.json` grading files directly | B5 |
| Comparison with an existing tool (`strace`) | Done: 39 of 39 calls identical in order and errno, evidence in `results/bonus/strace/` | [Why the numbers can be trusted](#why-the-numbers-can-be-trusted) |
| Measure the overhead of the observer itself | Done: per syscall, on the target, on unobserved processes and per ring-buffer event; it led to a 34% reduction for unobserved processes | [B6](#b6-overhead-of-the-observer-and-a-measured-improvement) |
| RSS, per-file I/O, block I/O latency, thread lifecycle events, stack traces, several processes, log levels, application-level metrics | Not attempted | n/a |

## Bonus features

### B1. Scheduler correlation: CPU time, blocked vs runnable, context switches, migrations

**What it does.** When both thread snapshots are available, a slow syscall event carries `running_ns`, `blocked_ns`, `runnable_ns` and `unknown_ns`. These sum to `duration_ns`. A sample with consistent scheduler coverage also includes
- `cpu_time_ns` (cumulative) and `cpu_percent`;
- `blocked_ns` and `runnable_ns` (off-CPU time, split);
- `context_switches` and `migrations`.

**How.** `tp_btf` hooks on `sched_switch`, `sched_wakeup`, `sched_wakeup_new` and `sched_migrate_task` keep one state per target thread: running, runnable, blocked or unknown. Threads are matched by `task->tgid`, because the task running on the CPU during a wakeup is usually another process. At syscall entry and exit the program takes a snapshot of the thread's clocks, and the difference gives the phases.
- If a split does not add up exactly, it is not published.
- An ambiguous history, such as a missed wakeup, is charged to `unknown` instead of being guessed.
- The hooks load only in full mode. Basic mode and the 7 grading fields are unchanged.

The code is in `observer/sched_account.h`, `observer/sched.c` and `observer/observer.bpf.c`.

**How it was verified.**
- **Rootless.** `bazel test //observer:sched_test` runs 12 transition cases, using the same header as the BPF program.
- **Live.** `python3 scripts/sched_check.py` runs a probe with known behaviour on kernel 7.0.0-44:
  - a 2.5 s `clock_nanosleep` was split into 2500.105 ms blocked, 0.007 ms running and 0.003 ms runnable;
  - a following compute loop showed 99.95% CPU;
  - at nice 19 with three contenders, the original combined sleep population was 67.8% runnable. That included a 100 ms warm-up, which the revised check excludes.
- **Second kernel.** The same code also ran on WSL2 6.6.87, in the io-intensive runs.

**Example output** (io net consumer, sample 10):
```json
{"start_ns": 9006169994, "elapsed_ns": 1000750066, "syscall_count": 1585,
 "syscall_duration_histogram": [523, 532, 3, 526, 1],
 "syscalls": [{"name": "fsync", "count": 527, "total_ns": 946551143, ...}, ...],
 "scheduler": {"cpu_time_ns": 918359645, "cpu_percent": 9.1106,
               "blocked_ns": 901579396, "runnable_ns": 8085668,
               "context_switches": 1059, "migrations": 4}}
```
In one second, 527 `fsync` calls took 0.95 s of syscall time and the process was blocked 0.90 s. That is the I/O-bound picture from Q3 in a single line.

### B2. Per-syscall breakdown and slow-call events

**What it does.** Full-mode samples can include `syscalls` (count, errors, total and max time per name) and `duration_bins` (power-of-two bins). Every call ≥ `--threshold-ns` is sent through the ring buffer as a `slow_syscall` event with tid, return value and phases.
- `eligible_events` and `dropped_events` disclose any loss; there was none in all 20 runs.
- Checked against `strace` (39 of 39 calls identical) and against a calibration workload with known syscalls (`calibration/`): 10,998 of 11,000 expected calls landed in the right bucket, and 1,000 of 1,000 errors were reported.

**Example:**
```json
{"event": "slow_syscall", "id": 9420, "pid": 60358, "tid": 60358, "syscall": "fsync",
 "start_ns": 18902276985, "duration_ns": 73471943, "ret": 0,
 "phases": {"running_ns": 97836, "blocked_ns": 73356299, "runnable_ns": 17808, "unknown_ns": 0},
 "context_switches": 2}
```

### B3. Page faults: minor, major, in-syscall, handling time

**What it does.** In full mode, every sample gets a `page_faults` object for that interval:
- `total`, `minor` and `major`;
- `in_syscall`: faults taken while a syscall of the same thread was running, such as `copy_to_user` touching a fresh buffer;
- `duration_histogram_us`: handling time, using the syscall bucket edges (<10, <100, <1000, <10000, ≥10000 µs).

**How.** `fentry`/`fexit` hooks on `handle_mm_fault`, the function that resolves every user fault and `get_user_pages` fault, and that returns the classification. Counting copies `mm_account_fault`, which feeds the kernel's own `min_flt` and `maj_flt`:
- an attempt that returns `VM_FAULT_RETRY` is not counted, and its retry is;
- faults that fail (`VM_FAULT_ERROR`) are not counted;
- a fault is major if it returned `VM_FAULT_MAJOR` or was a retry.

Handling time runs from the first observed attempt to completion and can include waiting for I/O. If the kernel cannot attach the fault hooks, the observer warns and continues without page fault fields.

**How it was verified.** `python3 scripts/fault_check.py` (kernel 7.0.0-44, recording `results/bonus/faults-check-d6857695`) runs a probe whose faults are known. Its three phases are separated by sleeps longer than 1 s:

| interval | probe does | minor | major | in_syscall | handling time (µs buckets) |
|---|---|---:|---:|---:|---|
| 0 s | touches 20,000 anonymous pages (`MADV_NOHUGEPAGE`) and writes a 1,000-page file through `mmap` | 21,051 | 1 | 0 | 21,024 under 10 µs |
| 1 s | reads the 1,000 pages after `fsync` + `POSIX_FADV_DONTNEED`, with readahead off (`MADV_RANDOM`) | 0 | **1,000** | 0 | 974 in 10–100 µs, 24 in 0.1–1 ms, 2 slower |
| 2 s | `pread` of 256 pages into an untouched buffer | 259 | 0 | **256** | 257 under 10 µs |

- **Cross-check against the kernel.** In total the observer counted 21,310 minor and 1,001 major faults. The probe's own `getrusage()` reported 21,378 minor and **1,001** major. The 68 extra minor faults belong to `/bin/sh`, which runs in the same process before it `exec`s the probe, while the observer starts counting at the exec.
- **Unit checks.** `pytest` covers parsing, merging across samples and the validator rules: `total = minor + major`, histogram + `untimed` = `total`, and `in_syscall` ≤ `total`.

**Example output** (interval 1, the major-fault phase):
```json
{"start_ns": 1001518295, "elapsed_ns": 1000945918, "syscall_count": 3,
 "page_faults": {"total": 1000, "minor": 0, "major": 1000, "in_syscall": 0, "untimed": 0,
                 "duration_histogram_us": [0, 974, 24, 1, 1]}}
```

**What it shows.**
- The probe made only 3 syscalls in this interval and incurred 1,000 major faults while reading a memory mapping. Syscall counts alone miss this activity.
- The faults during start-up (interval 0) are normal initialisation, not memory pressure. That is why counts are per interval and should be read next to the process phase.
- Most major faults took 10–100 µs. The trace records kernel classifications and durations. Physical read counts, placement on disk and drive cache hits remain unknown.

**Limitation.** The graded runs were recorded before this feature, so their recordings have no `page_faults`.

### B4. Observer command-line options

```
observer PID [--interval-ms N] [--duration-s N] [--output FILE] [--wait-exec [--threshold-ns N]]
```
- `--interval-ms`: sampling interval, 10 ms to 1 h. The default is 1000, as the assignment requires.
- `--duration-s`: stop after N seconds. The last sample closes exactly at that point.
- `--output FILE` creates a new file after startup and refuses to overwrite an existing capture. The benchmark can use `/dev/null`. The `READY` handshake stays on stdout.
- `--help`; invalid values are rejected with a specific message and exit 1.

Parsing uses `getopt_long`. The runner protocol (`--wait-exec`, `--threshold-ns`) is unchanged.

**How it was verified.** `scripts/fault_check.py` attaches to a sleeping process with `--interval-ms 250 --duration-s 2 --output FILE`. The observer exited 0 after 2.26 s and wrote exactly **8** samples to the file, with nothing on stdout. The 0.26 s above 2 s is sudo and BPF load time before the observer's clock starts. Every invalid input (no PID, two PIDs, interval below 10 ms, non-numeric values, duration 0, `--threshold-ns` without `--wait-exec`, unknown option, unwritable output path) was tried by hand and rejected.

### B5. PULSE analysis tools (`uv run pulse ...`)

Running **`uv run pulse`** opens a form for a Linux executable and optional arguments. F2 opens the file picker. Enter starts the program with the observer attached before exec. **Overview** shows elapsed time, the distribution of thread time and the slowest recorded call. Enter opens its phase breakdown and a suggested experiment. E reveals the measurements behind the finding. **Slow calls** lists recorded calls over budget and **Timeline** lets the reader step through samples. The dashboard switches from live capture to replay on exit.

For example, launch `/usr/bin/sleep` with argument `2`. In a WSL2 check the observer recorded 108 system calls. The `clock_nanosleep` event lasted 2.000791 s, including 2.000754 s blocked. This is expected for a deliberate sleep. A budget violation alone does not establish a performance bug.

The launcher profiles a single process and its threads with standard input closed. It keeps program output separate from the event stream and leaves grading files untouched. The supplied paired workloads still use `run.sh`. See [docs/TUI.md](docs/TUI.md) and [docs/WEB.md](docs/WEB.md).

- **`pulse summary <recording>`**: totals, histogram, tail percentiles and the slowest calls with their phases. For percentiles it uses exact values from the events when it can, and otherwise reports an interval from the bins, labelled as such.
- **`pulse analyze <recording>`**: findings with evidence pointers (JSON pointers into the recording), alternative explanations and a testable next experiment. For example, on the market-data TCP producer:
  > *"The slowest, accept at 500.706ms, was mostly blocked. The thread spent 500.693ms of 500.706ms blocked."* Next experiment: *"Repeat with the peer process sped up or slowed down and check whether the blocked time follows it."*
- **`pulse compare A B`** and **`pulse check`**:
  - `compare` shows metric deltas between two runs and lists the configuration differences.
  - `check` is a regression check. It needs at least 3 runs per side and returns exit codes 0, 1 or 2. Limits are compared with exact fractions.
- **`pulse replay` / `pulse live`**: a Textual terminal UI with an interval view, a sparkline, a list of incidents above the budget and details for each call.
- **`pulse web`**: a local, read-only web view of all recordings. It has:
  - an overview matrix with a sparkline per run;
  - per run: syscalls over time, time per interval split by phase, page faults, the histogram and tails, grouped findings with clickable evidence, and the slowest calls;
  - side-by-side comparison of two runs.

  Every number comes from the same `pulse.core` code as the CLI, so the views cannot disagree. It uses only the Python standard library and plain SVG, without a CDN.

### B6. Overhead of the observer, and a measured improvement

**What it measures.** How much slower a process gets because it is being observed. It also measures how much slower **other** processes get, because the syscall tracepoints are global, and what a ring-buffer event costs.

**Measurement scope.** The two benchmarks used kernel 7.0.0-44 on the laptop. Both predate the change to interval accounting. Run `python3 scripts/overhead_check.py` for a current measurement.

- **Workload.** A probe makes 3,000,000 empty syscalls (`getpid`) and times them with the vDSO clock, which is not a syscall. An empty syscall is the worst case: everything the observer adds is visible.
- **Rounds.** All configurations run **interleaved** (none, basic, full, …, then again), 5 rounds each, so drift in machine state affects all of them alike.
- **Output.** Observer output goes to `/dev/null` through `--output`, so terminal speed is not measured.

Results after the prefilter (`results/bonus/overhead.json`, revision `1d23145`):

| configuration | median ns/call | 5 runs (min..max) | added per syscall | slowdown of an empty syscall |
|---|---:|---|---:|---:|
| no observer | 475.8 | 471.0..480.9 | n/a | 1.00× |
| observer, basic mode (TODO 1–6), on the probe | 873.9 | 872.7..891.0 | **+398 ns** | 1.84× |
| observer, full mode (threshold 100 µs, as in the campaign), on the probe | 914.4 | 908.0..923.8 | **+439 ns** | 1.92× |
| observer, full mode, threshold 0: **every call is also a ring-buffer event** | 1134.7 | 1130.5..1139.3 | **+659 ns** | 2.38× |
| observer, full mode, on **another** idle process | 611.7 | 610.0..614.7 | **+136 ns** | 1.29× |

The runs of one configuration differ by about 2%, while the configurations differ by 29–138%, so the differences are not noise.

**What it shows.**
- **Every process pays something.** `raw_syscalls/sys_enter` and `sys_exit` fire for every process on the machine, and our program has to run each time to reject the ones it does not observe.
- The basic target and full other-process medians differ by 262 ns. Changing both target and mode makes it impossible to isolate the hash operations by subtraction.
- **Full mode adds 41 ns per call** over basic: the per-syscall statistics and the duration bins.
- **A slow-call event costs ~220 ns** (full-every − full). In the campaign, events are emitted only for calls ≥ 100 µs, which take far longer than 220 ns themselves.

**The improvement we made from this measurement.** The first measurement (`results/bonus/overhead-before-prefilter.json`, revision `b91e3cc`) showed that an **unobserved** process paid **+205 ns** per syscall. The cause was that every syscall of every process went through `bpf_get_ns_current_pid_tgid`, the PID-namespace lookup, before being rejected.

We added a pre-filter (`other_process()` in `observer.bpf.c`). Once the target's kernel TGID is known (at `exec`, or from its first syscall in attach mode), any other process is rejected with one cheap `bpf_get_current_pid_tgid()` comparison. The page-fault hooks use the same filter.

| cost per syscall | before (`b91e3cc`) | after (`1d23145`) |
|---|---:|---:|
| unobserved process | +205 ns | **+136 ns (−34%)** |
| observed process, basic | +392 ns | +398 ns (unchanged within noise, as expected) |
| observed process, full | +430 ns | +439 ns (unchanged within noise) |

The remaining 136 ns includes tracepoint entry, BPF execution and the filter itself.

After the change, `sched_check` and `fault_check` were run again and passed with the same numbers as before: 2500.253 ms blocked, 73.7% runnable, and 1,001 major faults against `getrusage`'s 1,001. `correctness_check` was first run on this version too.

**Estimated effect on the graded workloads.** Added time = syscalls per second × 439 ns (full mode). This rests on two assumptions:
- every syscall pays what an empty one pays;
- the per-call cost measured on the laptop also holds on `racheta`, where the io-intensive runs were recorded.

| process | approximate rate or volume | added time | share of runtime |
|---|---:|---:|---:|
| io-intensive net producer (10,135 calls in 0.56 s) | 18,171 /s | 8.0 ms per s | **≈ 0.8%** |
| io-intensive consumers (net, unix, shm) | ≤ 1,617 /s | ≤ 0.71 ms per s | **< 0.1%** |
| cpu-intensive net producer | 10,042 calls | ≈ 4.4 ms over 11.7 s | ≈ 0.04% |
| market-data shm consumer | 39 calls | ≈ 17.1 µs over 435 µs | ≈ 3.9% |

The I/O TCP consumer emitted 10,118 events. At 220 ns per event, those would add roughly 2.2 ms over 19.8 s. The short shared-memory consumer shows why even a few calls can matter. These are illustrative estimates of syscall cost. The benchmark cannot establish an end-to-end overhead bound for any graded run.

### E1. Experiment: TCP batching (`net` vs `net-iovec`, io-intensive)

`pulse compare` output, consumers:

```
metric                           A             B    change
calls                       30,108        20,266    -32.7%
cpu_ns                     1.7973s      1.76632s     -1.7%
blocked_ns                17.8436s      18.7989s     +5.4%
context_switches            20,114        20,114     +0.0%
```

**Producer.** It went from 10,135 to **292** calls: **157 `writev`**, exactly the ideal ⌈10,000/64⌉. Its lifetime barely changed (0.56 s vs 0.51 s), because both versions spend ~500 ms blocked in `accept` waiting for the consumer.

**Consumer.** It went from 30,108 to 20,266 calls, because 10,003 `recvfrom` became 161 `readv`. But its lifetime did **not** improve (19.8 s vs 20.7 s), since both versions still perform 10,000 per-update log writes and syncs plus a final sync and `fsync` takes ~18.7–19.7 s.

Batching reduced transport calls. In these two runs, the consumer still spent most of its syscall time in `fsync`.

**Limitation:** one run per side, so this is an exploratory comparison, not a regression verdict.

### E2. Experiment: explaining a slow call

The slowest `accept` of the market-data TCP producer is event #1 in `market-data-net-producer-f8c0825ba731`, captured with threshold 100 µs and no events lost.
- It lasted 500.706 ms: **500.693 ms blocked**, 0.011 ms running and 0.002 ms runnable, with 1 switch-out.
- The largest phase is blocked, so the thread was waiting for an external event, not for the CPU. The event is the consumer connecting, which happens 500 ms later because of the launcher delay.
- **Testable follow-up:** change the delay in `scripts/run_workload.py` (`DELAY`). The blocked time should follow it one to one, while `sendto` time stays the same.

## Code quality

- **Observer.** It is split by responsibility:
  - `observer.bpf.c`: kernel side;
  - `main.c`: options, loop, output;
  - `detail.c`: per-syscall detail and events;
  - `sched.c` formats scheduler totals.
  - `sched_account.h`: the phase arithmetic.

  The arithmetic header is compiled into **both** the BPF program and a normal C unit test, so the logic that runs in the kernel is tested without root. Builds use `-Wall -Wextra`, and the test uses `-Werror`.
- **Defensive paths, with each failure visible rather than silent:**
  - a full map increments `start_failures`;
  - an unexpected return with no matching entry increments `unmatched_exits`;
  - a lost ring-buffer event increments `dropped_events`;
  - a scheduler split that does not add up is withheld;
  - a kernel without `fentry` runs without page faults and prints a warning.
- **Optional hooks are not loaded when not needed.** Basic mode and attach mode never load the system-wide scheduler or fault hooks.
- **Contracts.** Every output line is described by a JSON Schema (`docs/pulse-v1.schema.json`) and checked by `docs/validate.py`. The runner refuses a non-contiguous sample, an inconsistent histogram or an event count that disagrees with the kernel's counters.
- **Tests.**
  - Python regression tests (`uv run pytest`), covering parsing, statistics, diagnosis, CLI, TUI and web;
  - `sched_test`, with 12 cases;
  - live checks: `sched_check.py`, `fault_check.py`, `correctness_check.py` (strace, thread cleanup), `overhead_check.py` and `calibration/check.py`. `scripts/live_checks.sh` runs them all and keeps the log.
- **Assignment restrictions respected.**
  - The observer is C + eBPF + libbpf.
  - No metric is read from `/proc`.
  - The workloads are unchanged since the starter import (`git log 59f982d..HEAD -- market-data cpu-intensive io-intensive` is empty).

## How to run

All commands run from the repository root, or from the archive root, which works the same without `.git`. Anything that loads the observer needs root: the scripts call `sudo` themselves and ask for the password once.

**1. Prerequisites** (Ubuntu, as in the assignment):
```console
sudo apt install -y build-essential clang llvm libbpf-dev bpftool python3-jsonschema python3-jsonpointer
# Bazel via Bazelisk, see README.md "Setup"
ls /sys/kernel/btf/vmlinux        # the kernel must expose BTF
```

**2. Build and test, without root:**
```console
bazel build //...                       # observer, workloads, test programs
bazel test //observer:sched_test        # the BPF phase accounting, as a normal C test
```

**3. One run, as in the assignment:**
```console
./run.sh market-data shm consumer
./run.sh io-intensive net producer      # role: consumer (default) or producer
./run.sh cpu-intensive unix consumer --basic   # only the 7 required fields, no extra hooks
```
Named runs print their paths. In a checkout they write to `results/`. In either packaged ZIP they write to `run-results/`.

**4. Everything at once:**
```console
./run_all                               # evaluator path: check, build, test, all 20 runs, verdict table, interfaces (~7 min)
./run_all --no-cpu                      # the same without cpu-intensive (14 runs, ~3 min)
./run_all --quick                       # the same, market-data only (~1 min)
./build_and_run.sh                      # build, unit test, all 18 runs + net-iovec, then campaign_check
./build_and_run.sh market-data          # one workload only
```
Expect a few minutes: io-intensive takes about 20 s per run on an SSD, and much longer on a rotating disk (see Q3). The campaign script keeps logs, a manifest and provenance under `run-results/campaign/<time>/` in the packaged ZIP.

**5. The observer by hand,** attached to any process:
```console
sudo bazel-bin/observer/observer <PID>                                     # one JSON line per second, Ctrl-C to stop
sudo bazel-bin/observer/observer <PID> --interval-ms 250 --duration-s 10 --output out.jsonl
bazel-bin/observer/observer --help
```

**6. Check the results.** These scripts check the committed files and need no root:
```console
python3 -B scripts/campaign_check.py --iovec  # every results/*.json matches one complete recording
python3 -B docs/validate.py results/recordings/<run>
python3 -B scripts/report_tables.py     # regenerates every table in this report
python3 calibration/check.py results/calib.json
```
To record the calibration file again:
```console
bazel-bin/calibration/calib 66 & sudo bazel-bin/observer/observer $! --duration-s 65 --output /tmp/pulse-calib.json
```

**7. Checks against independent references** (root, about 4 minutes in total). The paths in the comments apply to a checkout. The ZIP puts these files under `run-results/`.
```console
./scripts/live_checks.sh                # runs all of the following, log in results/bonus/live-checks.log
python3 scripts/sched_check.py blocked cutoff runnable
python3 scripts/fault_check.py          # B3 + B4: page faults vs getrusage, CLI options
python3 scripts/correctness_check.py    # strace comparison, TODO 4 thread cleanup
python3 scripts/overhead_check.py       # B6 -> results/bonus/overhead.json
```

**8. Analysis tools** (optional, need [uv](https://docs.astral.sh/uv/)):
```console
uv sync && uv run pytest
uv run pulse summary results/recordings/<run>
uv run pulse analyze results/recordings/<run>
uv run pulse replay results/recordings/<run>     # terminal UI
uv run pulse web                                 # http://127.0.0.1:8000/
```

**9. The submission archive:**
```console
python3 scripts/package.py              # offline bundle in dist/PULSE.zip
make zip                                # committed snapshot in dist/jumptrade-pulse.zip
```

Build these archives from a Git checkout. The offline bundle includes all files under `results/`, even ignored diagnostic runs. Review logs before sharing. The Makefile builds from the last commit and includes a second copy of committed results in `artefacts/results/` and the commit ID in `REVISION`. It needs an internet connection for first-time dashboard setup.

## Limitations

- **Hardware.** The I/O workload ran on a different machine and kernel from the other workloads. We compare IPC variants within each workload.
- **Single runs.** Every configuration was measured once. Both counts and timings can vary.
- **Separate executions.** Producer and consumer were measured in separate executions, so their timelines must not be compared point by point.
- **Phases are totals only.** They show how much time went to each state, not the order of the transitions.
- **Scheduler hook cost is not isolated.** B6 measures the cost per syscall and per event. The cost of the scheduler hooks on a process that switches very often is part of the full-mode numbers, but is not measured on its own.
- **Optional data is withheld rather than published inconsistent.** The required totals are always complete, but the optional parts can be left out of a sample:
  - **Per-syscall breakdown.** It is left out of a sample whose map reads disagree with the mandatory totals. That happened in a few samples of two I/O runs, and in 2 of 46 samples of an earlier thread-test run.
  - **Scheduler totals.** An older reader retried per-thread map reads when workers exited. Raising the retry count from 8 to 64 restored all 46 samples in `threads-check-e8207140`. The current reader uses closed per-CPU banks, so that retry loop is gone. It withholds scheduler totals when the phase history is incomplete or inconsistent.
- **Page faults are not in the graded runs.** The feature was added after the campaign, so it is demonstrated on a dedicated probe (B3), not on the 18 workloads.
