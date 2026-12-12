"""Build the collector against the running kernel, including on VMs without Bazel."""

import os
import re
import shutil
import subprocess
from pathlib import Path


def _native_observer(root: Path, out: Path) -> None:
    source = root / "observer"
    out.mkdir(parents=True, exist_ok=True)
    path = os.environ.get("PATH", "") + ":/usr/sbin:/usr/local/sbin"
    bpftool = os.environ.get("BPFTOOL") or shutil.which("bpftool", path=path)
    if not bpftool or not shutil.which("clang") or not shutil.which("cc"):
        raise RuntimeError("Install build-essential, clang, llvm, libbpf-dev and bpftool "
                           "for live capture, or run bash run.sh --replay")

    with (out / "vmlinux.h").open("wb") as header:
        subprocess.run([bpftool, "btf", "dump", "file", "/sys/kernel/btf/vmlinux",
                        "format", "c"], stdout=header, check=True)
    obj = out / "observer.bpf.o"
    subprocess.run(["clang", "-g", "-O2", "-target", "bpf", "-I", out, "-c",
                    source / "observer.bpf.c", "-o", obj], check=True)
    with (out / "observer.skel.h").open("wb") as header:
        subprocess.run([bpftool, "gen", "skeleton", obj], stdout=header, check=True)

    # Match the Bazel rule. Syscall numbers depend on the guest's native ABI.
    macros = subprocess.check_output(
        ["cc", "-dM", "-E", "-include", "sys/syscall.h", "-"], input="", text=True)
    names = sorted(re.findall(r"^#define SYS_(\w+) ", macros, re.MULTILINE))
    if not names:
        raise RuntimeError("No syscall definitions in sys/syscall.h")
    (out / "syscall_names.inc").write_text(
        "".join(f'[SYS_{name}] = "{name}",\n' for name in names))
    subprocess.run(["cc", "-Wall", "-Wextra", "-I", out, source / "main.c",
                    source / "detail.c", source / "sched.c", "-lbpf",
                    "-o", out / "observer"], check=True)


def build(root: Path, pair: tuple[Path, str] | None = None) -> Path:
    """Return the directory containing observer/observer and the requested binaries."""
    bazel = shutil.which("bazel") or shutil.which("bazelisk")
    if bazel:
        target = "//..." if pair else "//observer:observer"
        subprocess.run([bazel, "build", target], cwd=root, check=True)
        return root / "bazel-bin"

    print("Bazel unavailable. Building directly with the local eBPF toolchain.", flush=True)
    out = root / "build/native"
    _native_observer(root, out / "observer")
    if pair:
        source, prefix = pair
        binaries = out / source.parent.name
        binaries.mkdir(parents=True, exist_ok=True)
        extra = [source / "collatz.c"] if prefix == "cpuint-shm" else []
        for role in ("producer", "consumer"):
            subprocess.run(["cc", source / f"{role}.c", *extra, "-pthread",
                            "-o", binaries / f"{prefix}-{role}"], check=True)
    return out
