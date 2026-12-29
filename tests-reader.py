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
from terminal_companion.reader import (
    KIND_FINISHED,
    KIND_OUTPUT,
    KIND_PROGRESS,
    SPEECH_BATCH,
    SPEECH_LINE,
    SPEECH_QUEUE,
    Reader,
    ReaderSettings,
    should_interrupt,
)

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
    """Feed (text, time) chunks, flushing after each; return the texts said.

    flush() returns Utterance objects carrying a kind; most rows care only
    about the words, so this unwraps them. The rows that care about kinds
    use run_kinds instead.
    """
    return [u.text for u in run_full(r, chunks)]


def run_full(r, chunks):
    """As run, but keeping the Utterance objects."""
    said = []
    for text, when in chunks:
        r.add(text)
        said.extend(r.flush(when))
    return said


def run_kinds(r, chunks):
    """The (text, kind) pairs said."""
    return [(u.text, u.kind) for u in run_full(r, chunks)]


# --- plain autoread ---------------------------------------------------------

check("a line of output is read",
      run(reader(), [("hello\n", 0.0)]), ["hello"])
# A flush fires on a timer, so it routinely lands mid-line. Replaying real
# captured output through the first version produced "###### ] 55%" and
# "... +4 lines (5" -- both halves of lines whose remainder arrived in the
# next insertion. An unterminated line is therefore held back.
check("an unterminated fragment is held back, not spoken",
      run(reader(), [("hel", 0.0)]), [])
check("and is spoken once the rest of the line arrives",
      run(reader(), [("hel", 0.0), ("lo world\n", 0.1)]), ["hello world"])
check("complete lines are spoken while a fragment waits",
      run(reader(), [("one\ntwo\nthr", 0.0)]), ["one", "two"])
check("the fragment then joins what follows it",
      run(reader(), [("one\ntwo\nthr", 0.0), ("ee\n", 0.1)]),
      ["one", "two", "three"])
check("a fragment that never completes is spoken after the grace period",
      run(reader(partial_grace=1.0), [("prompt-with-no-newline", 0.0),
                                      ("", 2.0)]),
      ["prompt-with-no-newline"])
check("and is not spoken before the grace period is up",
      run(reader(partial_grace=5.0), [("waiting", 0.0), ("", 1.0)]), [])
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

