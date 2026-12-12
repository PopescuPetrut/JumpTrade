#!/bin/bash
# Serial 18-run collection (docs/AGENT_HANDOFF.md section 9), full mode.
#   scripts/campaign.sh                 all 18 runs + io-intensive net-iovec
#   scripts/campaign.sh market-data     only one workload
# Stops at the first failure; rerun with the missing workload afterwards.
# Writes results/campaign/<timestamp>/ with the log, provenance and updates.log
# copies.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
cd "$root"

workloads=("${@:-market-data cpu-intensive io-intensive}")
read -r -a workloads <<<"${workloads[*]}"
stamp=$(date +%Y%m%d-%H%M%S)
out="results/campaign/$stamp"
mkdir -p "$out"
exec > >(tee -a "$out/log.txt") 2>&1

provenance() {
	echo "== $1: $(date -Is)"
	echo "host $(hostname) kernel $(uname -r) cpus $(nproc)"
	# The submission archive has no .git: fall back to its REVISION file.
	git rev-parse HEAD 2>/dev/null || cat REVISION 2>/dev/null || echo unknown
	git status --short 2>/dev/null || true
}
provenance start >"$out/provenance.txt"

bazel build //... >/dev/null
sudo -v
python3 -B scripts/smoke_observer.py

run() {
	printf '\n### %s %s %s\n' "$1" "$2" "$3"
	./run.sh "$1" "$2" "$3"
	if python3 -c 'import jsonschema, jsonpointer' 2>/dev/null; then
		python3 -B docs/validate.py "results/$1-$2-$3.json"
	else
		echo "schema check skipped: apt install python3-jsonschema python3-jsonpointer"
	fi
	# Consumers truncate the log, so keep each run's copy.
	if [ -f updates.log ]; then cp updates.log "$out/$1-$2-$3.updates.log"; fi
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
python3 -B scripts/campaign_check.py
echo "Campaign log: $out"
