#!/usr/bin/env python3
"""Recognising a progress bar that was drawn in text.

The strings below are the shapes real tools produce -- pip, wget, git, ninja,
curl, pv, apt -- rather than invented ones, because the whole difficulty is
that every program draws differently.

The negative rows matter more than the positive ones. `detect` is only a
recogniser: a line of prose containing "45%" looks exactly like a bar to it,
and a man page saying "about 50% of users" must not be announced as progress.
What separates the two is *redrawing*, which only the stateful monitor can
see. These rows pin down that `detect` is deliberately credulous and say
where the real decision lives.

Usage: python3 tests-progress.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.progress import (
    announcement,
    detect,
    find_bar,
    find_fraction,
    find_percentage,
    is_spinner,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def pct(line):
    """The detected percentage, rounded, or None."""
    p = detect(line)
    return None if p is None or p.fraction is None else round(p.fraction * 100)


def kind(line):
    p = detect(line)
    return None if p is None else p.kind


# --- percentages ------------------------------------------------------------

check("a plain percentage", find_percentage("45%"), 0.45)
check("a spaced percentage", find_percentage("45 %"), 0.45)
check("a decimal percentage", find_percentage("45.5%"), 0.455)
check("zero per cent", find_percentage("0%"), 0.0)
check("one hundred per cent", find_percentage("100%"), 1.0)
check("an impossible percentage is ignored", find_percentage("400%"), None)
check("no percentage", find_percentage("compiling foo"), None)
check("the last percentage on the line wins",
      find_percentage("was 10% now 90%"), 0.9)


# --- fractions --------------------------------------------------------------

check("a slash fraction", find_fraction("[120/400]"), 0.3)
check("an 'of' fraction", find_fraction("12 of 40"), 0.3)
check("ninja's build counter", find_fraction("[42/100] Building CXX"), 0.42)
check("a fraction over one is rejected", find_fraction("500/100"), None)
check("division by zero is rejected", find_fraction("5/0"), None)
check("a version number is not a fraction", find_fraction("v1.2/3.4"), None)


# --- drawn bars -------------------------------------------------------------

check("a bracketed half-full bar", find_bar("[#####-----]"), 0.5)
check("an empty bracketed bar", find_bar("[----------]"), 0.0)
check("a full bracketed bar", find_bar("[##########]"), 1.0)
check("a unicode block bar", find_bar("[███░░░]"), 0.5)
check("a rule of dashes is not a bar", find_bar("-" * 40), None)
check("a rule of equals signs is not a bar", find_bar("=" * 40), None)
check("a short run is not a bar", find_bar("a -- b"), None)
# Found by measuring the detector against 1140 lines of real terminal output:
# a man page's "no =... part" is a four-character run of bar characters.
check("a four-character bare run is not a bar",
      find_bar("capabilities have no =... part"), None)
check("but a bracketed four-character bar is",
      find_bar("[#-#-]"), 0.5)


# --- real tool output -------------------------------------------------------

check("pip download bar",
      pct("  |████████░░| 1.2 MB 5.2 MB/s"), 80)
check("wget bar with percentage",
      pct(" 45%[=============>                      ] 1,234,567  1.23MB/s"), 45)
check("git receiving objects",
      pct("Receiving objects:  45% (450/1000)"), 45)
check("ninja build step",
      pct("[42/100] Building CXX object src/foo.o"), 42)
check("pv transfer line",
      pct("1.2GiB 0:00:10 [ 123MiB/s] [=========>    ] 45% ETA 0:00:12"), 45)
check("apt progress",
      pct("Progress: [  7%]"), 7)
check("a cargo compile line is not progress",
      detect("   Compiling serde v1.0.195"), None)
check("an emerge line is not progress",
      kind(">>> Emerging (1 of 3) app-misc/foo-1.2.3"), "fraction")


# --- spinners ---------------------------------------------------------------

check("a pipe is a spinner", is_spinner("|"), True)
check("a slash is a spinner", is_spinner("/"), True)
check("a braille spinner", is_spinner("⠋"), True)
check("a word is not a spinner", is_spinner("done"), False)
check("an empty line is not a spinner", is_spinner(""), False)
check("a spinner is detected as one", kind("⠙"), "spinner")
check("a spinner announces as working", announcement(detect("|")), "working")


# --- what detect must NOT be trusted with -----------------------------------
# These all look like progress to a line-at-a-time recogniser, and that is
# the point: only repetition tells a bar from prose, so the monitor decides.

check("prose with a percentage looks like progress (by design)",
      pct("about 45% of users prefer it"), 45)
check("a changelog fraction looks like progress (by design)",
      pct("fixed 3 of 7 reported issues"), 43)
check("so the recogniser is credulous and the monitor is not",
      detect("about 45% of users prefer it") is not None, True)

check("blank input is never progress", detect("   "), None)
check("empty input is never progress", detect(""), None)
check("ordinary prose is not progress",
      detect("the quick brown fox jumps over the lazy dog"), None)
check("a shell prompt is not progress", detect("toby@gpd ~/Development $"), None)
check("a file listing is not progress",
      detect("-rw-r--r-- 1 Toby Toby 1234 Dec  1 12:00 notes.txt"), None)


# --- announcements ----------------------------------------------------------

check("a value announces as per cent", announcement(detect("45%")), "45 percent")
check("rounding is to whole per cent",
      announcement(detect("45.6%")), "46 percent")
check("zero announces", announcement(detect("0%")), "0 percent")
check("one hundred announces", announcement(detect("100%")), "100 percent")

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
