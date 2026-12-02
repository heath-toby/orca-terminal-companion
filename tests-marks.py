#!/usr/bin/env python3
"""Marking an area to watch, with two presses of one key.

The state machine is small but has four ways to go wrong: marking when the
review cursor cannot be located, marking bottom-up, closing an area onto the
same line, and a pending mark left dangling when regions are cleared. Each
has a row here.

The review-cursor lookup is stubbed, because flat review needs a live Orca.
What is *not* stubbed is the arithmetic that turns a review offset into a
line index -- that is covered in tests-regions.py, and it is where marking
the wrong line would come from.

Usage: python3 tests-marks.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, "/usr/lib/python3.14/site-packages")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion import TerminalCompanion

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


SCREEN = ["build log", "compiling foo.c", "[####----] 40%", "status: ok"]


def extension(review_line=None, lines=None):
    """An extension with the review cursor and terminal text stubbed."""
    e = TerminalCompanion()
    said: list[str] = []
    e._say = staticmethod(lambda m: said.append(m))          # type: ignore[method-assign]
    e._review_line_index = lambda: review_line               # type: ignore[method-assign]
    e._terminal_lines = staticmethod(                        # type: ignore[method-assign]
        lambda: (SCREEN if lines is None else lines))
    return e, said


# --- the happy path --------------------------------------------------------

e, said = extension(review_line=1)
e._mark_area()
check("the first press marks the start", said, ["Start marked at line 2"])
check("and nothing is being watched yet", e._regions.names(), [])

e._review_line_index = lambda: 2
e._mark_area()
check("the second press closes the area", said[-1], "Watching lines 2 to 3")
check("and the region is now watched", e._regions.names(), ["lines 2 to 3"])
check("the pending mark is cleared", e._pending_mark, None)


# --- bottom-up, and a single line ------------------------------------------

e2, said2 = extension(review_line=3)
e2._mark_area()
e2._review_line_index = lambda: 0
e2._mark_area()
check("marking bottom-up gives the same span",
      e2._regions.names(), ["lines 1 to 4"])

e3, said3 = extension(review_line=2)
e3._mark_area()
e3._mark_area()
check("two presses on one line watch that line",
      e3._regions.names(), ["line 3"])
check("and it is announced as one line", said3[-1], "Watching line 3")


# --- when the review cursor cannot be located ------------------------------

e4, said4 = extension(review_line=None)
e4._mark_area()
check("marking without flat review refuses, and says what to do",
      said4, ["Move flat review to the line first, inside a terminal"])
check("and marks nothing", e4._pending_mark, None)

e5, said5 = extension(review_line=1)
e5._mark_area()
e5._review_line_index = lambda: None
e5._mark_area()
check("losing the cursor mid-mark keeps the pending start",
      e5._pending_mark, 1)
check("and still watches nothing", e5._regions.names(), [])


# --- listing and clearing with a mark pending ------------------------------

e6, said6 = extension(review_line=0)
e6._list_regions()
check("listing nothing says so", said6[-1], "No regions are being watched")
e6._mark_area()
e6._list_regions()
check("a pending mark is reported when listing",
      said6[-1], "start marked at line 1, waiting for the end")

e7, said7 = extension(review_line=1)
e7._mark_area()
e7._clear_regions()
check("clearing drops the pending mark too",
      said7[-1], "Stopped watching 0 regions, and dropped the pending mark")
check("and the mark really is gone", e7._pending_mark, None)

e8, said8 = extension(review_line=1)
e8._review_line_index = lambda: 1
e8._mark_area()
e8._review_line_index = lambda: 2
e8._mark_area()
e8._clear_regions()
check("clearing a watched region without a mark says only that",
      said8[-1], "Stopped watching 1 region")


# --- the marked region actually reports changes ----------------------------

e9, _ = extension(review_line=2)
e9._mark_area()
e9._mark_area()
check("a freshly marked region reports nothing yet",
      e9._regions.changes(SCREEN), [])
check("but reports when its line changes",
      e9._regions.changes(
          ["build log", "compiling foo.c", "[########] 90%", "status: ok"]),
      [("line 3", ["[########] 90%"])])
check("and ignores a change elsewhere",
      e9._regions.changes(
          ["CHANGED", "compiling foo.c", "[########] 90%", "status: ok"]), [])


# --- a mark means the lines that were pointed at ---------------------------
# Anchoring a bottom-edge mark to "the end" was tried and reverted: it turns
# a one-line mark into a growing range, so marking the status line and then
# letting the screen grow reported "status: ok\nstatus: busy". The preset on
# Orca+Ctrl+W is what "the last line, whatever it is" is for.

e11, _ = extension(review_line=3)
e11._mark_area()
e11._mark_area()
check("a mark on the last line keeps that line's index",
      e11._regions.regions["line 4"].last_line, 3)
check("so it stays one line when the screen grows",
      e11._regions.changes(SCREEN + ["status: busy"]), [])
check("and reports when that line itself changes",
      e11._regions.changes(
          ["build log", "compiling foo.c", "[####----] 40%", "status: busy"]),
      [("line 4", ["status: busy"])])

e12, _ = extension(review_line=1)
e12._mark_area()
e12._mark_area()
check("a mark in the middle keeps its index too",
      e12._regions.regions["line 2"].last_line, 1)

# The preset, by contrast, is explicitly anchored to the end.
e13, _ = extension(review_line=None)
e13._watch_last_line()
check("the last-line preset IS anchored to the end",
      e13._regions.regions["line 4"].last_line, -1)


# --- the last-line preset still works -------------------------------------

e10, said10 = extension(review_line=None)
e10._watch_last_line()
check("watching the last line needs no review cursor",
      e10._regions.names(), ["line 4"])
check("an empty terminal is reported, not watched",
      (lambda x: (x[0]._watch_last_line(), x[1][-1])[1])(
          extension(review_line=None, lines=[])),
      "The terminal is empty")
check("and a non-terminal is reported",
      (lambda x: (x[0]._watch_last_line(), x[1][-1])[1])(
          extension(review_line=None, lines=None) if False else
          (lambda e, s: (setattr(e, "_terminal_lines", staticmethod(lambda: None)), (e, s))[1])(
              *extension(review_line=None))),
      "Not in a terminal")

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
