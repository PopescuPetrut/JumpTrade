# PULSE | Six-hour build plan

**Demo question** — Two syscalls took 12 ms each. Was the thread blocked, waiting for CPU time, or running? Select a spike, replay the evidence, then compare a second run against a latency budget.

The [assignment](../README.md) defines grading. The [v1 contract](recording-schema.md), [fixtures](fixtures/) and [validator](validate.py) are available now. The collector supports synchronized launch, per-syscall breakdowns, duration bins and slow-call events. Full mode adds scheduler clocks and optional fault hooks. See [current verification status](STATUS.md), [terminal](TUI.md) and [web](WEB.md).

## Team boundaries

| Owner | Files | First handoff |
|---|---|---|
| A · collector and experiments | `observer/`, `run.sh`, `scripts/`, `results/` | A real, validated short VM capture with a final sample |
| B · analysis and interfaces | `pulse/core/`, `pulse/tui/`, `pulse/web/` | Replay both fixtures, highlight the slowest call, compare budgets |
| Both | `docs/`, `REPORT.md` | Agree on contract changes together. A writes methods and limitations, B writes findings and demo steps. |

Use separate branches and merge small working changes. Develop in WSL. Pull the same revision into the Ubuntu course VM, check BTF, Bazel, Clang, bpftool and libbpf, then build and attach the example **in the first 15 minutes**. Only the observer needs tracing privileges. Run builds, workloads and interfaces as the regular user. No application source changes and no /proc sampling for eBPF metrics.

## Data path

```text
 unmodified workload -> Linux syscall + scheduler tracepoints
                              |
                 C eBPF programs and maps
                   |                  |
         per-CPU totals          slow calls via ring buffer
                   |                  |
                  C/libbpf collector (one target TGID)
                   |                  |
             samples.jsonl        events.jsonl      metadata.json
                   └──────────────────┴────────────────────┘
                                  |
                      Python recording reader
                                  |
                      shared analysis core ---- optional AI
                     /            |           \
            Textual TUI    local web API    reports / CI
                                  |
                            web viewer
```

The collector works without Python or a network. Keep the existing PID CLI and one JSON object per line on stdout. Logs go to stderr. The runner owns workload startup, readiness, result naming, process cleanup and exit status. The reader can tail complete lines live or iterate a saved recording. Pausing the UI never pauses collection. Both views use the same Python calculations. No database or second statistics implementation.

## Schedule and exit criteria

| Elapsed | A | B | Checkpoint |
|---|---|---|---|
| 0–0:15 | Smoke-test the VM and example | Validate fixtures, implement reader | Both can work independently |
| 0:15–1:15 | Six TODOs, synchronized launch, final flush | Textual overview, history, budgets, compare | A short SHM run is visible in replay |
| 1:15–2:30 | Start baseline matrix, add syscall IDs, fine histogram and slow-call stream | Incident list, scrubbing, tail bounds, A/B and regression checks | Inspect a real slow syscall |
| 2:30–4:00 | Scheduler correlation and loss counters | Decomposition view, local diagnosis, report tables | Reproduce and inspect a spike. Freeze the format. |
| 4:00–5:15 | Final VM matrix, overhead and TCP batching experiments | Analyze real captures, add web or AI only if core passes | All 18 results validated, report drafted |
| 5:15–6:00 | Review numbers and limitations | Rehearse replay and comparison | Commit results and report, rehearse offline |

Start long runs early. Serialize workload pairs because socket paths, ports, log files and shared objects are reused. Keep captures from different revisions separate. If time slips, cut AI, web and optional measurements first. Keep replay, honest latency decomposition and the graded submission.

## Capture correctness

The original starter runner attached the observer last. The [SHM producer](../market-data/shm/producer.c) only waits **before inserting into a full buffer**. Its 100 updates fit in [100 slots](../market-data/shm/include/utils.h). It never tries to insert number 101. It can exit during the runner's 500 ms sleep. The consumer can still read every update. The observer can't retrieve past calls such as the producer's mmap and close. The [current runner](../scripts/run_workload.py) attaches before the selected program starts.

