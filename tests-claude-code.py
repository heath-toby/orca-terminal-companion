#!/usr/bin/env python3
"""Not reading Claude Code's own interface as if it were output.

The strings here are measured from a live screen, not invented: three
samples four seconds apart gave the chrome, and the content lines come from
real builds, pings and file listings that passed through the same terminal.

The negative rows carry the weight. These patterns would eat legitimate
output elsewhere -- a line of prose reading "(see above)", a bare path, a
lone "$" at a shell prompt -- which is why the filter is inert until it has
actually seen Claude Code, and why that gate has rows of its own.

Usage: python3 tests-claude-code.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.claude_code import (
    DEFAULT_LINGER,
    ClaudeCodeFilter,
    is_chrome,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


MODE_LINE = "auto mode on (shift+tab to cycle)  ·  esc to interrupt"

# --- chrome, as measured from the screen -----------------------------------

CHROME = [
    MODE_LINE,
    "auto mode on (shift+tab to cycle)  ·  esc to interrupt · ↓ to manage",
    "/rc",
    "$",
    "Running…",
    "Running…  (8s)",
    "Hyperspacing…",
    "Cogitating…",
    "Polishing…",
    "(ctrl+b to run in background)",
    "(3s · timeout 1m)",
    "… +9 lines (ctrl+o to expand)",
    "… +1 line (4s · timeout 1m)",
    "Tip: Run claude --continue or claude --resume to resume a session",
]
for line in CHROME:
    check(f"chrome: {line[:44]!r}", is_chrome(line), True)

# Status rows. The hollow circle is U+25EF LARGE CIRCLE, which is what the
# screen actually contains -- U+25CB WHITE CIRCLE was the obvious wrong
# guess and matched nothing, so these rows carry the real code points.
check("a git-branch status row is chrome",
      is_chrome("\u25cf main"), True)
check("a running-task status row is chrome",
      is_chrome("\u25ef  code-review Reading command.py running"), True)
check("the wrong circle would not have matched the real screen",
      is_chrome("\u25cb something"), True)
check("a bullet in prose is not a status row, having no glyph lead",
      is_chrome("the \u25cf marks a branch"), False)

check("a spinner verb never seen before is still caught, by shape",
      is_chrome("Woolgathering…"), True)
check("and with three dots instead of an ellipsis",
      is_chrome("Ruminating..."), True)


# --- content, which must survive -------------------------------------------

CONTENT = [
    "make: Entering directory '/home/Toby/build'",
    "CC   src/main.c",
    "warning: unused variable in src/parse.c",
    "64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=12.3 ms",
    "[Toby@gpd]$ emerge --sync",
    "-rw-r--r-- 1 root root 26821 Nov 23 23:45 patch",
    "(see the note above for details)",
    "(a) the first option",
    "/usr/lib/python3.14/site-packages/orca",
    "def is_chrome(line: str) -> bool:",
    "2 packets transmitted, 2 received",
    "Running the tests now",
    "+12 -3",
    "Tips for the reader are in the manual",
]
for line in CONTENT:
    check(f"content: {line[:44]!r}", is_chrome(line), False)

check("a blank line is not chrome", is_chrome(""), False)
check("whitespace is not chrome", is_chrome("   "), False)


# --- the gate: inert until Claude Code is actually on screen ---------------
# Without this, a file containing "(see above)" or a script's "/usr" would
# be silently dropped anywhere in the terminal.

f = ClaudeCodeFilter()
check("inert before Claude Code is seen", f.active(0.0), False)
check("so chrome-shaped output is NOT dropped",
      f.should_drop("Running…", 0.0), False)

f.observe(MODE_LINE, 10.0)
check("the mode line wakes it", f.active(10.0), True)
check("and now chrome is dropped", f.should_drop("Running…", 10.0), True)
check("while content still is not",
      f.should_drop("CC src/main.c", 10.0), False)

check("it stays awake for the linger",
      f.active(10.0 + DEFAULT_LINGER - 1), True)
check("and sleeps again after it",
      f.active(10.0 + DEFAULT_LINGER + 1), False)
check("so leaving Claude Code stops the filtering",
      f.should_drop("Running…", 10.0 + DEFAULT_LINGER + 1), False)

f.observe(MODE_LINE, 10.0 + DEFAULT_LINGER - 1)
check("each sighting refreshes the linger",
      f.active(10.0 + DEFAULT_LINGER + 5), True)

check("a non-marker line does not wake it",
      (lambda g: (g.observe("ordinary output", 0.0), g.active(0.0))[1])(
          ClaudeCodeFilter()), False)
check("reset puts it back to sleep",
      (lambda g: (g.observe(MODE_LINE, 0.0), g.reset(), g.active(0.0))[2])(
          ClaudeCodeFilter()), False)
check("a short linger can be configured",
      (lambda g: (g.observe(MODE_LINE, 0.0), g.active(2.0))[1])(
          ClaudeCodeFilter(linger=1.0)), False)


# --- through the reader ----------------------------------------------------

from terminal_companion.monitor import ProgressMonitor  # noqa: E402
from terminal_companion.reader import Reader, ReaderSettings  # noqa: E402


def said(text, **settings):
    r = Reader(settings=ReaderSettings(**settings),
               monitor=ProgressMonitor(announce_interval=0.0))
    r.add(text)
    return [u.text for u in r.flush(0.0)]


SCREEN = (
    "claude: here is the answer\n"
    "make: Entering directory '/home/Toby/build'\n"
    "Running…  (8s)\n"
    "(ctrl+b to run in background)\n"
    "Hyperspacing…\n"
    + MODE_LINE + "\n"
    "/rc\n"
    "$\n"
)

# The marker sits near the bottom of the screen, so this also pins the
# ordering fix: chrome printed *above* the mode line used to leak, because
# the filter was still asleep when those lines were judged.
check("with the filter on, only the content is read",
      said(SCREEN),
      ["claude: here is the answer",
       "make: Entering directory '/home/Toby/build'"])
check("with the filter off, the chrome is read too",
      len(said(SCREEN, filter_claude_chrome=False)) > 2, True)
check("the filter is on by default",
      ReaderSettings().filter_claude_chrome, True)
check("outside Claude Code, chrome-shaped output survives",
      said("Running…\n(see above)\n"), ["Running…", "(see above)"])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
