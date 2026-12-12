"""Playback state for the terminal UI, kept free of any Textual code.

The view shows the recording as it was at a chosen sample, the cursor:
everything up to and including that sample, nothing after it. Playback
only moves the cursor through recorded samples; it never invents data.

Incidents are recorded slow calls that exceed the current budget.
"""

from __future__ import annotations

from dataclasses import dataclass

from pulse.core.recording import Event, Follower, Recording
from pulse.core.stats import Window, exit_ns, window

DEFAULT_BUDGET_NS = 100_000


@dataclass
class Playback:
    rec: Recording
    budget_ns: int
    cursor: int = -1  # last visible sample; -1 means nothing yet
    playing: bool = False  # replay: advance one sample per tick
    follow: bool = False  # live: stick to the newest sample
    follower: Follower | None = None

    # ---- construction ----------------------------------------------------

    @classmethod
    def for_replay(cls, rec: Recording, budget_ns: int | None = None) -> Playback:
        return cls(rec, _default_budget(rec, budget_ns), cursor=len(rec.samples) - 1)

    @classmethod
    def for_live(cls, follower: Follower, budget_ns: int | None = None) -> Playback:
        rec = follower.poll()
        pb = cls(rec, _default_budget(rec, budget_ns), follow=True, follower=follower)
        pb.cursor = len(rec.samples) - 1
        return pb

    # ---- state -----------------------------------------------------------

    @property
    def live(self) -> bool:
        return self.follower is not None

    @property
    def count(self) -> int:
        return len(self.rec.samples)

    @property
    def at_end(self) -> bool:
        return self.cursor >= self.count - 1

    @property
    def behind(self) -> int:
        """Samples recorded after the cursor (live view paused or seeking)."""
        return max(0, self.count - 1 - self.cursor)

    @property
    def view(self) -> Window:
        """Everything recorded up to the cursor."""
        return window(self.rec, 0, self.cursor + 1)

    @property
    def interval(self) -> Window | None:
        """Only the sample under the cursor."""
        if self.cursor < 0:
            return None
        return window(self.rec, self.cursor, self.cursor + 1)

    @property
    def time_ns(self) -> int | None:
        """End of the cursor sample, from the recording origin."""
        return self.view.end_ns if self.cursor >= 0 else None

    # ---- incidents -------------------------------------------------------

    def incidents(self, visible_only: bool = True) -> list[Event]:
        """Recorded calls over budget, in replay order."""
        events = self.view.events if visible_only else self.rec.events
        return [e for e in events if e.duration_ns > self.budget_ns]

    def sample_of(self, event: Event) -> int:
        """Index of the sample in which the call's exit was counted."""
        end = exit_ns(event)
        for i, s in enumerate(self.rec.samples):
            if s.start_ns is None:
                break
            lower_ok = s.start_ns < end or (i == 0 and end == s.start_ns)
            if lower_ok and end <= s.start_ns + s.elapsed_ns:
                return i
        raise ValueError(f"event {event.id} is outside the recorded samples")

    def jump(self, direction: int, selected: Event | None) -> Event | None:
        """Move to the next (+1) or previous (-1) incident and reveal it."""
        everything = self.incidents(visible_only=False)
        if not everything:
            return None
        if selected is None or selected not in everything:
            # Start from the cursor: first incident after it, or last before it.
            visible = self.incidents()
            target = (everything[len(visible)] if direction > 0 and len(visible) < len(everything)
                      else visible[-1] if visible else everything[0])
        else:
            i = everything.index(selected) + direction
            if not 0 <= i < len(everything):
                return selected  # already at the first or last incident
            target = everything[i]
        self.pause()
        self.cursor = self.sample_of(target)
        return target

    # ---- movement --------------------------------------------------------

    def seek(self, delta: int) -> None:
        self.pause()
        self.cursor = min(max(self.cursor + delta, 0 if self.count else -1), self.count - 1)

    def home(self) -> None:
        self.seek(-self.count)

    def end(self) -> None:
        self.seek(self.count)

    def pause(self) -> None:
        self.playing = False
        self.follow = False

    def toggle(self) -> None:
        """Space: pause or resume. Collection is never paused."""
        if self.live:
            self.follow = not self.follow
            if self.follow:
                self.cursor = self.count - 1
            return
        if self.playing:
            self.playing = False
        else:
            if self.at_end:
                self.cursor = 0 if self.count else -1  # replay from the start
            self.playing = True

    def tick(self) -> bool:
        """Advance playback or pick up new live data. True if the view changed."""
        changed = False
        if self.follower is not None and not self.follower.finished:
            before = (self.count, len(self.rec.events), self.rec.metadata.get("status"))
            self.rec = self.follower.poll()
            changed = before != (self.count, len(self.rec.events),
                                 self.rec.metadata.get("status"))
        if self.live:
            if self.follow and self.cursor != self.count - 1:
                self.cursor = self.count - 1
                changed = True
            return changed
        if self.playing:
            if self.at_end:
                self.playing = False
            else:
                self.cursor += 1
                if self.at_end:
                    self.playing = False
            changed = True
        return changed


def _default_budget(rec: Recording, budget_ns: int | None) -> int:
    if budget_ns is not None:
        return budget_ns
    threshold = (rec.metadata or {}).get("threshold_ns")
    return threshold if threshold else DEFAULT_BUDGET_NS
