#!/usr/bin/env python3
"""What a terminal emits, and what is worth speaking of it.

A terminal writes in whatever sized pieces the program chose, so these rows
feed the module the shapes real programs produce -- a progress bar redrawing
itself with carriage returns, a rule made of two hundred dashes, a build log
arriving one fragment at a time -- and check what comes out the other end.

Pure functions only: no Orca, no AT-SPI, no display.

Usage: python3 tests-output.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.output import (
    DEFAULT_MAX_CHARACTERS,
    apply_overwrites,
    collapse_repeats,
    is_speakable,
    strip_control,
    summarize,
    to_lines,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- control characters and escapes -----------------------------------------

check("plain text is untouched", strip_control("hello world"), "hello world")
check("a colour escape is removed",
      strip_control("\x1b[31mred\x1b[0m"), "red")
check("a cursor-position escape is removed",
      strip_control("\x1b[2;5Hhere"), "here")
check("a bare escape sequence is removed",
      strip_control("\x1bMhello"), "hello")
check("tabs, newlines and carriage returns survive stripping",
      strip_control("a\tb\nc\rd"), "a\tb\nc\rd")
check("a bell is removed", strip_control("done\x07"), "done")
check("a null byte is removed", strip_control("a\x00b"), "ab")


# --- overwrites: the progress-bar case --------------------------------------

check("a carriage return discards what it overwrote",
      apply_overwrites("50%\r75%"), "75%")
check("several carriage returns keep only the last write",
      apply_overwrites("10%\r20%\r30%\r40%"), "40%")
check("a backspace removes the character before it",
      apply_overwrites("abc\b"), "ab")
check("backspaces do not run off the start",
      apply_overwrites("\b\b\bx"), "x")
check("a line with neither is unchanged",
      apply_overwrites("ordinary line"), "ordinary line")
# The real shape: a bar redrawing itself, then finishing.
check("a redrawing bar reads as its final state",
      apply_overwrites("[##        ] 20%\r[#####     ] 50%\r[##########] 100%"),
      "[##########] 100%")


# --- repeated glyphs --------------------------------------------------------

check("a short run is left alone", collapse_repeats("abc--def"), "abc--def")
check("a long run becomes a count",
      collapse_repeats("a" + "-" * 10 + "b"), "a - 10 times b")
check("a full-width rule is collapsed",
      collapse_repeats("=" * 80), " = 80 times ")
check("spaces are never collapsed, they separate words",
      collapse_repeats("a" + " " * 10 + "b"), "a" + " " * 10 + "b")
check("braille blanks are not collapsed either",
      collapse_repeats("⠀" * 10), "⠀" * 10)
check("a threshold below 2 disables collapsing",
      collapse_repeats("-" * 10, 1), "-" * 10)
check("two different runs both collapse",
      collapse_repeats("#" * 6 + "." * 6), " # 6 times  . 6 times ")


# --- speakability -----------------------------------------------------------

check("a blank line is not speakable", is_speakable(""), False)
check("spaces alone are not speakable", is_speakable("     "), False)
check("a tab alone is not speakable", is_speakable("\t"), False)
check("braille blanks alone are not speakable",
      is_speakable("⠀⠀"), False)
check("text is speakable", is_speakable("  ok  "), True)


# --- lines ------------------------------------------------------------------

check("one line comes back as one line", to_lines("hello"), ["hello"])
check("a trailing newline makes no empty line",
      to_lines("hello\n"), ["hello"])
check("two lines come back as two",
      to_lines("one\ntwo"), ["one", "two"])
check("lines are stripped of surrounding space",
      to_lines("   padded   \n"), ["padded"])
check("a run of blank lines becomes a single break",
      to_lines("a\n\n\n\nb"), ["a", "", "b"])
check("leading blank lines are dropped",
      to_lines("\n\n\nreal"), ["real"])
check("trailing blank lines are dropped",
      to_lines("real\n\n\n"), ["real"])
check("a wholly blank insertion yields nothing",
      to_lines("\n\n   \n\t\n"), [])
check("escapes are gone by the time we have lines",
      to_lines("\x1b[32mgreen\x1b[0m\nplain"), ["green", "plain"])
check("a progress bar across lines keeps only final states",
      to_lines("step 1\n10%\r90%\nstep 2"), ["step 1", "90%", "step 2"])


# --- the flood guard --------------------------------------------------------

short = ["first line", "second line"]
check("a short burst is spoken in full",
      summarize(short, DEFAULT_MAX_CHARACTERS), short)

flood = [f"line number {i} of the build log" for i in range(200)]
got = summarize(flood, DEFAULT_MAX_CHARACTERS)
check("a flood is summarised rather than spoken",
      len(got), 2)
check("the summary keeps the first line",
      got[0], "line number 0 of the build log")
check("and says how many were not spoken",
      got[1], "and 199 more lines")
check("a single over-long line is truncated, not counted",
      summarize(["x" * 5000], 100), ["x" * 100])
check("an empty list summarises to nothing", summarize([], 100), [])
check("blank lines do not inflate the 'more lines' count",
      summarize(["head"] + [""] * 50 + ["t" * 2000], 100)[1],
      "and 1 more line")
check("and the plural is right above one",
      summarize(["head", "a" * 2000, "b" * 2000], 100)[1],
      "and 2 more lines")

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
