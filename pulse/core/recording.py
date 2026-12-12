"""Read PULSE v1 recordings and seven-field grading files.

A recording is a directory written by the collector and runner:
    metadata.json   identity, capture status, event counters
    samples.jsonl   one object per sampling interval
    events.jsonl    slow syscalls (only when a threshold was set)

A grading file (results/<workload>-<ipc>-<role>.json) holds only the seven
assignment keys per line. It has no timing or identity, so those fields stay
None: the contract forbids inventing them.

The same JsonlTail reader serves replay (read everything once) and live mode
(call read_new() repeatedly while the collector appends).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "docs" / "pulse-v1.schema.json"
BUCKET_LABELS = ("<10us", "<100us", "<1ms", "<10ms", ">=10ms")
# Exclusive upper limits of the five mandatory buckets; the last is open.
BUCKET_LIMITS_NS = (10_000, 100_000, 1_000_000, 10_000_000)


class RecordingError(ValueError):
    """The input breaks the v1 contract. The message names file and line."""


# --------------------------------------------------------------------------
# Typed views of the wire objects
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SyscallStat:
    name: str
    count: int
    errors: int
    total_ns: int
    max_ns: int


@dataclass(frozen=True)
class Scheduler:
    cpu_time_ns: int  # cumulative since origin
    cpu_percent: float  # per interval
    blocked_ns: int
    runnable_ns: int
    context_switches: int
    migrations: int | None  # optional in the contract


@dataclass(frozen=True)
class Sample:
    # None in grading files: no timing was recorded, so none is invented.
    start_ns: int | None
    elapsed_ns: int | None
    timestamp: int
    pid: int
    syscall_count: int
    syscall_errors: int
    unmatched_exits: int
    start_failures: int
    histogram: tuple[int, int, int, int, int]
    # Optional extensions. None means "not measured", never zero.
    syscalls: tuple[SyscallStat, ...] | None = None
    duration_bins: dict[int, int] | None = None
    scheduler: Scheduler | None = None


@dataclass(frozen=True)
class Phases:
    running_ns: int
    blocked_ns: int
    runnable_ns: int
    unknown_ns: int


@dataclass(frozen=True)
class Event:
    id: int
    pid: int
    tid: int
    syscall: str
    start_ns: int
    duration_ns: int
    ret: int
    phases: Phases | None = None
    context_switches: int | None = None


@dataclass
class Recording:
    path: Path
    kind: str  # "recording" or "grading"
    metadata: dict[str, Any] | None
    samples: list[Sample] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    # Raw objects in file order, so JSON pointers like /events/0 resolve.
    raw: dict[str, Any] = field(default_factory=dict)
    # Non-fatal problems the interfaces must show (loss, partial capture...).
    issues: list[str] = field(default_factory=list)

    @property
    def run_id(self) -> str:
        if self.metadata:
            return self.metadata["run_id"]
        return self.path.stem

    @property
    def live(self) -> bool:
        return bool(self.metadata) and self.metadata["status"] == "recording"

    @property
    def has_timing(self) -> bool:
        return self.kind == "recording"


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


@lru_cache(maxsize=None)
def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _validator(kind: str) -> Draft202012Validator:
    defs = _schema()["$defs"]
    return Draft202012Validator({"$defs": defs, "$ref": f"#/$defs/{kind}"})


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON number {value}")


def parse_object(text: str, kind: str, where: str) -> dict[str, Any]:
    """Parse one JSON object and validate it against a schema definition."""
    try:
        value = json.loads(text, parse_constant=_reject_constant)
        _validator(kind).validate(value)
    except (ValueError, ValidationError) as error:
        message = error.message if isinstance(error, ValidationError) else error
        raise RecordingError(f"{where}: {message}") from error
    return value


class JsonlTail:
    """Incremental JSON Lines reader.

    Returns only complete lines (ending in a newline). A partial last line
    is kept until more bytes arrive, which is what live mode needs.
    finalize() rejects a leftover partial line, as the contract requires
    for a finished recording.
    """

    def __init__(self, path: Path, kind: str):
        self.path = path
        self.kind = kind
        self._offset = 0
        self._pending = b""
        self._line = 0

    def read_new(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open("rb") as stream:
            stream.seek(self._offset)
            chunk = stream.read()
        self._offset += len(chunk)
        data = self._pending + chunk
        *complete, self._pending = data.split(b"\n")
        objects = []
        for raw_line in complete:
            self._line += 1
            where = f"{self.path}:{self._line}"
            try:
                text = raw_line.decode("utf-8")
            except UnicodeDecodeError as error:
                raise RecordingError(f"{where}: not UTF-8") from error
            objects.append(parse_object(text, self.kind, where))
        return objects

    def finalize(self) -> None:
        if self._pending:
            raise RecordingError(
                f"{self.path}:{self._line + 1}: unterminated last line")


def _sample(obj: dict[str, Any]) -> Sample:
    sched = obj.get("scheduler")
    syscalls = obj.get("syscalls")
    bins = obj.get("duration_bins")
    return Sample(
        start_ns=obj.get("start_ns"),
        elapsed_ns=obj.get("elapsed_ns"),
        timestamp=obj["timestamp"],
        pid=obj["pid"],
        syscall_count=obj["syscall_count"],
        syscall_errors=obj["syscall_errors"],
        unmatched_exits=obj["unmatched_exits"],
        start_failures=obj["start_failures"],
        histogram=tuple(obj["syscall_duration_histogram"]),
        syscalls=tuple(SyscallStat(**s) for s in syscalls) if syscalls is not None else None,
        duration_bins={int(k): v for k, v in bins.items()} if bins is not None else None,
        scheduler=Scheduler(migrations=sched.get("migrations"),
                            **{k: v for k, v in sched.items() if k != "migrations"})
        if sched is not None else None,
    )


def _event(obj: dict[str, Any]) -> Event:
    phases = obj.get("phases")
    return Event(
        id=obj["id"],
        pid=obj["pid"],
        tid=obj["tid"],
        syscall=obj["syscall"],
        start_ns=obj["start_ns"],
        duration_ns=obj["duration_ns"],
        ret=obj["ret"],
        phases=Phases(**phases) if phases is not None else None,
        context_switches=obj.get("context_switches"),
    )


# --------------------------------------------------------------------------
# Consistency checks. Fatal ones raise; disclosures go to issues.
# --------------------------------------------------------------------------


def _check_sample(sample: Sample, where: str) -> None:
    if sum(sample.histogram) != sample.syscall_count:
        raise RecordingError(f"{where}: histogram sum differs from syscall_count")
    if sample.syscall_errors > sample.syscall_count:
        raise RecordingError(f"{where}: more errors than calls")
    if sample.duration_bins is not None and \
            sum(sample.duration_bins.values()) != sample.syscall_count:
        raise RecordingError(f"{where}: duration_bins sum differs from syscall_count")


def _disclose(rec: Recording) -> None:
    """Collect facts every view must show next to the numbers."""
    meta = rec.metadata
    if rec.kind == "grading":
        rec.issues.append("Grading file: no timing, identity or event detail. "
                          "Coverage unknown.")
    elif meta["status"] == "recording":
        rec.issues.append("Live recording: numbers are provisional.")
    elif meta["status"] == "partial":
        rec.issues.append("Partial capture (attached to a running process).")
    elif meta["status"] == "failed":
        rec.issues.append("Failed run: exclude from comparisons.")

    unmatched = sum(s.unmatched_exits for s in rec.samples)
    failures = sum(s.start_failures for s in rec.samples)
    if unmatched:
        rec.issues.append(f"{unmatched} unmatched exit(s): calls already in "
                          "progress at attach, or lost entries.")
    if failures:
        rec.issues.append(f"{failures} start failure(s): entry map was full.")

    if meta and "threshold_ns" in meta and meta["status"] != "recording":
        eligible, dropped = meta["eligible_events"], meta["dropped_events"]
        if len(rec.events) + dropped != eligible:
            rec.issues.append(f"Event stream does not reconcile: {len(rec.events)} "
                              f"saved + {dropped} dropped != {eligible} eligible.")
        if dropped:
            rec.issues.append(f"{dropped} slow-call event(s) dropped: "
                              "exact tail and budget values are unavailable.")


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------


def load(path: str | Path) -> Recording:
    """Load a recording directory or a grading .json file."""
    path = Path(path)
    if path.is_dir():
        return _load_recording(path)
    if path.is_file():
        return _load_grading(path)
    raise RecordingError(f"{path}: no such file or directory")


def _load_grading(path: Path) -> Recording:
    tail = JsonlTail(path, "grading_sample")
    raw = tail.read_new()
    tail.finalize()
    rec = Recording(path=path, kind="grading", metadata=None, raw={"samples": raw})
    for i, obj in enumerate(raw):
        sample = _sample(obj)
        _check_sample(sample, f"{path}:{i + 1}")
        rec.samples.append(sample)
    _disclose(rec)
    return rec


def _load_recording(directory: Path) -> Recording:
    meta_path = directory / "metadata.json"
    if not meta_path.exists():
        raise RecordingError(f"{directory}: missing metadata.json")
    meta = parse_object(meta_path.read_text(encoding="utf-8"), "metadata", str(meta_path))
    finished = meta["status"] != "recording"

    sample_tail = JsonlTail(directory / "samples.jsonl", "sample")
    raw_samples = sample_tail.read_new()
    event_path = directory / "events.jsonl"
    raw_events: list[dict[str, Any]] = []
    if "threshold_ns" in meta:
        event_tail = JsonlTail(event_path, "event")
        raw_events = event_tail.read_new()
        if finished:
            event_tail.finalize()
    elif event_path.exists():
        raise RecordingError(f"{event_path}: events present but no threshold_ns in metadata")
    if finished:
        sample_tail.finalize()

    rec = Recording(path=directory, kind="recording", metadata=meta,
                    raw={"metadata": meta, "samples": raw_samples, "events": raw_events})

    expected_start = 0
    for i, obj in enumerate(raw_samples):
        where = f"{sample_tail.path}:{i + 1}"
        if obj["run_id"] != meta["run_id"] or obj["pid"] != meta["pid"]:
            raise RecordingError(f"{where}: run_id or pid differs from metadata")
        sample = _sample(obj)
        if sample.start_ns != expected_start:
            raise RecordingError(f"{where}: gap or overlap (starts at "
                                 f"{sample.start_ns}, expected {expected_start})")
        expected_start += sample.elapsed_ns
        _check_sample(sample, where)
        rec.samples.append(sample)

    seen_ids: set[int] = set()
    for i, obj in enumerate(raw_events):
        where = f"{event_path}:{i + 1}"
        if obj["run_id"] != meta["run_id"] or obj["pid"] != meta["pid"]:
            raise RecordingError(f"{where}: run_id or pid differs from metadata")
        event = _event(obj)
        if event.id in seen_ids:
            raise RecordingError(f"{where}: duplicate event id {event.id}")
        seen_ids.add(event.id)
        if event.phases is not None:
            p = event.phases
            if p.running_ns + p.blocked_ns + p.runnable_ns + p.unknown_ns != event.duration_ns:
                raise RecordingError(f"{where}: phases do not sum to duration_ns")
        rec.events.append(event)
    # Replay order; raw keeps file order so evidence pointers stay valid.
    rec.events.sort(key=lambda e: (e.start_ns, e.id))

    if finished and not rec.samples:
        raise RecordingError(f"{directory}: finalized recording has no samples")
    if finished and meta["status"] in ("complete", "partial") and \
            expected_start != meta["duration_ns"]:
        raise RecordingError(f"{directory}: samples end at {expected_start} ns, "
                             f"metadata duration_ns is {meta['duration_ns']}")
    _disclose(rec)
    return rec
