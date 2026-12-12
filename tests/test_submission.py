"""Regression checks for judge startup and preserving the submitted measurements."""

import hashlib
import json
import shutil
import urllib.request
from zipfile import ZipFile

import pytest

from pulse import build as builder
from pulse.stream import capture_results
from pulse.web.api import Library, NotFound
from scripts import judge, package, run_workload


def test_vm_build_without_bazel_uses_local_sources(tmp_path, monkeypatch):
    pair = tmp_path / "cpu-intensive/shm"
    commands = []
    monkeypatch.setattr(builder.shutil, "which", lambda name: None)
    monkeypatch.setattr(builder, "_native_observer", lambda root, out: commands.append(out))
    monkeypatch.setattr(builder.subprocess, "run",
                        lambda args, **opts: commands.append(args))
    out = builder.build(tmp_path, (pair, "cpuint-shm"))
    assert commands[0] == out / "observer"
    for role, command in zip(("producer", "consumer"), commands[1:], strict=True):
        assert pair / f"{role}.c" in command
        assert pair / "collatz.c" in command
        assert command[-1] == out / "cpu-intensive" / f"cpuint-shm-{role}"


def test_snapshot_covers_ignored_files_and_redirects_outputs(tmp_path):
    source = tmp_path / "source"
    data = {"results/recordings/exec-test/stderr.log": b"test output\n",
            "results/checks/probe/samples.jsonl": b"{}\n",
            "results/bonus/threads/events.jsonl": b"",
            "results/market-data-unix-producer.json": b"original"}
    for name, content in data.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    assert capture_results(source) == source / "results"
    with ZipFile(tmp_path / "test.zip", "w") as archive:
        assert package.add_results(archive, source) == len(data)
        archive.extractall(tmp_path)
    root = tmp_path / "PULSE"
    output = capture_results(root)
    assert output == root / "run-results"
    output.mkdir()
    (output / "market-data-unix-producer.json").write_text("fresh")
    assert (root / "results.sha256").read_text().splitlines() == [
        f"{hashlib.sha256(data[name]).hexdigest()}  {name}" for name in sorted(data)
    ]
    for name, content in data.items():
        assert (root / name).read_bytes() == content


def test_revision_without_a_git_checkout(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "pulse").mkdir()
    for path in ("run.sh", "scripts/run_workload.py", "pulse/stream.py", "pulse/build.py",
                 "MODULE.bazel", ".bazelversion"):
        (tmp_path / path).touch()
    monkeypatch.setattr(run_workload, "ROOT", tmp_path)
    revision = run_workload.source_revision()
    assert revision.startswith("source-sha256-")
    (tmp_path / "results.sha256").touch()
    assert run_workload.output_root() == tmp_path / "run-results"
    assert run_workload.source_revision() == revision
    (tmp_path / "run.sh").write_text("changed")
    assert run_workload.source_revision() != revision


def test_run_all_keeps_its_own_output_in_both_archives(tmp_path, monkeypatch):
    root = tmp_path / "unpacked"
    root.mkdir()
    monkeypatch.setattr(run_workload, "ROOT", root)
    monkeypatch.delenv("RESULTS_DIR", raising=False)
    assert run_workload.output_root() == root / "results"
    (root / "results.sha256").touch()
    (root / "REVISION").write_text("a" * 40 + "\n")
    assert run_workload.source_revision() == "a" * 40
    assert run_workload.output_root() == root / "run-results"
    for output in (root / "run_all-results", tmp_path / "external"):
        monkeypatch.setenv("RESULTS_DIR", str(output))
        assert run_workload.output_root() == output


def test_combined_dashboard_pins_fresh_run_without_replacing_grading(tmp_path):
    submitted = judge.submitted_run(judge.CASE)
    current = shutil.copytree(submitted, tmp_path / "new-run")
    for name in ("metadata.json", "samples.jsonl", "events.jsonl"):
        path = current / name
        path.write_text(path.read_text().replace(submitted.name, current.name))
    shutil.copytree(current, tmp_path / "unrelated")
    library = Library(judge.SAVED, session_run=current)
    with pytest.raises(NotFound):
        library.path_of("unrelated")
    with judge.dashboard(current) as url:
        def get(endpoint):
            with urllib.request.urlopen(url + endpoint, timeout=5) as response:
                return json.load(response)
        selected, = (run for run in get("api/runs") if run["selected"])
        assert selected["run_id"] == current.name and not selected["graded"]
        assert get("api/runs/new-run")["run_id"] == current.name
        assert submitted.name in {cell["run_id"] for cell in get("api/matrix")["cells"]}
    with pytest.raises(OSError):
        get("api/runs")


def test_capture_failure_reports_saved_replay(monkeypatch, capsys):
    def fail(case, *, results):
        assert tuple(case) == judge.CASE and results == judge.FRESH
        raise RuntimeError("no observer")
    monkeypatch.setattr(run_workload, "main", fail)
    assert judge.run(open_browser=False) == 1
    captured = capsys.readouterr()
    assert "no observer" in captured.err and "saved replay" in captured.out
    assert judge.run(open_browser=False, replay=True) == 0
