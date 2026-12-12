#!/bin/bash
# Usage: bash run.sh                build, capture and open both dashboards
#        bash run.sh --replay       open both dashboards from the saved evidence
#        ./run.sh <workload> <ipc> [role] [--basic | --threshold-ns N]
#   workload: market-data | cpu-intensive | io-intensive
#   ipc:      shm | unix | net | net-iovec (I/O only)
#   role:     consumer (default) | producer
# Named workloads write results/ in a checkout, run-results/ in a submission ZIP.

set -euo pipefail

root=$(cd "$(dirname "$0")" && pwd)
cd "$root"
if [[ $# == 0 || $1 == --replay || $1 == --no-browser ]]; then
    exec python3 start.py judge "$@"
fi
exec python3 scripts/run_workload.py "$@"
