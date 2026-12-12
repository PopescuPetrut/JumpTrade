"""One-command capture and review session for the extracted submission."""

import errno
import os
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager

from pulse.core import RecordingError, load
from pulse.tui.app import PulseApp
from pulse.tui.model import Playback
from pulse.web.api import Library
from pulse.web.server import make_server
from scripts import run_workload

ROOT = run_workload.ROOT
SAVED = ROOT / "results"
FRESH = ROOT / "run-results"
CASE = ("market-data", "unix", "producer")


def submitted_run(case):
    for row in Library(SAVED).runs():
        if row["graded"] and (row["workload"], row["ipc"], row["role"]) == case:
            return SAVED / "recordings" / row["run_id"]
    raise RecordingError(f"Missing submitted recording for {' / '.join(case)}")


@contextmanager
def dashboard(current):
    """Bind before advertising a URL. Never take over an occupied port."""
    def bind(port):
        return make_server(SAVED, port=port, session_run=current, quiet=True)

    try:
        server = bind(8000)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        server = bind(0)
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def open_page(url):
    # A browser running inside the terminal would compete with Textual for input.
    opener = shutil.which("wslview")
    if not opener and os.environ.get("WSL_DISTRO_NAME"):
        opener = shutil.which("explorer.exe")
    if not opener and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        opener = shutil.which("xdg-open")
    if opener:
        try:
            subprocess.Popen([opener, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass  # The URL stays on screen for remote and headless sessions.


def run(*, replay=False, open_browser=True):
    """Report a failed capture even if the submitted replay can still be viewed."""
    failed = False
    fresh = None
    if not replay:
        print("PULSE  ·  Building the observer and workloads.", flush=True)
        print("The observer may request sudo. New measurements go to run-results/.", flush=True)
        try:
            fresh = run_workload.main(list(CASE), results=FRESH)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
            failed = True
            print(f"Capture failed ({error}). Opening submitted results. "
                  "See README.md for build prerequisites.", file=sys.stderr, flush=True)

    try:
        if fresh is None:
            current = submitted_run(("cpu-intensive", "unix", "consumer"))
            other = submitted_run(("cpu-intensive", "net", "consumer"))
            mode = "Capture failed · saved replay" if failed else "Saved replay"
        else:
            current = fresh
            other = submitted_run(CASE)
            mode = "Fresh capture"
        rec = load(current)
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(f"{mode} · {rec.run_id} · {len(rec.samples)} samples")
            print("Run bash run.sh in a terminal to open both dashboards.")
            return int(failed)

        with dashboard(current) as url:
            print(f"{mode} · {url} · Q stops both dashboards", flush=True)
            if open_browser:
                open_page(url + "#/run/" + rec.run_id)
            PulseApp(Playback.for_replay(rec), compare_path=str(other),
                     session=f"{mode}   ·   Web {url}   ·   Q stops both").run()
    except (OSError, RecordingError) as error:
        print(f"Cannot open PULSE ({error}).", file=sys.stderr)
        return 1
    return int(failed)
