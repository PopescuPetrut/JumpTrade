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
# New results go to results/ (results/<workload>-<ipc>-<role>.json plus
# results/recordings/). The submitted results are a separate snapshot in
# artefacts/results/, which this script never writes to. Needs sudo for the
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
echo "Done. New results: results/   Submitted results: artefacts/results/"
