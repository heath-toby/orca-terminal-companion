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

from .progress import _BRACKETED, FILLED, EMPTY, Progress, announcement, detect

#: Characters replaced when reducing a line to its shape: digits, runs of
#: bar characters, and runs of whitespace.
#:
#: Whitespace matters and is easy to miss. A bracketed bar pads its unfilled
#: part with spaces -- "[##        ] 10%" then "[#####     ] 25%" -- and
#: space is deliberately *not* in EMPTY, because a free-standing run of
#: spaces is not a bar. Without collapsing whitespace here, those two frames
#: have different shapes, the redraw is never recognised, and every frame of
#: every bar gets read out as text. Found by replaying a real captured bar
#: through the reader.
_VARIABLE = re.compile(
    r"[\d]+|[" + re.escape(FILLED + EMPTY) + r"]{2,}|\s{2,}"
)

#: Default seconds within which a redraw must arrive to count as one. A bar
#: that updates less often than this is, for a reader's purposes, just
#: occasional lines of output.
DEFAULT_REDRAW_WINDOW = 4.0
#: Default minimum seconds between two spoken progress announcements.
DEFAULT_ANNOUNCE_INTERVAL = 2.0
#: Default minimum change, in percentage points, worth interrupting for.
DEFAULT_ANNOUNCE_DELTA = 5.0

#: How many distinct progress shapes to remember at once.
_MAX_TRACKED_SHAPES = 16


def shape_of(line: str) -> str:
    """``line`` with its numbers and bar fill blanked out.

    Two readings of the same bar share a shape; two rows of a table about
    different things do not.
    """

    # A bracketed bar first, as one thing. Taken piece by piece, a bar
    # with both fill and padding is two runs and a full one is a single
    # run, so "[#######   ] 70%" and "[##########] 100%" came out as
    # different shapes -- and the frame that says a bar has *finished*
    # was the one frame never recognised as belonging to it. Found on a
    # real terminal: every step of a bar sounded except the last.
    line = _BRACKETED.sub("[\x01]", line.strip())
    return _VARIABLE.sub("#", line)


#: The shape used for every spinner. A spinner's whole signal is that its
#: character changes, so shape-of-the-line would make each frame a new
#: shape and no redraw would ever be detected. Giving them all one shape
#: makes the changing character the value instead, which is the right way
#: round.
_SPINNER_SHAPE = "\x00spinner"


#: A build tool's step counter at the head of a line: ``[25/109]`` from
#: ninja, ``[ 25%]`` from CMake's makefiles. These are progress that never
#: redraws -- every step is a new line, and each names a different file,
#: so no two share a shape and the redraw test above never fires. What
#: they do share is the counter, so the counter *is* the shape: the same
#: total with a different count is the same bar, one step on.
_LEADING_COUNT = re.compile(r"^\s*\[\s*\d+\s*/\s*(\d+)\s*\]")
_LEADING_PERCENT = re.compile(r"^\s*\[\s*\d{1,3}\s*%\s*\]")


def progress_shape(line: str) -> str:
    """The shape a progress line is tracked under."""

    counted = _LEADING_COUNT.match(line)
    if counted:
        return f"\x00count/{counted.group(1)}"
    if _LEADING_PERCENT.match(line):
        return "\x00percent"
    return shape_of(line)