1. Prepare the selected target as a stopped child before exec. Verify the stop, configure the observer for its PID and wait for explicit readiness after all hooks attach. Time out and clean up both children on failure. Never start a second connection to test socket readiness because the server accepts one client.
2. Always execute the producer binary first. When profiling the producer, resume it after attach, then start the consumer after the starter's 500 ms delay. When profiling the consumer, finish attaching to the stopped consumer **before** starting the producer. Resume the consumer after the same delay. The delay keeps the original startup convention and cannot guarantee readiness. Check both exit codes, even when the SHM producer has already exited successfully.
3. Use `sched_process_exec` as time zero for launch. Ignore launcher activity, including the return of that initial exec, whose entry predates the window. In PID attach mode start immediately after attachment and label coverage partial. Use the same monotonic clock for all measurements. Record target exit independently of ring-buffer delivery. For multithreaded programs the first thread exit does not establish process exit.
4. Sample once per second. On exit drain the ring, take the final snapshot and emit any remaining interval once, even for a run under one second. End it at the observed exit time. No artificial zero samples. Fail the launched experiment on missing boundaries, failed workload, timeout, empty recording or collector failure. An idle interval is valid inside a confirmed capture.
5. Report startup effects. A producer blocked in accept during the launcher delay measures that delay too. Separate setup from steady-state claims. Distinguish total process duration from the time spent exchanging updates.

## Collector design

- Filter by TGID, match syscall entry and exit by thread identity in a shared hash. Threads can move CPUs between entry and exit. On exit count matched calls, negative returns, duration buckets and optional per-syscall totals. Track missing starts, unmatched exits and thread cleanup separately. Sum per-CPU snapshots and subtract the previous snapshot.
- Keep aggregate counters for **all** matched calls. When duration ≥ threshold, increment `eligible_events` before reserving ring space. Count reservation failures in `dropped_events`. Poll continuously between sample deadlines. Reconcile both counters with the persisted events after draining. A write failure invalidates the run.
- In full mode the kernel also aggregates by syscall number and power-of-two duration bin. Two per-CPU slots alternate each interval so a previous maximum cannot carry over. User space sums counts, errors and total time across CPUs, takes the largest maximum and clears the inactive slot. The build generates names from the native ABI's syscall headers.
- Syscalls, scheduler transitions and faults share a monotonic cutoff and two alternating counter banks. A writer increments a per-CPU guard before reading the clock. An exit at the cutoff still belongs to the closing bank. After the cutoff, the reader waits for outstanding writers, copies the closed bank, clears its detail slot and arms the next deadline. If the reader falls behind, the next interval can be longer. The timed stop remains fixed.
- Each thread entering a state at time T subtracts T from that state’s balance and increments its open count. Leaving adds T and decrements the count. At a cutoff, sum across CPUs and banks, then add cutoff × open count. Exiting threads close their final span once. No process snapshot depends on walking a changing thread map.
- Build the mandatory count from the five histogram deltas. Emit optional per-call breakdowns and fine histograms only when consistent with that sample. Flag discrepancies in the run notes. Do not silently adjust totals or use missing bins as zeros.
- For each tracked TID maintain its current state and last transition time. On switch-out, charge running time, then enter runnable if preempted or still ready, otherwise blocked. On wakeup move blocked to runnable. On switch-in charge runnable delay and resume running. Include new-task wakeups. Use the event's target or prev/next TIDs, as the current task can be the waker. Count switch-outs, and optionally migrations. Clean up on thread exit.
- Save cumulative thread-state counters at syscall entry. At exit account for the open state and subtract that baseline. This handles calls spanning sample boundaries. If transitions are missing or inconsistent, mark decomposition unknown or partial. Never infer disk latency solely from a blocked fsync. Suppress process scheduler totals when the accumulated history becomes ambiguous.

## Product scope

**Required submission** — C/eBPF/libbpf, all six TODOs, each of three workloads × shm/unix/net × producer/consumer via run.sh, 18 committed JSON files and a short REPORT.md. Answer the three assignment questions with observed counts, distributions and explanations. For each bonus include method, example output, interpretation and limitations. Prepare a short presentation.

**Demo priorities**

1. Textual live view and replay. Space pauses, arrows seek, n/p jump between incidents, Enter opens the selected call, b sets a budget, d compares runs, ? shows keys. Show capture status, sample range, lost events and unavailable metrics. Playback reconstructs recorded observations only.
2. Incident view. Display per-syscall totals and the slowest calls. Split running, blocked, runnable and unknown time. Show proportions when only totals exist. Draw an ordered phase timeline only if transitions were recorded.
3. Tail explorer and latency budgets. Show p50/p95/p99/p99.9 bounds, sample size, threshold violations and dominant syscalls in the observed tail. Keep syscall latency separate from application latency.
4. A/B and regression testing. Compare per-message counts, rates, tail bounds, CPU and blocked time. Distinguish exploratory comparisons from repeatable regression checks. Report pass, fail or inconclusive with reasons.
5. Local diagnosis and observer overhead. Rank evidence-backed observations, offer a follow-up experiment and report measurement cost.

