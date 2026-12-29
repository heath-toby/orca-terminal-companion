#!/usr/bin/env python3
"""Play each of Terminal Companion's cues, naming it first.

For choosing a volume and learning the sounds without waiting for a build
to make them. Each name is printed before its sound, so a screen reader
reading the terminal announces what is about to play.

Usage: python3 demo-sounds.py [--silent]

``--silent`` plays into a null sink, for checking the script itself.
"""

from __future__ import annotations

import os
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# The package __init__ imports Orca; the cue modules do not need it.
_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(HERE, "terminal_companion")]
sys.modules["terminal_companion"] = _package

import gi  # noqa: E402

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

from terminal_companion import tones  # noqa: E402
from terminal_companion.cues import CuePlayer  # noqa: E402

DEMO = (
    ("Progress at 0, 25, 50, 75 and 100 percent",
     [("progress", f) for f in (0.0, 0.25, 0.5, 0.75, 1.0)]),
    ("Job started", [("started",)]),
    ("Job built and waiting to merge", [("waiting",)]),
    ("Job complete, early in a merge", [("done", 0.1)]),
    ("Job complete, late in a merge", [("done", 0.9)]),
    ("Job failed", [("failed",)]),
    ("Heartbeat tick, three times", [("tick",)] * 3),
)


def main() -> int:
    Gst.init(None)
    sink = None
    if "--silent" in sys.argv:
        sink = Gst.ElementFactory.make("fakesink", None)
        sink.set_property("sync", True)
    player = CuePlayer(audio_sink=sink)
    player.set_volume(0.6)
    context = GLib.MainContext.default()

    def wait(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end or player.busy:
            context.iteration(False)
            time.sleep(0.01)

    for label, cues in DEMO:
        print(label, flush=True)
        wait(2.5)  # long enough for the label to be spoken first
        for cue in cues:
            player.play(tones.render(*cue))
            wait(0.45)
        wait(0.6)
    player.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
