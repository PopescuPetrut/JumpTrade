"""Launch one producer/consumer pair and publish a completed PULSE recording."""

import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import platform
import select
import signal
import subprocess
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
DELAY = 0.5
TIMEOUT = 600
PREFIXES = {"market-data": "md", "cpu-intensive": "cpuint", "io-intensive": "io"}
DIRECTORIES = {"shm": "shm", "unix": "unix-sock", "net": "net-sock",
               "net-iovec": "net-sock-iovec"}
GRADING_FIELDS = ("timestamp", "pid", "syscall_count", "syscall_errors",
                  "unmatched_exits", "start_failures", "syscall_duration_histogram")


def source_revision():
    """Commit of the code that ran, with -dirty for uncommitted source changes.

    Outside a git checkout (the submission archive has no .git), fall back to
    the REVISION file that `make zip` writes, so runs never depend on git.
    """
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                           stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        stamp = ROOT / "REVISION"
        return stamp.read_text().strip() if stamp.exists() else "unknown"
    # Source changes only: replacing a tracked result must not mark later runs dirty.
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--", ".", ":(exclude)results"],
                      cwd=ROOT).returncode:
        revision += "-dirty"
    return revision


def write_metadata(directory, metadata):
    pending = directory / "metadata.tmp"
    pending.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    pending.replace(directory / "metadata.json")


def start_stopped(binary, cwd):
    # The shell and its replacement share a PID. Wait for the actual stop.
    child = subprocess.Popen(
        ["/bin/sh", "-c", 'kill -STOP $$; exec "$1"', "launcher", binary],
        cwd=cwd, stdout=subprocess.DEVNULL,
    )
    _, status = os.waitpid(child.pid, os.WUNTRACED)
    if not os.WIFSTOPPED(status):
        child.returncode = os.waitstatus_to_exitcode(status)
        raise RuntimeError("target exited before synchronization")
    return child


def check_children(children):
    for role, child in children.items():
        if child.poll() not in (0, None):
            raise RuntimeError(f"{role} exited with status {child.returncode}")


def stream_rows(pipe, children, deadline):
    """Read in chunks so a burst of events doesn't require one read per byte."""
    pending = b""
    while True:
        check_children(children)
        if time.monotonic() >= deadline:
            raise TimeoutError("workload timed out")
        if not select.select([pipe], [], [], 0.25)[0]:
            continue
        chunk = os.read(pipe.fileno(), 65536)
        if not chunk:
            if pending:
                raise RuntimeError("truncated observer record")
            return
        *lines, pending = (pending + chunk).split(b"\n")
        for line in lines:
            yield json.loads(line)


def save_stream(rows, metadata, recording):
    """Keep the seven grading fields separate from optional replay detail."""
    detailed = "threshold_ns" in metadata
    identity = {"schema_version": 1, "run_id": metadata["run_id"]}
    duration = event_count = omitted = no_scheduler = calls = last_event_end = 0
    ended = False
    with (
        (recording / "samples.jsonl").open("w", encoding="utf-8") as samples,
        (recording / "grading.tmp").open("w", encoding="utf-8") as grading,
        (recording / "events.jsonl").open("w", encoding="utf-8") if detailed
        else nullcontext() as events,
    ):
        for row in rows:
            if ended:
                raise RuntimeError("data after event stream ended")
            if detailed and row.get("event") == "stream_end":
                ended = True
                metadata.update(eligible_events=row["eligible_events"],
                                dropped_events=row["dropped_events"])
                if event_count + row["dropped_events"] != row["eligible_events"]:
                    raise RuntimeError("event count differs from collector totals")
                if row["eligible_events"] > calls or (
                    metadata["threshold_ns"] == 0 and row["eligible_events"] != calls
                ):
                    raise RuntimeError("event count inconsistent with matched calls")
                if last_event_end > duration:
                    raise RuntimeError("event exceeds the recorded lifetime")
                continue
            if row["pid"] != metadata["pid"]:
                raise RuntimeError("observer returned a different target PID")
            if "event" in row:
                if not detailed or row["event"] != "slow_syscall":
                    raise RuntimeError("unexpected event type")
                if (row["duration_ns"] < metadata["threshold_ns"]
                        or row["id"] != event_count + 1):
                    raise RuntimeError("invalid slow syscall event")
                last_event_end = max(last_event_end, row["start_ns"] + row["duration_ns"])
                print(json.dumps(row | identity), file=events)
                event_count += 1
                continue
            if row["start_ns"] != duration or row["elapsed_ns"] <= 0:
                raise RuntimeError("non-contiguous sample")
            if sum(row["syscall_duration_histogram"]) != row["syscall_count"]:
                raise RuntimeError("inconsistent syscall histogram")
            duration += row["elapsed_ns"]
            calls += row["syscall_count"]
            if not metadata["exec_seen"]:
                metadata["exec_seen"] = True
                write_metadata(recording, metadata)
            if detailed:
                events.flush()
                if "duration_bins" not in row or "syscalls" not in row:
                    omitted += 1
                if "scheduler" not in row:
                    no_scheduler += 1
            print(json.dumps(row | identity), file=samples, flush=True)
            print(json.dumps({key: row[key] for key in GRADING_FIELDS}), file=grading)
    if detailed and not ended:
        raise RuntimeError("missing final event counters")
    notes = []
    if omitted:
        notes.append(f"Partial optional breakdown in {omitted} sample(s).")
    if no_scheduler:
        notes.append(f"Scheduler totals unavailable in {no_scheduler} sample(s): "
                     "ambiguous, untracked or inconsistent thread state.")
    if notes:
        metadata["notes"] = notes
    return duration


