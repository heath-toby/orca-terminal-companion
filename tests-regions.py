#!/usr/bin/env python3
"""Watching part of a terminal and reporting when it changes.

The cases that matter are the awkward ones: a region that outlives a window
resize, a status line addressed as "the last line" without knowing how tall
the screen is, and a region whose content disappears -- which is news, not
silence.

Usage: python3 tests-regions.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.regions import Region, RegionSet

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


SCREEN = ["first line", "second line", "third line", "status: ok"]


# --- extracting -------------------------------------------------------------

check("a single line", Region("x", 1, 1).extract(SCREEN), "second line")
check("a range of lines",
      Region("x", 0, 1).extract(SCREEN), "first line\nsecond line")
check("the last line, addressed as -1",
      Region("x", 3, -1).extract(SCREEN), "status: ok")
check("line 1 to the end",
      Region("x", 2, -1).extract(SCREEN), "third line\nstatus: ok")
check("a column range",
      Region("x", 3, 3, 0, 5).extract(SCREEN), "status")
check("a column range to the end of the line",
      Region("x", 3, 3, 8, -1).extract(SCREEN), "ok")
check("a single column",
      Region("x", 0, 0, 0, 0).extract(SCREEN), "f")


# --- surviving a resize -----------------------------------------------------

check("a region past the bottom clamps to what is there",
      Region("x", 2, 99).extract(SCREEN), "third line\nstatus: ok")
check("a region wholly past the bottom gives the last line",
      Region("x", 50, 60).extract(SCREEN), "status: ok")
check("a column past the end of a short line clamps",
      Region("x", 3, 3, 0, 999).extract(SCREEN), "status: ok")
check("an empty screen gives empty text",
      Region("x", 0, 2).extract([]), "")
check("a negative first line clamps to zero",
      Region("x", -5, 0).extract(SCREEN), "first line")


# --- descriptions, as a reader would hear them ------------------------------

check("one line reads as one line",
      Region("build", 4, 4).describe(), "build: line 5")
check("a range reads as a range",
      Region("build", 0, 2).describe(), "build: lines 1 to 3")
check("to the end reads as such",
      Region("build", 3, -1).describe(), "build: line 4 to the end")
check("columns are included when set",
      Region("build", 1, 1, 0, 9).describe(),
      "build: line 2, columns 1 to 10")
check("a single column reads as one column",
      Region("build", 1, 1, 4, 4).describe(), "build: line 2, column 5")


# --- the watch set ----------------------------------------------------------

def fresh():
    s = RegionSet()
    s.add(Region("status", 3, 3), SCREEN)
    return s


check("marking a region does not immediately report a change",
      fresh().changes(SCREEN), [])

s = fresh()
check("a change in the region is reported",
      s.changes(["first line", "second line", "third line", "status: busy"]),
      [("status", "status: busy")])
check("and is only reported once",
      s.changes(["first line", "second line", "third line", "status: busy"]), [])

s = fresh()
check("a change outside the region is not reported",
      s.changes(["CHANGED", "second line", "third line", "status: ok"]), [])

s = fresh()
check("content vanishing is reported, as empty text",
      s.changes(["a", "b", "c", ""]), [("status", "")])

s = RegionSet()
s.add(Region("top", 0, 0), SCREEN)
s.add(Region("bottom", 3, 3), SCREEN)
check("two regions are both watched", s.names(), ["top", "bottom"])
check("both report when both change",
      s.changes(["TOP", "second line", "third line", "BOTTOM"]),
      [("top", "TOP"), ("bottom", "BOTTOM")])

s = RegionSet()
s.add(Region("a", 0, 0), SCREEN)
check("removing a watched region succeeds", s.remove("a"), True)
check("removing it again reports nothing to remove", s.remove("a"), False)
check("and it is no longer watched", s.changes(["X"]), [])

s = RegionSet()
s.add(Region("a", 0, 0), SCREEN)
s.add(Region("b", 1, 1), SCREEN)
s.clear()
check("clearing removes everything", s.names(), [])

s = RegionSet()
s.add(Region("a", 0, 0))
check("a region added without a snapshot reports its first content",
      s.changes(SCREEN), [("a", "first line")])

s = RegionSet()
s.add(Region("dup", 0, 0), SCREEN)
s.add(Region("dup", 1, 1), SCREEN)
check("adding the same name twice replaces rather than duplicates",
      (len(s.names()), s.regions["dup"].first_line), (1, 1))
check("descriptions come back for the list command",
      RegionSet(regions={"a": Region("a", 0, 0)}).describe_all(),
      ["a: line 1"])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
