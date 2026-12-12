import json
import shutil
from pathlib import Path

import pytest

from pulse.core import load
from pulse.core.compare import check, compare, exit_code, load_group
from pulse.core.recording import parse_object

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


def make_run(root: Path, run_id: str, fsync_ns: int, **meta_changes) -> Path:
    """Copy the blocked fixture under a new run_id with a different fsync."""
    d = root / run_id
    shutil.copytree(FIXTURES / "blocked", d)
    (d / "analysis.json").unlink()
    meta = json.loads((d / "metadata.json").read_text())
    meta.update(run_id=run_id, input_id="updates-v1", launch_delay_ns=500_000_000)
    meta.update(meta_changes)
    (d / "metadata.json").write_text(json.dumps(meta))
    for name in ("samples.jsonl", "events.jsonl"):
        rows = [json.loads(x) for x in (d / name).read_text().splitlines()]
        for row in rows:
            row["run_id"] = run_id
        (d / name).write_text("".join(json.dumps(r) + "\n" for r in rows))
    # Shrink the fsync and the matching aggregates, keeping everything consistent.
    events = [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
    events[0]["duration_ns"] = fsync_ns
    events[0]["start_ns"] = 1_007_000_000 - fsync_ns
    events[0]["phases"] = {"running_ns": 0, "blocked_ns": fsync_ns,
                           "runnable_ns": 0, "unknown_ns": 0}
    (d / "events.jsonl").write_text(json.dumps(events[0]) + "\n")
    samples = [json.loads(x) for x in (d / "samples.jsonl").read_text().splitlines()]
    for row in samples[1]["syscalls"]:
        if row["name"] == "fsync":
            row["total_ns"] = row["max_ns"] = fsync_ns
    samples[1]["duration_bins"] = {"11": 1, str(max(fsync_ns - 1, 1).bit_length()): 1}
    (d / "samples.jsonl").write_text("".join(json.dumps(r) + "\n" for r in samples))
    return d


def group(root: Path, prefix: str, values, **meta) -> Path:
    g = root / prefix
    g.mkdir()
    for i, v in enumerate(values):
        make_run(g, f"{prefix}-{i}", v, **meta)
    return g


def valid(result):
    parse_object(json.dumps(result), "comparison", "comparison")
    return result


def test_fixture_comparison_is_inconclusive():
    a, b = load(FIXTURES / "blocked"), load(FIXTURES / "runnable")
    result = valid(check([a], [b], "max_syscall_ns", 10))
    expected = json.loads((FIXTURES / "comparison.json").read_text())
    for key in ("baseline", "candidate", "metric", "unit", "baseline_median",
                "candidate_median", "delta_percent", "verdict"):
        assert result[key] == expected[key], key
    assert exit_code(result) == 2


def test_pass_and_fail(tmp_path):
    base = load_group(group(tmp_path, "base", [10_000_000, 11_000_000, 12_000_000]))
    same = load_group(group(tmp_path, "same", [11_000_000, 11_500_000, 12_000_000]))
    slow = load_group(group(tmp_path, "slow", [12_000_000, 13_000_000, 14_000_000]))

    ok = valid(check(base, same, "max_syscall_ns", 10))
    assert ok["verdict"] == "pass" and exit_code(ok) == 0
    assert ok["delta_percent"] == pytest.approx(100 * (11.5 / 11 - 1))

    bad = valid(check(base, slow, "max_syscall_ns", 10))
    assert bad["verdict"] == "fail" and exit_code(bad) == 1
    assert bad["delta_percent"] == pytest.approx(100 * (13 / 11 - 1))


def test_limit_is_strict_and_unrounded(tmp_path):
    base = load_group(group(tmp_path, "b", [10_000_000] * 3))
    edge = load_group(group(tmp_path, "e", [11_000_000] * 3))  # exactly +10%
    assert check(base, edge, "max_syscall_ns", 10)["verdict"] == "pass"


def test_control_mismatch_is_inconclusive(tmp_path):
    base = load_group(group(tmp_path, "b", [10_000_000] * 3))
    other = load_group(group(tmp_path, "o", [10_000_000] * 3, kernel="other"))
    result = valid(check(base, other, "max_syscall_ns", 10))
    assert result["verdict"] == "inconclusive"
    assert any("kernel" in r for r in result["reasons"])


def test_dropped_events_are_relevant_loss(tmp_path):
    base = load_group(group(tmp_path, "b", [10_000_000] * 3))
    lossy = load_group(group(tmp_path, "l", [10_000_000] * 3,
                             eligible_events=2, dropped_events=1))
    result = valid(check(base, lossy, "max_syscall_ns", 10))
    assert result["verdict"] == "inconclusive"
    assert any("dropped" in r for r in result["reasons"])


def test_duplicate_run_ids_rejected():
    a = load(FIXTURES / "blocked")
    with pytest.raises(ValueError):
        check([a], [a], "max_syscall_ns", 10)


def test_exploratory_compare_shows_phase_shift():
    rows = {r.metric.name: r for r in compare(load(FIXTURES / "blocked"),
                                               load(FIXTURES / "runnable"))}
    assert rows["max_syscall_ns"].delta == 0
    assert rows["blocked_ns"].a.value == 11_000_000
    assert rows["runnable_ns"].b.value == 11_000_000
    assert "calls_per_message" not in rows  # unavailable on both sides


def test_just_above_limit_fails(tmp_path):
    base = load_group(group(tmp_path, "b", [10_000_000] * 3))
    above = load_group(group(tmp_path, "a", [11_000_001] * 3))
    assert check(base, above, "max_syscall_ns", 10)["verdict"] == "fail"
