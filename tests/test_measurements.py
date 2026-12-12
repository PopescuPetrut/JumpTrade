"""Regression cases for interval accounting, replay and campaign validation."""

import json
import shutil
from pathlib import Path

import pytest

from docs.validate import validate
from pulse.core import load
from pulse.core.quality import event_boundary_mismatches, scheduler_mismatches
from pulse.core.stats import budget, tail, totals, window, window_lossless
from pulse.web.api import Library, run_view
from scripts import campaign_check, report_tables
from scripts.run_workload import GRADING_FIELDS, manifest_entry, update_count
from scripts.sched_check import check_cutoff, check_runnable

FIXTURE = Path(__file__).resolve().parents[1] / "docs/fixtures/blocked"


def test_exit_on_boundary_belongs_to_closing_sample():
    meta = {"threshold_ns": 10_000, "dropped_events": 0}
    samples = [
        {"start_ns": 0, "elapsed_ns": 20_000, "syscall_duration_histogram": [1, 1, 0, 0, 0]},
        {"start_ns": 20_000, "elapsed_ns": 20_000, "syscall_duration_histogram": [0] * 5},
    ]
    event = {"start_ns": 10_000, "duration_ns": 10_000}
    assert not event_boundary_mismatches(meta, samples, [event])
    event["start_ns"] += 1
    assert event_boundary_mismatches(meta, samples, [event]) == {1}
    meta["threshold_ns"] = 10_001
    assert not event_boundary_mismatches(meta, samples, [])


def test_late_event_only_downgrades_affected_windows(tmp_path, capsys):
    path = shutil.copytree(FIXTURE, tmp_path / "run")
    file = path / "events.jsonl"
    event = json.loads(file.read_text())
    event["start_ns"] = 1_000_000_000 - event["duration_ns"]
    file.write_text(json.dumps(event) + "\n")
    validate(path)
    assert "event histogram mismatch" in capsys.readouterr().err
    with pytest.raises(ValueError, match="sample ends"):
        validate(path, strict=True)
    rec = load(path)
    assert rec.uncertain_boundaries == {1}
    for win in (window(rec, 0, 1), window(rec, 1, 2)):
        assert not window_lossless(win)
        assert tail(win, 1).source != "events"
        assert budget(win, 100_000).excess_ns is None
    assert window_lossless(window(rec))
    assert tail(window(rec), 1).source == "events"
    assert budget(window(rec), 100_000).excess_ns == 11_900_000


def test_scheduler_invariant_only_for_known_single_threaded_launches():
    samples = [{"elapsed_ns": 100, "scheduler": {
        "cpu_time_ns": 110, "runnable_ns": 0, "blocked_ns": 0,
    }}]
    meta = {"capture": "launch", "workload": "market-data"}
    assert scheduler_mismatches(meta, samples) == [1]
    assert scheduler_mismatches(meta | {"workload": "threads-probe"}, samples) == []
    assert scheduler_mismatches(meta | {"capture": "attach"}, samples) == []


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    label = "market-data-shm-consumer"
    run_id = label + "-abc"
    path = tmp_path / "recordings" / run_id
    path.mkdir(parents=True)
    meta = json.loads((FIXTURE / "metadata.json").read_text())
    meta.update(run_id=run_id, workload="market-data", ipc="shm", role="consumer")
    (path / "metadata.json").write_text(json.dumps(meta))
    for name in ("samples.jsonl", "events.jsonl"):
        (path / name).write_text((FIXTURE / name).read_text().replace("demo-blocked", run_id))
    rows = [json.loads(line) for line in (path / "samples.jsonl").read_text().splitlines()]
    (tmp_path / f"{label}.json").write_text("".join(
        json.dumps({key: row[key] for key in GRADING_FIELDS}) + "\n" for row in rows))
    monkeypatch.setattr(campaign_check, "RESULTS", tmp_path)
    return path, label, meta


def test_campaign_checks_complete_recording_and_exact_identity(campaign):
    path, label, meta = campaign
    entry = manifest_entry(label, meta)
    campaign_check.check_run(label, strict=True, entry=entry)
    with pytest.raises(ValueError, match="manifest"):
        campaign_check.check_run(label, entry=entry | {"kernel": "different"})
    with pytest.raises(ValueError, match="identity"):
        campaign_check.check_run(label, entry=entry | {"run_id": "some-other-run"})
    (path / "events.jsonl").unlink()
    with pytest.raises(ValueError, match="event file"):
        campaign_check.check_run(label)


