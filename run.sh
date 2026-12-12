#!/bin/bash
# Usage: ./run.sh <workload> <ipc> [role] [--basic | --threshold-ns N]
#   workload: market-data | cpu-intensive | io-intensive
#   ipc:      shm | unix | net | net-iovec (I/O only)
#   role:     consumer (default) | producer
# Output:     results/<workload>-<ipc>-<role>.json (one JSON object per line)

set -euo pipefail

root=$(cd "$(dirname "$0")" && pwd)
cd "$root"
exec python3 scripts/run_workload.py "$@"
