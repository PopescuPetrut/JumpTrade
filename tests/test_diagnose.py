import json
import shutil
from pathlib import Path

import pytest
from jsonpointer import resolve_pointer

from pulse.core import load
from pulse.core.diagnose import analyze
from pulse.core.recording import parse_object
from pulse.core.stats import window

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


def logical(rec):
    """The object evidence pointers resolve against."""
    return {k: rec.raw[k] for k in ("metadata", "samples", "events") if k in rec.raw}


def assert_valid(rec, result):
    parse_object(json.dumps(result), "analysis", "analysis")  # schema
    for finding in result["findings"]:
        for pointer in finding["evidence"]:
            resolve_pointer(logical(rec), pointer)  # raises if dangling


@pytest.mark.parametrize("name", ["blocked", "runnable"])
def test_matches_expected_fixture_analysis(name):
    rec = load(FIXTURES / name)
    result = analyze(rec)
    expected = json.loads((FIXTURES / name / "analysis.json").read_text())
    assert_valid(rec, result)
    assert result["run_id"] == expected["run_id"]
    assert result["source"] == "local"
    (got,) = result["findings"]
    (want,) = expected["findings"]
    # Same conclusion, same evidence, same hypotheses as the hand-written example.
    assert got["severity"] == want["severity"]
    assert got["evidence"] == want["evidence"]
    assert got["alternatives"] == want["alternatives"]
    assert name in result["summary"]


def test_slow_call_outside_window_is_not_explained():
    rec = load(FIXTURES / "blocked")
    result = analyze(rec, window(rec, 0, 1))
    assert result["findings"] == []
    assert any("Window covers" in x for x in result["limitations"])
    assert_valid(rec, result)


@pytest.mark.parametrize("fixture", ["blocked", "runnable"])
def test_sleep_diagnosis_depends_on_phase(fixture, tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / fixture, copy)
    for name in ("samples.jsonl", "events.jsonl"):
        path = copy / name
        path.write_text(path.read_text().replace('"fsync"', '"clock_nanosleep"'))
    rec = load(copy)
    result = analyze(rec)
    assert_valid(rec, result)
    (finding,) = result["findings"]
    if fixture == "blocked":
        assert finding["title"] == "Timed sleep" and finding["severity"] == "info"
        assert "/events/0/syscall" in finding["evidence"]
    else:
        assert "waiting for CPU" in finding["title"] and finding["severity"] == "warning"


def test_event_without_phases_stays_unexplained(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    event = json.loads((copy / "events.jsonl").read_text())
    del event["phases"]
    (copy / "events.jsonl").write_text(json.dumps(event) + "\n")
    rec = load(copy)
    result = analyze(rec)
    (finding,) = result["findings"]
    assert finding["title"] == "Slow fsync without phase data"
    assert "cannot tell" in finding["explanation"]
    assert_valid(rec, result)


def test_mixed_phases(tmp_path):
    copy = tmp_path / "rec"
    shutil.copytree(FIXTURES / "blocked", copy)
    event = json.loads((copy / "events.jsonl").read_text())
    event["phases"] = {"running_ns": 4_000_000, "blocked_ns": 4_000_000,
                       "runnable_ns": 4_000_000, "unknown_ns": 0}
    (copy / "events.jsonl").write_text(json.dumps(event) + "\n")
    rec = load(copy)
    (finding,) = analyze(rec)["findings"]
    assert finding["title"].startswith("Mixed phases") and finding["severity"] == "info"
    assert_valid(rec, analyze(rec))


def grading_file(tmp_path, rows):
    path = tmp_path / "workload-ipc-role.json"
    lines = []
    for hist, errors, unmatched in rows:
        lines.append(json.dumps({
            "timestamp": 1, "pid": 9, "syscall_count": sum(hist),
            "syscall_errors": errors, "unmatched_exits": unmatched,
            "start_failures": 0, "syscall_duration_histogram": hist}))
    path.write_text("\n".join(lines) + "\n")
    return load(path)


def test_waiting_process(tmp_path):
    rec = grading_file(tmp_path, [([10, 0, 0, 100, 90], 0, 0)] * 3)
    result = analyze(rec)
    titles = [f["title"] for f in result["findings"]]
    assert "Mostly waiting inside syscalls" in titles
    assert_valid(rec, result)


def test_failing_calls_and_unmatched(tmp_path):
    rec = grading_file(tmp_path, [([200, 0, 0, 0, 0], 120, 2)])
    result = analyze(rec)
    titles = [f["title"] for f in result["findings"]]
    assert titles == ["Exits without a recorded entry", "Many syscalls fail"]
    assert_valid(rec, result)


def test_few_calls_report_no_shares(tmp_path):
    rec = grading_file(tmp_path, [([0, 0, 0, 0, 5], 5, 0)])
    result = analyze(rec)
    assert result["findings"] == []
    assert any("Only 5 calls" in x for x in result["limitations"])


def test_run_id_from_grading_file_fits_schema(tmp_path):
    path = tmp_path / "market data (copy).json"
    path.write_text(json.dumps({
        "timestamp": 1, "pid": 9, "syscall_count": 0, "syscall_errors": 0,
        "unmatched_exits": 0, "start_failures": 0,
        "syscall_duration_histogram": [0, 0, 0, 0, 0]}) + "\n")
    rec = load(path)
    assert_valid(rec, analyze(rec))