def test_campaign_checks_every_row(campaign):
    path, label, _ = campaign
    file = path.parents[1] / f"{label}.json"
    rows = file.read_text().splitlines()
    rows[-1] = json.dumps(json.loads(rows[-1]) | {"unexpected": True})
    file.write_text("\n".join(rows) + "\n")
    with pytest.raises(ValueError, match="unexpected"):
        campaign_check.check_run(label)


def test_manifest_checks_the_campaign_output_even_outside_checkout(campaign, monkeypatch):
    path, label, meta = campaign
    results = path.parents[1]
    monkeypatch.setattr(campaign_check, "RESULTS", results / "unrelated")
    archive = results / "campaign" / "123"
    campaign_check.check_run(label, strict=True, entry=manifest_entry(label, meta),
                             archive=archive)


def test_report_handles_basic_and_partial_scheduler_coverage(campaign):
    path, label, meta = campaign
    (path / "events.jsonl").unlink()
    for key in ("threshold_ns", "dropped_events", "eligible_events"):
        del meta[key]
    meta.update(mode="basic")
    (path / "metadata.json").write_text(json.dumps(meta))
    file = path / "samples.jsonl"
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    del rows[0]["scheduler"]
    file.write_text("".join(json.dumps(row) + "\n" for row in rows))
    summary = report_tables.summarize(label)
    assert not summary["events"]
    assert summary["sched_samples"] == 1
    assert summary["cpu_ns"] is None and summary["blocked_ns"] is None


def test_update_verification_checks_content_and_count(tmp_path):
    source, log = tmp_path / "input.txt", tmp_path / "updates.log"
    source.write_text("ABC 123\nABC 456\n")
    log.write_text("[ADDED] ABC 123 [latency: 20 ns]\n[UPDATE] ABC 123 -> 456 [latency: 5 ns]\n")
    assert update_count(source, log) == 2
    source.write_text("ABC 123\nABC 789\n")
    with pytest.raises(ValueError, match="update 2"):
        update_count(source, log)
    source.write_text("ABC 123\n")
    with pytest.raises(ValueError, match="input rows"):
        update_count(source, log)


def test_runnable_excludes_warmup():
    warmup = {"syscall": "nanosleep", "start_ns": 0, "duration_ns": 100_000_000}
    short = {"syscall": "nanosleep", "start_ns": 100_000_000, "duration_ns": 2_000_000,
             "phases": {"running_ns": 0, "blocked_ns": 1_200_000, "runnable_ns": 800_000,
                        "unknown_ns": 0}}
    samples = [{"scheduler": {"runnable_ns": 80_000_000}}]
    assert check_runnable(samples, [warmup] + [short] * 100) == []
    assert check_runnable(samples, [warmup] + [short] * 99)


def test_unbalanced_scheduler_windows_do_not_drive_diagnosis(campaign):
    path, _, _ = campaign
    file = path / "samples.jsonl"
    samples = [json.loads(row) for row in file.read_text().splitlines()]
    samples[0]["scheduler"]["blocked_ns"] += 1
    samples[1]["scheduler"]["blocked_ns"] -= 1
    file.write_text("".join(json.dumps(row) + "\n" for row in samples))
    with pytest.raises(ValueError, match="scheduler time"):
        validate(path, strict=True)
    rec = load(path)
    assert totals(window(rec, 0, 1)).scheduler is None
    assert totals(window(rec, 1, 2)).scheduler is None
    assert totals(window(rec)).scheduler.cpu_ns == 1_038_500_000
    assert all(s["cpu_percent"] is None for s in run_view(rec)["samples"])


def test_web_grade_requires_matching_content_even_with_same_pid(campaign):
    path, label, _ = campaign
    lib = Library(path.parents[1])
    assert lib.runs()[0]["graded"]
    grade = path.parents[1] / f"{label}.json"
    grade.write_text(grade.read_text().splitlines()[0] + "\n")
    assert not lib.runs()[0]["graded"]


def test_cutoff_checks_breakdown_even_if_bucket_counts_agree():
    samples = [{
        "start_ns": start, "elapsed_ns": 500_000_000, "syscall_count": 1,
        "duration_bins": {"7": 1}, "syscalls": [{"name": "getpid", "total_ns": 100}],
        "unmatched_exits": 0, "start_failures": 0,
    } for start in (0, 500_000_000)]
    events = [{"syscall": "getpid", "start_ns": start, "duration_ns": 100}
              for start in (499_999_900, 500_000_000)]
    assert check_cutoff(samples, events) == []
    samples[0]["syscalls"][0]["total_ns"] += 1
    assert check_cutoff(samples, events)
