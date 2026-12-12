"""Start PULSE from an extracted ZIP or a source checkout."""

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def prepare():
    """Prefer the self-contained Linux bundle. A source ZIP can set up its own venv."""
    abi = f"cp{sys.version_info.major}{sys.version_info.minor}"
    vendor = ROOT / "vendor"
    native = vendor / f"{abi}-{platform.machine()}"
    if sys.platform == "linux" and sys.implementation.name == "cpython" and native.is_dir():
        sys.path[:0] = [str(native), str(vendor / "common")]
        return

    venv = ROOT / ".venv"
    python = venv / "bin/python"
    if not (venv / "bin/pulse").is_file():
        if shutil.which("uv"):
            # Use this checkout even if the caller set another project environment.
            env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(venv))
            os.execvpe("uv", ["uv", "run", "--frozen", "--no-dev", "python", *sys.argv], env)
        if sys.version_info < (3, 12):  # noqa: UP036 - bootstrap runs before installation
            sys.exit("PULSE needs Python 3.12+ or uv. See README.md.")
        print("Setting up PULSE in .venv for this source archive…", flush=True)
        if not python.is_file():
            if subprocess.call([sys.executable, "-m", "venv", ".venv"]):
                sys.exit("Install python3-venv or uv, then retry. See README.md.")
        if subprocess.call([str(python), "-m", "pip", "install", "-e", "."]):
            sys.exit("Could not install PULSE. Check the connection or use the offline ZIP.")
    if Path(sys.prefix) != venv:
        os.execv(python, [str(python), *sys.argv])


def replay_args():
    """Pick the same CPU consumer recordings as the web matrix after any new campaign."""
    from pulse.web.api import Library

    runs = {r["ipc"]: r["run_id"] for r in Library("results").runs()
            if r["graded"] and r["workload"] == "cpu-intensive" and r["role"] == "consumer"}
    if "unix" not in runs:
        sys.exit("Missing CPU/UNIX recording. Extract the full archive, including results/.")
    args = ["replay", f"results/recordings/{runs['unix']}"]
    if "net" in runs:
        args.extend(["--compare", f"results/recordings/{runs['net']}"])
    return args


def main():
    # Give run_all the same offline dependencies and bootstrap as run.sh.
    if sys.argv[1:2] == ["cli"]:
        os.chdir(ROOT)
        sys.argv[0] = str(ROOT / "start.py")
        prepare()
        from pulse.cli import main as pulse

        return pulse(sys.argv[2:])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", nargs="?", choices=("tui", "web", "profile", "judge"),
                        default="tui",
                        help="saved replay (default), web, program launcher or combined judge run")
    parser.add_argument("--replay", action="store_true", help="judge mode without a new capture")
    parser.add_argument("--no-browser", action="store_true", help="only print the browser URL")
    parser.add_argument("--port", type=int, help="web server port (default 8000)")
    args = parser.parse_args()
    if args.view != "judge" and (args.replay or args.no_browser):
        parser.error("--replay and --no-browser apply to judge mode")
    if args.port is not None and (args.view != "web" or not 0 <= args.port <= 65535):
        parser.error("--port requires web and a value between 0 and 65535")
    os.chdir(ROOT)
    sys.argv[0] = str(ROOT / "start.py")
    prepare()
    if args.view == "judge":
        from scripts.judge import run

        return run(replay=args.replay, open_browser=not args.no_browser)
    from pulse.cli import main as pulse

    if args.view == "web":
        port = 8000 if args.port is None else args.port
        try:
            return pulse(["web", "--port", str(port)])
        except OSError as error:
            sys.exit(f"Could not start PULSE on port {port} ({error}). "
                     "Try python3 start.py web --port 0 for an available port.")
    return pulse(replay_args() if args.view == "tui" else [])


if __name__ == "__main__":
    sys.exit(main())
