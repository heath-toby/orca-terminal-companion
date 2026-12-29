#!/usr/bin/env python3
"""Telling a real progress bar from a table of percentages.

The recogniser in progress.py flags 19 lines in 1140 lines of real terminal
output, and every one is a df or ps column. These rows check that the monitor
turns that into zero, by requiring a *redraw*: the same line shape arriving
again with a different value.

The clock is a plain number passed in, so nothing here sleeps.

Usage: python3 tests-monitor.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.monitor import ProgressMonitor, shape_of

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- shapes -----------------------------------------------------------------

check("two readings of one bar share a shape",
      shape_of("Progress: [ 45%]") == shape_of("Progress: [ 46%]"), True)
check("a full bar and an empty one share a shape",
      shape_of("[####------] 40%") == shape_of("[########--] 80%"), True)
check("two df rows for different mounts do not share a shape",
      shape_of("/dev/mapper/root 605G 374G 228G 63% /")
      == shape_of("tmpfs 14G 8.0K 14G 1% /dev/shm"), False)
check("digits are blanked", shape_of("45%"), "#%")


# --- the redraw requirement -------------------------------------------------

def feed(lines, **kw):
    """Feed (line, time) pairs; return the announcements made."""
    m = ProgressMonitor(**kw)
    out = []
    for line, when in lines:
        got = m.feed(line, when)
        if got is not None:
            out.append(got)
    return out


check("one sighting of a percentage says nothing",
      feed([("45%", 0.0)]), [])
check("a redraw with a new value announces",
      feed([("45%", 0.0), ("60%", 1.0)], announce_delta=1.0), ["60 percent"])
check("a redraw with the same value says nothing",
      feed([("45%", 0.0), ("45%", 1.0)]), [])
check("a redraw after too long says nothing",
      feed([("45%", 0.0), ("60%", 99.0)]), [])
check("a bar climbing announces as it goes",
      feed([(f"[{'#'*i}{'-'*(10-i)}] {i*10}%", float(i))
            for i in range(1, 11)], announce_interval=0.0, announce_delta=1.0),
      [f"{i*10} percent" for i in range(2, 11)])


# --- the cases that used to be false positives ------------------------------

DF = [
    ("/dev/mapper/root                605G  374G  228G  63% /", 0.0),
    ("devtmpfs                        4.0M     0  4.0M   0% /dev", 0.1),
    ("tmpfs                            14G  8.0K   14G   1% /dev/shm", 0.2),
    ("efivarfs                       128K   46K   78K  38% /sys/firmware/efi", 0.3),
    ("tmpfs                           5.4G  2.9M  5.4G   1% /run", 0.4),
    ("/dev/mapper/root                605G  374G  228G  63% /home", 0.5),
]
check("a df table announces nothing at all",
      feed(DF, announce_interval=0.0, announce_delta=0.0), [])

PS = [
    ("root           1  0.0  0.0 168352 13608 ?  Ss   09:14   0:02 /sbin/init", 0.0),
    ("root           2  0.0  0.0      0     0 ?  S    09:14   0:00 [kthreadd]", 0.1),
    ("Toby        1954  1.2  0.9 998877 77777 ?  Sl   09:15   0:31 orca", 0.2),
]
check("a ps listing announces nothing",
      feed(PS, announce_interval=0.0, announce_delta=0.0), [])

check("prose with a percentage, said once, announces nothing",
      feed([("about 45% of users prefer it", 0.0)]), [])
check("the same prose line twice announces nothing (value unchanged)",
      feed([("about 45% of users prefer it", 0.0),
            ("about 45% of users prefer it", 0.5)]), [])


# --- throttling -------------------------------------------------------------

climb = [("10%", 0.0), ("20%", 0.1), ("30%", 0.2), ("40%", 0.3), ("50%", 0.4)]
check("announcements are throttled by time",
      len(feed(climb, announce_interval=10.0, announce_delta=0.0)), 1)
check("a small move is not worth interrupting for",
      feed([("50%", 0.0), ("51%", 1.0), ("52%", 2.0)],
           announce_interval=0.0, announce_delta=5.0),
      ["51 percent"])
check("but reaching the end always announces",
      feed([("50%", 0.0), ("99%", 1.0), ("100%", 2.0)],
           announce_interval=0.0, announce_delta=90.0),
      ["99 percent", "100 percent"])


# --- keeping autoread quiet about a confirmed bar ---------------------------

m = ProgressMonitor(announce_interval=0.0, announce_delta=0.0)
check("an unconfirmed line is not yet a progress line",
      m.is_progress_line("45%"), False)
m.feed("45%", 0.0)
check("still not, after one sighting", m.is_progress_line("45%"), False)
m.feed("60%", 1.0)
check("once redrawn, its shape is known to be a bar",
      m.is_progress_line("72%"), True)
check("an unrelated line is not that bar",
      m.is_progress_line("compiling foo.c"), False)
m.reset()
check("a reset forgets the bar", m.is_progress_line("72%"), False)


# --- two bars at once -------------------------------------------------------
# A real screen often has two things that look like progress: the build's bar
# and the terminal application's own elapsed-time counter. With a single
# last-seen slot they overwrite each other, neither sees its own redraw, and
# the announcements interleave in the wrong order. Replaying a real build
# inside a full-screen program produced "45 percent, 20 percent, 45 percent".

def interleaved():
    m = ProgressMonitor(announce_interval=0.0, announce_delta=1.0)
    out = []
    # Two shapes that are both really detected: a drawn bar, and a
    # percentage with its own distinct prefix. ("3s of 60s" is NOT
    # progress -- the "s" breaks the fraction pattern -- which is how the
    # first version of this row came to expect an announcement that could
    # never happen.)
    for line, when in [
        ("[##        ] 20%", 0.0),
        ("downloading 5%", 0.1),
        ("[####      ] 40%", 0.2),
        ("downloading 30%", 0.3),
        ("[######    ] 60%", 0.4),
    ]:
        got = m.feed(line, when)
        if got is not None:
            out.append(got)
    return out


check("two interleaved bars each advance in their own order",
      interleaved(), ["40 percent", "30 percent", "60 percent"])

m = ProgressMonitor(announce_interval=0.0, announce_delta=1.0)
m.feed("[##        ] 20%", 0.0)
m.feed("[####      ] 40%", 0.1)
check("the build bar is recognised as a bar",
      m.is_progress_line("[#####     ] 50%"), True)
check("an unrelated shape is not that bar",
      m.is_progress_line("compiling foo.c"), False)

flood = ProgressMonitor(announce_interval=0.0, announce_delta=0.0)
for i in range(200):
    flood.feed(f"item {i} is 50% done and unique {i}", float(i))
check("tracking does not grow without bound",
      len(flood._seen) <= 16, True)


# --- spinners ---------------------------------------------------------------

check("a spinner cycling announces that work is happening",
      feed([("|", 0.0), ("/", 0.5)], announce_interval=0.0), ["working"])
check("a spinner that has not moved says nothing",
      feed([("|", 0.0), ("|", 0.5)], announce_interval=0.0), [])


# --- 1.8.0: readings, tones, quarters and step counters ---------------------

from terminal_companion.monitor import progress_shape  # noqa: E402

check("a full bar shares its shape with a part-filled one -- the frame that "
      "says a bar finished used to be the one never recognised",
      shape_of("[#######   ] 70%") == shape_of("[##########] 100%"), True)
check("and with an empty one",
      shape_of("[          ] 0%") == shape_of("[#####     ] 50%"), True)
check("ninja steps share a shape whatever file they name",
      progress_shape("[25/109] Compiling foo.c")
      == progress_shape("[26/109] Linking bar"), True)
check("but not with a different total",
      progress_shape("[25/109] Compiling foo.c")
      == progress_shape("[25/200] Compiling foo.c"), False)
check("CMake's percentage steps share a shape",
      progress_shape("[ 25%] Building C object a.o")
      == progress_shape("[ 26%] Linking C executable b"), True)
check("a counter mid-line is not a step counter",
      progress_shape("see [25/109] above") == progress_shape("[26/109] x"), False)


def readings(lines, **kw):
    m = ProgressMonitor(**kw)
    return [m.feed_reading(line, when) for line, when in lines]


BAR = [(f"[{'#' * (p // 10):<10}] {p}%", index * 0.3)
       for index, p in enumerate((10, 25, 40, 55, 70, 100))]
got = readings(BAR)  # the default two seconds between spoken figures
check("the first sighting says nothing", got[0], None)
check("every later step of a bar is a reading, for its note",
      [r is not None for r in got[1:]], [True] * 5)
check("but only the first is due to be spoken, inside two seconds",
      [r.due for r in got[1:]], [True, False, False, False, False])
check("the first reading and each quarter are milestones",
      [r.milestone for r in got[1:]], [True, False, True, False, True])
check("the plain feed still speaks only what is due",
      feed(BAR), ["25 percent"])
check("frames faster than a note can follow are thinned",
      [r is not None for r in readings(
          [("10%", 0.0), ("11%", 0.05), ("12%", 0.1), ("13%", 0.4)])],
      [False, True, False, True])
check("the end always sounds, however soon after the last note",
      readings([("98%", 0.0), ("99%", 0.05), ("100%", 0.1)])[2] is not None, True)
check("a bar that starts again counts its quarters afresh",
      [r.milestone for r in readings(
          [("10%", 0.0), ("80%", 0.5), ("5%", 1.0), ("30%", 1.5)])[1:]],
      [True, False, True])
steps = readings([(f"[{n}/12] Compiling thing{n}.cpp", n * 0.3)
                  for n in range(1, 8)])
check("build steps become readings from the second line on",
      [r is not None for r in steps], [False] + [True] * 6)
check("a spinner has no fraction and is always a milestone",
      [(r.fraction, r.milestone) for r in readings(
          [("|", 0.0), ("/", 0.5)], announce_interval=0.0) if r], [(None, True)])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
