# PULSE | Collector handoff for the next coding agent

**12 December 2026 · JumpTrade OS hackathon · checkpoint `e61c37c`**

Mihai is building the eBPF collector for a two-person team. **Start with one real slow syscall whose elapsed time can be divided into running, blocked and runnable time.** The current collector already measures the duration and saves the event. Scheduler attribution is the next piece. Preserve the working syscall observer and the recording format.

## 1. Paste this into the next session

> I am Mihai, member A of the PULSE team. Read `docs/AGENT_HANDOFF.md`, starting with sections 2, 6, 7 and 8. Check the current Git state first. Continue implementing the collector in this checkout. We have working eBPF syscall statistics, synchronized launch, per-syscall breakdowns and loss-accounted ring-buffer events. Next implement scheduler correlation and per-call latency decomposition in full mode, then interval CPU and scheduling metrics where defensible. Use the existing v1 JSON fields. Test the transition logic without root, build with Bazel and verify the actual kernel behavior where possible. If sudo requires my terminal, give me the exact command and inspect the resulting files yourself. Preserve the seven grading fields, basic mode, the existing workloads and my teammate's work. Explain the important eBPF ideas in plain English. I handle Git commits and pushes. The final deliverables still include the 18 course-VM results and REPORT.md. If the deadline is close, prioritize those.

**For a fresh chat in this checkout** the file is available even before it is committed. **For a different clone or the course VM** transfer this file or include it in a commit first. A new clone also needs its own build and recordings.

