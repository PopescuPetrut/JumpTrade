"""Exercise the built observer against this process for four seconds."""

import errno
import json
import os
from pathlib import Path
import subprocess
import time


OBSERVER = Path(__file__).resolve().parents[1] / "bazel-bin/observer/observer"


def main():
    if not OBSERVER.is_file():
        raise SystemExit("Build the observer first with bazel build //observer")

    pid = os.getpid()
    command = ["timeout", "--signal=INT", "--kill-after=2s", "4s", str(OBSERVER), str(pid)]
    if os.geteuid() != 0:
        subprocess.run(["sudo", "-v"], check=True)
        command = ["sudo", "-n", *command]

    # Only the collector needs privileges. Keep generating calls until timeout.
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as observer:
        while observer.poll() is None:
            os.getpid()
            try:
                os.close(-1)
            except OSError as error:
                if error.errno != errno.EBADF:
                    raise
            time.sleep(0.05)
        output = observer.stdout.read()

    print(output, end="")
    if observer.returncode != 124:  # GNU timeout expired as planned
        raise SystemExit(f"Observer stopped unexpectedly (exit {observer.returncode})")
    for line in output.splitlines():
        sample = json.loads(line)
        buckets = sample["syscall_duration_histogram"]
        if sample["pid"] != pid or len(buckets) != 5 or sum(buckets) != sample["syscall_count"]:
            raise SystemExit("Invalid PID or inconsistent histogram")
        if sample["syscall_errors"] > 0 and buckets[4] > 0:
            print("PASS: captured failed calls and calls lasting at least 10 ms")
            return
    raise SystemExit("FAIL: no sample captured both the failed closes and the sleeps")


if __name__ == "__main__":
    main()
