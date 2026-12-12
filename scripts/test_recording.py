"""Rootless contract checks. Run with python3 -m unittest scripts.test_recording."""

import json
from pathlib import Path
import tempfile
import unittest

from scripts.run_workload import GRADING_FIELDS, ROOT, save_stream


FIXTURE = ROOT / "docs/fixtures/blocked"


def fixture_rows(name):
    rows = (FIXTURE / name).read_text(encoding="utf-8").splitlines()
    return [{key: value for key, value in json.loads(line).items()
             if key not in ("run_id", "schema_version")} for line in rows]


class RecordingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.meta = json.loads((FIXTURE / "metadata.json").read_text())
        self.meta.update(status="recording", exec_seen=False, exit_seen=False)
        for key in ("duration_ns", "eligible_events", "dropped_events"):
            del self.meta[key]
        self.first, self.second = fixture_rows("samples.jsonl")
        self.event, = fixture_rows("events.jsonl")
        self.end = dict(event="stream_end", eligible_events=1, dropped_events=0)

    def save(self, *rows):
        return save_stream(rows, self.meta, self.directory)

    def test_splits_events_without_changing_grading_format(self):
        self.meta["threshold_ns"] = self.event["duration_ns"]
        duration = self.save(self.first, self.event, self.second, self.end)
        self.assertEqual(duration, 1_050_000_000)
        self.assertEqual(self.meta["eligible_events"], 1)
        for name in ("samples.jsonl", "events.jsonl"):
            actual = (self.directory / name).read_text().splitlines()
            expected = (FIXTURE / name).read_text().splitlines()
            self.assertEqual(list(map(json.loads, actual)), list(map(json.loads, expected)))
        grading = (self.directory / "grading.tmp").read_text().splitlines()
        self.assertEqual(len(grading), 2)
        for line, sample in zip(grading, (self.first, self.second)):
            self.assertEqual(json.loads(line), {key: sample[key] for key in GRADING_FIELDS})

    def test_basic_recording_without_events(self):
        del self.meta["threshold_ns"]
        self.meta["mode"] = "basic"
        row = {key: self.first[key] for key in (*GRADING_FIELDS, "start_ns", "elapsed_ns")}
        self.assertEqual(self.save(row), row["elapsed_ns"])
        self.assertFalse((self.directory / "events.jsonl").exists())

    def test_dropped_event_is_accounted_for(self):
        self.end["dropped_events"] = 1
        self.save(self.first, self.second, self.end)
        self.assertEqual(self.meta["dropped_events"], 1)
        self.assertEqual((self.directory / "events.jsonl").read_text(), "")

    def test_missing_event_fails(self):
        with self.assertRaisesRegex(RuntimeError, "collector totals"):
            self.save(self.first, self.second, self.end)

    def test_truncated_stream_fails(self):
        with self.assertRaisesRegex(RuntimeError, "missing final"):
            self.save(self.first, self.event, self.second)

    def test_zero_threshold_requires_every_call(self):
        self.meta["threshold_ns"] = 0
        with self.assertRaisesRegex(RuntimeError, "matched calls"):
            self.save(self.first, self.event, self.second, self.end)

    def test_event_outside_capture_fails(self):
        with self.assertRaisesRegex(RuntimeError, "lifetime"):
            self.save(self.first, self.event, self.end)


if __name__ == "__main__":
    unittest.main()
