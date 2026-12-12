# eBPF Market Data Observer

## Open PULSE from the ZIP

Extract the entire archive. In the folder containing [REPORT.md](REPORT.md), run

```bash
bash run.sh
```

This builds the observer and workloads, runs the market-data UNIX socket pair, traces the producer and opens the terminal and web dashboards together. Enter your sudo password if prompted for the eBPF observer. **Enter** inspects the slowest call, **Esc** returns and **D** compares the fresh run with the submitted one. **Q** from the main screen stops both dashboards.

On an Ubuntu VM, the live run needs `build-essential`, `clang`, `llvm`, `libbpf-dev`, `bpftool` and kernel BTF. The launcher uses Bazel if available. Otherwise, it builds the observer and the selected workload directly with the VM’s compilers. Both paths generate the eBPF headers from the running kernel. See [setup](#setup) for installation commands.

The script tries to open a browser on the same machine. The terminal shows the URL throughout the session, usually [http://127.0.0.1:8000/](http://127.0.0.1:8000/). It chooses a free port if 8000 is busy. Use `bash run.sh --no-browser` to skip automatic browser launch.

**Without an eBPF toolchain**, run `bash run.sh --replay`. Both dashboards open on the saved CPU-intensive UNIX consumer. The packaged ZIP supports offline replay on Ubuntu or WSL with standard CPython 3.12–3.14 on x86-64 or ARM64. If a normal build or capture fails, the script labels the fallback as saved replay and returns a failure status on exit. See [build prerequisites](#building-and-running) for fresh measurements.

The submitted evidence stays in `results/`. New measurements from `bash run.sh` go into `run-results/`. Run `sha256sum --quiet -c results.sha256` in the extracted ZIP to verify every submitted file.

### Open one dashboard separately

| What to open | Command | First steps |
|---|---|---|
| Terminal dashboard | `python3 start.py tui` | Press **Enter** to inspect the long `readv` call. **Esc** returns. **3** opens the timeline and **D** compares UNIX with TCP. **Q** quits. |
| Web dashboard | `python3 start.py web` | Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) on the same machine. Select a workload to inspect it. **Ctrl+C** stops the server. |

For a different standalone web port, run `python3 start.py web --port 0` and open the printed URL.

A GitHub source ZIP omits the bundled dependencies. The same commands set up a local `.venv` on first use with internet access and either `uv` or Python 3.12+ with `venv`. On Ubuntu the latter is available via `sudo apt install python3-venv`.

To **capture a new program**, follow the [eBPF setup](#building-and-running) and run `python3 start.py profile`. For the course workload pairs, use [run.sh](#build-and-run).

[Report and design](REPORT.md) · [Analysis and UI](docs/README.md) · [Recording contract](docs/recording-schema.md)

### Run the full comparison

With Bazel installed, use the following commands to compare fresh measurements with the submitted results.

```console
./run_all            # everything: check tools, build, unit test, all 3 workloads x 3 IPC x producer/consumer
                     # + net-iovec (20 runs, ~7 min on an SSD), verdict table, web + terminal interfaces
./run_all --no-cpu   # everything except cpu-intensive (its shm runs take ~100 s each), ~3 min
./run_all --quick    # market-data only, ~1 min
./run_all --no-ui    # stop after the verdict table
```

`./run_all` checks the machine, builds the project, runs the scheduler test and requests sudo for the observer. It writes to `run_all-results/` and prints a verdict for each run beside the figures in `results/`. Each invocation replaces the previous `run_all-results/`. Use `--no-ui` to stop at the table.

The web dashboard runs in this terminal. The replay opens in a new terminal window or a tmux pane when available. On a headless machine, use the printed URL and replay command. **Ctrl+C** stops the web server. The dashboards use the same Python environment as `bash run.sh`.

For the strict campaign with archived I/O logs and a manifest of run IDs, install `python3-jsonschema` and `python3-jsonpointer`, then use `./build_and_run.sh`. With either dependency missing, the script reports that it skipped validation.

## Objectives

* Learn how a process interacts with the kernel: system calls, scheduling, memory.
* Write and load your first eBPF programs (kernel side + user side).
* Use kernel-level metrics to explain why an application becomes slow.

## Statement

In trading systems, a market data feed is a stream of price updates (`SYMBOL PRICE`) that must reach the consumers as fast as possible.
Even small delays matter, and their cause is often hidden in the interaction between the application and the operating system: too many system calls, waiting for the CPU, context switches, page faults.

You are given a set of **producer / consumer** applications that exchange data using the IPC mechanisms studied in the course:

* POSIX shared memory (`shm`)
* UNIX sockets (`unix-sock`)
* TCP sockets (`net-sock`)

Your task is to build an **observer**: a tool that attaches to a running process (by PID) and reports, every second, what that process is doing from the **kernel's point of view**.
The observer is built with [eBPF](https://ebpf.io/what-is-ebpf/), which allows small, verified programs to run inside the kernel when certain events happen (e.g. a system call starts or ends).

Then use the observer to compare the workloads and IPC mechanisms and explain the differences.

## Support Code

```text
├── MODULE.bazel .bazelversion # Bazel workspace, pinned Bazel version
├── market-data/               # market data feed (producer -> consumer)
├── cpu-intensive/             # consumer does heavy computation (Collatz)
├── io-intensive/              # many small I/O operations
├── example/                   # minimal eBPF syscall counter - start here
└── observer/                  # the eBPF observer - your work goes here
    ├── observer.bpf.c         # kernel side (eBPF programs)
    ├── main.c                 # user side (loads programs, prints stats)
    ├── observer.h             # types shared by both sides
    └── BUILD.bazel
```

Each workload has three variants (`shm`, `unix-sock`, `net-sock`), each with a `producer` and a `consumer`.
In `market-data/`, the producer reads `updates.txt`, sends each update to the consumer, and the consumer stores the latest price per symbol in a hashmap.
See [market-data/README.md](market-data/README.md) for details.

### How the observer works

```text
 user space                          kernel space
 ┌──────────────┐   load/attach     ┌─────────────────────────────┐
 │   observer   │ ────────────────► │ sys_enter / sys_exit        │
 │   (main.c)   │                   │ tracepoints (observer.bpf.c)│
 │              │ ◄──────────────── │   updates BPF maps          │
 └──────────────┘   read maps / 1s  └─────────────────────────────┘
```

* `observer.bpf.c` runs in the kernel on every system call of the target process and updates **BPF maps** (key-value stores shared with user space).
* `main.c` reads the maps once per second and prints a JSON line.

## Tasks

### 0. Getting started

If this is your first eBPF program, start with [example/](example/README.md): a ~30-line program that counts the syscalls of a process.
Build it, run it, and try the small changes suggested there before moving to the observer.

### 1. Syscall observer (required)

Complete the `TODO`s in `observer/`:

| TODO | File | What to do |
| ---- | ---- | ---------- |
| 1 | `observer.bpf.c` | map a duration to a histogram bucket |
| 2 | `observer.bpf.c` | on syscall entry, save the timestamp per thread |
| 3 | `observer.bpf.c` | on syscall exit, compute duration, update histogram and error counter |
| 4 | `observer.bpf.c` | clean up when a thread exits |
| 5 | `main.c` | compute the difference between two samples |
| 6 | `main.c` | read the per-CPU map and sum the values |

Expected output (one line per second):

```json
{"timestamp":1765300000,"pid":1234,"syscall_count":5021,"syscall_errors":0,"unmatched_exits":0,"start_failures":0,"syscall_duration_histogram":[4980,35,6,0,0]}
```

Histogram buckets: `<10us`, `<100us`, `<1ms`, `<10ms`, `>=10ms`.

### 2. Analysis

Run the observer on the consumer (and producer) of each workload and each IPC variant.
Generate the data with `run.sh` (see [Building and Running](#building-and-running)) and write a short `REPORT.md` that answers:

* Which IPC mechanism makes the most system calls? Why?
* Why does the `shm` variant behave differently from the socket ones?
* How does the histogram change between `cpu-intensive` and `io-intensive`?

### 3. Additional tasks / tie-breakers (bonus)

The required observer only reports aggregate syscall statistics for one process.
Everything below is **not implemented** and can be used to differentiate your solution.
Pick what you find interesting; each feature must be documented in `REPORT.md` (what it does, how it was measured, an example of output and what it shows).

**More kernel metrics** (see [observer/README.md](observer/README.md) for definitions and suggested tracepoints):

* CPU time and CPU utilization (`sched_switch`)
* context switches and CPU migrations (`sched_switch`, `sched_migrate_task`)
* runnable delay: time spent waiting for a CPU (`sched_wakeup`, `sched_switch`)
* off-CPU time, split into runnable vs. blocked
* page faults (minor / major)
* RSS memory
* I/O activity: bytes and operations per file, socket or pipe
* block I/O latency
* thread lifecycle events (`thread_start`, `thread_exit`)

**Better syscall statistics:**

* per-syscall breakdown (`read`, `write`, `futex`, ...) instead of a single total
* top N slowest syscalls in each interval
* user-space stack traces for slow syscalls (`bpf_get_stack()`)

**Observer features:**

* observe several processes at once (e.g. producer and consumer) or a whole process tree
* logging with levels (`-v`, `-q`) and a separate log file for observer diagnostics
* command line options: sampling interval, output file, duration
* send individual events to user space with a ring buffer (`BPF_MAP_TYPE_RINGBUF`) instead of only reading counters
* latency alerts: define a threshold and, when it is exceeded, log the evidence (which syscall, how long, was the thread waiting for a CPU)
* measure the overhead of the observer itself on the workload

**Analysis and tooling:**

* a script that plots the `results/*.json` files (histograms, metrics over time)
* new scenarios: bursts of updates, a slow consumer, extra CPU load (`stress-ng`), several consumers
* application-level metrics (message latency, queue depth) correlated with kernel metrics
* a comparison with existing tools (`strace -c`, `perf trace`, `bpftrace`)

## Building and Running

Run the experiments inside the Ubuntu 26.04 course VM linked in the [official setup instructions](https://cs-pub-ro.github.io/operating-systems/assignments/ebpf-observer/#building-and-running).

### Setup

For live measurements on a fresh VM, install the eBPF toolchain once. The full campaign and Bazel tests also use Bazel.

1. Install the compiler, `libbpf` and `bpftool`:

   ```console
   sudo apt update
   sudo apt install -y build-essential clang llvm libbpf-dev bpftool python3-jsonschema python3-jsonpointer
   ```

   `clang` compiles the kernel side to BPF bytecode, `bpftool` generates `vmlinux.h` and the skeleton headers, and `libbpf-dev` provides the library the user side links against.

1. For the full build, install Bazel through [Bazelisk](https://github.com/bazelbuild/bazelisk), which downloads the Bazel version pinned in `.bazelversion` on first use.

   ```console
   ARCH=$(dpkg --print-architecture)    # amd64, or arm64 on Apple Silicon
   sudo curl -fL -o /usr/local/bin/bazel \
       "https://github.com/bazelbuild/bazelisk/releases/latest/download/bazelisk-linux-$ARCH"
   sudo chmod +x /usr/local/bin/bazel
   ```

1. Check that everything is in place:

   ```console
   bazel version                 # for the full build
   clang --version
   sudo bpftool version
   ls /sys/kernel/btf/vmlinux    # the kernel must expose BTF type information
   ```

### Build and run

Build everything from the assignment directory, the one holding `MODULE.bazel`:

```console
bazel build //...
```

Run a workload together with the observer:

```console
./run.sh <market-data|cpu-intensive|io-intensive> <shm|unix|net> [consumer|producer]
```

The script builds the programs, starts the producer and the consumer, attaches the observer to the chosen process (`consumer` by default) and writes one JSON object per second. A named workload writes `results/<workload>-<ipc>-<role>.json` in a source checkout. In the submission ZIP, the presence of `results.sha256` routes named workloads to `run-results/` as well.
Use these files for the analysis in `REPORT.md`.

You can also run the binaries by hand (the producer must start first and input files are opened relative to the variant directory):

```console
cd market-data/shm/
../../bazel-bin/market-data/md-shm-producer &
../../bazel-bin/market-data/md-shm-consumer &
sudo ../../bazel-bin/observer/observer $(pgrep -n md-shm-consumer)
```

Useful targets:

| Workload | Targets |
| -------- | ------- |
| market-data | `md-{shm,unix,net}-{producer,consumer}` |
| cpu-intensive | `cpuint-{shm,unix,net}-{producer,consumer}` |
| io-intensive | `io-{shm,unix,net}-{producer,consumer}` |

## Grading

| Part | Points |
| ---- | ------ |
| Syscall observer (TODO 1-6) | 50 |
| Analysis (`REPORT.md`) | 30 |
| Code quality | 10 |
| Additional tasks (bonus) | up to 30 |

## Evaluation

There is no automatic checker: the captured events depend on the kernel, the VM and the load of the system.
Your solution is evaluated based on:

* the `results/*.json` files you generate with `run.sh` (committed with your solution)
* the explanations in `REPORT.md`
* a short presentation of your observer

## Restrictions

* The observer must be written in C, using eBPF and `libbpf`.
* Do not read `/proc` for metrics that can be collected with eBPF.
* Do not modify the workloads (you may add new ones for testing).

## Resources

* [What is eBPF?](https://ebpf.io/what-is-ebpf/)
* [libbpf-bootstrap](https://github.com/libbpf/libbpf-bootstrap) - minimal eBPF examples
* [BPF map types](https://docs.kernel.org/bpf/maps.html)
* [Tracepoints list](https://docs.kernel.org/trace/events.html): `sudo cat /sys/kernel/tracing/available_events`
