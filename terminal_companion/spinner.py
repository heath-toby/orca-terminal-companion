"""Noticing that a spinner is spinning.

A spinner is the one kind of progress with nothing to say: no percentage,
no count, only "still working". Speaking that is noise, which is why the
reader has always let spinner frames fall on the floor. A *sound* that
lasts as long as the spinner does says the same thing without a word.

This module only decides whether one is spinning. What to do about it --
play something -- is the watcher's business.

**What a spinner is, measured rather than assumed.** Recorded from a real
VTE terminal running an emerge-style twirl, a braille line spinner and a
bracketed one:

1. An ASCII spinner arrives as a one-character insertion, at the same
   offset every time, carrying a different character each time::

       insert  offset 25  "/"
       insert  offset 25  "-"
       insert  offset 25  "\\"

2. A spinner that shares its line with a counter sometimes redraws more
   than itself -- ``"|] working 2"`` -- but still at the offset the
   spinner lives at, and still starting with its character.

3. A spinner drawn with characters outside ASCII is **misreported**. VTE
   compares the old and new screen as bytes, and consecutive braille
   patterns differ only in the last byte of three, so the insertion it
   announces is the character *after* the spinner, unchanged::

       insert  offset 35  " "        (the screen holds "⠙ Installing")
       insert  offset 35  " "        (the screen holds "⠹ Installing")

   The event's own text is therefore useless, and the only way to see
   the frame is to read the character before the offset back from the
   terminal. The caller does that and passes it in as ``before``; this
   module stays free of AT-SPI.

So a spinner is: the same position, a different spinner character, three
times running, each soon after the last. Position is what makes this safe
with ``-`` and ``|`` in the set -- output is full of both, but output
moves on, and a spinner is the thing that does not.

Pure: no Orca, no AT-SPI, no display, and the clock is injected.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .progress import SPINNERS

#: The classic twirl. Common characters, so only ever trusted by position.
ASCII_FRAMES = "|/-\\"

#: Spinner characters beyond ASCII, besides the whole braille block (which
#: :func:`is_glyph` accepts by range -- spinner libraries draw with dozens
#: of different braille patterns, and listing them invites missing one).
GLYPH_FRAMES = "".join(c for c in SPINNERS if ord(c) > 127) + (
    "\u25f0\u25f3\u25f2\u25f1"  # quartered squares
    "\u25e2\u25e3\u25e4\u25e5"  # corner triangles
    "\u2596\u2598\u259d\u2597"  # quadrants
    "\u2190\u2196\u2191\u2197\u2192\u2198\u2193\u2199"  # arrows
)

#: Frames needed, each different from the one before, to call it a spinner.
#: Two would do for a braille pattern; three is for ``-`` then ``|``, which
#: can happen once by accident and does not happen twice.
CONFIRM_FRAMES = 3
#: Seconds within which the next frame must arrive to belong to the same
#: run. Spinners tick every 80 to 250 ms; this allows a stall.
FRAME_GAP = 1.0
#: Seconds a confirmed spinner is still considered spinning after its last
#: frame. Deliberately longer than a tick: emerge's twirl advances with the
#: work rather than the clock and pauses for a second at a time, and a
#: sound that stops and starts with it is worse than one that runs on.
LINGER = 1.5
#: Seconds allowed once other output has appeared. A spinner usually ends
#: by being overwritten -- "... done!" -- so ordinary output is the best
#: evidence that it is over. Not an immediate stop, because a screen with
#: a spinner on it can have other things changing too; a frame arriving
#: within this time puts the full linger back.
SETTLE = 0.3


def is_glyph(char: str) -> bool:
    """Whether ``char`` is a spinner character from outside ASCII."""

    return len(char) == 1 and (
        "\u2800" <= char <= "\u28ff" or char in GLYPH_FRAMES
    )


def is_frame(char: str) -> bool:
    """Whether ``char`` is something a spinner draws itself with."""

    return len(char) == 1 and (char in ASCII_FRAMES or is_glyph(char))


def wants_lookback(text: str) -> bool:
    """Whether the character before this insertion is worth reading back.

    Reading back costs a round trip to the terminal, so it is asked for
    only when the insertion could be VTE's misreport of a glyph spinner:
    a character or two that is not itself a frame. Digits are excluded
    because a ticking counter is by far the commonest tiny insertion and
    is never this.
    """

    return 0 < len(text) <= 2 and not is_frame(text[0]) and not text.isdigit()


@dataclass
class SpinnerTracker:
    """Follows one terminal's insertions and says whether a spinner spins."""

    confirm_frames: int = CONFIRM_FRAMES
    frame_gap: float = FRAME_GAP
    linger: float = LINGER
    settle: float = SETTLE
    #: Where the current run of frames is, and the last frame seen there.
    _offset: int | None = field(default=None, repr=False)
    _char: str = field(default="", repr=False)
    _count: int = field(default=0, repr=False)
    _last: float = field(default=0.0, repr=False)
    #: When a confirmed spinner stops counting as spinning.
    _until: float = field(default=0.0, repr=False)

    def reset(self) -> None:
        """Forget the run in progress."""

        self._offset = None
        self._char = ""
        self._count = 0
        self._last = 0.0
        self._until = 0.0

    def observe(self, text: str, offset: int, now: float, before: str = "") -> bool:
        """Take in one insertion. True if it was a spinner frame.

        ``before`` is the character on screen immediately before
        ``offset``, when the caller read it back (see
        :func:`wants_lookback`), and empty otherwise.
        """

        frame = self._frame(text, offset, before)
        if frame is None:
            if self._count >= self.confirm_frames:
                self._until = min(self._until, now + self.settle)
            return False

        char, where = frame
        if where == self._offset and now - self._last <= self.frame_gap:
            if char == self._char:
                # The same frame again is a repaint: not progress, and not
                # evidence that the spinner has stopped either.
                return True
            self._count += 1
        else:
            self._offset = where
            self._count = 1
        self._char = char
        self._last = now
        if self._count >= self.confirm_frames:
            self._until = now + self.linger
        return True

    def claims(self, text: str, offset: int, now: float) -> bool:
        """Whether this insertion is a frame of the run now under way.

Asked on Orca's behalf: Orca speaks a frame as readily as any other
        text that follows Return, and this is how it is told not to. It
        covers what a lone frame character does not -- VTE's misreport of a
        glyph, which looks like ordinary text and is only recognisable by
        where it lands.
        """

        if self._offset is None or not 0 < len(text) <= 2:
            return False
        if now - self._last > self.frame_gap:
            return False
        if is_frame(text[0]):
            return len(text) == 1 and offset == self._offset
        # VTE's misreport of a glyph: the character after it, one along.
        return is_glyph(self._char) and offset - 1 == self._offset

    def _frame(self, text: str, offset: int, before: str) -> tuple[str, int] | None:
        """The spinner character this insertion shows and where, or None."""

        if not text:
            return None
        if is_frame(text[0]) and (len(text) == 1 or offset == self._offset):
            # Longer text counts only where a run is already under way: a
            # line that merely begins with a dash is not a spinner.
            return text[0], offset
        if before and is_glyph(before[-1]) and len(text) <= 2:
            return before[-1], offset - 1
        return None

    def spinning(self, now: float) -> bool:
        """Whether a confirmed spinner is still going at ``now``."""

        return self._count >= self.confirm_frames and now < self._until
