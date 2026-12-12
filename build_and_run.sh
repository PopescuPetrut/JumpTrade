#!/bin/bash
# Compiles everything and runs every required experiment.
#
#   ./build_and_run.sh                    all 18 runs + io-intensive net-iovec
#   ./build_and_run.sh market-data        one workload only
#
# 1. bazel build //...                    observer, workloads, test programs
# 2. bazel test //observer:sched_test     rootless test of the BPF accounting
# 3. scripts/campaign.sh                  ./run.sh for every workload x ipc x
#                                         role, validation of each result,
#                                         and scripts/campaign_check.py
#
# New results go to run-results/ in packaged archives or results/ in a
# checkout. RESULTS_DIR overrides the destination. Needs sudo for the
# observer (asked once). io-intensive takes about 20 s per run on an SSD.
set -euo pipefail
cd "$(dirname "$0")"

echo "== build"
bazel build //...
echo "== unit test"
bazel test //observer:sched_test
echo "== experiments"
scripts/campaign.sh "$@"
echo
echo "Done. New results: $(python3 -c 'from scripts.run_workload import output_root; print(output_root())')"
