import argparse
import json
from pathlib import Path

import pytest

from pulse.cli import main, parse_duration

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"


@pytest.mark.parametrize("text, ns", [
    ("100us", 100_000), ("12ms", 12_000_000), ("1.5s", 1_500_000_000),
    ("250", 250), ("100µs", 100_000), ("0.5ms", 500_000),
])
def test_parse_duration(text, ns):
    assert parse_duration(text) == ns


@pytest.mark.parametrize("text", ["", "ms", "5parsecs", "-3ms", "1e3us"])
def test_parse_duration_rejects(text):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_duration(text)


def test_summary(capsys):
    assert main(["summary", str(FIXTURES / "blocked"), "--budget", "100us"]) == 0
    out = capsys.readouterr().out
    assert "1 of 5 calls over budget (20.00%), excess 11.9ms" in out
    assert "p99 = 12ms (poorly sampled)" in out
    assert "mostly blocked" in out


def test_analyze_to_file(tmp_path):
    out = tmp_path / "a.json"
    assert main(["analyze", str(FIXTURES / "runnable"), "-o", str(out)]) == 0
    assert json.loads(out.read_text())["findings"][0]["title"].startswith("Ready")


def test_check_exit_code(capsys):
    code = main(["check", str(FIXTURES / "blocked"), str(FIXTURES / "runnable")])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["verdict"] == "inconclusive"


def test_missing_path_is_invalid(capsys):
    assert main(["summary", "/nonexistent/recording"]) == 2
    assert "no such file" in capsys.readouterr().err
