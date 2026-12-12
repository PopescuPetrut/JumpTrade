"""Launch one producer/consumer pair and publish a completed PULSE recording."""

import argparse
import hashlib
import json
import os
import platform
import re
import select
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pulse.build import build  # noqa: E402
from pulse.stream import GRADING_FIELDS as GRADING_FIELDS  # noqa: E402
from pulse.stream import (  # noqa: E402
    capture_results,
    check_children,
    save_stream,
    stream_rows,
    write_metadata,
)

DELAY = 0.5
TIMEOUT = 600
PREFIXES = {"market-data": "md", "cpu-intensive": "cpuint", "io-intensive": "io"}
DIRECTORIES = {"shm": "shm", "unix": "unix-sock", "net": "net-sock",
               "net-iovec": "net-sock-iovec"}


def output_root():
    # run_all compares its captures with results/ in both a checkout and a ZIP.
    if directory := os.environ.get("RESULTS_DIR"):
        return Path(directory).resolve()
    return capture_results(ROOT)


def source_revision():
    if not (ROOT / ".git").exists():
        stamp = ROOT / "REVISION"
        if stamp.is_file():
            return stamp.read_text().strip()
        # A ZIP may be extracted inside an unrelated checkout. Fingerprint the
        # sources actually present instead of borrowing the parent repository's HEAD.
        digest = hashlib.sha256()
        paths = [ROOT / name for name in ("run.sh", "scripts/run_workload.py", "pulse/build.py",
                                          "pulse/stream.py", "MODULE.bazel", ".bazelversion")]
        for folder in ("observer", *PREFIXES):
            paths.extend(p for p in (ROOT / folder).rglob("*")
                         if p.suffix in (".c", ".h", ".bazel"))
        for path in sorted(paths):
            digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        return "source-sha256-" + digest.hexdigest()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    # Source changes only: replacing a tracked result must not mark later runs dirty.
    if subprocess.run(["git", "diff", "--quiet", "HEAD", "--", ".", ":(exclude)results"],
                      cwd=ROOT).returncode:
        revision += "-dirty"
    return revision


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


def manifest_entry(label, metadata):
    fields = ("run_id", "revision", "environment", "kernel", "mode", "threshold_ns",
              "input_id", "launch_delay_ns", "messages")
    return {"label": label, **{key: metadata[key] for key in fields if key in metadata}}


def update_count(source, log):
    """Match the consumer's persisted symbols and prices to the input in order."""
    expected = source.read_text().splitlines()
    actual = log.read_text().splitlines(keepends=True)
    if not expected or len(actual) != len(expected):
        raise ValueError(f"{log}: {len(actual)} updates for {len(expected)} input rows")
    pattern = re.compile(r"\[(?:ADDED|UPDATE)\] (\S+) (?:\d+ -> )?(\d+) \[latency: -?\d+ ns\]\n")
    for number, (row, line) in enumerate(zip(expected, actual, strict=True), 1):
        match = pattern.fullmatch(line)
        if not match or row.split() != list(match.groups()):
            raise ValueError(f"{log}: update {number} differs from input")
    return len(actual)


def capture(binaries, cwd, collector, metadata, recording, output, campaign_dir=None):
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
        if metadata["workload"] == "io-intensive":
            log = cwd / "updates.log"
            if campaign_dir is not None:
                saved = campaign_dir / f"{output.stem}.updates.log"
                with saved.open("xb") as archive:
                    archive.write(log.read_bytes())
                log = saved
            metadata["messages"] = update_count(cwd.parent / "updates__10k.txt", log)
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
            (recording / "grading.tmp").unlink(missing_ok=True)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="./run.sh", description=__doc__,
        epilog="Omit the workload to build, capture and open both dashboards. "
               "Use bash run.sh --replay to review the saved data without sudo.",
    )
    parser.add_argument("workload", choices=PREFIXES)
    parser.add_argument("ipc", choices=DIRECTORIES)
    parser.add_argument("role", choices=("consumer", "producer"), default="consumer", nargs="?")
    parser.add_argument("--campaign-dir", type=Path, help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--basic", action="store_true", help="collect assignment counters only")
    mode.add_argument("--threshold-ns", type=int, default=100_000,
                      help="record calls at least this long in ns (default 100000, 0 for all)")
    args = parser.parse_args(argv)
    if args.ipc == "net-iovec" and args.workload != "io-intensive":
        parser.error("net-iovec is only available for io-intensive")
    if not 0 <= args.threshold_ns < 2**64:
        parser.error("threshold must be an unsigned 64-bit integer")
    return args


def main(argv=None, *, results=None):
    args = parse_args(argv)
    workload, ipc, role = args.workload, args.ipc, args.role
    directory = ROOT / workload / DIRECTORIES[ipc]
    prefix = ipc if ipc == "net-iovec" else f"{PREFIXES[workload]}-{ipc}"
    built = build(ROOT, (directory, prefix))
    collector = [built / "observer/observer"]
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        collector = ["sudo", "-n", *collector]
    binaries = {
        name: built / workload / f"{prefix}-{name}"
        for name in ("producer", "consumer")
    }
    label = f"{workload}-{ipc}-{role}"
    output = (results or output_root()) / f"{label}.json"
    run_id = f"{label}-{uuid.uuid4().hex[:12]}"
    recording = output.parent / "recordings" / run_id
    metadata = dict(
        schema_version=1, run_id=run_id, workload=workload, ipc=ipc, role=role,
        revision=source_revision(), environment=platform.node(), kernel=platform.release(),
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
    capture(binaries, directory, collector, metadata, recording, output, args.campaign_dir)
    if args.campaign_dir is not None:
        with (args.campaign_dir / "runs.jsonl").open("a", encoding="utf-8") as manifest:
            print(json.dumps(manifest_entry(label, metadata)), file=manifest)
    print(f"Observer output: {os.path.relpath(output, ROOT)}")
    if not args.basic:
        print(f"Eligible events: {metadata['eligible_events']}, "
              f"dropped: {metadata['dropped_events']}")
    for note in metadata.get("notes", []):
        print(note, file=sys.stderr)
    return recording


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        sys.exit(f"Capture failed: {error}")
