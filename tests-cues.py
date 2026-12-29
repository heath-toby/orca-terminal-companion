#!/usr/bin/env python3
"""The synthesised cues, and the player that queues them.

The player is driven with real GStreamer into a sink that makes no noise;
that half passes vacuously where GStreamer is absent.

Usage: python3 tests-cues.py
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


import struct  # noqa: E402
import time  # noqa: E402

from terminal_companion import tones  # noqa: E402

NAMES = ("progress", "done", "started", "waiting", "failed", "tick")
sounds = {name: tones.render(name, 0.5) for name in NAMES}


def samples(pcm):
    return [struct.unpack_from("<h", pcm, i)[0] for i in range(0, len(pcm), 4)]


check("every cue renders", [len(s) > 0 for s in sounds.values()], [True] * 6)
check("as whole stereo frames", [len(s) % 4 for s in sounds.values()], [0] * 6)
check("no two cues are the same sound", len(set(sounds.values())), 6)
check("every cue starts at silence",
      [abs(samples(s)[0]) < 200 for s in sounds.values()], [True] * 6)
check("and ends at silence, so nothing clicks",
      [abs(samples(s)[-1]) < 200 for s in sounds.values()], [True] * 6)
check("none comes near full scale",
      [max(map(abs, samples(s))) <= tones.PEAK for s in sounds.values()],
      [True] * 6)
check("the tick is the shortest",
      min(sounds, key=lambda n: len(sounds[n])), "tick")
check("progress rises two octaves from nothing to done",
      round(tones.progress_frequency(1.0) / tones.progress_frequency(0.0), 6), 4.0)
check("a quarter of a bar is half an octave",
      round(tones.progress_frequency(0.25) / tones.progress_frequency(0.0), 4),
      round(2 ** 0.5, 4))
check("the bell rises one octave", round(
    tones.done_frequency(1.0) / tones.done_frequency(0.0), 6), 2.0)
check("fractions out of range are clamped",
      (tones.progress_frequency(-1), tones.progress_frequency(7)),
      (tones.progress_frequency(0), tones.progress_frequency(1)))
check("10 and 90 per cent are different notes",
      tones.render("progress", 0.1) != tones.render("progress", 0.9), True)
check("a bar crawling by a hair reuses the rendered note",
      tones.render("progress", 0.500) is tones.render("progress", 0.501), True)
check("duration is reported in seconds",
      round(tones.duration(tones.render("tick")), 3), 0.045)
try:
    tones.render("no-such-cue")
    check("an unknown cue is an error", "no error", "ValueError")
except ValueError:
    check("an unknown cue is an error", "ValueError", "ValueError")

try:
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import GLib, Gst

    Gst.init(None)
except Exception as error:  # pylint: disable=broad-exception-caught
    print(f"\n  GStreamer unavailable ({error}); player not tested.")
    report()

from terminal_companion.cues import MAX_WAITING, CuePlayer  # noqa: E402


def spin(seconds):
    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        context.iteration(False)
        time.sleep(0.005)


def silent_sink():
    sink = Gst.ElementFactory.make("fakesink", None)
    sink.set_property("sync", True)
    return sink


def state(player):
    return player._pipeline.get_state(Gst.SECOND)[1]


bell, tick = tones.render("done", 0.5), tones.render("tick")

player = CuePlayer(audio_sink=silent_sink())
check("a cue plays", player.play(bell), True)
check("and the player is busy while it sounds", player.busy, True)
spin(0.1)
check("a cue arriving meanwhile waits rather than cutting in",
      (player.play(tick), player.play(tick), len(player.played)), (True, True, 1))
spin(1.2)
check("what waited is played as one clip when the first ends",
      player.played[1:], [tones.GAP.join([tick, tick])])
check("the device is closed between cues", state(player), Gst.State.NULL)
check("and the player is idle again", player.busy, False)

player.set_volume(0.3)
check("the volume is applied",
      round(player._volume.get_property("volume"), 2), 0.3)
player.set_volume(9)
check("and clamped", player._volume.get_property("volume"), 1.0)

player.play(bell)
for _ in range(20):
    player.play(tick)
check("a backlog is capped, so sounds never describe the distant past",
      len(player._waiting), MAX_WAITING)
check("nothing is nothing", player.play(b""), False)
player.close()
check("close lets go of the pipeline", player._pipeline, None)
player.close()
check("closing twice is harmless", player._pipeline, None)
check("a closed player builds itself again on demand", player.play(tick), True)
player.close()

# A lost end-of-stream must not silence every cue after it.
clock = [0.0]
player = CuePlayer(audio_sink=silent_sink(), clock=lambda: clock[0])
player.play(tick)
check("busy by the injected clock", player.busy, True)
clock[0] += 5.0
check("but not for ever, whatever the pipeline says", player.busy, False)
before = len(player.played)
player.play(tick)
check("so the next cue plays rather than waiting on a ghost",
      len(player.played), before + 1)
player.close()

report()
