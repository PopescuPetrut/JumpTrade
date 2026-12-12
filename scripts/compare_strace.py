"""Compare a single-threaded PULSE launch with a separate strace -qq run."""

import argparse
import errno
from itertools import zip_longest
import json
from pathlib import Path
import re
import sys


def recorded_calls(directory):
    meta = json.loads((directory / "metadata.json").read_text())
    if (meta["status"] != "complete" or meta["capture"] != "launch"
            or meta.get("threshold_ns") != 0 or meta["dropped_events"]):
        raise ValueError("use a complete launch with --threshold-ns 0 and zero drops")
    calls = []
    for line in (directory / "events.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event["run_id"] != meta["run_id"] or event["tid"] != meta["pid"]:
            raise ValueError("expected one run and only the main thread")
        # Successful values such as addresses and PIDs can differ between runs.
        calls.append((event["syscall"], max(0, -event["ret"])))
    if not calls or len(calls) != meta["eligible_events"]:
        raise ValueError("incomplete or empty event stream")
    return calls


def traced_calls(path):
    lines = path.read_text().splitlines()
    if (not lines or not lines[0].startswith("execve(")
            or not lines[-1].startswith(("exit_group(0)", "exit(0)"))):
        raise ValueError("expected strace -qq from execve through successful exit")

    calls = []
    for line in lines[1:-1]:
        match = re.fullmatch(r"(\w+)\(.*\)\s+= (.+)", line)
        if not match or match[2].startswith("?"):
            raise ValueError(f"unsupported strace line: {line}")
        error = 0
        if match[2].startswith("-1 "):
            name = match[2].split()[1]
            error = getattr(errno, name, None)
            if error is None:
                raise ValueError(f"unknown errno: {name}")
            print(line)
        calls.append((match[1], error))
    return calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    observed = recorded_calls(args.recording)
    traced = traced_calls(args.trace)
    for index, (event, call) in enumerate(zip_longest(observed, traced), 1):
        if event != call:
            sys.exit(f"First difference at call {index} (name, errno): "
                     f"PULSE {event}, strace {call}")
    print(f"PASS: {len(observed)} calls match in order, including errno values")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"Comparison failed: {error}")
