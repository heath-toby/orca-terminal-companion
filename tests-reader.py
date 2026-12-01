#!/usr/bin/env python3
"""What a terminal's new output ends up saying.

The reader is where progress bars, prompts and plain output meet, so these
rows are mostly about precedence and ordering: a bar's repaints must not be
read as text, a "finished" must land after the output it followed and not
before, and a terminal that starts shouting must be silenceable at once.

Clock and speech are injected, so nothing here sleeps or speaks.

Usage: python3 tests-reader.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.monitor import ProgressMonitor
from terminal_companion.reader import Reader, ReaderSettings

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def reader(**kw):
    """A reader with prompt throttling out of the way for clarity."""
    return Reader(
        settings=ReaderSettings(**kw),
        monitor=ProgressMonitor(announce_interval=0.0, announce_delta=1.0),
    )


def run(r, chunks):
    """Feed (text, time) chunks, flushing after each; return all said."""
    said = []
    for text, when in chunks:
        r.add(text)
        said.extend(r.flush(when))
    return said


# --- plain autoread ---------------------------------------------------------

check("a line of output is read",
      run(reader(), [("hello\n", 0.0)]), ["hello"])
check("fragments of one line are joined before speaking",
      run(reader(), [("hel", 0.0)]) + run(reader(), [("hello world\n", 0.0)]),
      ["hel", "hello world"])
check("several lines are read in order",
      run(reader(), [("one\ntwo\nthree\n", 0.0)]), ["one", "two", "three"])
check("blank output says nothing",
      run(reader(), [("\n\n  \n", 0.0)]), [])
check("autoread off says nothing",
      run(reader(autoread=False), [("hello\n", 0.0)]), [])
check("escape sequences never reach speech",
      run(reader(), [("\x1b[32mgreen\x1b[0m\n", 0.0)]), ["green"])
check("a long rule is collapsed",
      run(reader(), [("-" * 20 + "\n", 0.0)]), ["- 20 times"])
check("but a progress-shaped line is never mangled by collapsing",
      run(reader(), [("[##--------] 20%\n", 0.0)]), ["[##--------] 20%"])
check("collapsing can be switched off",
      run(reader(collapse_repeats=False), [("-" * 20 + "\n", 0.0)]),
      ["-" * 20])
check("a flood is summarised",
      len(run(reader(max_characters=60),
              [("".join(f"line {i}\n" for i in range(50)), 0.0)])), 2)


# --- progress bars ----------------------------------------------------------

bar = reader()
check("a bar's first sighting is read as text, since it may not be a bar",
      run(bar, [("[##--------] 20%\n", 0.0)]), ["[##--------] 20%"])
check("once it redraws, the value is announced instead of the line",
      run(bar, [("[####------] 40%\n", 1.0)]), ["40 percent"])
check("and further repaints are not read as text at all",
      run(bar, [("[#####-----] 50%\n", 1.2)]), ["50 percent"])
check("a repaint throttled away is still not read as text",
      run(Reader(settings=ReaderSettings(),
                 monitor=ProgressMonitor(announce_interval=999.0)),
          [("[##--------] 20%\n", 0.0), ("[###-------] 30%\n", 1.0),
           ("[####------] 40%\n", 1.1)])[:1],
      ["[##--------] 20%"])
check("progress speech can be switched off while autoread stays on",
      run(reader(speak_progress=False),
          [("20%\n", 0.0), ("40%\n", 1.0)]), ["20%"])


# --- a command finishing ----------------------------------------------------

check("a prompt after output announces the command that finished",
      run(reader(), [("[Toby@gpd]$ make\n", 0.0), ("compiling\n", 0.1),
                     ("[Toby@gpd]$\n", 0.2)]),
      ["compiling", "make finished"])
check("an idle prompt announces nothing",
      run(reader(), [("[Toby@gpd]$\n", 0.0)]), [])
check("the announcement can be switched off",
      run(reader(announce_finished=False),
          [("[Toby@gpd]$ make\n", 0.0), ("out\n", 0.1),
           ("[Toby@gpd]$\n", 0.2)]),
      ["out"])
check("a finish with no known command still says something",
      run(reader(), [("some output\n", 0.0), ("[Toby@gpd]$\n", 0.1)]),
      ["some output", "finished"])
check("ordering holds when output and a finish arrive in one flush",
      run(reader(), [("[Toby@gpd]$ make\n", 0.0),
                     ("warning: foo\nerror: bar\n[Toby@gpd]$\n", 0.1)]),
      ["warning: foo", "error: bar", "make finished"])
check("a prompt line itself is never read aloud as text",
      run(reader(), [("[Toby@gpd]$ ls -la\n", 0.0)]), [])
check("a Python comment does not announce a finish",
      run(reader(), [("out\n", 0.0), ("# Copyright 2026\n", 0.1)]),
      ["out", "# Copyright 2026"])


# --- the quiet key ----------------------------------------------------------

q = reader()
q.arm_quiet()
check("armed, output says nothing", run(q, [("noisy\n", 0.0)]), [])
check("and it reports as quiet", q.quiet, True)
check("what arrived while quiet is dropped, not saved up",
      (q.disarm_quiet(), run(q, [("after\n", 1.0)]))[1], ["after"])
check("disarming twice reports that it was not armed",
      q.disarm_quiet(), False)

q2 = reader()
q2.add("buffered but not yet spoken\n")
q2.arm_quiet()
check("arming drops what was already buffered", q2.flush(1.0), [])


# --- housekeeping -----------------------------------------------------------

r = reader()
r.add("thrown away\n")
r.discard()
check("discard drops the buffer", r.flush(0.0), [])

r2 = reader()
run(r2, [("20%\n", 0.0), ("40%\n", 1.0)])
r2.reset()
check("a reset forgets the confirmed bar, so it reads as text again",
      run(r2, [("60%\n", 2.0)]), ["60%"])
check("an empty flush is empty", reader().flush(0.0), [])
check("adding empty text changes nothing",
      (lambda r: (r.add(""), r.flush(0.0))[1])(reader()), [])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
