import json
import shutil
from pathlib import Path

import pytest

from pulse.core import RecordingError, load
from pulse.core.recording import JsonlTail

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


@pytest.mark.parametrize("name, run_id, blocked, runnable", [
    ("blocked", "demo-blocked", 11_000_000, 500_000),
    ("runnable", "demo-runnable", 500_000, 11_000_000),
])
def test_fixture_loads(name, run_id, blocked, runnable):
    rec = load(FIXTURES / name)
    # Identity comes from metadata, not from the directory name.
    assert rec.run_id == run_id
    assert rec.kind == "recording" and not rec.live
    assert len(rec.samples) == 2
    assert [s.elapsed_ns for s in rec.samples] == [1_000_000_000, 50_000_000]
    assert sum(s.syscall_count for s in rec.samples) == 5
    total = [sum(col) for col in zip(*(s.histogram for s in rec.samples))]
    assert total == [4, 0, 0, 0, 1]
    (event,) = rec.events
    assert (event.syscall, event.start_ns, event.duration_ns) == ("fsync", 995_000_000, 12_000_000)
    assert event.phases.blocked_ns == blocked
    assert event.phases.runnable_ns == runnable
    assert rec.issues == []


def test_works_without_analysis_files(tmp_path):
    copy = tmp_path / "anything"
    shutil.copytree(FIXTURES / "blocked", copy)
    (copy / "analysis.json").unlink()
    assert load(copy).run_id == "demo-blocked"


def test_grading_file_has_no_invented_timing(tmp_path):
    path = tmp_path / "md-shm-consumer.json"
    path.write_text(json.dumps({
        "timestamp": 1, "pid": 7, "syscall_count": 3, "syscall_errors": 1,
        "unmatched_exits": 2, "start_failures": 0,
        "syscall_duration_histogram": [2, 1, 0, 0, 0]}) + "\n")
    rec = load(path)
    assert rec.kind == "grading" and not rec.has_timing
    assert rec.samples[0].start_ns is None and rec.samples[0].elapsed_ns is None
    assert any("Grading file" in issue for issue in rec.issues)
    assert any("unmatched" in issue for issue in rec.issues)


def test_rejects_bad_histogram(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({
        "timestamp": 1, "pid": 7, "syscall_count": 4, "syscall_errors": 0,
        "unmatched_exits": 0, "start_failures": 0,
        "syscall_duration_histogram": [2, 1, 0, 0, 0]}) + "\n")
    with pytest.raises(RecordingError, match="histogram sum"):
        load(path)


def test_rejects_unterminated_line_in_finished_recording(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    samples = copy / "samples.jsonl"
    samples.write_bytes(samples.read_bytes().rstrip(b"\n"))
    with pytest.raises(RecordingError, match="unterminated"):
        load(copy)


def test_tail_waits_for_complete_lines(tmp_path):
    path = tmp_path / "samples.jsonl"
    line = (FIXTURES / "blocked" / "samples.jsonl").read_text().splitlines()[0]
    tail = JsonlTail(path, "sample")
    assert tail.read_new() == []  # file not created yet
    path.write_text(line[:40])  # collector wrote half a line
    assert tail.read_new() == []
    with path.open("a") as f:
        f.write(line[40:] + "\n")
    (obj,) = tail.read_new()
    assert obj["run_id"] == "demo-blocked"
    tail.finalize()


def test_reports_unreconciled_events(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    meta = json.loads((copy / "metadata.json").read_text())
    meta["eligible_events"] = 3
    meta["dropped_events"] = 1
    (copy / "metadata.json").write_text(json.dumps(meta))
    issues = load(copy).issues
    assert any("does not reconcile" in i for i in issues)
    assert any("dropped" in i for i in issues)
