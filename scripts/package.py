"""Build dist/PULSE.zip with the source, saved results and offline Python runtime packages."""

import hashlib
import io
import subprocess
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
# Keep internal coordination notes in the repository. Ship the report, user
# guides, schemas, fixtures and all implementation and test files.
TEAM_NOTES = {"docs/AGENT_HANDOFF.md", "docs/PROGRES-pulse-core.md",
              "docs/STATUS.md", "docs/architecture.md"}
# The course VM runs Ubuntu on x86-64 or ARM64. Only rpds-py has native code.
TARGETS = [(f"cp3{minor}", arch) for minor in (12, 13, 14) for arch in ("x86_64", "aarch64")]


def runtime_wheels():
    """Follow runtime dependencies and requested extras, excluding test and build tools."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    packages = {p["name"]: p for p in lock["package"]}
    pending = list(packages["pulse"]["dependencies"])
    seen = set()
    while pending:
        spec = pending.pop()
        name = spec["name"]
        package = packages[name]
        for extra in spec.get("extra", []):
            pending.extend(package["optional-dependencies"][extra])
        if name in seen:
            continue
        seen.add(name)
        pending.extend(package.get("dependencies", []))
        wheels = package["wheels"]
        if name == "rpds-py":
            for abi, arch in TARGETS:
                tag = f"-{abi}-{abi}-manylinux_2_17_{arch}."
                yield f"{abi}-{arch}", next(w for w in wheels if tag in w["url"])
        else:
            yield "common", next(w for w in wheels if w["url"].endswith("-none-any.whl"))


def fetch(entry):
    folder, wheel = entry
    url = wheel["url"]
    if not url.startswith("https://files.pythonhosted.org/"):
        raise ValueError(f"Unexpected wheel source {url}")
    path = DIST / "wheels" / url.rsplit("/", 1)[1]
    if path.exists():
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(url, timeout=30) as response:
            data = response.read()
    if "sha256:" + hashlib.sha256(data).hexdigest() != wheel["hash"]:
        raise ValueError(f"Wheel failed the uv.lock checksum check: {path.name}")
    if not path.exists():
        path.write_bytes(data)
    return folder, data


def source_files():
    """Include the current source tree. Results are collected independently of Git."""
    def listed(*args):
        data = subprocess.check_output(["git", "ls-files", "-z", *args], cwd=ROOT)
        return set(data.decode().split("\0")) - {""}

    names = listed("--cached")
    names.update(listed("--others", "--exclude-standard", "--",
                        "start.py", "pulse/*.py", "scripts/*.py", "tests/*.py"))
    for name in sorted(names - TEAM_NOTES):
        path = ROOT / name
        if path.is_file() and not path.is_symlink() and not name.startswith(
            ("results/", "run-results/")
        ):
            yield path


def add_results(archive, root):
    """Snapshot every result, including untracked experiments and ignored logs."""
    checksums = []
    for path in sorted((root / "results").rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Cannot archive a result symlink: {path}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"Expected a regular result file: {path}")
        name = path.relative_to(root).as_posix()
        data = path.read_bytes()
        archive.writestr(f"PULSE/{name}", data)
        checksums.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    if not checksums:
        raise ValueError("No results to package")
    archive.writestr("PULSE/results.sha256", "".join(checksums))
    return len(checksums)


def main():
    (DIST / "wheels").mkdir(parents=True, exist_ok=True)
    target = DIST / "PULSE.zip"
    with ThreadPoolExecutor(max_workers=5) as pool:
        wheels = list(pool.map(fetch, runtime_wheels()))
    with ZipFile(target.with_suffix(".tmp"), "w", ZIP_DEFLATED) as archive:
        for path in source_files():
            archive.write(path, f"PULSE/{path.relative_to(ROOT)}")
        count = add_results(archive, ROOT)
        for folder, data in wheels:
            # Keep each wheel's license and metadata alongside its importable files.
            with ZipFile(io.BytesIO(data)) as wheel:
                for file in wheel.namelist():
                    if file.startswith("/") or ".." in file.split("/"):
                        raise ValueError(f"Invalid wheel member {file!r}")
                    archive.writestr(f"PULSE/vendor/{folder}/{file}", wheel.read(file))
    target.with_suffix(".tmp").replace(target)
    print(f"Built {target} ({target.stat().st_size / 1e6:.1f} MB)")
    print(f"Included all {count} files in results/. Review program logs before sharing.")


if __name__ == "__main__":
    main()