@dataclass(frozen=True)
class Reading:
    """A progress announcement that is due.

    ``fraction`` is None for a spinner. ``milestone`` is true when the
    figure itself is worth saying aloud even to someone following by
    sound: the first reading of a bar, and each quarter it passes.
    """

    text: str
    fraction: float | None
    milestone: bool
    #: Whether enough time and movement have passed to *say* it. A tone
    #: is due far more often than a sentence is: a reading that is not
    #: due is worth a note and not worth a word.
    due: bool = True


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
    #: The last sighting **per shape**, not one global last sighting. A
    #: screen often has two things that look like progress at once -- a
    #: build's bar and the terminal application's own elapsed-time counter
    #: -- and with a single slot they overwrite each other, so neither ever
    #: sees its own redraw and the announcements come out in the wrong
    #: order. Replaying a real build inside a full-screen program produced
    #: "45 percent, 20 percent, 45 percent" before this was a dict.
    _seen: dict = field(default_factory=dict, repr=False)
    #: None until the first announcement. Zero would mean "announced at
    #: time zero", which throttles the very first announcement away.
    _last_announced: float | None = field(default=None, repr=False)
    _announced_fraction: dict = field(default_factory=dict, repr=False)
    _confirmed: set = field(default_factory=set, repr=False)
    #: Minimum seconds between two progress notes.
    tone_interval: float = 0.25
    _last_tone: float | None = field(default=None, repr=False)
    _toned_fraction: dict = field(default_factory=dict, repr=False)
    #: The last quarter spoken, per shape. See :class:`Reading`.
    _spoken_quarter: dict = field(default_factory=dict, repr=False)

    def reset(self) -> None:
        """Forget everything -- for a new terminal or a finished command."""

        self._seen.clear()
        self._last_announced = None
        self._announced_fraction.clear()
        self._confirmed.clear()
        self._spoken_quarter.clear()
        self._last_tone = None
        self._toned_fraction.clear()

    def is_progress_line(self, line: str) -> bool:
        """Whether this line belongs to a bar we have already confirmed.

        Autoread uses this to stay quiet: once a line is known to be a
        redrawing bar, its every repaint must not be read out as text.
        """

        if not self._confirmed:
            return False
        found = detect(line)
        shape = (_SPINNER_SHAPE if (found and found.kind == "spinner")
                 else progress_shape(line))
        return shape in self._confirmed

    def feed(self, line: str, now: float) -> str | None:
        """What to say for ``line``, or None to stay quiet."""

        reading = self.feed_reading(line, now)
        return reading.text if reading is not None and reading.due else None

    def feed_reading(self, line: str, now: float) -> Reading | None:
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
            shape = progress_shape(line)
            value = found.fraction

        previous = self._seen.get(shape)
        self._seen[shape] = _Seen(shape, value, found.fraction, now)
        if len(self._seen) > _MAX_TRACKED_SHAPES:
            # Keep the newest; a screen cannot have many live bars, and an
            # unbounded dict would grow with every distinct line of output.
            for stale in sorted(self._seen, key=lambda s: self._seen[s].when)[
                : len(self._seen) - _MAX_TRACKED_SHAPES
            ]:
                del self._seen[stale]

        if previous is None:
            # First sighting of this shape. It may be a bar; it may be a row
            # of a table. Nothing is said until it redraws.
            return None
        if now - previous.when > self.redraw_window:
            return None
        if previous.value == value:
            # Redrawn unchanged: a repaint, not progress.
            return None

        self._confirmed.add(shape)
        if len(self._confirmed) > _MAX_TRACKED_SHAPES:
            # Unbounded, this set silently swallows output for the rest of
            # the session: any later line whose shape matches a bar
            # confirmed hours ago is dropped before autoread sees it.
            self._confirmed = {
                s for s in self._confirmed if s in self._seen
            } or {shape}
        return self._announce(found, shape, now)

    def _announce(self, found: Progress, shape: str, now: float) -> Reading | None:
        """The announcement for a confirmed bar, if one is due."""

        speech = self._speech_due(found, shape, now)
        tone = self._tone_due(found, shape, now)
        if not speech and not tone:
            return None
        if speech:
            self._last_announced = now
            self._announced_fraction[shape] = found.fraction
        if tone:
            self._last_tone = now
            self._toned_fraction[shape] = found.fraction
        return Reading(announcement(found), found.fraction,
                       self._is_milestone(found, shape), speech)

    def _speech_due(self, found: Progress, shape: str, now: float) -> bool:
        if (
            self._last_announced is not None
            and now - self._last_announced < self.announce_interval
        ):
            return False
        previous_fraction = self._announced_fraction.get(shape)
        if found.fraction is not None and previous_fraction is not None:
            moved = abs(found.fraction - previous_fraction) * 100
            # Always let the end through: finishing is worth hearing even
            # when the last step was a small one.
            if moved < self.announce_delta and found.fraction < 1.0:
                return False
        return True

    def _tone_due(self, found: Progress, shape: str, now: float) -> bool:
        """Whether a note is due: far oftener than speech, but not per frame.

        A bar can redraw thirty times a second. A note for each is a
        buzz; a few a second is a rising line that can be followed.
        """

        if found.fraction is None:
            return False
        previous = self._toned_fraction.get(shape)
        finishing = found.fraction >= 1.0 and (previous is None or previous < 1.0)
        if finishing:
            return True
        if self._last_tone is not None and now - self._last_tone < self.tone_interval:
            return False
        return previous is None or abs(found.fraction - previous) * 100 >= 1.0

    def _is_milestone(self, found: Progress, shape: str) -> bool:
        """Whether this reading is the first of its bar or passes a quarter."""

        if found.fraction is None:
            return True
        quarter = int(found.fraction * 4)
        previous = self._spoken_quarter.get(shape)
        self._spoken_quarter[shape] = quarter
        if len(self._spoken_quarter) > _MAX_TRACKED_SHAPES:
            self._spoken_quarter = {shape: quarter}
        # A bar that has gone *down* is a new bar of the same shape -- the
        # next file of a download -- and starts counting quarters afresh.
        return previous is None or quarter > previous
