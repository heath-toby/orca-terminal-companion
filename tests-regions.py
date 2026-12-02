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

from terminal_companion.regions import (
    Region,
    new_lines,
    RegionSet,
    describe_span,
    line_index_for_offset,
    region_from_marks,
)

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
      [("status", ["status: busy"])])
check("and is only reported once",
      s.changes(["first line", "second line", "third line", "status: busy"]), [])

s = fresh()
check("a change outside the region is not reported",
      s.changes(["CHANGED", "second line", "third line", "status: ok"]), [])

s = fresh()
check("content vanishing is reported, as an empty list",
      s.changes(["a", "b", "c", ""]), [("status", [])])

s = RegionSet()
s.add(Region("top", 0, 0), SCREEN)
s.add(Region("bottom", 3, 3), SCREEN)
check("two regions are both watched", s.names(), ["top", "bottom"])
check("both report when both change",
      s.changes(["TOP", "second line", "third line", "BOTTOM"]),
      [("top", ["TOP"]), ("bottom", ["BOTTOM"])])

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
      s.changes(SCREEN), [("a", ["first line"])])

s = RegionSet()
s.add(Region("dup", 0, 0), SCREEN)
s.add(Region("dup", 1, 1), SCREEN)
check("adding the same name twice replaces rather than duplicates",
      (len(s.names()), s.regions["dup"].first_line), (1, 1))
check("descriptions come back for the list command",
      RegionSet(regions={"a": Region("a", 0, 0)}).describe_all(),
      ["a: line 1"])

# --- marking an area with the review cursor ---------------------------------
# Flat review reports a position as an offset into the accessible's text; a
# region is addressed by line. These rows pin the conversion, including the
# cases that would silently mark the wrong line.

TEXT = "alpha\nbeta\ngamma\ndelta"

check("offset 0 is line 0", line_index_for_offset(TEXT, 0), 0)
check("an offset inside the first line is line 0",
      line_index_for_offset(TEXT, 3), 0)
check("the offset just after the first newline is line 1",
      line_index_for_offset(TEXT, 6), 1)
check("an offset inside the third line is line 2",
      line_index_for_offset(TEXT, 12), 2)
check("the last offset is the last line",
      line_index_for_offset(TEXT, len(TEXT)), 3)
check("an offset past the end clamps to the last line",
      line_index_for_offset(TEXT, 9999), 3)
check("a negative offset clamps to the first line",
      line_index_for_offset(TEXT, -5), 0)
check("empty text is line 0", line_index_for_offset("", 10), 0)
check("the newline character itself belongs to the line it ends",
      line_index_for_offset(TEXT, 5), 0)

check("two marks top-down span those lines",
      region_from_marks("a", 2, 5), Region("a", 2, 5))
check("two marks bottom-up span the same lines",
      region_from_marks("a", 5, 2), Region("a", 2, 5))
check("marking the same line twice is a one-line region",
      region_from_marks("a", 3, 3), Region("a", 3, 3))
check("a marked region is full width",
      (region_from_marks("a", 1, 2).first_column,
       region_from_marks("a", 1, 2).last_column), (0, -1))

check("one line describes as one line", describe_span(4, 4), "line 5")
check("a span describes as a range", describe_span(1, 3), "lines 2 to 4")
check("and reads the same marked bottom-up", describe_span(3, 1), "lines 2 to 4")

# End to end: mark two lines of a real-looking screen, then change one.
screen = ["build log", "compiling", "[####----] 40%", "status: ok"]
marked = region_from_marks(describe_span(2, 2), 2, 2)
watch = RegionSet()
watch.add(marked, screen)
check("a marked progress line reports when it advances",
      watch.changes(["build log", "compiling", "[########] 80%", "status: ok"]),
      [("line 3", ["[########] 80%"])])
check("and not when something else changes",
      watch.changes(["build log", "CHANGED", "[########] 80%", "status: ok"]), [])

# --- only the new lines, and surviving a scroll ----------------------------
# The reason changes() reports lines rather than the region's whole text: a
# content region is tens of lines, and re-speaking all of them because one
# arrived is no use. And the diff is a multiset, not positional, because a
# terminal region *scrolls* -- add one line at the bottom and every line
# above it shifts up, which a positional diff calls a total rewrite.

check("nothing added, nothing new", new_lines(["a", "b"], ["a", "b"]), [])
check("a line appended is the only new line",
      new_lines(["a", "b"], ["a", "b", "c"]), ["c"])
check("a scroll reports only the line that arrived",
      new_lines(["a", "b", "c"], ["b", "c", "d"]), ["d"])
check("a scroll of several reports only the arrivals",
      new_lines(["a", "b", "c"], ["c", "d", "e"]), ["d", "e"])
check("a changed line in place is reported",
      new_lines(["a", "b", "c"], ["a", "X", "c"]), ["X"])
check("a genuinely repeated line is reported again, not collapsed",
      new_lines(["tick"], ["tick", "tick"]), ["tick"])
check("and two of a line already seen twice are not reported",
      new_lines(["tick", "tick"], ["tick", "tick"]), [])
check("lines removed report nothing new",
      new_lines(["a", "b", "c"], ["a"]), [])
check("everything replaced is all new",
      new_lines(["a", "b"], ["x", "y"]), ["x", "y"])

# The case Toby asked about: a region over the content area, with the
# status line deliberately outside it.
CONTENT = ["reply line one", "reply line two", "tool: Bash", "", "status: busy"]
watch = RegionSet()
watch.add(Region("content", 0, 2), CONTENT)      # lines 1-3, status excluded
check("churn on the status line outside the region is ignored",
      watch.changes(["reply line one", "reply line two", "tool: Bash", "",
                     "status: thinking"]), [])
check("and only genuinely new content is announced",
      watch.changes(["reply line two", "tool: Bash", "tool: Read", "",
                     "status: idle"]),
      [("content", ["tool: Read"])])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
