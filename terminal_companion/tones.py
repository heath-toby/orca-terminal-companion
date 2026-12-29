"""The add-on's own sounds, synthesised rather than shipped.

Five short cues, each a different *shape* of sound so that none has to be
learned by pitch alone:

1. **progress** -- one plucked note whose pitch rises with the percentage.
   Two octaves from nothing to done, so a quarter of a bar is a clear step.
2. **done** -- a bell, longer and brighter than the pluck: one unit of a
   larger job has completed. Its pitch follows how far the whole job is.
3. **started** -- two quick notes going up: something new has begun.
4. **waiting** -- the same note twice: built, and standing in the queue.
5. **failed** -- a low double buzz.
6. **tick** -- a soft low tock: output is still arriving, unread.

Deliberately not Orca's own progress beep, which is a plain sine: a bar in
a terminal and a bar in a dialog should not sound alike, because they are
found in different places.

Every sound starts and ends at silence under an envelope, so nothing
clicks. Pure: no audio device, no GStreamer. Rendered once and cached.
"""

from __future__ import annotations

import math
import struct
from functools import lru_cache

SAMPLE_RATE = 44100
#: Peak level of a rendered cue, out of 32767. Well short of full scale:
#: these play over speech and are meant to sit under it.
PEAK = 11000

PROGRESS_LOW_HZ = 330.0
DONE_LOW_HZ = 523.25

_PACK = struct.Struct("<hh").pack


def progress_frequency(fraction: float) -> float:
    """The pluck's pitch for a bar this far along: two octaves, 0 to 1."""

    return PROGRESS_LOW_HZ * 2.0 ** (2.0 * max(0.0, min(1.0, fraction)))


def done_frequency(fraction: float) -> float:
    """The bell's pitch for a job this far along: one octave, 0 to 1."""

    return DONE_LOW_HZ * 2.0 ** max(0.0, min(1.0, fraction))


def _note(
    frequency: float,
    seconds: float,
    decay: float,
    partials: tuple[tuple[float, float], ...] = ((1.0, 1.0),),
    level: float = 1.0,
    clip: float = 0.0,
) -> list[float]:
    """One enveloped note as floats in -1..1.

    ``partials`` is (multiple of the frequency, weight). ``decay`` is the
    time constant of the exponential fall, in seconds. ``clip`` above zero
    overdrives and clips the wave, for a buzz.
    """

    total = int(SAMPLE_RATE * seconds)
    attack = max(1, int(SAMPLE_RATE * 0.003))
    release = max(1, int(SAMPLE_RATE * 0.008))
    weight = sum(w for _m, w in partials) or 1.0
    step = 2.0 * math.pi * frequency / SAMPLE_RATE
    out = []
    for index in range(total):
        value = sum(w * math.sin(index * step * m) for m, w in partials) / weight
        if clip:
            value = max(-1.0, min(1.0, value * clip))
        envelope = math.exp(-index / (decay * SAMPLE_RATE))
        if index < attack:
            envelope *= index / attack
        if index >= total - release:
            envelope *= (total - 1 - index) / release
        out.append(value * envelope * level)
    return out


def _silence(seconds: float) -> list[float]:
    return [0.0] * int(SAMPLE_RATE * seconds)


def _pcm(samples: list[float]) -> bytes:
    frames = bytearray()
    for value in samples:
        sample = int(max(-1.0, min(1.0, value)) * PEAK)
        frames += _PACK(sample, sample)
    return bytes(frames)


#: The gap between two cues played one after the other.
GAP = _pcm(_silence(0.07))


@lru_cache(maxsize=128)
def _render(name: str, step: int) -> bytes:
    fraction = step / 48.0
    if name == "progress":
        return _pcm(_note(progress_frequency(fraction), 0.11, 0.035,
                          ((1.0, 1.0), (2.0, 0.5))))
    if name == "done":
        return _pcm(_note(done_frequency(fraction), 0.38, 0.11,
                          ((1.0, 1.0), (2.0, 0.6), (3.0, 0.25))))
    if name == "started":
        return _pcm(_note(392.0, 0.07, 0.05) + _silence(0.02)
                    + _note(523.25, 0.09, 0.05))
    if name == "waiting":
        return _pcm(_note(440.0, 0.07, 0.05) + _silence(0.05)
                    + _note(440.0, 0.07, 0.05))
    if name == "failed":
        return _pcm(_note(110.0, 0.14, 0.4, clip=3.0, level=0.7) + _silence(0.05)
                    + _note(98.0, 0.2, 0.4, clip=3.0, level=0.7))
    if name == "tick":
        return _pcm(_note(196.0, 0.045, 0.012, level=0.6))
    raise ValueError(f"no such cue: {name}")


def render(name: str, fraction: float | None = None) -> bytes:
    """A cue as interleaved stereo signed 16-bit little-endian PCM.

    ``fraction`` matters only to ``progress`` and ``done``. It is snapped
    to one of 49 steps -- a quarter tone for the pluck -- so that a bar
    crawling upward reuses rendered sounds rather than making new ones.
    """

    step = 0 if fraction is None else round(max(0.0, min(1.0, fraction)) * 48)
    return _render(name, step)


def duration(pcm: bytes) -> float:
    """How long a rendered cue lasts, in seconds."""

    return len(pcm) / 4 / SAMPLE_RATE
