"""Finding a progress bar that was drawn in text.

Orca already presents progress bars, but only ones a toolkit exposes as a
widget with a value. A bar a program draws in a terminal is not a widget:
it is a line of hashes and a number, redrawn a few times a second. Nothing
in the accessibility stack knows it is a bar, so nothing throttles it, and
autoread would otherwise read every redraw aloud.

So this module recognises the shapes programs actually draw, pulls a
percentage out where there is one, and leaves the deciding of what to *do*
about it to the caller. Pure functions: no Orca, no AT-SPI, no display.

The shapes covered, in the order they are tried:

1. An explicit percentage -- ``45%``, ``45.5 %``.
2. A fraction that reads as progress -- ``[120/400]``, ``12 of 40``.
3. A filled bar with no number -- ``[####------]``, ``━━━━╸────``.
4. A spinner -- a single character cycling through a known set.

A bar with both a drawing and a number is reported from the number, which
is the more precise of the two.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Characters programs fill the *done* part of a bar with. Deliberately
#: generous -- pip, cargo, curl, dd, apt, ninja and friends all choose
#: differently -- but kept strictly disjoint from EMPTY below, or a bar
#: drawn with shading characters reads as more complete than it is.
FILLED = (
    "#=*>"
    "\u2588"  # FULL BLOCK, pip and many others
    "\u2593"  # DARK SHADE
    "\u25a0"  # BLACK SQUARE
    "\u25ac"  # BLACK RECTANGLE
    "\u2501"  # BOX DRAWINGS HEAVY HORIZONTAL, cargo's style
    "\u2550"  # BOX DRAWINGS DOUBLE HORIZONTAL
    "\u2579"  # BOX DRAWINGS HEAVY UP
)
#: Characters that mark the part still to do. A space belongs here too, but
#: only inside a bracketed bar: a free-standing run of spaces is just
#: whitespace, and treating it as a bar matches every indented line.
EMPTY = (
    ".-_"
    "\u2591"  # LIGHT SHADE
    "\u2592"  # MEDIUM SHADE
    "\u00b7"  # MIDDLE DOT
    "\u2504"  # BOX DRAWINGS LIGHT TRIPLE DASH HORIZONTAL
    "\u2500"  # BOX DRAWINGS LIGHT HORIZONTAL, the unfilled half of cargo's
)
#: Characters a spinner cycles through.
SPINNERS = (
    "|/-\\"
    "\u2502\u2571\u2500\u2572"
    "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
    "\u25d0\u25d3\u25d1\u25d2"
    "\u25f4\u25f7\u25f6\u25f5"
)

_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*%")
_FRACTION = re.compile(
    r"(?<![\d.])(\d+)\s*(?:/|\bof\b)\s*(\d+)(?![\d.])", re.IGNORECASE
)
#: A bar inside brackets. The least ambiguous form, and the only one where
#: spaces may be part of the bar.
_BRACKETED = re.compile(
    r"[\[(<|]([" + re.escape(FILLED + EMPTY) + r" ]{4,})[\])>|]"
)
#: A bar with no brackets: a run of bar characters, spaces excluded.
_BAR_RUN = re.compile(r"[" + re.escape(FILLED + EMPTY) + r"]{4,}")

#: Below this many characters, a *bracketed* run is punctuation rather than
#: a bar. Brackets are a strong enough signal to allow a short one.
MIN_BAR_WIDTH = 4
#: Below this many characters, a run with no brackets around it is not a
#: bar. Much higher than the bracketed floor, because without brackets
#: there is nothing to tell a bar from ordinary text: "no =... part" in a
#: man page is a four-character run of bar characters and nothing more.
MIN_BARE_BAR_WIDTH = 8


@dataclass(frozen=True)
class Progress:
    """What was found on a line.

    ``fraction`` is 0.0 to 1.0 where a value could be determined, and None
    for a bar or spinner that shows motion without a value -- a spinner
    says "still working", which is worth presenting even though there is
    nothing to put on a scale.
    """

    fraction: float | None
    kind: str
    text: str


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def find_percentage(line: str) -> float | None:
    """A percentage on the line, as 0.0 to 1.0, or None."""

    best: float | None = None
    for match in _PERCENT.finditer(line):
        value = float(match.group(1))
        if value > 100:
            continue
        best = value / 100.0
    return None if best is None else _clamp(best)


def find_fraction(line: str) -> float | None:
    """A progress fraction such as ``120/400`` on the line, or None."""

    for match in _FRACTION.finditer(line):
        done, total = int(match.group(1)), int(match.group(2))
        if total <= 0 or done > total:
            continue
        return _clamp(done / total)
    return None


def find_bar(line: str) -> float | None:
    """The fill ratio of a drawn bar on the line, or None.

    Two kinds of candidate, and brackets are what separate them:

    1. **Bracketed.** ``[####----]``. Brackets are a strong signal, so a
       bracketed run counts even when every character is the same -- a
       finished bar really does read ``[########]``, and nobody draws a
       horizontal rule inside brackets.
    2. **Bare.** A run of bar characters with no brackets. Here a run of
       one repeated character is rejected, because ``--------`` as a rule
       under a heading is far commoner than a bar at nought per cent, and
       on a single line the two are identical.
    """

    for match in _BRACKETED.finditer(line):
        ratio = _ratio(match.group(1))
        if ratio is not None:
            return ratio

    bare = [
        m.group(0) for m in _BAR_RUN.finditer(line)
        if len(m.group(0)) >= MIN_BARE_BAR_WIDTH and len(set(m.group(0))) > 1
    ]
    if not bare:
        return None
    return _ratio(max(bare, key=len))


def _ratio(bar: str) -> float | None:
    """How much of ``bar`` is filled, or None if it is not a bar at all."""

    filled = sum(1 for c in bar if c in FILLED)
    empty = sum(1 for c in bar if c in EMPTY or c == " ")
    if filled + empty == 0:
        return None
    return _clamp(filled / (filled + empty))


def is_spinner(line: str) -> bool:
    """Whether the line is just a spinner, with no progress value in it."""

    stripped = line.strip()
    if not stripped or len(stripped) > 3:
        return False
    return all(c in SPINNERS for c in stripped)


def detect(line: str) -> Progress | None:
    """What progress, if any, this line is reporting."""

    if not line or not line.strip():
        return None

    value = find_percentage(line)
    if value is not None:
        return Progress(value, "percentage", line)

    value = find_fraction(line)
    if value is not None:
        return Progress(value, "fraction", line)

    value = find_bar(line)
    if value is not None:
        return Progress(value, "bar", line)

    if is_spinner(line):
        return Progress(None, "spinner", line)

    return None


def announcement(progress: Progress) -> str:
    """How to say a progress reading aloud."""

    if progress.fraction is None:
        return "working"
    return f"{round(progress.fraction * 100)} percent"
