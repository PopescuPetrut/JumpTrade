"""Web layer: JSON views match pulse.core, and the server serves only what it should."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from pulse.core import load
from pulse.core.stats import totals, window
from pulse.web.api import Library, NotFound, compare_view, run_view
from pulse.web.server import make_server

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


@pytest.fixture
def results(tmp_path):
    rec = tmp_path / "recordings"
    rec.mkdir()
    shutil.copytree(FIXTURES / "blocked", rec / "demo-blocked")
    shutil.copytree(FIXTURES / "runnable", rec / "demo-runnable")
    return tmp_path


@pytest.fixture
def server(results):
    srv = make_server(results, "127.0.0.1", 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as res:
            return res.status, res.headers, res.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def test_run_view_matches_core(results):
    lib = Library(results)
    rec = lib.recording("demo-blocked")
    view = run_view(rec)
    tot = totals(window(load(results / "recordings" / "demo-blocked")))
    assert view["totals"]["calls"] == tot.calls
    assert view["totals"]["histogram"] == list(tot.histogram)
    assert len(view["samples"]) == len(rec.samples)
    # The slowest call carries phases that add up to its duration.
    top = view["slowest"][0]
    assert sum(top["phases"].values()) == top["duration_ns"]
    assert view["analysis"]["run_id"] == "demo-blocked"
    json.dumps(view)  # serializable as is


def test_runs_lists_recordings(results):
    runs = Library(results).runs()
    assert [r["run_id"] for r in runs] == ["demo-blocked", "demo-runnable"]
    assert not any(r["graded"] for r in runs)  # no grading files here


def test_rejects_unknown_and_unsafe_ids(results):
    lib = Library(results)
    for bad in ("nope", "../recordings", "demo-blocked/../../x", "", "a b"):
        with pytest.raises(NotFound):
            lib.recording(bad)


def test_compare_view(results):
    lib = Library(results)
    view = compare_view(lib.recording("demo-blocked"), lib.recording("demo-runnable"))
    metrics = {r["metric"]: r for r in view["rows"]}
    assert metrics["blocked_ns"]["a"] > metrics["blocked_ns"]["b"]
    assert metrics["runnable_ns"]["a"] < metrics["runnable_ns"]["b"]


def test_server_routes(server):
    status, headers, body = get(server + "/")
    assert status == 200 and b"<title>PULSE</title>" in body
    assert "script-src 'self'" in headers["Content-Security-Policy"]

    status, _, body = get(server + "/api/runs")
    assert status == 200 and len(json.loads(body)) == 2

    status, _, body = get(server + "/api/runs/demo-runnable")
    assert status == 200 and json.loads(body)["run_id"] == "demo-runnable"

    status, _, body = get(server + "/api/compare?a=demo-blocked&b=demo-runnable")
    assert status == 200 and json.loads(body)["rows"]


@pytest.mark.parametrize("path", [
    "/api/runs/..%2F..%2Fetc", "/api/runs/missing", "/static/../pulse/cli.py",
    "/api/compare?a=demo-blocked&b=", "/nothing",
])
def test_server_refuses(server, path):
    status, _, body = get(server + path)
    assert status == 404
    assert "error" in json.loads(body)


def test_invalid_recording_is_reported_not_drawn(results, server):
    bad = results / "recordings" / "demo-blocked" / "samples.jsonl"
    bad.write_text(bad.read_text().replace('"syscall_count"', '"syscall_cnt"', 1))
    status, _, body = get(server + "/api/runs/demo-blocked")
    assert status == 422
    assert "error" in json.loads(body)


def test_bonus_capture_discovery_and_duplicate_precedence(results):
    bonus = results / "bonus"
    bonus.mkdir()
    shutil.move(results / "recordings/demo-blocked", bonus / "demo-blocked")
    shutil.copytree(FIXTURES / "runnable", bonus / "demo-runnable")
    lib = Library(results)
    assert [r["run_id"] for r in lib.runs()] == ["demo-blocked", "demo-runnable"]
    assert lib.recording("demo-blocked").path == bonus / "demo-blocked"
    assert lib.path_of("demo-runnable") == results / "recordings/demo-runnable"