# finished_after=0.0 in these rows: they test the announcement itself, and
# the default two-second floor would (correctly) suppress a command that
# finishes in 0.2s of test time.
check("a prompt after output announces the command that finished",
      run(reader(finished_after=0.0),
          [("[Toby@gpd]$ make\n", 0.0), ("compiling\n", 0.1),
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
      run(reader(finished_after=0.0),
          [("[Toby@gpd]$ make\n", 0.0),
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


# --- repaint suppression ----------------------------------------------------
# Measured, not supposed. Registering an AT-SPI listener on a live terminal
# and classifying every insertion showed all of them as UNKNOWN -- including
# ones whose text had already been sent moments earlier, because VTE re-emits
# a screenful when the terminal scrolls. Orca's reason cannot tell those from
# new output, so identical text arriving again within a short window is the
# only signal there is.

check("the same line arriving again at once is not read twice",
      run(reader(), [("hello\n", 0.0), ("hello\n", 0.2)]), ["hello"])
check("a screenful re-sent on scroll is not read twice",
      run(reader(), [("one\ntwo\nthree\n", 0.0), ("two\nthree\nfour\n", 0.3)]),
      ["one", "two", "three", "four"])
check("the same line again after the window IS read, output can repeat",
      run(reader(repeat_window=1.0),
          [("tick\n", 0.0), ("tick\n", 5.0)]), ["tick", "tick"])
check("suppression can be switched off entirely",
      run(reader(repeat_window=0.0), [("hello\n", 0.0), ("hello\n", 0.1)]),
      ["hello", "hello"])
check("two different lines are both read",
      run(reader(), [("alpha\n", 0.0), ("beta\n", 0.1)]), ["alpha", "beta"])
check("duplicates within one flush are collapsed too",
      run(reader(), [("same\nsame\nsame\n", 0.0)]), ["same"])
check("a reset clears the memory of what was read",
      (lambda r: (run(r, [("x\n", 0.0)]), r.reset(),
                  run(r, [("x\n", 0.1)]))[-1])(reader()), ["x"])
check("a prompt repeating does not trip the suppression into silence",
      run(reader(finished_after=0.0),
          [("[Toby@gpd]$ make\n", 0.0), ("out\n", 0.1),
           ("[Toby@gpd]$\n", 0.2), ("[Toby@gpd]$ make\n", 0.3),
           ("out\n", 0.4), ("[Toby@gpd]$\n", 0.5)]),
      ["out", "make finished", "make finished"])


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

# --- how new output meets speech already in progress -----------------------
# Orca's speak_message queues, so by default a fast terminal has the reader
# hearing the past rather than the present. These three modes choose.

check("queueing never interrupts",
      [should_interrupt(SPEECH_QUEUE, i) for i in range(3)],
      [False, False, False])
check("batch interrupts once, at the start of the burst",
      [should_interrupt(SPEECH_BATCH, i) for i in range(3)],
      [True, False, False])
check("line interrupts before every message",
      [should_interrupt(SPEECH_LINE, i) for i in range(3)],
      [True, True, True])
check("an unknown mode is treated as queueing, not as a crash",
      should_interrupt("nonsense", 0), False)
check("the default mode is queueing",
      ReaderSettings().speech_mode, SPEECH_QUEUE)

# --- kinds, and why an announcement must not interrupt --------------------
# Toby's report: with speech_mode batch, "Finished" arrived in a later flush
# than ping's output and cut that output off mid-read. An announcement is a
# remark *about* output; letting it interrupt silences what it refers to.

check("output is marked as output",
      run_kinds(reader(), [("hello\n", 0.0)]), [("hello", KIND_OUTPUT)])

prog = reader()
run(prog, [("20%\n", 0.0)])
check("a progress announcement is marked as progress",
      run_kinds(prog, [("60%\n", 1.0)]), [("60 percent", KIND_PROGRESS)])

check("a finish is marked as finished",
      [k for _t, k in run_kinds(reader(finished_after=0.0),
          [("[Toby@gpd]$ make\n", 0.0), ("out\n", 0.1),
           ("[Toby@gpd]$\n", 0.2)])],
      [KIND_OUTPUT, KIND_FINISHED])

check("output may interrupt in batch mode",
      should_interrupt(SPEECH_BATCH, 0, KIND_OUTPUT), True)
check("a finish may NOT interrupt, whatever the mode",
      [should_interrupt(m, 0, KIND_FINISHED)
       for m in (SPEECH_QUEUE, SPEECH_BATCH, SPEECH_LINE)],
      [False, False, False])
check("nor may a progress reading",
      [should_interrupt(m, 0, KIND_PROGRESS)
       for m in (SPEECH_QUEUE, SPEECH_BATCH, SPEECH_LINE)],
      [False, False, False])
check("line mode still interrupts for every output line",
      [should_interrupt(SPEECH_LINE, i, KIND_OUTPUT) for i in range(3)],
      [True, True, True])


# --- the duration floor ----------------------------------------------------
# "Finished" after every `ls` is noise. The point of it is the command you
# walked away from.

def finish(floor, started, ended):
    """Run a command between two times; return what was said."""
    r = reader(finished_after=floor)
    return run(r, [("[Toby@gpd]$ make\n", started),
                   ("out\n", started + 0.01),
                   ("[Toby@gpd]$\n", ended)])


check("a quick command is not announced",
      finish(2.0, 0.0, 0.3), ["out"])
check("a slow command is announced",
      finish(2.0, 0.0, 9.0), ["out", "make finished"])
check("a floor of zero announces everything",
      finish(0.0, 0.0, 0.1), ["out", "make finished"])
check("the default floor is two seconds",
      ReaderSettings().finished_after, 2.0)
check("a finish that could not be timed is still announced",
      run(reader(finished_after=5.0),
          [("out\n", 0.0), ("[Toby@gpd]$\n", 0.1)]),
      ["out", "finished"])
check("announce_finished off beats any floor",
      finish(0.0, 0.0, 9.0)[:1]
      + run(reader(announce_finished=False, finished_after=0.0),
            [("[Toby@gpd]$ make\n", 0.0), ("out\n", 0.1),
             ("[Toby@gpd]$\n", 9.0)]),
      ["out", "out"])


# --- 1.8.0: lines redrawn in place ------------------------------------------

from terminal_companion.reader import (  # noqa: E402
    KIND_FLOOD, PROGRESS_BEEP, PROGRESS_BOTH, PROGRESS_SPEAK)


def redraws(r, lines):
    """Feed (line, time) through redraw; return (taken, [(text, sound)])."""
    out = []
    for line, when in lines:
        taken, said = r.redraw(line, when)
        out.append((taken, [(u.text, u.sound) for u in said]))
    return out


# What a real terminal shows as a bar advances. The *insertions* for these
# were "#        ] 25", "##      ] 40" ... "###] 10": fragments with no
# percent sign, and the last not even the right number.
BAR = ["[#         ] 10%", "[##        ] 25%", "[####      ] 40%",
       "[#####     ] 55%", "[#######   ] 70%", "[##########] 100%"]

r = Reader(settings=ReaderSettings())
got = redraws(r, [(line, i * 0.3) for i, line in enumerate(BAR)])
check("the first sighting of a bar is not taken -- it may be a table row",
      got[0], (False, []))
check("each redraw after it is taken, with a note at its height",
      [(taken, said[0][1]) for taken, said in got[1:]],
      [(True, ("progress", f)) for f in (0.25, 0.4, 0.55, 0.7, 1.0)])
check("and the figure is spoken at the first reading and each quarter",
      [said[0][0] for _taken, said in got[1:]],
      ["25 percent", "", "55 percent", "", "100 percent"])

r = Reader(settings=ReaderSettings(progress_mode=PROGRESS_SPEAK))
got = redraws(r, [(line, i * 0.3) for i, line in enumerate(BAR)])
check("speak mode: taken all the same, no note, the figure when due",
      [(taken, said) for taken, said in got[1:]],
      [(True, [("25 percent", None)])] + [(True, [])] * 4)

r = Reader(settings=ReaderSettings(progress_mode=PROGRESS_BOTH),
           monitor=ProgressMonitor(announce_interval=0.0, announce_delta=1.0))
got = redraws(r, [(line, i * 0.3) for i, line in enumerate(BAR)])
check("both: a note and the figure every time",
      [said[0] for _taken, said in got[1:]],
      [(f"{p} percent", ("progress", p / 100)) for p in (25, 40, 55, 70, 100)])

r = Reader(settings=ReaderSettings(speak_progress=False))
got = redraws(r, [(line, i * 0.3) for i, line in enumerate(BAR)])
check("with progress off a confirmed bar is still taken, and silent",
      got[1:], [(True, [])] * 5)

r = Reader(settings=ReaderSettings())
check("ordinary text is not taken", r.redraw("hello world", 0.0), (False, []))
check("nor an empty line", r.redraw("   \n", 0.0), (False, []))
check("nor the prompt line, whatever is on it",
      [r.redraw(f"[Toby@gpd]$ tar czf {p}%.tgz", p * 0.1)[0] for p in (10, 20)],
      [False, False])
r.arm_quiet()
check("nor anything while quiet", r.redraw(BAR[1], 0.0), (False, []))

r = Reader(settings=ReaderSettings())
check("nothing is claimed for Orca before a bar is confirmed",
      r.claims(BAR[1]), False)
redraws(r, [(BAR[0], 0.0), (BAR[1], 0.3)])
check("a confirmed bar is", r.claims(BAR[2]), True)
before = r.monitor._seen.copy()
r.claims(BAR[3])
check("and asking changes nothing", r.monitor._seen, before)
check("the jobs line is claimed on sight",
      r.claims("Jobs: 1 of 5 complete, 2 running"), True)
check("but not with emerge sounds off",
      Reader(settings=ReaderSettings(emerge_sounds=False)).claims(
          "Jobs: 1 of 5 complete, 2 running"), False)

# A finish must still be announced when all a command did was redraw a bar.
r = Reader(settings=ReaderSettings(finished_after=0))
run(r, [("[Toby@gpd]$ wget x\n", 0.0)])
redraws(r, [(BAR[0], 1.0), (BAR[1], 2.0)])
check("a command whose only output was a bar still finishes",
      run(r, [("[Toby@gpd]$ \n", 3.0)]), ["wget x finished"])

# --- Portage's jobs line -----------------------------------------------------

r = Reader(settings=ReaderSettings())
got = redraws(r, [(">>> Jobs: 0 of 4 complete, 1 running      Load avg: 0.5", 0.0),
                  (">>> Jobs: 1 of 4 complete, 1 running      Load avg: 0.5", 2.0),
                  (">>> Jobs: 1 of 4 complete, 1 running, 1 failed  Load avg", 4.0)])
check("a job starting is a sound and no words",
      got[0], (True, [("", ("started",))]))
check("a completion is a bell at the merge's height, a start, and a count "
      "at the quarter",
      got[1], (True, [("", ("done", 0.25)), ("", ("started",)),
                      ("1 of 4 complete", None)]))
check("a failure is a buzz and is said -- with the start of the job that "
      "took its place, since one is still running",
      got[2], (True, [("", ("failed",)), ("", ("started",)),
                      ("1 failed", None)]))
r = Reader(settings=ReaderSettings())
check("the jobs line scrolling past as output is sounded, not read",
      [(u.text, u.sound) for u in run_full(
          r, [(">>> Jobs: 0 of 4 complete, 1 running   Load avg: 0.5\n", 0.0)])],
      [("", ("started",))])
r = Reader(settings=ReaderSettings(emerge_sounds=False))
check("with emerge sounds off it is left to the ordinary progress path",
      r.redraw("Jobs: 0 of 4 complete, 1 running", 0.0), (False, []))

# --- lines printed before the screen has begun to scroll ---------------------

# A terminal that is not yet full holds its empty rows already, so each
# line arrives without a newline, one offset on from the end of the last.
r = Reader(settings=ReaderSettings())
r.add("first line", 0)
r.add("second line", 11)
r.add("third line", 23)
r.add("\n", 33)
check("lines arriving row by row are each a whole line, not a dropped "
      "fragment", [u.text for u in r.flush(0.0)],
      ["first line", "second line", "third line"])
r = Reader(settings=ReaderSettings())
r.add("status: idle", 0)
r.add("somewhere else entirely\n", 400)
check("a fragment followed by a write elsewhere is still dropped",
      [u.text for u in r.flush(0.0)], ["somewhere else entirely"])

# --- the heartbeat -----------------------------------------------------------


def build(r, count, start=0.0, step=0.1, prefix="gcc -c file"):
    """Feed `count` lines, one flush each; return what was said and sounded."""
    said = []
    for n in range(count):
        r.add(f"{prefix}{n}.c\n")
        said.extend(r.flush(start + n * step))
    return said


r = Reader(settings=ReaderSettings(finished_after=0))
run(r, [("[Toby@gpd]$ make\n", 0.0)])
said = build(r, 100, start=0.1)
spoken = [u.text for u in said if u.text]
check("a build is read for its first three seconds",
      (spoken[0], spoken[-1]), ("gcc -c file0.c", "gcc -c file29.c"))
check("and then gives way to a tick that drops the backlog",
      [(u.kind, u.sound) for u in said if u.sound][0], (KIND_FLOOD, ("tick",)))
check("ticking every three seconds for as long as it runs",
      len([u for u in said if u.sound == ("tick",)]), 3)
check("the reader says it is flooding", r.flooding, True)
r.add("src/x.c:3: error: expected ';'\n")
check("an error still breaks through",
      [u.text for u in r.flush(10.2)], ["src/x.c:3: error: expected ';'"])
build(r, 5, start=10.3, prefix="ld obj")
r.add("Finished in 10.8s\n[Toby@gpd]$ \n")
check("when the prompt returns, the last lines are read and then the finish",
      [u.text for u in r.flush(10.9)],
      ["ld obj3.c", "ld obj4.c", "Finished in 10.8s", "make finished"])
check("and the flood is over", r.flooding, False)

r = Reader(settings=ReaderSettings())
said = [u.text for u in build(r, 200, step=0.001)]
check("many lines in an instant are not a flood -- `ls` of a big directory",
      (r.flooding, len(said)), (False, 200))
r = Reader(settings=ReaderSettings())
build(r, 60, step=1.0, prefix="64 bytes from host seq ")
check("nor is a line a second for ever -- `ping`", r.flooding, False)
r = Reader(settings=ReaderSettings(heartbeat=False))
build(r, 100)
check("the heartbeat can be switched off", r.flooding, False)

r = Reader(settings=ReaderSettings())
build(r, 100)
r.add("after a long pause\n")
check("silence ends a flood, and what follows is read",
      ([u.text for u in r.flush(60.0)], r.flooding),
      (["after a long pause"], False))

r = Reader(settings=ReaderSettings())
r.add("  auto mode on (shift+tab to cycle)\n")
r.flush(0.0)
said = []
for n in range(100):
    r.add(f"a line of a long reply {n}\n  auto mode on (shift+tab to cycle)\n")
    said.extend(u.text for u in r.flush(0.1 + n * 0.1))
check("never inside Claude Code: a long reply is read to the end",
      (r.flooding, len(said)), (False, 100))

r = Reader(settings=ReaderSettings())
build(r, 60)
r.monitor = ProgressMonitor(tone_interval=0.0)
said = []
for n in range(1, 40):
    r.add(f"[{n}/40] Compiling unit{n}.cpp\n")
    said.extend(r.flush(6.0 + n * 0.2))
names = [u.sound[0] for u in said if u.sound]
check("progress during a flood is its own sign of life: once the notes "
      "begin there are no more ticks",
      "tick" in names[names.index("progress"):], False)
check("and the notes do come", names.count("progress") > 30, True)

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
