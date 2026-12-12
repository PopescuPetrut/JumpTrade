#!/usr/bin/env bash
# Every live check of the observer, in sequence, with the full output kept
# as evidence in results/bonus/live-checks.log. Needs sudo (asked once).
set -o pipefail
cd "$(dirname "$0")/.." || exit 1
output=$(python3 -c 'from scripts.sched_check import CHECK_RESULTS; print(CHECK_RESULTS)') || exit 1
log="$output/bonus/live-checks.log"
mkdir -p "$output/bonus" || exit 1
sudo -v || exit 1
{
    echo "# $(date -Is)  revision $(python3 -c 'from scripts.run_workload import source_revision; print(source_revision())')  kernel $(uname -r)"
    status=0
    for check in scripts/sched_check.py scripts/fault_check.py \
                 scripts/correctness_check.py scripts/overhead_check.py; do
        echo
        echo "### python3 $check"
        python3 -B "$check" || status=1
    done
    echo
    echo "### overall: $([ $status = 0 ] && echo PASS || echo FAILED)"
    exit $status
} 2>&1 | tee "$log"
