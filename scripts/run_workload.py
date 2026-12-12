"""Launch one producer/consumer pair and publish a completed PULSE recording."""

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


def capture(binaries, cwd, collector, metadata, recording, output):
    role = metadata["role"]
    target = start_stopped(binaries[role], cwd)
    children = {role: target}
    observer = None
    try:
        metadata["pid"] = target.pid
        write_metadata(recording, metadata)
        observer = subprocess.Popen(
            [*collector, str(target.pid), "--wait-exec"], stdout=subprocess.PIPE, bufsize=0
        )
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
        duration = 0
        with (
            (recording / "samples.jsonl").open("w", encoding="utf-8") as samples,
            (recording / "grading.tmp").open("w", encoding="utf-8") as grading,
        ):
            while True:
                check_children(children)
                if time.monotonic() >= deadline:
                    raise TimeoutError("workload timed out")
                if not select.select([pipe], [], [], 0.25)[0]:
                    continue
                line = pipe.readline()
                if not line:
                    break
                row = json.loads(line)
                if (row["pid"] != target.pid or row["start_ns"] != duration
                        or row["elapsed_ns"] <= 0):
                    raise RuntimeError("invalid target or non-contiguous sample")
                if sum(row["syscall_duration_histogram"]) != row["syscall_count"]:
                    raise RuntimeError("inconsistent syscall histogram")
                duration += row["elapsed_ns"]
                if not metadata["exec_seen"]:
                    metadata["exec_seen"] = True
                    write_metadata(recording, metadata)
                sample = dict(row, schema_version=1, run_id=metadata["run_id"])
                print(json.dumps(sample), file=samples, flush=True)
                del row["start_ns"], row["elapsed_ns"]
                print(json.dumps(row), file=grading)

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


def main(workload, ipc, role, prefix, directory):
    collector = [ROOT / "bazel-bin/observer/observer"]
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        collector = ["sudo", "-n", *collector]
    binaries = {
        name: ROOT / "bazel-bin" / workload / f"{prefix}-{ipc}-{name}"
        for name in ("producer", "consumer")
    }
    label = f"{workload}-{ipc}-{role}"
    output = ROOT / "results" / f"{label}.json"
    run_id = f"{label}-{uuid.uuid4().hex[:12]}"
    recording = output.parent / "recordings" / run_id
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=ROOT).returncode:
        revision += "-dirty"
    metadata = dict(
        schema_version=1, run_id=run_id, workload=workload, ipc=ipc, role=role,
        revision=revision, environment=platform.node(), kernel=platform.release(),
        mode="basic", capture="launch", status="recording", exec_seen=False,
        exit_seen=False, launch_delay_ns=int(DELAY * 1e9),
    )
    recording.mkdir(parents=True)
    print(f"Recording: {recording.relative_to(ROOT)}", flush=True)
    capture(binaries, ROOT / workload / directory, collector, metadata, recording, output)
    print(f"Observer output: {output.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        sys.exit(f"Capture failed: {error}")
