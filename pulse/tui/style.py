"""Common terminal palette, compact actions and overview formatting."""

from rich.text import Text
from textual.widgets import Button

MINT = "#61e1c4"
BLUE = "#9eb5ff"
GOLD = "#f4c27e"
ROSE = "#ff9999"
MUTED = "#a0b2c7"

BASE_CSS = """
Screen { background: #0c141f; color: #edf3fa; align: center middle; }
ModalScreen { background: #030811 75%; }
Button { min-width: 6; width: auto; height: 1; border: none; padding: 0 1; text-wrap: nowrap;
         color: #b7c8dc; background: transparent; text-style: none; }
Button:hover, Button:focus { background: #24394b; color: #ffffff; }
Button.primary { background: #61e1c4; color: #0c2024; text-style: bold; padding: 0 2; }
Button.primary:hover, Button.primary:focus { background: #a0f4e3; color: #071d20; }
Button.active { background: #1b3d42; color: #79f1d8; text-style: bold; }
Button:disabled { opacity: 60%; }
Input { height: 3; background: #0d1826; color: #edf3fa; padding: 1 1;
        border: none; border-left: thick #32485b; }
Input:focus { border: none; border-left: thick #61e1c4; background: #102130; }
Input>.input--placeholder { color: #8599b0; }
.dialog { width: 68; max-width: 96%; height: auto; max-height: 94%; padding: 1 2;
          background: #162535; border: round #40566c; }
.wide { width: 92; }
.muted { color: #a0b2c7; }
.heading { color: #61e1c4; text-style: bold; }
"""


def control(label: str, action: str, *, id: str | None = None, primary: bool = False) -> Button:
    """Clickable shortcuts leave arrow-key focus in the current view."""
    button = Button(label, action=f"app.{action}", compact=True, flat=True, id=id,
                    classes="primary" if primary else None)
    button.can_focus = False
    return button


def duration(ns: int | None) -> str:
    """Short values for the overview. Inspect a call to get its full precision."""
    if ns is None:
        return "—"
    for scale, unit in ((1_000_000_000, "s"), (1_000_000, "ms"), (1_000, "µs")):
        if ns >= scale:
            return f"{ns / scale:,.2f} {unit}"
    return f"{ns} ns"


def brand() -> Text:
    return Text("▂▅▇▃  PULSE", style=f"bold {MINT}")