**Extensions** — The local read-only web viewer uses Python and SVG. Optional AI commentary on a selected recording. Migration and fault counters are available in full mode. Defer block-device attribution, RSS, stacks and process trees until the demo is reliable.

## Experiments and demo

- Test a short SHM producer, a quiet process and a known failed syscall. Verify the histogram sum, error count, no lost entries and a final snapshot. Inject a slow syscall across two sample boundaries. Expect one incident, charged on completion. Test CPU contention on one CPU and a sleeping call separately.
- For A/B compare the same 10,000 I/O updates over regular TCP and [vectored TCP](../io-intensive/net-sock-iovec/producer.c). Check measured send calls against 157 ideal batches of up to 64. Retries can increase counts. Both consumers still sync every update. The batched timestamps exclude batch accumulation and use one receive time per batch. Do not equate reported receive latency with end-to-end processing time.
- Normalize counts per completed update and disclose unequal work. CPU SHM uses 50,000 values × 5,000 sequences on the producer versus 10,000 × 3,000 on sockets. The [CPU UNIX producer](../cpu-intensive/unix-sock/producer.c) computes all values before sending them in [groups of up to 1,024](../cpu-intensive/unix-sock/include/utils.h). Its consumer reads the whole array before computing. The [CPU TCP producer](../cpu-intensive/net-sock/producer.c) sends each result immediately. Expect different overlap, wait times and syscall counts even with the same computation. Avoid ranking transports by raw runtime. Archive I/O logs before subsequent runs overwrite them.
- Measure overhead with the same launcher and workload, observer off/basic/full, UI off. Time the same start and end events outside the observer, exclude builds, warm up, interleave at least three repeats per mode, report median and range. Overhead % = 100 × (observed median / baseline median − 1). Keep negative values and disclose noise.
- Demo offline. Replay a real slow call, inspect evidence, change the budget, compare the two TCP variants and show overhead. If the hypothesis fails, show what the data actually says.

### Cross-check the SHM consumer with strace

Run `./run.sh market-data shm consumer --threshold-ns 0` from the repository root. Set `recording` to the directory printed by that run. Use the same binaries and host for both tools. Install `strace` if needed and run one workload pair at a time.

```bash
recording=results/recordings/market-data-shm-consumer-ef039d94b645  # replace with your run
(
    set -eu
    python3 docs/validate.py "$recording" results/market-data-shm-consumer.json
    trace=$(mktemp)
    echo "Saving strace output to $trace"
    (
        cd market-data/shm
        if [ -e /dev/shm/shm-object-name ]; then
            echo "SHM object in use or left over from an earlier run" >&2
            exit 1
        fi
        ../../bazel-bin/market-data/md-shm-producer >/dev/null
        strace -qq -o "$trace" ../../bazel-bin/market-data/md-shm-consumer >/dev/null
    )
    python3 scripts/compare_strace.py "$recording" "$trace"
)
```

The producer can finish first because all 100 updates fit in this buffer. Other workloads may need a concurrent consumer. The [comparison script](../scripts/compare_strace.py) checks call order and error numbers for one thread. It excludes the initial `execve` because its entry preceded capture and the final `exit_group` because it never returns. Separate runs can differ with scheduling or library versions. Use this check for coverage only. Tracing affects timings.

**WSL2 development result** (`market-data-shm-consumer-ef039d94b645`). All 39 comparable calls matched, with zero dropped events, unmatched exits or failed inserts. The consumer ran for 1.620 ms. Its slowest call was an `openat` at 48.667 µs, below the default 100 µs event threshold. The separate trace showed two expected failures. The loader checked for an absent optional `/etc/ld.so.preload` file (`ENOENT`) and `ioctl` checked whether stdout redirected to `/dev/null` was a terminal (`ENOTTY`). The sole `read` loaded part of libc. The consumer accessed packets through the shared mapping and made no `futex` calls in this run. Repeat on the course VM for the report.
