# PULSE | Analysis and dashboards

## Opening and building the offline ZIP

From the extracted folder, run `bash run.sh` to build the code, trace the market-data UNIX producer and open both dashboards. Use `bash run.sh --replay` for both dashboards without compilation or sudo. The replay opens the CPU-intensive UNIX consumer selected by the same grading-file match as the web matrix. **D** opens its TCP comparison. See the [quick start](../README.md#open-pulse-from-the-zip).

To refresh the archive from a Git working tree, run `python3 scripts/package.py` on Python 3.12+. It creates `dist/PULSE.zip` and caches runtime wheels under `dist/wheels/`. The first build downloads the files listed in `uv.lock` and verifies their SHA-256 hashes. The archive includes Python package metadata and licenses, plus native `rpds` modules for standard CPython 3.12, 3.13 and 3.14 on Ubuntu x86-64 and ARM64.

Packaging uses the current contents of tracked files and new Python sources in `pulse/`, `scripts/`, `tests/` and `start.py`. **Every file under `results/` goes into the ZIP**, including untracked experiments, ignored checks and local program logs. Review these for private data before sharing. The archive omits `run-results/`, virtual environments and Bazel output. Rebuild after changing code, results or the report. In the extracted folder, `sha256sum --quiet -c results.sha256` checks the evidence against the packaged hashes.

## Profile a Linux executable

From a source checkout with the eBPF toolchain installed, run `uv run pulse`.
If the project environment is already set up, `.venv/bin/pulse` works directly.
The launcher builds the observer if the binary is missing. For a Bazel build, run
`bazel build //observer:observer` after changing collector code.

1. Enter a path or press **F2** to browse. Type to filter names. Use **↑ ↓** and **Enter** to open a folder or select a file.
2. Press **Tab** for optional arguments. The file browser takes you there automatically. Try `/usr/bin/sleep` with argument `2`. Select **Change** to edit the working directory if needed.
3. Press **Enter** to run. Authenticate the observer with sudo if prompted. **Overview** opens live and becomes a replay after exit. Press **Enter** again to inspect the slowest recorded call. **E** toggles the underlying measurements.
4. **Esc** steps back. From Overview it reopens the launcher with the previous program and arguments filled in. **Q** quits the dashboard. Leaving a running program asks before terminating its process group.

Click the tabs or use the keyboard.

| Key | View | What to look for |
|---|---|---|
| **1** | Overview | Elapsed time, call count, budget violations and where threads spent their time |
| **2** | Slow calls | Use **↑ ↓** to select a recorded call over budget and **Enter** to inspect it. **B** changes the budget. |
| **3** | Timeline | **← →** step through samples. **Space** pauses or resumes the view while collection continues. |
| **O** | Output | Recent program output and observer logs for the current launch |

**I** opens recording details and warnings. **D** compares runs. **?** shows the shortcuts.

This mode profiles one non-interactive process and its threads. Standard input is closed. Separate child processes require their own capture. Use `run.sh` for the supplied producer/consumer pairs. The default event threshold is 100 µs. A smaller budget can use histogram bounds for calls below that threshold.

Each capture has its own `recordings/exec-*/` directory under `run-results/` in the ZIP or `results/` in a checkout. It holds the recording and `stdout.log`, `stderr.log` and `observer.log`. Check logs for sensitive output before sharing. Only the executable digest identifies the revision. Arguments are omitted from metadata, so these captures are suitable for exploration and lack the verified input controls for a regression verdict.

## Explore recordings offline

**First replay test** — Open two recordings, jump to the same 12 ms syscall in each, and show why the delays differ. In one run the thread was blocked. In the other it was ready but waiting for a CPU. Start with the fixtures below. You can work without root, Bazel, the course VM or a running collector.

For the C/eBPF observer, scheduler work and experiments, see the [report](../REPORT.md). The collector and both dashboards use the same [schema](pulse-v1.schema.json) and [recording rules](recording-schema.md).

## First 15 minutes

Run the fixture checks from the repository root. If Python already has jsonschema and jsonpointer, the last command is enough.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install 'jsonschema>=4' jsonpointer
python3 docs/validate.py
```

Expect two successful recordings with five calls and one detailed event each, followed by a successful comparison check. These files are synthetic development inputs. Keep them out of the [graded results](../README.md#evaluation).

- Read [the design](../REPORT.md#how-we-designed-pulse-and-used-ai) and [the v1 contract](recording-schema.md). See [terminal commands](TUI.md) and [web commands](WEB.md).
- Start the reader in `pulse/core/`. Load [blocked](fixtures/blocked/) and [runnable](fixtures/runnable/) from arbitrary directory paths. Use metadata for identity. Fixture directory names differ from their run IDs.
- Compute results from the raw streams. The two `analysis.json` files and [comparison.json](fixtures/comparison.json) are examples of expected output. Replay must work if those files are absent.

## Components and acceptance criteria

1. **Shared Python core.** Load or follow recordings, compute statistics, diagnose incidents and compare runs. Keep presentation and API calls out of the calculations. Include dependency and launch instructions with your implementation.
2. **Textual terminal UI** in `pulse/tui/`. Run `pulse replay DIR` and `pulse live DIR` with the same reader. Show capture status, time, counts, latency histogram and lost detail. Space pauses the view, arrows seek, n/p jump between incidents, Enter inspects a call, b sets the budget, d opens comparison, ? shows keys and q quits. Support a short recording with a single partial interval.
3. **Investigation.** Show the slowest calls, phase totals, budget violations, tail percentiles and local findings linked to evidence. Keep exact values and histogram bounds distinct. Make descriptions of possible causes testable with a follow-up experiment.
4. **Comparison and regression.** Support one-off A/B exploration and separate repeat-based checks. Compare only available metrics. A long syscall alone cannot tell you what blocked it. Use both fixtures to demonstrate this.
5. **Web explorer.** Run `uv run pulse web` for the local viewer in `pulse/web/`. It shares analysis with the CLI and TUI. The library includes top-level recording directories in `results/bonus/`.

## Acceptance checks for the first demo

| What to inspect | Expected in both fixtures |
|---|---|
| Recording length | 1.05 s, including a final 50 ms sample |
| Matched calls | 5 total, histogram `[4, 0, 0, 0, 1]` |
| Slow call | One fsync from 995 ms to 1,007 ms, counted in the second sample |
| 100 µs budget | 1 of 5 calls exceeds budget, 11.9 ms excess |
| 12 ms budget | No violations because equality meets the budget |
| p99 | 12 ms, poorly sampled |
| A/B max duration | 0% change, regression verdict inconclusive with only one run per side |

Both calls ran for 0.5 ms. The blocked fixture spent 11 ms blocked and 0.5 ms runnable. The runnable fixture reverses those times. Display totals without guessing the sequence of transitions.

## Integrating real captures

Use [the recording commands](recording-schema.md#capturing-data-for-replay) to capture on WSL or the VM. The first basic capture has no event stream, scheduler data or fine bins. Full captures add syscall details, events, optional scheduler data and page fault counts. Keep the overview usable and show unavailable detail explicitly. The seven-field `results/*.json` files support aggregate plots only.

Check a real short run before building extra views. The [report](../README.md#2-analysis) should include capture methods, measured results, interpretation and limitations. Document each implemented bonus with its method, measured example and interpretation.
