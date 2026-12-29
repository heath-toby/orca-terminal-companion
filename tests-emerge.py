#!/usr/bin/env python3
"""Portage's jobs line, turned into events.

The readings are the ones a real terminal showed while Portage's own
``JobStatusDisplay`` drew them -- including the half-updated ones, which
are the reason the tracker is built the way it is.

Usage: python3 tests-emerge.py
"""

from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# The package __init__ imports Orca; register a bare package instead so
# the pure submodules import on their own.
_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "terminal_companion")]
sys.modules["terminal_companion"] = _package

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def report():
    width = max(len(r[0]) for r in rows)
    print()
    for name, want, got_, status in rows:
        print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
    print(f"\n{len(rows) - fails}/{len(rows)} rows green")
    sys.exit(1 if fails else 0)


from terminal_companion.emerge import (  # noqa: E402
    DONE, FAILED, STARTED, WAITING, EmergeTracker, Jobs, parse_jobs)

LINE = (">>> Jobs: 2 of 5 complete, 1 running, 1 failed, 3 merge wait"
        "          Load avg: 0.50, 0.54, 0.73")
check("every count is read", parse_jobs(LINE), Jobs(2, 5, 1, 1, 3))
check("absent counts are zero",
      parse_jobs("Jobs: 0 of 12 complete      Load avg: 1.0"), Jobs(0, 12))
check("running alone", parse_jobs("Jobs: 3 of 9 complete, 2 running"),
      Jobs(3, 9, 2))
check("merge wait without failures",
      parse_jobs("Jobs: 3 of 9 complete, 2 running, 1 merge wait"),
      Jobs(3, 9, 2, 0, 1))
check("a line about something else is not a jobs line",
      parse_jobs("3 of 9 tests complete"), None)
check("the fraction", Jobs(3, 12).fraction, 0.25)
check("a total of nought is not a division", Jobs(0, 0).fraction, 0.0)


def run(*readings):
    tracker = EmergeTracker()
    return [tracker.update(parse_jobs("Jobs: " + r)) for r in readings]


# As drawn on a real terminal. Portage redraws the moment "complete"
# changes and corrects "running" a moment later, so the fourth and sixth
# readings are states that never existed.
REAL = (
    "0 of 5 complete, 1 running",
    "0 of 5 complete, 2 running",
    "0 of 5 complete, 1 running, 1 merge wait",
    "1 of 5 complete, 1 running, 1 merge wait",   # half-updated
    "1 of 5 complete, 2 running",
    "2 of 5 complete, 2 running",                 # half-updated
    "2 of 5 complete, 1 running",
    "2 of 5 complete, 1 running, 1 failed",
    "5 of 5 complete, 1 failed",
)
out = run(*REAL)
check("the first job starting", out[0], ([STARTED], ""))
check("a second", out[1], ([STARTED], ""))
check("one built and waiting -- not a start", out[2], ([WAITING], ""))
check("a completion, and the job it made room for", out[3][0], [DONE, STARTED])
check("the correction that follows is not a second start", out[4], ([], ""))
check("a completion says so at a quarter", out[5],
      ([DONE, STARTED], "2 of 5 complete"))
check("a job ending with none to replace it is silent", out[6], ([], ""))
check("a failure is sounded and said", out[7], ([FAILED], "1 failed"))
check("several at once are capped, and the end is said",
      out[8], ([DONE, DONE, STARTED], "5 of 5 complete"))
check("starts never exceed the jobs there are",
      sum(events.count(STARTED) for events, _ in out), 5)

check("the same reading twice is no news",
      run("1 of 5 complete, 2 running", "1 of 5 complete, 2 running")[1],
      ([], ""))
check("a merge first seen under way is taken as it stands",
      run("40 of 300 complete, 3 running")[0], ([], ""))
check("and reports from there",
      run("40 of 300 complete, 3 running", "41 of 300 complete, 3 running")[1][0],
      [DONE, STARTED])
check("a new merge starts the count again",
      run("5 of 5 complete", "0 of 3 complete, 1 running")[1], ([STARTED], ""))

tracker = EmergeTracker()
tracker.update(Jobs(3, 5, 1))
tracker.reset()
check("reset forgets the merge", tracker.update(Jobs(0, 5, 1)), ([STARTED], ""))

report()
