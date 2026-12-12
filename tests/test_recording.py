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
    total = [sum(col) for col in zip(*(s.histogram for s in rec.samples), strict=True)]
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


def test_failed_run_without_loss_counters_loads(tmp_path):
    # A run that fails before finalization has no eligible/dropped counters.
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    meta = json.loads((copy / "metadata.json").read_text())
    meta["status"] = "failed"
    meta.pop("eligible_events")
    meta.pop("dropped_events")
    (copy / "metadata.json").write_text(json.dumps(meta))
    rec = load(copy)
    assert any("Failed run" in i for i in rec.issues)
    assert any("Loss counters missing" in i for i in rec.issues)

    from pulse.core.stats import events_lossless

    assert not events_lossless(rec)  # no exact tails without the counters


def test_follow_a_live_recording(tmp_path):
    from pulse.core import Follower
    from pulse.core.stats import budget, totals, window

    src = FIXTURES / "blocked"
    final_meta = json.loads((src / "metadata.json").read_text())
    live_meta = {k: v for k, v in final_meta.items()
                 if k not in ("duration_ns", "eligible_events", "dropped_events")}
    live_meta.update(status="recording", exit_seen=False)
    samples = (src / "samples.jsonl").read_text().splitlines(keepends=True)
    event = (src / "events.jsonl").read_text()

    d = tmp_path / "live"
    d.mkdir()
    (d / "metadata.json").write_text(json.dumps(live_meta))
    (d / "samples.jsonl").write_text(samples[0][:30])  # half a line so far

    follower = Follower(d)
    rec = follower.poll()
    assert rec.live and rec.samples == []
    assert any("provisional" in i for i in rec.issues)

    with (d / "samples.jsonl").open("a") as f:
        f.write(samples[0][30:])
    assert len(follower.poll().samples) == 1
    assert totals(window(rec)).calls == 3

    with (d / "samples.jsonl").open("a") as f:
        f.write(samples[1])
    (d / "events.jsonl").write_text(event)
    rec = follower.poll()
    assert len(rec.samples) == 2 and len(rec.events) == 1
    # Live: the event stream is not reconciled yet, so no exact excess.
    assert budget(window(rec), 100_000).excess_ns is None

    (d / "metadata.json").write_text(json.dumps(final_meta))
    rec = follower.poll()
    assert follower.finished and not rec.live and rec.issues == []
    assert budget(window(rec), 100_000).excess_ns == 11_900_000
    assert follower.poll() is rec  # finished: no more reading


def test_follow_rejects_duration_mismatch(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    meta = json.loads((copy / "metadata.json").read_text())
    meta["duration_ns"] = 2_000_000_000
    (copy / "metadata.json").write_text(json.dumps(meta))
    with pytest.raises(RecordingError, match="samples end at"):
        load(copy)