| If you have time for only one thing | Go to |
|---|---|
| Establish what is already working | [Checkpoint](#2-checkpoint) |
| Recover the build or test environment | [Environment](#3-environment) |
| Understand the capture race and PID issue | [Capture mechanics](#4-capture-mechanics) |
| Check the evidence behind the current claims | [Verified runs](#5-verified-runs) |
| Edit the collector without breaking the UI | [Wire format](#6-wire-format) |
| Implement the next feature | [Scheduler plan](#7-scheduler-plan) |
| Prove the measurements | [Test plan](#8-test-plan) |
| Finish the graded work | [VM collection](#9-vm-collection) and [Report](#10-report-and-experiments) |
| Coordinate with the teammate and rehearse | [Demo](#11-demo-and-team-handoff) |
| Diagnose a problem or hand over again | [Troubleshooting](#12-troubleshooting) and [Final checklist](#13-final-checklist) |

## 2. Checkpoint

### Repository and working agreement

- Project directory in Mihai's WSL shell is `/home/mihai/Anul_2/SO/hackathon/JumpTrade`. Run commands below from the repository root unless a block changes directory.
- GitHub repository is `PopescuPetrut/JumpTrade`. The observed local branch `main` and local tracking reference `origin/main` both pointed to `e61c37ccbe467572eb57dcd48e81063c5577bd3c`. This is a snapshot. Check for newer teammate work before editing.
- Mihai commits and pushes. Leave changes unstaged unless he explicitly requests otherwise. Do not discard his results, rewrite history or change Git configuration. A teammate also works on the project. A divergence occurred earlier, so inspect the branch state before suggesting a push.
- The initial time budget was about six hours for two people. The actual time remaining is unknown. The user mentioned 12% of a usage indicator remaining when requesting this handoff. That figure is unrelated to the competition deadline.
- WSL is the development environment. The [assignment](https://cs-pub-ro.github.io/operating-systems/assignments/ebpf-observer/) and [local brief](../README.md) specify the Ubuntu 26.04 course VM for the experiments. No final VM measurements have been verified in this checkout.
- Mihai is learning eBPF. Explain a change in terms of the kernel event being measured, the data kept between events and the observable test. Keep updates short during the hackathon. Give exact commands when his terminal is needed. Never ask him to paste credentials.

```bash
git status --short --branch
git log -5 --oneline --decorate
git diff --stat
git diff --cached --stat
git ls-files results
```

At handoff the only pre-existing local changes were untracked `results/market-data-shm-consumer.json` and `results/recordings/market-data-shm-consumer-ef039d94b645/`. The earlier WSL producer result and basic recording are already tracked. An agent starting in a fresh clone may see only the producer. This handoff is a separate documentation addition.

| Commit | What to look for |
|---|---|
| `c390556` | Team responsibilities, architecture, synthetic fixtures and recording contract |
| `962254d` | Required observer, PID namespace handling, synchronized recording, early WSL producer data |
| `9ea5d4e` | Runner and smoke test scripts |
| `e61c37c` | Per-syscall statistics, fine bins, thresholded ring buffer, recorder checks and strace comparison |

### Division of work

| Owner | Scope |
|---|---|
| Mihai / A | `observer/`, `run.sh`, `scripts/`, capture correctness, scheduler tracing, WSL testing, VM experiments, overhead and method limitations |
| Teammate / B | Python analysis shared by replay and live views, Textual terminal UI, budgets, tails, diagnosis, A/B and regression views, optional web and AI layers |
| Both | Recording semantics, integration, experimental interpretation, report, presentation |

There was no `pulse/` or `web/` implementation on this branch at the checkpoint. That says nothing about the teammate's branch. Coordinate changes to fields with B. They can already build from [their guide](README.md) and [fixtures](fixtures/).

### Priority and grading

| Requirement from the brief | State and remaining action |
|---|---|
| Required observer, 50 points | All six TODOs implemented. Recheck after each scheduler change and run on the VM. |
| Analysis, 30 points | The 18 VM captures and root `REPORT.md` are outstanding. These need time even if bonus development goes well. |
| Code quality, 10 points | Keep the C code reviewable, preserve smoke tests and validators, explain timing and loss semantics. |
| Additional tasks, up to 30 points | Per-syscall breakdown, thresholded events, ring buffer, strace comparison are implemented. Add real evidence and limitations for each claimed feature. Scheduler metrics, replay integration and overhead still need work. |
| Presentation | Show a real incident, a comparison and the evidence supporting a diagnosis. Have an offline replay ready. |

**Time pressure decision.** If the VM is available, check it early and begin a baseline set on a known working commit while developing on WSL. Keep different revisions and modes labeled. If time runs out, keep the complete validated baseline, report its configuration and demonstrate newer features on separately identified runs. Cut optional web features, external AI and extra probes before jeopardizing the required results or report. The assignment offers a menu of bonuses, with no requirement to finish every item.

## 3. Environment

### Known working WSL setup

| Component | Observed value |
|---|---|
| OS and kernel | Ubuntu 24.04.4 LTS, `6.6.87.2-microsoft-standard-WSL2` |
| Compiler and Python | Ubuntu Clang 18.1.3, Python 3.12.3 |
| Bazel | Bazelisk at `~/.local/bin/bazel`, [.bazelversion](../.bazelversion) pins 9.3.3 |
| bpftool | `~/.local/bin/bpftool` resolves locally to `/usr/lib/linux-tools-6.8.0-155/bpftool`, version 7.4.0 |
| libbpf | `pkg-config --modversion libbpf` returned 1.3.0. The bpftool build reports its own libbpf version. |
| Kernel BTF | `/sys/kernel/btf/vmlinux` was available. Bazel generates `bazel-bin/observer/vmlinux.h` from the host. |

The WSL user config `~/.bazelrc` contains `build --action_env=BPFTOOL=/home/mihai/.local/bin/bpftool`. This solved a local tool lookup problem. Keep machine-specific paths out of the repo. Use the VM's native packages and its own kernel BTF. The [build instructions](../README.md#building-and-running) cover the VM packages and Bazelisk.

```bash
uname -r
command -v bazel clang bpftool python3
test -r /sys/kernel/btf/vmlinux
bpftool version
bazel build //...
./run.sh --help
```

A full build worked on WSL with 32 targets at this revision. A targeted edit can use `bazel build //observer:observer`. In a restricted agent shell the Bazel user cache may require filesystem approval. For a build that avoids changing the tracked lockfile, the earlier session used `bazel build --lockfile_mode=off //...`. The regular runner uses `bazel build //...`. Do not regenerate the project or install a custom WSL kernel merely because another environment has different tools.

### Checks that need no kernel privileges

```bash
python3 -B -m unittest -v scripts.test_recording
python3 -B docs/validate.py
python3 -B docs/validate.py results/*.json results/recordings/*
git diff --check
```

Use the results glob only when those files and directories exist and are finalized. For an isolated new recording pass its exact path. If validator imports are missing, install `jsonschema>=4` and `jsonpointer` in a virtual environment as described in [docs/README.md](README.md). The launcher itself uses Python's standard library.

### Commands requiring a real host with tracing privileges

```bash
python3 scripts/smoke_observer.py
./run.sh market-data shm consumer --threshold-ns 0
./run.sh market-data net producer
```

Run as the regular user. The scripts obtain sudo for the observer. The manual attach form is `sudo ./bazel-bin/observer/observer PID` with a real numerical PID. The normal attach CLI runs until interrupted. It prints seven-field JSON lines and sends diagnostic messages to stderr.

A separate agent shell may lack Mihai's interactive sudo authorization. Build and exercise rootless tests there, then have Mihai run the short commands above in his WSL terminal if needed. Read the resulting recordings directly from the shared checkout. Distinguish a successful compilation from an actual verifier load, tracepoint attachment and runtime measurement.

## 4. Capture mechanics

### The minimum eBPF mental model

A tracepoint is a place in the kernel where our program can run when something happens. A BPF map stores state between callbacks. A ring buffer transports selected individual records to the collector in user space. The kernel verifier checks the program before loading. A successful Clang compilation alone cannot test that step.

A syscall has an entry and, for a returning call, an exit. Save a monotonic timestamp for that thread at entry. Subtract it at exit. If the thread sleeps during the call, the clock keeps advancing. The current duration therefore includes time running, time blocked and time ready but waiting for a CPU. Only scheduler observations can separate these phases.

```text
run.sh -> scripts/run_workload.py -> stopped target process
                                  -> C observer -> attach eBPF programs
                                  <- READY
                                  -> resume target according to its role

kernel    syscall entry/exit -> shared start map + per-CPU totals
                            -> interval detail + optional ring event
          exec / exit       -> launch and exit times

observer  libbpf maps + ring + pidfd -> samples, events, final counters
runner    split stream -> metadata.json, samples.jsonl, events.jsonl
                       -> results/<workload>-<ipc>-<role>.json
teammate  recording reader -> live view, replay, diagnosis, comparison
```

### The shared memory race in numbers

The [market-data producer](../market-data/shm/producer.c) reads 100 updates. The [shared buffer](../market-data/shm/include/utils.h) has 100 slots. It checks for a full buffer **before the next insertion**. Before update 100, only 99 slots need be occupied. There is no update 101 to make the producer wait. It can set `finished`, close the mapping and exit. The shared object remains available for the [consumer](../market-data/shm/consumer.c) to open and read.

The old runner delayed 500 ms before starting the consumer and attached the observer late. In the first successful synchronized capture the producer lived only about 1 ms. The consumer could process every update even if the whole producer had already run before observation began. eBPF hooks cannot recover earlier syscall entry and exit events.

There is also a separate reason for a small syscall count. After setup the consumer reads shared memory through ordinary memory accesses. With no contention, synchronization can complete without a kernel wait. One update need not generate a `read` or `futex` syscall. Distinguish a correctly observed short lifetime from a late attachment by checking the launch and exit markers.

### How the launcher avoids the race

1. [run.sh](../run.sh) invokes [scripts/run_workload.py](../scripts/run_workload.py). The runner selects the right working directory because input paths are relative to the variant.
2. `start_stopped` starts a tiny shell that stops itself before `exec`. The runner verifies the stop with `waitpid`. The eventual program keeps the same PID.
3. `capture` starts the C observer with `PID --wait-exec` and an optional threshold. The observer loads and attaches the hooks, prepares the ring reader if enabled and flushes a private `READY` line. The runner waits up to 15 seconds for readiness.
4. The producer binary executes first. When profiling the consumer, the stopped launcher is already prepared before the producer starts. A 500 ms head start is preserved between starting the producer and consumer. No extra connection probes are used because these servers accept one client.
5. The target's `sched_process_exec` defines time zero. Ignore the return of that initial exec because the corresponding entry preceded the capture. A non-returning `exit_group` cannot supply a matched exit. Clean up the thread's pending state on thread exit.
6. [observer/main.c](../observer/main.c) polls the process pidfd and optional ring between deadlines. The pidfd signals whole-process termination. `last_exit_ns` comes from a target exit hook. Drain pending records, read the final counters and emit the last partial interval exactly once. A 1.6 ms lifetime is a valid single sample.
7. The runner checks process statuses, contiguous intervals, counts, event timing and final counters. It publishes the grading file only after success and finalizes metadata. A failed launch may leave a failed recording directory alongside a previous valid grading file. Always check the new run ID and status. The current workload timeout is 600 seconds.

### Code map

| Path | Functions and responsibilities |
|---|---|
| [observer/observer.bpf.c](../observer/observer.bpf.c) | `current_target`, `on_exec`, `on_sys_enter`, `on_sys_exit`, `on_thread_exit`, `duration_bucket`, `duration_bin`, `record_detail`, `emit_call` |
| [observer/observer.h](../observer/observer.h) | Shared C structs for stats, interval detail and binary ring records. Update both sides together when changing a struct. |
| [observer/main.c](../observer/main.c) | Parse arguments, namespace identity, BPF skeleton, ring and pidfd polling, `read_totals`, `stats_add`, `stats_sub`, `print_sample` |
| [observer/detail.c](../observer/detail.c) and [detail.h](../observer/detail.h) | Aggregate interval detail, check totals, resolve generated syscall names, serialize individual events and assign IDs |
| [observer/BUILD.bazel](../observer/BUILD.bazel) | Generate host BTF header, compile BPF object, generate skeleton and syscall table, link native collector with libbpf. Declare new headers in the proper targets. |
| [scripts/run_workload.py](../scripts/run_workload.py) | `start_stopped`, `capture`, `stream_rows`, `save_stream`, metadata, stream checks, process cleanup and output paths |
| [scripts/test_recording.py](../scripts/test_recording.py) | Seven rootless unit tests for event counts, boundaries, truncation, basic mode and grading format |
| [scripts/smoke_observer.py](../scripts/smoke_observer.py) | Controlled attach test using failed closes and 50 ms sleeps |
| [scripts/compare_strace.py](../scripts/compare_strace.py) | Offline comparison of single-threaded syscall names and errno values with a separate trace |

### Maps and measurement boundaries

- `syscall_start` is a shared hash keyed by the namespace-local TGID and TID packed into a 64-bit key. A thread can enter on one CPU and return on another. Its start must remain accessible across that move.
- `stats` is a per-CPU array with one key. User space allocates for all possible CPUs, sums cumulative counters and subtracts the previous snapshot. `syscall_count` is the sum of the five interval histogram buckets.
- `details` has two per-CPU slots. The collector flips the active slot, aggregates the old one and clears it. Interval maxima cannot be recovered by subtracting lifetime maxima. Changes across maps are not atomic. Optional bins or rows whose counts disagree with the mandatory totals are omitted and the runner records a note.
- `events` is a 1 MiB ring. For a qualifying call the kernel increments `eligible_events` before reserving space. A failed reservation increments `dropped_events`. Aggregate counters cover matched calls even if a ring event is lost.
- The current detail array covers syscall IDs 0 through 511. The build obtains names from the native syscall ABI. Unknown names can fall back to `nr_<number>`. An out-of-range call may lead to an omitted optional breakdown.
- The original attach path could show all zeros on WSL for an active test process. `stat("/proc/self/ns/pid")` supplies namespace device and inode for `bpf_get_ns_current_pid_tgid`. This is namespace identification only. Keep all process metrics in eBPF. An idle shell alone is a poor positive test.

## 5. Verified runs

These are WSL development measurements on specific executions. They are useful for regression checks. Capture the official results on the course VM.

| Observation | SHM producer | SHM consumer |
|---|---:|---:|
| Run ID suffix | `74d2e7de48de` | `ef039d94b645` |
| Mode | Basic | Full, threshold 0 ns |
| Duration | 1,000,734 ns | 1,619,886 ns |
| Matched calls | 44 | 39 |
| Negative returns | 2 | 2 |
| Unmatched exits / failed starts | 0 / 0 | 0 / 0 |
| Histogram | `[35, 9, 0, 0, 0]` | `[22, 17, 0, 0, 0]` |
| Detail | Disabled | 39 eligible, 39 saved, 0 drops |
| Metadata revision | `c390556…-dirty` | `9ea5d4e…-dirty` |

Both metadata files recorded complete launches with exec and exit seen. The runs predate their corresponding commits. Do not assign new revision IDs to old measurements. The two sides were measured in different launches.

### How to read the consumer result

The 39 events covered 19 distinct syscall names. Their durations summed to 439,869 ns. The remaining process lifetime cannot be assigned to user CPU or any other specific phase from these data alone. The maximum was 48,667 ns for an `openat`. A default 100,000 ns threshold would have selected **zero** events for those same timings. All calls would still contribute to the histogram.

The event stream reproduced both histograms, all per-syscall counts, errors, duration totals and maxima, and the seven grading fields agreed with the single sample. Nine `mmap` calls totaled 187,322 ns. Several mappings belonged to startup. The consumer had one `read` and no `futex`. A separate trace showed the read was for libc and a single buffered write emitted 2,490 bytes of output.

A separate `strace -qq` run produced 41 syscall lines. Removing the initial `execve` and final `exit_group` left 39 comparable calls. The comparison script matched their order and errno values. It also rejected a missing call, a changed errno and a truncated trace in negative checks. Repeat with the [exact strace procedure](architecture.md#cross-check-the-shm-consumer-with-strace).

| Event in this consumer run | Explanation supplied by the separate trace |
|---|---|
| 3, `access` returned −2 | The loader checked for optional `/etc/ld.so.preload` and got `ENOENT`. |
| 35, `ioctl` returned −25 | A terminal check on stdout redirected to `/dev/null` got `ENOTTY`. |

These two negative returns are normal in this execution. The eBPF records contain syscall names and signed return values. Argument paths came from strace. The earlier producer has no detailed events, so the cause of its two errors is unverified. Comparing separate runs establishes useful evidence about call coverage in this workload. Timings can change when a tracer runs.

### Recent checks

- The WSL attach smoke test reported intervals with approximately 76–79 calls, 19–20 failures and 19 calls in the ≥10 ms bucket. It passed. One unmatched exit appeared in the first interval, consistent with attaching during a syscall. Launch mode should avoid this particular late-attach effect.
- `python3 -B -m unittest -v scripts.test_recording` passed all seven tests. `python3 -B docs/validate.py` passed both synthetic recordings and the sample comparison. Both real recording directories and both grading JSON files passed separate validation at handoff.
- A grading file alone lacks duration, origin and loss metadata. A validator message saying lifetime coverage is unknown for that file is expected. Check its paired recording for coverage.

## 6. Wire format

Use [recording-schema.md](recording-schema.md) for semantics, [pulse-v1.schema.json](pulse-v1.schema.json) for exact keys and [validate.py](validate.py) for cross-record checks. The version is 1. The schema already has optional scheduler and phase objects. No format redesign is needed for the planned core feature.

### Three interfaces

1. **Public attach CLI** — `observer PID` emits one aggregate JSON object per line. Keep diagnostics on stderr.
2. **Private launch protocol** — `observer PID --wait-exec [--threshold-ns N]` emits `READY` once, then samples with relative times. Full mode interleaves `slow_syscall` records and ends with a `stream_end` carrying cumulative eligible and dropped counts. The Python runner consumes these messages. Avoid extra stdout banners or unexpected event types.
3. **Files** — `results/<workload>-<ipc>-<role>.json` contains JSON Lines with exactly seven keys, even though its extension is `.json`. Replay uses a unique sibling directory under `results/recordings/`. The next successful capture of the same combination replaces the grading file and retains previous recording directories.

The seven-field shape is fixed by `GRADING_FIELDS`. Example from the real consumer follows.

```json
{"timestamp":1797073758,"pid":48610,"syscall_count":39,"syscall_errors":2,"unmatched_exits":0,"start_failures":0,"syscall_duration_histogram":[22,17,0,0,0]}
```

| Recording file | Meaning |
|---|---|
| `metadata.json` | Identity, host, kernel, revision, input, launch delay, PID, mode, start/end evidence, status, duration, optional event threshold and counters |
| `samples.jsonl` | Grading counters plus `schema_version`, `run_id`, `start_ns`, `elapsed_ns` and available interval details |
| `events.jsonl` | Present with threshold enabled. May be empty. Each event includes unique ID, PID, TID, syscall, relative start, duration and signed return. |
| `analysis.json`, `ai-analysis.json` | Optional output from B. The reader must be able to recompute from raw data. |
| `comparison.json` | Separate comparison object referring to runs on each side |

### Invariants worth testing after every change

- Use nanoseconds on the monotonic timeline. `timestamp` is Unix seconds for display. It can repeat. First sample starts at zero. Each subsequent start equals the preceding end. The final end equals `metadata.duration_ns`. Use actual elapsed time for rates.
- Charge a matched syscall once on completion, even if it started several intervals earlier. Count negative returned values as errors. Unmatched exits and failed start inserts are separate health counters.
- Bucket boundaries in ns are `[0,10000)`, `[10000,100000)`, `[100000,1000000)`, `[1000000,10000000)` and `[10000000,∞)`. Their sum equals `syscall_count`. Fine bin `k` represents `(2^(k−1), 2^k]` ns, with 0 and 1 ns in bin 0. Keys are decimal strings.
- If present, `syscalls` rows contain `name`, `count`, `errors`, `total_ns` and `max_ns`. Counts and errors must reconcile with the sample. Missing optional data means unavailable. A measured zero has a different meaning.
- Basic mode omits threshold, ring records and optional detail. Full mode defaults to `100000` ns. A duration equal to the threshold qualifies. `--threshold-ns 0` is useful for short checks. It can generate substantial data on long workloads.
- After drain, `saved events + dropped_events = eligible_events`. With threshold 0, `eligible_events = sum(syscall_count)`. A complete launch may still have lost detail. Keep the distinction visible to the reader.
- Order replay by `(start_ns, id)`. Preserve original file indices for JSON Pointer evidence. A caller on one CPU can finish before a call that started earlier on another CPU.

### Scheduler objects already agreed with B

The following example is from the **synthetic** blocked fixture. The sample fragment shows the first interval. The event spans the boundary and is charged to the second interval.

```json
{"scheduler":{"cpu_time_ns":995500000,"cpu_percent":99.55,"blocked_ns":4500000,"runnable_ns":0,"context_switches":1,"migrations":0}}
```

```json
{"schema_version":1,"run_id":"demo-blocked","event":"slow_syscall","id":1,"pid":4201,"tid":4201,"syscall":"fsync","start_ns":995000000,"duration_ns":12000000,"ret":0,"phases":{"running_ns":500000,"blocked_ns":11000000,"runnable_ns":500000,"unknown_ns":0},"context_switches":1}
```

`scheduler` is optional. When present it requires cumulative `cpu_time_ns`, interval `cpu_percent`, `blocked_ns`, `runnable_ns` and `context_switches`. `migrations` is optional. Event-level `phases` and `context_switches` are optional independently. When emitting phases, include all four nonnegative fields and require their sum to equal `duration_ns` exactly. Synthetic examples illustrate the contract. The real WSL recordings at this checkpoint contain no scheduler attribution.

## 7. Scheduler plan

**Everything in this section is proposed work.** Inspect the current sources before applying it. Aim for a narrow, verified first implementation. Leave the existing syscall measurements available if a scheduler feature is unsupported.

### The question to answer

Imagine a 12 ms syscall. The kernel ran that thread for 0.5 ms. It slept while waiting for something for 11 ms. It then waited 0.5 ms for a CPU. In a second run the same total arose from 0.5 ms running, 0.5 ms blocked and 11 ms ready in the run queue. The elapsed time alone cannot distinguish the two. The next experiment for the first case might examine storage synchronization. For the second, it might vary CPU contention. The thread's state does not identify a particular device or lock.

Use the [observer metric definitions](../observer/README.md) for counting rules. A switch is counted when a target thread is switched **out**. Count once, even though a switch also has an incoming task. A preempted thread that remains ready immediately starts accumulating runnable delay.

### 7.1 Identify the right task in both PID domains

This is the most important WSL issue. The current `current_target` works for syscall callbacks because the calling thread is current. At a wakeup, current may be a different process waking the target. At a switch the incoming task can be the target even when the outgoing task is unrelated. Filtering a whole scheduler callback with `current_target` would lose relevant transitions.

Proposed approach for launch mode follows.

1. At confirmed target exec, keep the namespace-local PID and TID used by the public API. In the same callback record the kernel identity used for scheduling. Verify this correspondence on the actual kernel. Maintain a mapping to the same per-thread accounting record that syscall entry and exit use.
2. Process both sides of each switch independently. Look up the task being woken by its identity carried in the wakeup event. Check membership before expensive work. A PID visible in the shell can differ from a scheduler tracepoint's task identifier.
3. For more than one thread, establish membership from the target thread group. A separate child process created by fork can have its own TGID. When task pointers are available, compare the kernel TGID to the one captured at target exec. Register same-group new tasks early enough to observe their first runnable period. A late discovery leaves an unknown prefix.
4. Remove per-thread state on exit after preserving accumulated totals. Handle TID reuse. Never let a first thread exit finalize the entire process. If initial support is limited to the supplied single-threaded workloads, label the limitation and withhold misleading process totals for other runs.
5. Keep the public namespace-local `pid` and `tid` unchanged in events. The kernel identity is internal. Do not infer identity from task names or by adding a constant PID offset.

### 7.2 Choose tracepoints and inspect the actual kernel

The generated WSL header was checked at this revision. It contains the following shapes. The course VM may have different signatures. Header availability alone does not demonstrate attachment support.

| Generated type | Relevant fields or arguments |
|---|---|
| `trace_event_raw_sched_switch` | `prev_pid`, `prev_state`, `next_pid` and task names/priorities |
| `trace_event_raw_sched_wakeup_template` | `pid`, `target_cpu` and task info |
| `trace_event_raw_sched_migrate_task` | `pid`, `orig_cpu`, `dest_cpu` |
| `trace_event_raw_sched_process_fork` | `parent_pid`, `child_pid` |
| `btf_trace_sched_switch` | In this BTF, after the context argument, a boolean, two task pointers and an unsigned state value |
| `btf_trace_sched_wakeup` / `btf_trace_sched_wakeup_new` | A task pointer after context |

```bash
bazel build //observer:observer
rg -n -A 10 'struct trace_event_raw_sched_(switch|wakeup_template|migrate_task|process_fork) ' bazel-bin/observer/vmlinux.h
rg -n 'btf_trace_sched_(switch|wakeup|wakeup_new|migrate_task|process_fork)' bazel-bin/observer/vmlinux.h
```

If readable on that host, inspect `/sys/kernel/tracing/events/sched/sched_switch/format` as well. Choose ordinary tracepoints with a verified state encoding or typed BTF tracepoints with verified signatures and attachment support. Interpret the state according to the chosen hook. In particular, verify how preemption is represented before treating any nonzero formatted `prev_state` as sleep. Do not copy a kernel-specific magic mask into both implementations.

Keep optional hooks disabled for unsupported modes before loading the BPF object. A conditional return inside a program alone cannot prevent an unsupported hook from failing to load or attach. If full mode degrades, report what is unavailable through diagnostics and recording notes. Avoid injecting text into the JSON protocol.

### 7.3 Account for transitions per thread

Store the last transition timestamp, current state, cumulative nanoseconds by phase, cumulative switch-outs, optional migrations and a validity indicator. Keep a single record for the thread across CPUs. Use one timestamp per transition. Account for the previous state up to that timestamp before moving to the next state.

| Observation | Accounting action | New state |
|---|---|---|
| Target begins execution at confirmed exec | Initialize its clock at launch | Running |
| Target switches out still ready or preempted | Charge running time, increment switch-outs | Runnable |
| Target switches out sleeping | Charge running time, increment switch-outs | Blocked |
| Wakeup of a blocked target | Charge blocked time until wakeup | Runnable |
| Newly created target thread becomes ready | Initialize when membership is known | Runnable |
| Target switches in | Charge ready time since wakeup or preemption | Running |
| Migration observed for a tracked thread | Count a migration, preserve phase accounting | Unchanged |
| Thread exits | Close the final open span, preserve totals and clean pending state | Finished |

Handle duplicate wakeups without resetting a runnable wait. A switch-in from blocked with no observed wakeup leaves the split uncertain. Mark the ambiguous part unknown. Guard against reversed timestamps and invalid transitions. Avoid unsigned subtraction underflow. Consider cross-CPU readers and writers when choosing synchronization. A global scalar holding the last switched thread cannot describe multiple target threads.

### 7.4 Attribute a completed syscall

A useful design is a cumulative per-thread clock with a snapshot at syscall entry. It naturally handles a call spanning several samples.

```text
snapshot(thread, now)
    copy cumulative totals
    include the elapsed part of the current open phase through now
    return totals and switch count without charging that span twice

entry
    retain the mandatory start timestamp
    if scheduler state is valid, save snapshot(thread, start)

exit
    compute duration from the original start and the same exit timestamp
    always update existing aggregate counters
    if eligible for a detailed event, calculate the snapshot difference
    check nonnegative components and exact sum before publishing phases
    clean per-call state on every path
```

Changing the existing map value from a timestamp to a struct is one possible implementation. A separate optional map is also viable if its loss cannot discard valid required observations. Keep the BPF stack bounded. Extend `struct slow_call`, reserve the new size, initialize all fields, and update `print_event` atomically with the binary record layout. Retain the existing size check. A validity flag can distinguish unavailable data from a measured zero.

If the thread history was missing, omit `phases` or use the contract's explicit unknown field for the uncertain duration. Preserve measured syscall duration. An arithmetic remainder is not evidence that the thread ran. Compute event switch-outs from counters for that thread at entry and exit. Other threads' switches must not leak into its event.

### 7.5 Publish per-interval process metrics

First deliver a correct event split. Interval metrics have an additional boundary problem. A task may run for two seconds without switching, or sleep across multiple deadlines. An implementation that only updates totals at switch time can report a false zero and a later spike.

One option is to snapshot completed spans plus the open span of every tracked thread at the same sample boundary. Preserve totals for exited threads. Account for transitions crossing a read and avoid double counting a thread in both active and exited totals. Define how you detect inconsistent snapshots and surface missing coverage. An alternative is to split spans at the interval boundaries in a dedicated accounting layer.

- `cpu_time_ns` is cumulative execution time across target threads since origin. Derive interval CPU percent as `100 × (current_cpu_ns − previous_cpu_ns) / elapsed_ns`. Use actual elapsed time and at least two decimal places. Multiple concurrent threads can exceed 100%.
- `blocked_ns`, `runnable_ns`, `context_switches` and optional `migrations` describe the interval. For one continuously covered thread, running plus blocked plus runnable should cover its observed lifetime within the declared uncertainty.
- The syscall duration includes the same time represented by phases. Adding syscall durations to CPU or blocked totals would count part of the interval twice.
- If the required scheduler fields cannot be measured defensibly, omit the optional `scheduler` object and explain the limitation. Event phases can ship independently. Distributions of individual waits are a possible extension after reliable totals.

### 7.6 Suggested order of edits

1. Add small rootless tests with explicit transition timestamps. Exercise the same accounting logic that will run in production where practical.
2. Implement target identity tracking and switch/wakeup state in the kernel side. Include state cleanup and error handling. Check a verifier load early.
3. Add event-level phases and switch-outs. Keep existing threshold and loss accounting intact. Verify a real sleep or producer accept before expanding scope.
4. Add interval snapshots and CPU utilization. Count migrations only where the hook and identity mapping are verified.
5. Integrate with B using a real recording. Check old basic recordings, both synthetic fixtures and new recordings. Document supported modes and residual uncertainty.

## 8. Test plan

### Deterministic tests before a kernel run

Times below are relative to the call start, in milliseconds for readability. Use integer nanoseconds in tests.

| Input transitions | Expected result |
|---|---|
| Start running at 0, return at 2 | 2 ms running, no off-CPU phase, zero switches |
| Switch out sleeping at 0.25, wake at 11.25, resume at 11.75, return at 12 | 0.5 ms running, 11 ms blocked, 0.5 ms runnable, one switch-out |
| Switch out sleeping at 0.25, wake at 0.75, resume at 11.75, return at 12 | 0.5 ms running, 0.5 ms blocked, 11 ms runnable, one switch-out |
| Switch out ready at 1, resume at 5, return at 6 | 2 ms running, 4 ms runnable, zero blocked, one switch-out |
| Duplicate wakeup halfway through a runnable span | Keep the original wait start |
| Missing wakeup between sleep and resume | Leave an unknown split or omit phases. Preserve the measured duration. |
| Call starts at 995 ms and returns at 1,007 ms relative to launch | One event, 12 ms duration, counted in the second sample. Interval totals split at 1,000 ms. |
| Run for 2.2 s without switching | Each full interval receives its share of CPU time. The final partial interval receives 0.2 s. |
| Thread exits while a second thread remains | Retain completed CPU time, clean the first thread and keep observing the process. |
| Thread moves between CPUs during a call | Same start matched at exit, no duplicate call or lost phase |
| Threshold exactly equals duration | Event emitted. A budget equal to that duration is met. |
| Simulated ring reservation failure | Mandatory counts preserved. Eligible and dropped both increase, saved does not. |

Use [blocked](fixtures/blocked/) and [runnable](fixtures/runnable/) as expected-output examples. They exercise replay and the contract. They cannot exercise BPF attachment, the PID mapping or kernel transitions.

### Host integration sequence

1. Rebuild and run the rootless tests in section 3. Run the existing smoke test to protect direct attach mode. It intentionally produces failures and long sleeps. It does not exercise detailed launch mode.
2. Run `./run.sh market-data shm consumer --threshold-ns 0`. Validate that recording and the corresponding grading file. Expect a very short complete run. The exact call count can change. Zero switches are plausible here.
3. Run `./run.sh market-data net producer`. Look for an `accept` or equivalent lasting a substantial fraction of the intentional 500 ms startup gap. This is a useful candidate for a blocked-call demonstration. Verify the actual name, duration and phases before making the claim. This delay says little about steady-state TCP performance.
4. Add a dedicated test under `scripts/` or a new test target if needed. Reuse the stopped-target launch protocol to record a sleep lasting over two sample boundaries. A normal attach run cannot produce the full event stream at this revision.
5. For runnable delay, run a bounded CPU contender and a test target on the same permitted logical CPU. Compare with the same target without the contender. A pure user-space compute loop may show interval runnable delay without producing a slow syscall. A target that repeatedly wakes from short sleeps can expose ready time inside a syscall. Keep the collector away from the test CPU if practical. Stop only the processes owned by the test.
6. Run `./run.sh io-intensive net consumer` and inspect slow `fsync` events. Confirm the application processed the expected input. A blocked syscall establishes off-CPU time, with the exact underlying resource still uncertain.
7. Test `--basic` and full mode independently. Compare the graded keys, status, loss accounting and partial final interval. Use separate recording IDs because repeated launches replace the corresponding grading file.
8. Repeat on the VM. Record compiler, kernel, CPU allocation, workload role, mode, threshold, run ID and any warnings. Share a small validated real capture with B.

### Inspect a recording without the dashboard

Set `recording` to the path printed by the runner. This example works on the current WSL consumer. Use the same command with a scheduler recording later.

```bash
recording=results/recordings/market-data-shm-consumer-ef039d94b645
python3 -B docs/validate.py "$recording"
python3 - "$recording" <<'PY'
import json
from pathlib import Path
import sys

directory = Path(sys.argv[1])
meta = json.loads((directory / "metadata.json").read_text())
samples = [json.loads(line) for line in (directory / "samples.jsonl").read_text().splitlines()]
path = directory / "events.jsonl"
events = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
print(meta["run_id"], meta["status"], meta["mode"], meta.get("notes", []))
print("calls", sum(s["syscall_count"] for s in samples), "samples", len(samples))
print("saved", len(events), "dropped", meta.get("dropped_events", "disabled"))
print("scheduler samples", sum("scheduler" in s for s in samples))
print("events with phases", sum("phases" in e for e in events))
for event in sorted(events, key=lambda e: -e["duration_ns"])[:5]:
    print(event["id"], event["syscall"], event["duration_ns"], event.get("phases", "unavailable"))
PY
```

Read all health indicators before claiming a successful scheduler test. The existing validator permits optional fields to be absent. Add explicit assertions that the targeted real calls contain useful phase information. A validator pass on a run without phases is insufficient evidence for the new feature.

## 9. VM collection

### Preserve evidence and provenance

The required matrix is three workloads × three IPC variants × two roles. Every run launches both programs and observes one role. Each producer/consumer pair of results therefore comes from two independent executions. Do not join their timelines as though captured together.

Before starting a campaign, verify the VM checkout, build there and run a short smoke test. Keep copies of any previous grading files you need to preserve outside the directory being overwritten. Keep workload pairs serial. Several use TCP port 12026, `/tmp/producer_consumer.sock`, `/dev/shm/shm-object-name` or the same log filename. A second client could consume the only accepted connection.

**Revision caveat.** At this checkpoint `scripts/run_workload.py` uses `git diff --quiet HEAD` to decide whether to append `-dirty`. The earlier WSL producer grading file is tracked. Replacing it with a VM result can make later captures look dirty even when the code is unchanged. Untracked source files can also escape that test. Record `git rev-parse HEAD`, `git status --short` and any relevant changes before and after the campaign. For future runs consider reporting source changes separately from generated outputs, with tests. Keep original metadata intact.

### Serial baseline recipe

The commands below are a proposed VM procedure. They were not launched as part of this handoff. The default runs use full mode throughout. Append `--basic` consistently if collecting a separate minimal baseline. Save the list of printed recording IDs together with the configuration. The loop stops at the first failure. Resume with just the missing combinations after diagnosing the cause.

```bash
(
    set -eu
    for workload in market-data cpu-intensive io-intensive
    do
        for ipc in shm unix net
        do
            for role in consumer producer
            do
                printf '\nRunning %s %s %s\n' "$workload" "$ipc" "$role"
                ./run.sh "$workload" "$ipc" "$role"
                python3 -B docs/validate.py "results/$workload-$ipc-$role.json"
            done
        done
    done
)
```

If using the per-update I/O logs in the report, archive each `updates.log` immediately after that pair finishes, before profiling the other role. The supplied consumers open the file with truncation. For a repeatable campaign, extend the loop or add a wrapper to record each run ID, validate the exact directory and copy the matching log. Keep the graded filename unchanged.

### Completeness and aggregate count check

The validator checks individual files, so add an explicit check for the 18 filenames. The following prints a first table. Also validate the selected recording directories and check that all 18 grading files came from this VM campaign. Old files, including the tracked WSL example, can otherwise satisfy the name check.

```bash
python3 - <<'PY'
from itertools import product
from pathlib import Path
import json

missing = []
for workload, ipc, role in product(
    ("market-data", "cpu-intensive", "io-intensive"),
    ("shm", "unix", "net"),
    ("producer", "consumer"),
):
    path = Path("results") / f"{workload}-{ipc}-{role}.json"
    if not path.is_file() or not path.stat().st_size:
        missing.append(path.name)
        continue
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    calls = sum(r["syscall_count"] for r in rows)
    bins = [sum(r["syscall_duration_histogram"][i] for r in rows) for i in range(5)]
    if calls != sum(bins):
        raise SystemExit(f"Histogram mismatch in {path}")
    print(path.stem, "samples", len(rows), "calls", calls, "bins", bins)
if missing:
    raise SystemExit("Missing or empty files: " + ", ".join(missing))
PY
```

For each selected run confirm the correct role, environment, input, launch boundaries, complete status, matching PID, grading projection and health counters. Review notes and drops. Do not present an interrupted collector, generated fixture or stale previous file as a completed experiment. `io-intensive net-iovec` is an extra comparison outside the required 18.

## 10. Report and experiments

The report belongs at repository root in `REPORT.md`. Keep it short and grounded in measurements. The handoff can be much longer than the submission. Use the [brief's analysis questions](../README.md#2-analysis) as headings.

### Question 1. Which IPC issues the most syscalls and why?

Report measured counts by workload and role. Sum interval counts first. Give each side's most frequent syscalls and counts per verified update where possible. If comparing rates, use actual observed time from the recording. A single JSON line can cover a fraction of a second. Avoid a predetermined winner.

- Socket sends and receives enter the kernel. A library `send` or `recv` may appear with an ABI-specific kernel name. Count what the collector reports. Partial operations, retries, EOF, batching, startup and buffered stdout all affect counts.
- SHM uses setup calls and ordinary loads/stores. Synchronization under contention can add kernel waits. Inspect `futex` counts, mappings and timing before explaining a difference.
- The [CPU UNIX producer](../cpu-intensive/unix-sock/producer.c) computes all values before vectored writes in groups of up to 1,024. The [consumer](../cpu-intensive/unix-sock/consumer.c) reads the array before computing. The [CPU TCP producer](../cpu-intensive/net-sock/producer.c) sends each result after computing it. Transport, grouping and computation overlap differ.

### Question 2. Why does shared memory behave differently?

Use the 100 updates and 100 slots example in section 4. Explain the difference between setup and steady-state packet access. Document the 500 ms start delay and the producer's ability to finish early. A blocked socket producer may spend much of its lifetime in `accept` before the consumer starts. Separate that from the cost of transferring updates. A lack of `read` calls per packet is expected with direct memory access.

### Question 3. How do CPU and I/O histograms differ?

Report raw bucket counts and proportions. Look for computation-heavy intervals with few kernel entries and I/O intervals with repeated writes and synchronization. Use per-call data to see which calls actually populate the slow buckets. The supplied I/O consumers set `SYNC_INTERVAL` to 1 and issue a final `fsync`. Verify counts against the run. Distinguish workload-induced blocking from launcher delays.

CPU SHM uses 50,000 values and a Collatz batch of 5,000 on the producer. Socket versions use 10,000 and 3,000. The variants differ in computation volume and synchronization as well as IPC. The SHM consumer polls the shared counters. Be explicit about these differences before comparing rates or CPU usage. Keep the supplied workload sources unchanged.

### Bonus experiment A. Compare TCP batching

The runner already accepts the extra variant. Example commands follow.

```bash
./run.sh io-intensive net producer
./run.sh io-intensive net-iovec producer
./run.sh io-intensive net consumer
./run.sh io-intensive net-iovec consumer
```

These commands replace the normal TCP grading files if run in the same results directory. Preserve the selected campaign results. Each I/O input has 10,000 updates. The [vectored producer](../io-intensive/net-sock-iovec/producer.c) groups up to 64 per call, giving 157 ideal batches. Check actual `writev` counts. Retries can increase them. Compare [regular TCP](../io-intensive/net-sock/producer.c) with the vectored run by role. Both consumers still synchronize the output file for every update.

The vectored sender timestamps records when sending the assembled batch. The [vectored consumer](../io-intensive/net-sock-iovec/consumer.c) takes one receive time for the batch. The reported application latency excludes time waiting for the batch to fill and processing after receipt. A syscall duration, receive latency and end-to-end update latency answer different questions.

### Bonus experiment B. Measure observer overhead

There is no observer-off mode in the current runner. `--basic` still attaches eBPF. Implement a small controlled benchmark wrapper if time permits.

- Keep target, input, role, environment, CPU placement, launch order and measurement boundaries fixed. Measure from the same external clock in every mode. Exclude builds and password prompts.
- Compare unobserved, basic and full. Optionally add threshold 0 as a diagnostic stress case. Keep the UI off. Warm up and interleave at least three repeats per mode when feasible.
- Report medians and ranges. Calculate `100 × (observed median / unobserved median − 1)` for a positive baseline. Keep negative outcomes visible as possible measurement noise.
- A fixed 500 ms launcher delay can dominate a short program. State whether timing covers one target or the entire pair. Lost events measure data loss. They cannot establish low overhead on their own.

### Bonus experiment C. Explain a slow call

Save a real call ID, syscall, duration, phase totals, budget, loss counters, relevant interval and capture settings. Show the largest measured phase and one testable follow-up. For every submitted bonus include the implementation, measurement method, concrete output, interpretation and limitations. A synthetic fixture can illustrate the interface if explicitly labeled. Present VM evidence for experimental claims.

## 11. Demo and team handoff

The product idea is a fast terminal profiler for routine investigations with a richer optional web explorer using the same recording reader and analysis. The differentiator is the path from a latency spike to a measured explanation and a repeatable comparison.

1. Open a recording offline and show duration, role, threshold and lost events. Pause the view, seek through samples and jump to a slow call. Pausing the UI should leave capture running.
2. Inspect duration, return value, thread, running time, blocked time and runnable delay. Use proportions when only totals exist. Drawing the order of individual transitions requires actual transition records.
3. Set a latency budget. An event qualifies at `duration >= threshold`. A violation requires `duration > budget`. Count exact violations when the event stream is complete and the threshold permits it. Otherwise report bounds or mark the value unavailable.
4. Compare a second recording. A one-off A/B result is exploratory. The agreed regression rule calls for at least three independent runs per side with matching settings and positive baseline. Use medians and declare inconclusive when controls, coverage or data quality are insufficient.
5. Explain the evidence, alternatives and next experiment. Local deterministic diagnosis comes first. The optional AI layer may summarize selected redacted evidence on explicit request. Preserve offline operation and keep AI output separate from measurements and verdicts.

B's fixtures each contain five matched calls, a final 50 ms interval and one 12 ms `fsync`. At a 100 µs budget, one violation contributes 11.9 ms excess. At a 12 ms budget there are no violations. The two calls have the same maximum and very different dominant phases. Five calls give little information about the tail. The comparison verdict should remain inconclusive.

The commands `pulse live`, `pulse replay`, `pulse compare`, `pulse check` and `pulse web` were planned in the contract. Check the teammate's current implementation before advertising them. Share a validated real recording early. Tell B which optional objects are present and what the fields mean. The [six-hour plan](architecture.md) and [UI handoff](README.md) include controls and scope.

## 12. Troubleshooting

| Symptom | First check |
|---|---|
| Everything is zero in attach mode | Run the controlled smoke test. Check target lifetime and PID namespace handling. A shell waiting on its own foreground command may generate few calls. |
| Build works but the observer never reaches READY | Read stderr for the first verifier or attach failure. Check BTF, hook availability, privileges, generated skeleton and binary record layouts. |
| Syscalls work but scheduler totals are zero | Confirm that scheduler IDs and syscall keys refer to the same target. Check incoming switches and wakeups from other tasks. Verify that the workload actually blocks or gets preempted. |
| Nearly all off-CPU time appears blocked under load | Check the preemption encoding and the handling of still-runnable switch-outs. |
| CPU percent jumps between zero and a large spike | Inspect accounting for an open running span crossing a deadline. Verify actual elapsed time and cumulative versus interval fields. |
| Events file is empty | Check threshold and maximum call duration first. Then inspect eligible, dropped and saved counts. In basic mode there is no event file. |
| Grading feels stale after a failed attempt | The last valid file survives. Inspect the new recording status and note before using it. |
| Bins or syscall rows are missing | Look at metadata notes and interval boundary consistency. Preserve mandatory counts. Treat missing data as unavailable. |
| Producer or consumer hangs | Check for overlapping runs, stale shared objects or sockets, wrong working directory and workload progress. Check ownership before touching anything. Do not launch an extra client against the single-accept server. |
| VM result differs from WSL | Compare host, kernel, binary revision, input, mode, threshold, launcher delay and load. Run the VM comparison independently. Exact syscall counts are host-dependent. |
| Teammate pushed while working | Inspect the local changes and branch history. Coordinate the shared contract. Mihai handles Git operations. |

## 13. Final checklist

### Before handing the scheduler to the teammate

- [ ] Direct PID attach, synchronized launch, basic mode and full mode still work.
- [ ] Rootless transition tests and the recorder suite pass. Bazel builds the native and BPF sides.
- [ ] The actual host loads and attaches the hooks. A blocked case and a CPU contention case are exercised.
- [ ] Real events reconcile with the duration. Unknown or absent phases are handled honestly.
- [ ] Interval metrics cover open spans or are explicitly unavailable. Multiple threads and migrations have documented support limits.
- [ ] A real replay directory validates. B can inspect an event without elevated privileges.

### Before submission

- [ ] Verified course VM build and capture. All 18 required grading JSON files were produced with `run.sh` and selected deliberately for commit.
- [ ] Evidence for reported bonuses is saved with the right run IDs. Generated logs and unrelated development files were reviewed separately.
- [ ] `REPORT.md` answers the three questions using measured data. It explains the launch delay, unequal workloads, observation limits and method for each bonus.
- [ ] A short offline demo has been rehearsed. The presenters can distinguish a slow syscall from a slow update and explain one limitation.
- [ ] Mihai has reviewed what to commit and push. No passwords, keys, unrelated files or synthetic measurements enter the submission.

### If the next session must hand off again

Append the new HEAD, changed files, exact tests that passed, host used, recording paths, what remains unverified, the most recent error if any and the next smallest useful action. Preserve real evidence separately from proposed designs. Keep the opening restart prompt current.
