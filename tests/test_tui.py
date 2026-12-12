"""Terminal UI: playback rules (no Textual) and key handling (headless Textual)."""

import asyncio
import json
from pathlib import Path

import pytest
from textual.widgets import DataTable, Input, Static

from pulse.core import Follower, load
from pulse.tui.app import CallDetail, CompareView, Help, PulseApp, SampleTrack
from pulse.tui.model import DEFAULT_BUDGET_NS, Playback

FIXTURES = Path(__file__).resolve().parents[1] / "docs" / "fixtures"
MS = 1_000_000


def make_live_dir(tmp_path):
    """A recording in progress: metadata says 'recording', no samples yet."""
    src = FIXTURES / "blocked"
    final = json.loads((src / "metadata.json").read_text())
    live = {k: v for k, v in final.items()
            if k not in ("duration_ns", "eligible_events", "dropped_events")}
    live.update(status="recording", exit_seen=False)
    d = tmp_path / "live"
    d.mkdir()
    (d / "metadata.json").write_text(json.dumps(live))
    (d / "samples.jsonl").write_text("")
    lines = (src / "samples.jsonl").read_text().splitlines(keepends=True)
    return d, final, lines, (src / "events.jsonl").read_text()


# ---- playback model ----------------------------------------------------------

def test_replay_starts_at_end_paused():
    pb = Playback.for_replay(load(FIXTURES / "blocked"))
    assert pb.cursor == 1 and not pb.playing and pb.time_ns == 1_050 * MS
    assert pb.budget_ns == 100_000  # the capture threshold


def test_grading_file_budget_defaults():
    rec = load(FIXTURES / "blocked")
    rec.metadata = None
    assert Playback.for_replay(rec).budget_ns == DEFAULT_BUDGET_NS


def test_seek_is_clamped_and_hides_future():
    pb = Playback.for_replay(load(FIXTURES / "blocked"))
    pb.seek(-10)
    assert pb.cursor == 0 and pb.incidents() == []  # the fsync exits in sample 1
    assert len(pb.incidents(visible_only=False)) == 1
    pb.seek(+10)
    assert pb.cursor == 1 and len(pb.incidents()) == 1


def test_play_from_end_restarts_and_stops_at_end():
    pb = Playback.for_replay(load(FIXTURES / "blocked"))
    pb.toggle()
    assert pb.playing and pb.cursor == 0
    assert pb.tick() and pb.cursor == 1 and not pb.playing
    assert not pb.tick()


def test_budget_changes_incidents():
    pb = Playback.for_replay(load(FIXTURES / "blocked"))
    pb.budget_ns = 12 * MS  # equal to the duration: meets the budget
    assert pb.incidents() == []


def test_jump_reveals_incident():
    pb = Playback.for_replay(load(FIXTURES / "blocked"))
    pb.home()
    event = pb.jump(+1, None)
    assert event.syscall == "fsync" and pb.cursor == pb.sample_of(event) == 1
    assert pb.jump(+1, event) is event  # last incident: stay
    pb.budget_ns = 20 * MS
    assert pb.jump(+1, None) is None


def test_live_pause_keeps_collecting(tmp_path):
    d, final, lines, events = make_live_dir(tmp_path)
    pb = Playback.for_live(Follower(d))
    assert pb.cursor == -1 and pb.follow
    (d / "samples.jsonl").write_text(lines[0])
    assert pb.tick() and pb.cursor == 0
    pb.toggle()  # pause the view
    with (d / "samples.jsonl").open("a") as f:
        f.write(lines[1])
    pb.tick()
    assert pb.count == 2 and pb.cursor == 0 and pb.behind == 1
    pb.toggle()  # resume: jump to newest
    assert pb.cursor == 1 and pb.behind == 0


# ---- Textual app, headless ---------------------------------------------------

def run(app, script, size=(130, 34)):
    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await script(app, pilot)
    asyncio.run(go())


def status(app):
    return str(app.query_one("#status", Static).render())


def test_app_keys_on_fixture():
    app = PulseApp(Playback.for_replay(load(FIXTURES / "blocked")),
                   compare_path=str(FIXTURES / "runnable"), tick_seconds=0.05)

    async def script(app, pilot):
        table = app.query_one("#incidents", DataTable)
        assert app.page == "overview" and app.featured.syscall == "fsync"
        await pilot.press("2")
        assert table.row_count == 1 and "budget 100us" in status(app)
        await pilot.press("left")
        await pilot.press("2")
        await pilot.pause()
        assert app.pb.cursor == 0 and table.row_count == 0
        await pilot.press("n")
        await pilot.pause()
        assert app.pb.cursor == 1 and app.selected_event().syscall == "fsync"
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, CallDetail)
        await pilot.press("escape")
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, CompareView)
        await pilot.press("escape")
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, Help)
        await pilot.press("escape")
        await pilot.press("b")
        await pilot.pause()
        assert app.screen.query_one(Input).value == "100us"
        for key in "12ms":
            await pilot.press(key)  # replaces the preselected value
        await pilot.press("enter")
        await pilot.pause()
        assert app.pb.budget_ns == 12 * MS and table.row_count == 0
        await pilot.press("q")

    run(app, script)