def capture(binaries, cwd, collector, metadata, recording, output):
    role = metadata["role"]
    target = start_stopped(binaries[role], cwd)
    children = {role: target}
    observer = None
    try:
        metadata["pid"] = target.pid
        write_metadata(recording, metadata)
        command = [*collector, str(target.pid), "--wait-exec"]
        if "threshold_ns" in metadata:
            command.extend(["--threshold-ns", str(metadata["threshold_ns"])])
        observer = subprocess.Popen(command, stdout=subprocess.PIPE, bufsize=0)
        pipe = observer.stdout
        if not select.select([pipe], [], [], 15)[0] or pipe.readline() != b"READY\n":
            raise RuntimeError("observer failed to confirm attachment")

        for name in ("producer", "consumer"):
            if name == role:
                target.send_signal(signal.SIGCONT)
            else:
                children[name] = subprocess.Popen(
                    [binaries[name]], cwd=cwd, stdout=subprocess.DEVNULL
                )
            if name == "producer":
                time.sleep(DELAY)
                check_children(children)

        deadline = time.monotonic() + TIMEOUT
        duration = save_stream(stream_rows(pipe, children, deadline), metadata, recording)

        if observer.wait(timeout=5) != 0 or not duration:
            raise RuntimeError("observer did not capture a complete execution")
        metadata.update(exit_seen=True, duration_ns=duration)
        for child in children.values():
            child.wait(timeout=max(0, deadline - time.monotonic()))
        check_children(children)
        (recording / "grading.tmp").replace(output)
        metadata["status"] = "complete"
    except BaseException as error:
        metadata.update(status="failed", notes=[str(error) or "interrupted"])
        raise
    finally:
        for child in children.values():
            if child.poll() is None:
                child.kill()
            child.wait()
        try:
            if observer is not None:
                observer.communicate(timeout=5)
        finally:
            write_metadata(recording, metadata)


def parse_args():
    parser = argparse.ArgumentParser(prog="./run.sh", description=__doc__)
    parser.add_argument("workload", choices=PREFIXES)
    parser.add_argument("ipc", choices=DIRECTORIES)
    parser.add_argument("role", choices=("consumer", "producer"), default="consumer", nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--basic", action="store_true", help="collect assignment counters only")
    mode.add_argument("--threshold-ns", type=int, default=100_000,
                      help="record calls at least this long in ns (default 100000, 0 for all)")
    args = parser.parse_args()
    if args.ipc == "net-iovec" and args.workload != "io-intensive":
        parser.error("net-iovec is only available for io-intensive")
    if not 0 <= args.threshold_ns < 2**64:
        parser.error("threshold must be an unsigned 64-bit integer")
    return args


def main():
    args = parse_args()
    workload, ipc, role = args.workload, args.ipc, args.role
    directory = ROOT / workload / DIRECTORIES[ipc]
    prefix = ipc if ipc == "net-iovec" else f"{PREFIXES[workload]}-{ipc}"
    subprocess.run(["bazel", "build", "//..."], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    collector = [ROOT / "bazel-bin/observer/observer"]
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        collector = ["sudo", "-n", *collector]
    binaries = {
        name: ROOT / "bazel-bin" / workload / f"{prefix}-{name}"
        for name in ("producer", "consumer")
    }
    label = f"{workload}-{ipc}-{role}"
    # RESULTS_DIR lets ./run_all write elsewhere and leave results/ untouched.
    output = Path(os.environ.get("RESULTS_DIR", ROOT / "results")).resolve() / f"{label}.json"
    run_id = f"{label}-{uuid.uuid4().hex[:12]}"
    recording = output.parent / "recordings" / run_id
    revision = source_revision()
    metadata = dict(
        schema_version=1, run_id=run_id, workload=workload, ipc=ipc, role=role,
        revision=revision, environment=platform.node(), kernel=platform.release(),
        mode="basic" if args.basic else "full", capture="launch", status="recording",
        exec_seen=False, exit_seen=False, launch_delay_ns=int(DELAY * 1e9),
    )
    if not args.basic:
        metadata["threshold_ns"] = args.threshold_ns
    if workload == "cpu-intensive":
        source = directory / "include/utils.h"
    else:
        filename = "updates.txt" if workload == "market-data" else "updates__10k.txt"
        source = directory.parent / filename
    metadata["input_id"] = "sha256-" + hashlib.sha256(source.read_bytes()).hexdigest()
    recording.mkdir(parents=True)
    print(f"Recording: {os.path.relpath(recording, ROOT)}", flush=True)
    capture(binaries, directory, collector, metadata, recording, output)
    print(f"Observer output: {os.path.relpath(output, ROOT)}")
    if not args.basic:
        print(f"Eligible events: {metadata['eligible_events']}, dropped: {metadata['dropped_events']}")
    for note in metadata.get("notes", []):
        print(note, file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        sys.exit(f"Capture failed: {error}")
