#!/usr/bin/env python3
"""The spinner tracker, replayed against what a real terminal sent.

Every sequence below was recorded from a VTE 0.84 terminal over AT-SPI --
``object:text-changed:insert`` events, as (seconds, offset, text) -- while
a script drew the spinner named. Nothing here is what a spinner *ought* to
look like; the third capture in particular is not what anyone would guess.

Usage: python3 tests-spinner.py
"""

from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# The package's __init__ imports Orca; register a bare package instead so
# the pure submodules import on their own.
_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "terminal_companion")]
sys.modules["terminal_companion"] = _package

from terminal_companion.spinner import (  # noqa: E402
    LINGER,
    SETTLE,
    SpinnerTracker,
    is_frame,
    is_glyph,
    wants_lookback,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- captures ---------------------------------------------------------------

#: printf 'Calculating dependencies  ', then '\b' and the next of / - \ |
#: every 80 ms -- emerge's twirl -- then '\b\b... done!'.
EMERGE = [
    (2.115, 0, 'Calculating dependencies  \n'),
    (2.13, 25, '/'),
    (2.2, 25, '-'),
    (2.282, 25, '\\'),
    (2.365, 25, '|'),
    (2.447, 25, '/'),
    (2.53, 25, '-'),
    (2.611, 25, '\\'),
    (2.693, 25, '|'),
    (2.775, 25, '/'),
    (2.858, 25, '-'),
    (2.94, 25, '\\'),
    (3.023, 25, '|'),
    (3.105, 25, '/'),
    (3.187, 25, '-'),
    (3.269, 25, '\\'),
    (3.351, 25, '|'),
    (3.434, 25, '/'),
    (3.516, 25, '-'),
    (3.599, 25, '\\'),
    (3.681, 25, '|'),
    (3.764, 25, '/'),
    (3.846, 25, '-'),
    (3.929, 25, '\\'),
    (4.012, 25, '|'),
    (4.094, 24, '... done!'),
]

#: '\r[%s] working %ss' every 100 ms: a twirl sharing its line with a
#: counter, so every fourth redraw is longer than the spinner alone.
BRACKETED = [
    (7.571, 44, '[|] working 1s'),
    (7.673, 45, '/'),
    (7.776, 45, '-'),
    (7.878, 45, '\\'),
    (7.98, 45, '|] working 2'),
    (8.083, 45, '/'),
    (8.185, 45, '-'),
    (8.287, 45, '\\'),
    (8.39, 45, '|] working 3'),
    (8.492, 45, '/'),
    (8.594, 45, '-'),
    (8.697, 45, '\\'),
    (8.799, 59, 'done'),
]

#: Three spinners drawn outside ASCII, as (seconds, offset, text, the
#: character read back from the screen before the offset). The event text
#: is *wrong* in every frame: VTE names the character after the spinner.
#: Times are the drawing script's own 100 ms sleeps.
GLYPHS = [
    (0.0, 0, '⠋ Installing packages\n', ''),
    (0.1, 1, ' ', '⠙'),
    (0.2, 1, ' ', '⠹'),
    (0.3, 1, ' ', '⠸'),
    (0.4, 0, 'installed\nLoading ◐', ''),
    (0.5, 19, '\n', '◓'),
    (0.6, 19, '\n', '◑'),
    (0.7, 19, '\n', '◒'),
    (0.8, 19, '\n\n', '←'),
    (0.9, 19, '\n', '↖'),
    (1.0, 19, '\n', '↑'),
    (1.1, 20, '⠿Loading', ''),
    (1.2, 21, 'Lo', '⡀'),
    (1.3, 21, 'Lo', '⠿'),
    (1.4, 21, 'Lo', '⡀'),
]

# The first insertion of each capture really ended in a screenful of
# newlines (the empty rows below it); they are cut to one here for length.


def replay(capture, tracker=None):
    """Feed a capture through a tracker as the watcher would.

    Returns the tracker and, per event, whether it was spinning just after.
    The character before the offset is passed only where the watcher would
    have paid for it, so `wants_lookback` is under test too.
    """

    tracker = tracker or SpinnerTracker()
    states = []
    for event in capture:
        when, offset, text = event[:3]
        before = event[3] if len(event) > 3 and wants_lookback(text) else ""
        tracker.observe(text, offset, when, before)
        states.append(tracker.spinning(when))
    return tracker, states


# --- emerge -----------------------------------------------------------------

tracker, states = replay(EMERGE)
check("emerge: the line before the twirl is not a spinner", states[0], False)
check("emerge: one frame is not a spinner", states[1], False)
check("emerge: nor are two", states[2], False)
check("emerge: the third frame confirms it", states[3], True)
check("emerge: and it spins through every frame after",
      all(states[3:-1]), True)
done_at = EMERGE[-1][0]
check("emerge: '... done!' does not cut the sound dead",
      tracker.spinning(done_at + SETTLE - 0.05), True)
check("emerge: but ends it well inside the linger",
      tracker.spinning(done_at + SETTLE + 0.01), False)

# A twirl that simply stops, with nothing printed after it.
tracker, _ = replay(EMERGE[:-1])
last = EMERGE[-2][0]
check("a stalled twirl is still spinning inside the linger",
      tracker.spinning(last + LINGER - 0.1), True)
check("and has stopped after it", tracker.spinning(last + LINGER + 0.1), False)

# --- a twirl sharing its line with a counter --------------------------------

tracker, states = replay(BRACKETED)
check("bracketed: confirmed by the third frame", states[3], True)
check("bracketed: the longer redraw is a frame, not other output",
      all(states[3:-1]), True)
check("bracketed: 'done' elsewhere on screen starts the settle",
      tracker.spinning(BRACKETED[-1][0] + SETTLE + 0.01), False)

# --- spinners outside ASCII, which VTE misreports ---------------------------

tracker, states = replay(GLYPHS)
check("braille: the whole line appearing is not a frame", states[0], False)
check("braille: confirmed on the third read-back frame", states[3], True)
check("circles and arrows: confirmed likewise", states[7], True)
check("a two-character misreport is still followed", states[10], True)
check("a glyph hard against a word is found from 'Lo'", states[14], True)

# The same capture without the read-back: the event text alone is useless,
# which is the whole reason the watcher reads the screen.
blind = [event[:3] for event in GLYPHS]
_, states = replay(blind)
check("without the read-back no glyph spinner is ever seen",
      any(states), False)

# --- what must not be a spinner ---------------------------------------------

tracker = SpinnerTracker()
for index, line in enumerate(["- one\n", "- two\n", "| a | b |\n", "-\n"]):
    tracker.observe(line, index * 10, index * 0.1)
check("lines that begin with spinner characters are just lines",
      tracker.spinning(0.4), False)

tracker = SpinnerTracker()
for index, char in enumerate("/-\\|/-"):
    tracker.observe(char, index, index * 0.1)
check("spinner characters at successive offsets are output, not a spinner",
      tracker.spinning(0.6), False)

tracker = SpinnerTracker()
for index in range(6):
    tracker.observe("-", 25, index * 0.1)
check("one character repainted unchanged is not a spinner",
      tracker.spinning(0.6), False)

tracker = SpinnerTracker()
for index, char in enumerate("/-\\|"):
    tracker.observe(char, 25, index * 5.0)
check("frames seconds apart are not one run", tracker.spinning(15.0), False)

tracker = SpinnerTracker()
for index, char in enumerate("123456"):
    tracker.observe(char, 40, index * 0.1)
check("a ticking digit is not a spinner", tracker.spinning(0.6), False)

# --- other output while it spins --------------------------------------------

tracker, _ = replay(EMERGE[:6])
now = EMERGE[5][0]
tracker.observe("a log line elsewhere\n", 400, now + 0.02)
tracker.observe("-", 25, now + 0.08)
check("a frame after other output restores the full linger",
      tracker.spinning(now + 0.08 + LINGER - 0.1), True)

tracker.reset()
check("reset forgets the spinner", tracker.spinning(now + 0.1), False)

# --- what Orca is told not to read ------------------------------------------

tracker = SpinnerTracker()
tracker.observe("/", 25, 1.0)
check("a frame of the run under way is claimed",
      tracker.claims("/", 25, 1.0), True)
check("a frame somewhere else is not", tracker.claims("/", 30, 1.0), False)
check("nor is ordinary text at the spinner's place",
      tracker.claims("ok", 25, 1.0), False)
check("nor a longer redraw that starts with a frame",
      tracker.claims("|] working 2", 25, 1.0), False)
check("nor anything once the run has gone stale",
      tracker.claims("-", 25, 5.0), False)
check("an empty tracker claims nothing",
      SpinnerTracker().claims("/", 25, 1.0), False)

tracker = SpinnerTracker()
tracker.observe(" ", 1, 1.0, "\u2819")
check("VTE's misreport of a glyph frame is claimed, whatever it says",
      [tracker.claims(t, 1, 1.05) for t in (" ", "Lo", "\n")], [True] * 3)
check("but not a line of real text beside it",
      tracker.claims("Loading", 1, 1.05), False)

# --- the small predicates ---------------------------------------------------

check("ASCII twirl characters are frames",
      [is_frame(c) for c in "|/-\\"], [True] * 4)
check("but not glyphs", [is_glyph(c) for c in "|/-\\"], [False] * 4)
check("any braille pattern is a glyph",
      [is_glyph(c) for c in "\u2800\u280b\u28ff\u28f7"], [True] * 4)
check("letters and digits are neither",
      [is_frame(c) for c in "a1 ."], [False] * 4)
check("read back for a space, a newline, a letter pair",
      [wants_lookback(t) for t in (" ", "\n", "Lo", "\n\n")], [True] * 4)
check("not for a frame, a digit, nothing, or a line",
      [wants_lookback(t) for t in ("/", "7", "", "a line\n")], [False] * 4)

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
