#!/usr/bin/env python3
"""The looping player, driven with real GStreamer into a sink that is silent.

Needs GStreamer and its Python bindings; says so and passes if they are
missing, because the add-on itself is required to survive without them.
Makes no noise: every pipeline plays into a ``fakesink``.

Usage: python3 tests-sound.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import time
import types
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "terminal_companion")]
sys.modules["terminal_companion"] = _package

try:
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import GLib, Gst

    Gst.init(None)
except Exception as error:  # pylint: disable=broad-exception-caught
    print(f"\n  GStreamer unavailable ({error}); nothing to test.\n\n0/0 rows green")
    sys.exit(0)

from terminal_companion import sound  # noqa: E402
from terminal_companion.sound import LoopPlayer, to_uri  # noqa: E402

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def spin(seconds):
    """Run the main loop for a while, as Orca's would."""
    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        context.iteration(False)
        time.sleep(0.005)


def position(player):
    ok, nanoseconds = player._pipeline.query_position(Gst.Format.TIME)
    return nanoseconds / Gst.SECOND if ok else -1.0


def state(player):
    return player._pipeline.get_state(Gst.SECOND)[1]


def silent_sink():
    sink = Gst.ElementFactory.make("fakesink", None)
    sink.set_property("sync", True)  # keep real time, or position is meaningless
    return sink


directory = tempfile.mkdtemp(prefix="tc-sound-")


def tone(name, seconds):
    path = os.path.join(directory, name)
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(struct.pack("<h", 0) * int(8000 * seconds))
    return path


LONG = tone("long.wav", 5.0)
SHORT = tone("short.wav", 0.4)

# --- paths ------------------------------------------------------------------

check("a real file becomes a file URI", to_uri(LONG), "file://" + LONG)
check("a missing file is None", to_uri(os.path.join(directory, "absent.ogg")), None)
check("an empty path is None", to_uri(""), None)
check("a URI is passed through", to_uri("file:///x.ogg"), "file:///x.ogg")

# --- play, pause, resume ----------------------------------------------------

player = LoopPlayer(audio_sink=silent_sink())
check("a playable file plays", player.play(LONG, 0.5), True)
spin(0.6)
check("and reaches PLAYING", state(player), Gst.State.PLAYING)
check("at the volume asked for",
      round(player._pipeline.get_property("volume"), 2), 0.5)
before = position(player)
check("the position advances", before > 0.3, True)

player.pause()
spin(0.3)
check("pause pauses", state(player), Gst.State.PAUSED)
held = position(player)
player.play(LONG, 0.5)
spin(0.4)
resumed = position(player)
check("a prompt resume carries on rather than starting again",
      held <= resumed < held + 1.0 and resumed > 0.5, True)

# --- past the resume window it starts from the top --------------------------

player.pause()
spin(0.1)
player._cancel_release()
player._release()  # what the timer does after RESUME_SECONDS
check("a pause that outlives the window releases the pipeline",
      state(player), Gst.State.NULL)
player.play(LONG, 1.0)
spin(0.4)
check("and the next play is from the beginning",
      0.0 <= position(player) < 0.9, True)
player.close()
check("close lets go of the pipeline", player._pipeline, None)
player.close()
check("closing twice is harmless", player._pipeline, None)

# --- looping ----------------------------------------------------------------

player = LoopPlayer(audio_sink=silent_sink())
player.play(SHORT, 1.0)
spin(1.3)  # three times the file's length
check("a file shorter than the spinner goes round again",
      state(player), Gst.State.PLAYING)
check("so its position is back inside the file",
      0.0 <= position(player) <= 0.45, True)
player.close()

# --- things that cannot be played -------------------------------------------

player = LoopPlayer(audio_sink=silent_sink())
check("a missing file is refused", player.play("/no/such/file.ogg"), False)
calls = []
real = sound.to_uri
sound.to_uri = lambda path: (calls.append(path), real(path))[1]
player.play("/no/such/file.ogg")
player.play("/no/such/file.ogg")
sound.to_uri = real
check("and not looked for again on every frame", calls, [])
check("a different path is tried afresh", player.play(LONG), True)
player.pause()
player.pause()
check("pausing twice is harmless", state(player), Gst.State.PAUSED)
player.close()

garbage = os.path.join(directory, "garbage.ogg")
with open(garbage, "wb") as out:
    out.write(b"this is not audio" * 200)
player = LoopPlayer(audio_sink=silent_sink())
player.play(garbage)
spin(0.8)
check("a file that is not audio is dropped when the error arrives",
      player._pipeline, None)
check("and refused from then on", player.play(garbage), False)

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
