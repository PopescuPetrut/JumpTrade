# PULSE | Analysis and UI handoff

**First replay test** — Open two recordings, jump to the same 12 ms syscall in each, and show why the delays differ. In one run the thread was blocked. In the other it was ready but waiting for a CPU. Start with the fixtures below. You can work without root, Bazel, the course VM or a running collector.

For the C/eBPF observer, scheduler work, experiments and VM captures, see the [collector handoff](AGENT_HANDOFF.md). This guide covers the Python analysis core and interfaces. Both components use the same [schema](pulse-v1.schema.json) and [recording rules](recording-schema.md). Leave the supplied workloads unchanged.

## First 15 minutes

Run the fixture checks from the repository root. If Python already has jsonschema and jsonpointer, the last command is enough.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install 'jsonschema>=4' jsonpointer
python3 docs/validate.py
```

Expect two successful recordings with five calls and one detailed event each, followed by a successful comparison check. These files are synthetic development inputs. Keep them out of the [graded results](../README.md#evaluation).

- Read [the architecture](architecture.md) and [the v1 contract](recording-schema.md). The collector can already emit detailed syscall events. Scheduler phases and the `pulse` commands are still planned.
- Start the reader in `pulse/core/`. Load [blocked](fixtures/blocked/) and [runnable](fixtures/runnable/) from arbitrary directory paths. Use metadata for identity. Fixture directory names differ from their run IDs.
- Compute results from the raw streams. The two `analysis.json` files and [comparison.json](fixtures/comparison.json) are examples of expected output. Replay must work if those files are absent.

## Build in this order

1. **Shared Python core.** Load or follow recordings, compute statistics, diagnose incidents and compare runs. Keep presentation and API calls out of the calculations. Include dependency and launch instructions with your implementation.
2. **Textual terminal UI** in `pulse/tui/`. Implement `pulse replay DIR` and `pulse live DIR` with the same reader. Show capture status, time, counts, latency histogram and lost detail. Space pauses the view, arrows seek, n/p jump between incidents, Enter inspects a call, b sets the budget, d opens comparison, ? shows keys and q quits. Support a short recording with a single partial interval.
3. **Investigation.** Show the slowest calls, phase totals, budget violations, tail percentiles and local findings linked to evidence. Keep exact values and histogram bounds distinct. Make descriptions of possible causes testable with a follow-up experiment.
4. **Comparison and regression.** Support one-off A/B exploration and separate repeat-based checks. Compare only available metrics. A long syscall alone cannot tell you what blocked it. Use both fixtures to demonstrate this.
5. **If time remains**, build the read-only local web explorer in `pulse/api/` and `web/` with FastAPI, React, TypeScript, Vite and ECharts. Prioritize linked timelines, heatmap zoom and side-by-side inspection. Optional external AI can explain selected evidence on explicit request. Keep replay, diagnosis and checks usable offline.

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

Use [the recording commands](recording-schema.md#capturing-data-for-replay) to capture on WSL or the VM. The first basic capture has no event stream, scheduler data or fine bins. Full captures add syscall details and events, with scheduling still to come. Keep the overview usable and show unavailable detail explicitly. The seven-field `results/*.json` files support aggregate plots only.

Check a real short run before building extra views. The [report](../README.md#2-analysis) should include capture methods, measured results, interpretation and limitations. Document each implemented bonus with its method, measured example and interpretation.
