"""Profile one executable with the same stopped-target protocol as run.sh."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from pulse.build import build
from pulse.stream import capture_results, save_stream, stream_rows, write_metadata

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = capture_results(ROOT) / "recordings"
THRESHOLD_NS = 100_000

# An isolated, stopped launcher retains its PID across exec. No shell is
# involved, including for filenames with spaces or arguments containing '$'.
_LAUNCHER = """
import os, signal, sys
os.kill(os.getpid(), signal.SIGSTOP)
os.execv(sys.argv[1], sys.argv[1:])
"""


@dataclass(frozen=True)
class Program:
    path: Path
    arguments: str
    cwd: Path

    @classmethod
    def parse(cls, name: str, arguments: str, directory: str) -> Program:
        cwd = Path(directory.strip() or ".").expanduser().resolve()
        if not cwd.is_dir():
            raise ValueError(f"Working directory does not exist: {cwd}")
        name = name.strip()
        if not name:
            raise ValueError("Choose an executable or enter its path.")
        path = cwd / Path(name).expanduser()
        if "/" not in name and not path.exists():
            found = shutil.which(name)
            if found:
                path = Path(found).absolute()
        if not path.is_file():
            raise ValueError(f"File not found: {path}")
        if not os.access(path, os.X_OK):
            raise ValueError(f"File is not executable: {path}")
        shlex.split(arguments)  # validate quoting before authentication
        # Preserve symlinks. A name such as python in a venv can be significant.
        return cls(path, arguments, cwd)


def collector_command() -> list[str]:
    """Run before the dashboard takes control of the terminal."""
    observer = ROOT / "bazel-bin/observer/observer"
    if not observer.is_file():
        observer = build(ROOT) / "observer/observer"
    if os.geteuid() == 0:
        return [str(observer)]
    print("PULSE needs sudo for the eBPF observer. The program runs as your user.", flush=True)
    subprocess.run(["sudo", "-v"], check=True)
    return ["sudo", "-n", str(observer)]


def log_tail(path: Path, limit: int = 8192) -> str:
    """Bound the output pane even for a very verbose executable."""
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - limit))
            data = stream.read(limit)
    except OSError:
        return ""
    return "".join(c for c in data.decode(errors="replace") if c.isprintable() or c in "\t\n")


def _stop(target: subprocess.Popen) -> None:
    if target.poll() is None:
        # Only this launcher's private process group, never PULSE's terminal.
        with suppress(ProcessLookupError):
            os.killpg(target.pid, signal.SIGKILL)
        target.wait()


def _collect(directory, meta, target, observer):
    """Drain independently of rendering, including while the view is paused."""
    try:
        rows = stream_rows(observer.stdout, {}, deadline=None)
        duration = save_stream(rows, meta, directory, write_grade=False)
        if observer.wait(timeout=5) or not duration:
            raise RuntimeError("Observer ended before a complete capture. See observer.log.")
        code = target.wait(timeout=5)
        meta.update(exit_seen=True, exit_code=code, duration_ns=duration)
        if code != 0:
            raise RuntimeError(f"Program exited with status {code}. See stderr.log.")
        meta["status"] = "complete"
    except Exception as error:
        meta.update(status="failed", notes=[str(error) or "Collection interrupted"])
        _stop(target)
    finally:
        write_metadata(directory, meta)


@contextmanager
def profile(program: Program, collector: list[str], recordings: Path = RECORDINGS):
    """Yield the live recording directory only once the observer is ready."""
    slug = re.sub(r"[^a-zA-Z0-9_-]", "_", program.path.name)[:48]
    run_id = f"exec-{slug}-{uuid.uuid4().hex[:12]}"
    directory = recordings / run_id
    with program.path.open("rb") as binary:
        revision = hashlib.file_digest(binary, "sha256").hexdigest()
    directory.mkdir(mode=0o700, parents=True)
    meta = dict(
        schema_version=1, run_id=run_id, workload=f"exec-{slug}", ipc="none", role="other",
        revision=f"sha256-{revision}", environment=platform.node(), kernel=platform.release(),
        mode="full", capture="launch", status="recording", exec_seen=False, exit_seen=False,
        threshold_ns=THRESHOLD_NS,
    )
    target = observer = worker = None
    with (
        (directory / "stdout.log").open("xb") as out,
        (directory / "stderr.log").open("xb") as err,
        (directory / "observer.log").open("xb") as diagnostics,
    ):
        try:
            target = subprocess.Popen(
                [sys.executable, "-I", "-S", "-c", _LAUNCHER,
                 str(program.path), *shlex.split(program.arguments)],
                cwd=program.cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=True,
            )
            _, status = os.waitpid(target.pid, os.WUNTRACED)
            if not os.WIFSTOPPED(status):
                target.returncode = os.waitstatus_to_exitcode(status)
                raise RuntimeError("Launcher exited before synchronization")
            meta["pid"] = target.pid
            write_metadata(directory, meta)
            observer = subprocess.Popen(
                [*collector, str(target.pid), "--wait-exec", "--threshold-ns", str(THRESHOLD_NS)],
                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=diagnostics, bufsize=0,
            )
            pipe = observer.stdout
            if not select.select([pipe], [], [], 15)[0] or pipe.readline() != b"READY\n":
                reason = log_tail(directory / "observer.log", 500).strip()
                raise RuntimeError(f"Observer did not attach. {reason or 'No READY signal.'}")
            target.send_signal(signal.SIGCONT)
            worker = threading.Thread(target=_collect, args=(directory, meta, target, observer))
            worker.start()
            yield directory
        except BaseException as error:
            if worker is None and "pid" in meta:
                meta.update(status="failed", notes=[str(error) or "Launch interrupted"])
                write_metadata(directory, meta)
            raise
        finally:
            if target is not None:
                _stop(target)
            if worker is not None:
                worker.join(timeout=5)
            if observer is not None:
                if observer.poll() is None:
                    observer.terminate()
                    observer.wait(timeout=5)
                observer.stdout.close()
            if worker is not None and worker.is_alive():
                worker.join(timeout=5)
