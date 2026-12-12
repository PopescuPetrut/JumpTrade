"""Exercise the actual process launch protocol with a rootless observer stand-in."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest
from textual.widgets import DataTable, Input, Static

from docs.validate import validate
from pulse.cli import main
from pulse.core import Follower, load
from pulse.launch import Program, profile
from pulse.tui.app import CallDetail, RecordingInfo
from pulse.tui.launcher import Browse, LaunchApp, Output, ProfileApp, Stop
from pulse.tui.model import Playback

# Wait for target exit via pidfd (including a fast exit). The unprivileged
# collector stand-in provides one valid sample, with no fabricated live metrics
# written outside pytest's temporary directory.
COLLECTOR = [sys.executable, "-I", "-c", """
import json, os, select, sys
pid = int(sys.argv[1])
assert sys.argv[2:] == ["--wait-exec", "--threshold-ns", "100000"]
fd = os.pidfd_open(pid)
print("READY", flush=True)
if not select.select([fd], [], [], 5)[0]:
    sys.exit(1)
print(json.dumps(dict(pid=pid, timestamp=1, start_ns=0, elapsed_ns=100,
                      syscall_count=1, syscall_errors=0, unmatched_exits=0, start_failures=0,
                      syscall_duration_histogram=[1, 0, 0, 0, 0])))
