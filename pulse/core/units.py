"""Duration input shared by the command line and the terminal UI."""

from __future__ import annotations

import re

UNITS = {"ns": 1, "us": 1_000, "µs": 1_000, "ms": 1_000_000, "s": 1_000_000_000}


def parse_duration(text: str) -> int:
    """'100us', '12ms', '1.5s' or a plain number of nanoseconds."""
    match = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*([a-zµ]*)\s*", text)
    if not match or match.group(2) not in ("",) + tuple(UNITS):
        raise ValueError(f"bad duration {text!r} (try 100us, 12ms)")
    return round(float(match.group(1)) * UNITS[match.group(2) or "ns"])
