#!/bin/bash
# Serial 18-run collection (docs/AGENT_HANDOFF.md section 9), full mode.
#   scripts/campaign.sh                 all 18 runs + io-intensive net-iovec
#   scripts/campaign.sh market-data     only one workload
# Stops at the first failure; rerun with the missing workload afterwards.
# Writes campaign/<timestamp>/ under the active results directory.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

workloads=("${@:-market-data cpu-intensive io-intensive}")
read -r -a workloads <<<"${workloads[*]}"
stamp=$(date +%Y%m%d-%H%M%S)
results=$(python3 -c 'from scripts.run_workload import output_root; print(output_root().name)')
out="$results/campaign/$stamp"
mkdir -p "$results/campaign"
mkdir "$out"
exec > >(tee -a "$out/log.txt") 2>&1

provenance() {
	echo "== $1: $(date -Is)"
	echo "host $(hostname) kernel $(uname -r) cpus $(nproc)"
	python3 -c 'from scripts.run_workload import source_revision; print(source_revision())'
	if [[ -e .git ]]; then git status --short; fi
}
provenance start >"$out/provenance.txt"

bazel build //... >/dev/null
sudo -v
python3 -B scripts/smoke_observer.py

run() {
	printf '\n### %s %s %s\n' "$1" "$2" "$3"
	bash run.sh "$1" "$2" "$3" --campaign-dir "$out"
	sudo -v
}

for workload in "${workloads[@]}"; do
	for ipc in shm unix net; do
		for role in consumer producer; do
			run "$workload" "$ipc" "$role"
		done
	done
	if [ "$workload" = io-intensive ]; then
		for role in consumer producer; do
			run io-intensive net-iovec "$role"
		done
	fi
done

provenance end >>"$out/provenance.txt"
python3 -B scripts/campaign_check.py --strict --manifest "$out/runs.jsonl" \
    --iovec --workloads "${workloads[@]}"
echo "Campaign log: $out"