print(json.dumps(dict(event="stream_end", eligible_events=0, dropped_events=0)))
"""]


def finished(directory):
    for _ in range(300):
        meta = json.loads((directory / "metadata.json").read_text())
        if meta["status"] != "recording":
            return meta
        time.sleep(0.01)
    pytest.fail("the recording did not finalize")


def test_no_subcommand_opens_launcher(monkeypatch):
    monkeypatch.setattr("pulse.tui.launcher.launch", lambda: 17)
    assert main([]) == 17


def test_select_executable_and_arguments(tmp_path):
    target = tmp_path / "my program"
    target.touch(mode=0o700)
    (tmp_path / "other").touch(mode=0o600)
    app = LaunchApp()

    async def exercise():
        async with app.run_test(size=(80, 24)) as pilot:
            assert not app.query_one("#cwd").display
            await pilot.click("#folder-toggle")
            assert app.focused.id == "cwd"
            app.query_one("#cwd", Input).value = str(tmp_path)
            await pilot.press("enter")
            assert not app.query_one("#cwd").display
            await pilot.press("enter")
            assert "Choose an executable" in str(app.query_one("#message", Static).content)
            await pilot.press("tab")
            assert app.focused.id == "arguments"
            await pilot.press("f2")
            await pilot.pause()
            assert isinstance(app.screen, Browse)
            await pilot.press("m", "y", "enter")
            await pilot.pause()
            assert app.query_one("#path", Input).value == str(target)
            app.query_one("#arguments", Input).value = '"two words"'
            await pilot.press("enter")

    asyncio.run(exercise())
    assert app.return_value == Program(target, '"two words"', tmp_path)


def test_validate_before_launch(tmp_path):
    with pytest.raises(ValueError, match="Working directory"):
        Program.parse("/bin/true", "", str(tmp_path / "absent"))
    with pytest.raises(ValueError, match="File not found"):
        Program.parse("./absent", "", str(tmp_path))
    (tmp_path / "no-x").touch(mode=0o600)
    with pytest.raises(ValueError, match="not executable"):
        Program.parse("./no-x", "", str(tmp_path))
    with pytest.raises(ValueError, match="quotation"):
        Program.parse("/bin/true", '"unclosed', str(tmp_path))


def test_short_program_preserves_argv_output_and_exit(tmp_path):
    path = tmp_path / "my program"
    path.write_text('#!/bin/sh\npwd\nprintf "%s\\n" "$@"\necho warning >&2\n')
    path.chmod(0o700)
    program = Program.parse("./my program", '"two words" "$(touch surprise)"', str(tmp_path))
    with profile(program, COLLECTOR, tmp_path / "recordings") as directory:
        meta = finished(directory)
    assert meta["status"] == "complete" and meta["exit_code"] == 0
    assert (directory / "stdout.log").read_text().splitlines() == [
        str(tmp_path), "two words", "$(touch surprise)",
    ]
    assert (directory / "stderr.log").read_text() == "warning\n"
    assert not (tmp_path / "surprise").exists()
    assert "two words" not in json.dumps(meta)
    assert not (directory / "grading.tmp").exists()
    assert not list(tmp_path.glob("*.json"))
    assert directory.stat().st_mode & 0o077 == 0
    validate(directory, strict=True)
    assert load(directory).samples[0].syscall_count == 1


def test_failed_attachment_never_executes_target(tmp_path):
    program = Program.parse("/usr/bin/touch", "ran", str(tmp_path))
    with pytest.raises(RuntimeError, match="did not attach"):
        with profile(program, ["/bin/false"], tmp_path):
            pytest.fail("should not reach the dashboard")
    assert not (tmp_path / "ran").exists()
    meta = json.loads(next(tmp_path.glob("*/metadata.json")).read_text())
    assert meta["status"] == "failed"
    with pytest.raises(ProcessLookupError):
        os.kill(meta["pid"], 0)


def test_nonzero_target_can_still_be_inspected(tmp_path):
    with profile(Program(Path("/bin/false"), "", tmp_path), COLLECTOR, tmp_path) as directory:
        meta = finished(directory)
    assert meta["status"] == "failed" and meta["exit_code"] == 1
    assert "status 1" in meta["notes"][0]
    assert len(load(directory).samples) == 1


def test_dashboard_confirms_early_stop_and_reaps_target(tmp_path):
    program = Program(Path("/bin/sleep"), "60", tmp_path)
    with profile(program, COLLECTOR, tmp_path) as directory:
        app = ProfileApp(Playback.for_live(Follower(directory)))

        async def exercise():
            async with app.run_test() as pilot:
                await pilot.press("q")
                assert isinstance(app.screen, Stop)
                await pilot.press("escape", "o")
                assert isinstance(app.screen, Output)
                await pilot.press("escape", "escape")
                assert isinstance(app.screen, Stop)
                await pilot.press("y")

        asyncio.run(exercise())
        assert app.return_value is True
    meta = finished(directory)
    assert meta["status"] == "failed"
    with pytest.raises(ProcessLookupError):
        os.kill(meta["pid"], 0)


def test_live_dashboard_becomes_replay(tmp_path):
    program = Program(Path("/bin/sleep"), "0.5", tmp_path)
    with profile(program, COLLECTOR, tmp_path) as directory:
        app = ProfileApp(Playback.for_live(Follower(directory)), tick_seconds=0.03)

        async def exercise():
            async with app.run_test() as pilot:
                await pilot.pause(0.8)
                assert not app.pb.live
                assert app.pb.cursor == 0
                assert "complete" in str(app.query_one("#status", Static).content)
                await pilot.press("escape")

        asyncio.run(exercise())
        assert app.return_value is True


def test_profile_navigation_and_responsive_columns():
    source = Path(__file__).resolve().parents[1] / "docs/fixtures/blocked"
    app = ProfileApp(Playback.for_live(Follower(source)))

    async def exercise():
        async with app.run_test(size=(80, 24)) as pilot:
            table = app.query_one(DataTable)
            assert app.page == "overview" and not app.query_one("#calls").display
            assert app.query_one("#overview").max_scroll_y == 0
            assert "blocked" in str(app.query_one("#selection", Static).content)
            await pilot.click("#actions Button")
            assert isinstance(app.screen, CallDetail)
            assert not app.screen.query_one("#evidence").display
            await pilot.press("e")
            evidence = app.screen.query_one("#evidence", Static)
            assert evidence.display and "/events/0/phases/blocked_ns = 11000000" in str(
                evidence.content
            )
            await pilot.click("#evidence-toggle")
            assert not evidence.display and app.screen.query_one("#diagnosis").display
            await pilot.click("#close-call")
            assert app.page == "overview" and app.focused is not table
            await pilot.click("#see-calls")
            assert app.page == "calls" and app.focused is table
            assert len(table.columns) == 4 and table.row_count == 1
            await pilot.resize_terminal(60, 20)
            await pilot.pause()
            assert len(table.columns) == 2 and table.row_count == 1
            await pilot.resize_terminal(156, 40)
            await pilot.pause()
            assert len(table.columns) == 6 and table.row_count == 1
            await pilot.press("escape", "3", "left")
            assert app.page == "timeline" and app.pb.cursor == 0
            await pilot.press("n", "enter")
            assert isinstance(app.screen, CallDetail)
            await pilot.press("escape", "escape", "i")
            assert isinstance(app.screen, RecordingInfo)
            await pilot.press("escape")
            assert app.page == "overview"
            await pilot.click("#back")

    asyncio.run(exercise())
    assert app.return_value is True