def test_app_rejects_bad_budget():
    app = PulseApp(Playback.for_replay(load(FIXTURES / "blocked")), tick_seconds=0.05)

    async def script(app, pilot):
        await pilot.press("b")
        await pilot.pause()
        for key in "zz":
            await pilot.press(key)
        await pilot.press("enter")
        await pilot.pause()
        assert app.pb.budget_ns == 100_000

    run(app, script)


def test_app_live(tmp_path):
    d, final, lines, events = make_live_dir(tmp_path)
    app = PulseApp(Playback.for_live(Follower(d)), tick_seconds=0.02)

    async def script(app, pilot):
        assert "waiting for the first sample" in status(app)
        (d / "samples.jsonl").write_text(lines[0])
        await pilot.pause(0.15)
        assert "LIVE" in status(app) and "sample 1/1" in status(app)
        await pilot.press("space")
        with (d / "samples.jsonl").open("a") as f:
            f.write(lines[1])
        (d / "events.jsonl").write_text(events)
        await pilot.pause(0.15)
        assert "VIEW PAUSED" in status(app) and "+1 newer" in status(app)
        await pilot.press("space")
        await pilot.pause(0.1)
        await pilot.press("2")
        assert app.query_one("#incidents", DataTable).row_count == 1
        (d / "metadata.json").write_text(json.dumps(final))
        await pilot.pause(0.15)
        assert "CAPTURE FINISHED" in status(app)

    run(app, script)


def test_app_survives_broken_live_stream(tmp_path):
    d, final, lines, events = make_live_dir(tmp_path)
    app = PulseApp(Playback.for_live(Follower(d)), tick_seconds=0.02)

    async def script(app, pilot):
        (d / "samples.jsonl").write_text('{"not": "a sample"}\n')
        await pilot.pause(0.15)
        assert "Stopped following" in str(app.query_one("#notes", Static).render())

    run(app, script)


def test_timeline_progress_tracks_samples_including_idle_intervals(tmp_path):
    path = tmp_path / "five.json"
    with path.open("w") as stream:
        for count in (105, 0, 0, 0, 3):
            row = {"timestamp": 1, "pid": 7, "syscall_count": count, "syscall_errors": 0,
                   "unmatched_exits": 0, "start_failures": 0,
                   "syscall_duration_histogram": [count, 0, 0, 0, 0]}
            print(json.dumps(row), file=stream)
    app = PulseApp(Playback.for_replay(load(path)))

    async def script(app, pilot):
        track = app.query_one(SampleTrack)
        await pilot.press("home")
        await pilot.pause()
        width = track.size.width
        assert width > 5
        for completed in range(1, 6):
            if completed > 1:
                await pilot.press("right")
            bar, activity = track.render().plain.splitlines()
            assert len(bar) == width
            assert bar.index("●") + 1 == round(width * completed / 5)
            assert len(activity) == bar.index("●") + 1
            assert activity.count("█") == round(width / 5)
            if 1 < completed < 5:
                assert activity.endswith("·")
        await pilot.click("#track", offset=(width // 2, 0))
        assert app.pb.cursor == 2 and not app.pb.playing
        await pilot.press("left")
        assert track.render().plain.index("●") + 1 == round(width * 2 / 5)

    run(app, script, size=(80, 24))


@pytest.mark.parametrize("size", [(80, 24), (200, 60)])
def test_app_renders_grading_file_at_any_size(tmp_path, size):
    path = tmp_path / "g.json"
    row = {"timestamp": 1, "pid": 7, "syscall_count": 3, "syscall_errors": 0,
           "unmatched_exits": 0, "start_failures": 0,
           "syscall_duration_histogram": [3, 0, 0, 0, 0]}
    path.write_text(json.dumps(row) + "\n")
    app = PulseApp(Playback.for_replay(load(path)), tick_seconds=0.05)

    async def script(app, pilot):
        assert "grading file" in status(app)
        await pilot.press("n", "enter", "space")
        await pilot.pause(0.1)

    run(app, script, size=size)
