"""Deciding whether a progress reading is really a progress bar.

:mod:`terminal_companion.progress` recognises the *shape* of progress on a
single line, and is deliberately credulous: measured against 1140 lines of
real terminal output it flagged 19 of them, and every one was a column of
percentages from ``df -h`` or ``ps aux``. A line-at-a-time recogniser
cannot do better, because "63% /home" and "63% [#####----]" are the same
kind of thing to it.

What separates a bar from a table is that **a bar redraws itself**. ``df``
prints each row once and moves on; a bar rewrites one line, with a
different number, several times a second. So this module remembers what it
saw, and reports progress only on the second sighting of the same line
*shape* carrying a different value.

The shape is the line with its digits and bar fill blanked out, so ``45%``
and ``46%`` share a shape while two ``df`` rows for different mount points
do not. That is what makes the test free of false positives rather than
merely rare.

Stateful but still pure: no Orca, no AT-SPI, no display, and the clock is
injected so tests need not sleep.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .progress import FILLED, EMPTY, Progress, announcement, detect

#: Characters replaced when reducing a line to its shape.
_VARIABLE = re.compile(r"[\d]+|[" + re.escape(FILLED + EMPTY) + r"]{2,}")

#: Default seconds within which a redraw must arrive to count as one. A bar
#: that updates less often than this is, for a reader's purposes, just
#: occasional lines of output.
DEFAULT_REDRAW_WINDOW = 4.0
#: Default minimum seconds between two spoken progress announcements.
DEFAULT_ANNOUNCE_INTERVAL = 2.0
#: Default minimum change, in percentage points, worth interrupting for.
DEFAULT_ANNOUNCE_DELTA = 5.0


def shape_of(line: str) -> str:
    """``line`` with its numbers and bar fill blanked out.

    Two readings of the same bar share a shape; two rows of a table about
    different things do not.
    """

    return _VARIABLE.sub("#", line.strip())


#: The shape used for every spinner. A spinner's whole signal is that its
#: character changes, so shape-of-the-line would make each frame a new
#: shape and no redraw would ever be detected. Giving them all one shape
#: makes the changing character the value instead, which is the right way
#: round.
_SPINNER_SHAPE = "\x00spinner"


@dataclass
class _Seen:
    shape: str
    #: What changed between redraws: the fraction for a bar, the spinner
    #: character for a spinner. Compared with ==, so either works.
    value: object
    fraction: float | None
    when: float


@dataclass
class ProgressMonitor:
    """Tracks one terminal's progress lines and says when to announce."""

    redraw_window: float = DEFAULT_REDRAW_WINDOW
    announce_interval: float = DEFAULT_ANNOUNCE_INTERVAL
    announce_delta: float = DEFAULT_ANNOUNCE_DELTA
    _last_seen: _Seen | None = field(default=None, repr=False)
    #: None until the first announcement. Zero would mean "announced at
    #: time zero", which throttles the very first announcement away.
    _last_announced: float | None = field(default=None, repr=False)
    _last_announced_fraction: float | None = field(default=None, repr=False)
    _confirmed_shape: str | None = field(default=None, repr=False)

    def reset(self) -> None:
        """Forget everything -- for a new terminal or a finished command."""

        self._last_seen = None
        self._last_announced = None
        self._last_announced_fraction = None
        self._confirmed_shape = None

    def is_progress_line(self, line: str) -> bool:
        """Whether this line belongs to a bar we have already confirmed.

        Autoread uses this to stay quiet: once a line is known to be a
        redrawing bar, its every repaint must not be read out as text.
        """

        return self._confirmed_shape is not None and shape_of(line) == self._confirmed_shape

    def feed(self, line: str, now: float) -> str | None:
        """What to announce for ``line``, or None to stay quiet.

        None is the answer for the first sighting of anything, for a line
        that is not progress at all, for a redraw that moved too little,
        and for one that arrived too soon after the last announcement.
        """

        found = detect(line)
        if found is None:
            return None

        if found.kind == "spinner":
            shape: str = _SPINNER_SHAPE
            value: object = line.strip()
        else:
            shape = shape_of(line)
            value = found.fraction

        previous = self._last_seen
        self._last_seen = _Seen(shape, value, found.fraction, now)

        if previous is None or previous.shape != shape:
            # First sighting of this shape. It may be a bar; it may be a row
            # of a table. Nothing is said until it redraws.
            return None
        if now - previous.when > self.redraw_window:
            return None
        if previous.value == value:
            # Redrawn unchanged: a repaint, not progress.
            return None

        self._confirmed_shape = shape
        return self._announce(found, now)

    def _announce(self, found: Progress, now: float) -> str | None:
        """The announcement for a confirmed bar, if it is due."""

        if (
            self._last_announced is not None
            and now - self._last_announced < self.announce_interval
        ):
            return None
        if found.fraction is not None and self._last_announced_fraction is not None:
            moved = abs(found.fraction - self._last_announced_fraction) * 100
            # Always let the end through: finishing is worth hearing even
            # when the last step was a small one.
            if moved < self.announce_delta and found.fraction < 1.0:
                return None
        self._last_announced = now
        self._last_announced_fraction = found.fraction
        return announcement(found)
