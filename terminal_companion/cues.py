"""Playing the add-on's short cues.

    appsrc ! audioconvert ! volume ! autoaudiosink

The pipeline, and every decision in it, is the Indent Beeper's, where each
was paid for: the device is opened for a cue and **closed again when it
ends** (PLAYING, then NULL on end-of-stream), because a stream held open
across many short sounds drifts on a Bluetooth output until the sounds
shrink and vanish; and a cue is a clip stamped ``pts=0`` with its own
duration, not a moment on the wall clock.

What is different here is that cues arrive in clusters -- a job completes
and the next one starts in the same breath -- and one must not cut the
other off. So a cue that arrives while another is sounding waits, and
everything waiting is played as one clip when the first has finished.

GStreamer is imported on first use and its absence is survived.
"""

from __future__ import annotations

import time

from . import log
from .tones import GAP, SAMPLE_RATE, duration

_CAPS = f"audio/x-raw,format=S16LE,rate={SAMPLE_RATE},channels=2,layout=interleaved"

#: The most cues allowed to wait. More than this and the sounds are
#: describing the past; the oldest are dropped.
MAX_WAITING = 6

_gst = None
_gst_failed = False


def _load_gst():
    global _gst, _gst_failed
    if _gst is not None or _gst_failed:
        return _gst
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        _gst = Gst
    except Exception as error:  # pylint: disable=broad-exception-caught
        _gst_failed = True
        log.debug(f"GStreamer unavailable: {type(error).__name__}: {error}")
    return _gst


class CuePlayer:
    """Plays PCM cues one after another, closing the device in between."""

    def __init__(self, audio_sink=None, clock=time.monotonic) -> None:
        """
        Args:
            audio_sink: a GStreamer element to play into instead of the
                default output. For tests, which must not make a noise.
            clock: injected so the stuck-pipeline guard can be tested.
        """

        self._audio_sink = audio_sink
        self._clock = clock
        self._pipeline = None
        self._source = None
        self._volume = None
        self._bus = None
        self._waiting: list[bytes] = []
        #: When the cue now sounding should certainly have finished. Past
        #: this the pipeline is treated as idle whatever it says, so one
        #: lost end-of-stream cannot silence every cue after it.
        self._busy_until = 0.0
        self._level = 1.0
        self._broken = False
        #: What was handed to the device, newest last. For tests and logs.
        self.played: list[bytes] = []

    @property
    def busy(self) -> bool:
        """Whether a cue is sounding now."""

        return self._clock() < self._busy_until

    def set_volume(self, level: float) -> None:
        """Set the output level, 0.0 to 1.0."""

        self._level = max(0.0, min(1.0, level))
        if self._volume is not None:
            self._volume.set_property("volume", self._level)

    def play(self, pcm: bytes) -> bool:
        """Play a cue, after any already sounding. False if it cannot be."""

        if not pcm or self._broken:
            return False
        if self.busy:
            self._waiting.append(pcm)
            del self._waiting[:-MAX_WAITING]
            return True
        return self._start(pcm)

    def close(self) -> None:
        """Stop and let go of the device and the pipeline."""

        self._waiting.clear()
        self._busy_until = 0.0
        pipeline, self._pipeline = self._pipeline, None
        if pipeline is not None:
            try:
                pipeline.set_state(_gst.State.NULL)
                self._bus.remove_signal_watch()
            except Exception as error:  # pylint: disable=broad-exception-caught
                log.debug(f"cue close: {type(error).__name__}: {error}")
        self._source = self._volume = self._bus = None

    # --- internals ---

    def _build(self) -> bool:
        gst = _load_gst()
        if gst is None:
            self._broken = True
            return False
        make = gst.ElementFactory.make
        pipeline = gst.Pipeline.new(None)
        source = make("appsrc", None)
        convert = make("audioconvert", None)
        volume = make("volume", None)
        sink = self._audio_sink or make("autoaudiosink", None)
        if None in (pipeline, source, convert, volume, sink):
            self._broken = True
            log.debug("cue pipeline: a GStreamer element is missing")
            return False
        source.set_property("caps", gst.Caps.from_string(_CAPS))
        source.set_property("format", gst.Format.TIME)
        # Not live and not wall-clock stamped: a cue is a clip.
        source.set_property("is-live", False)
        source.set_property("do-timestamp", False)
        source.set_property("block", False)
        for element in (source, convert, volume, sink):
            pipeline.add(element)
        source.link(convert)
        convert.link(volume)
        volume.link(sink)
        volume.set_property("volume", self._level)
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", self._on_eos)
        bus.connect("message::error", self._on_error)
        self._pipeline, self._source, self._volume, self._bus = (
            pipeline, source, volume, bus)
        return True

    def _start(self, pcm: bytes) -> bool:
        if self._pipeline is None and not self._build():
            return False
        gst = _gst
        try:
            # NULL first: a fresh segment, so the clip starts at zero.
            self._pipeline.set_state(gst.State.NULL)
            if self._pipeline.set_state(gst.State.PLAYING) == gst.StateChangeReturn.FAILURE:
                log.debug("cue pipeline would not start")
                return False
            buffer = gst.Buffer.new_wrapped(pcm)
            buffer.pts = 0
            buffer.dts = 0
            # Without a duration the sink drains nothing and posts
            # end-of-stream at once, which closes the device on the cue.
            buffer.duration = (len(pcm) // 4) * gst.SECOND // SAMPLE_RATE
            self._source.emit("push-buffer", buffer)
            self._source.emit("end-of-stream")
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"cue failed: {type(error).__name__}: {error}")
            self.close()
            self._broken = True
            return False
        self._busy_until = self._clock() + duration(pcm) + 1.0
        self.played.append(pcm)
        del self.played[:-20]
        return True

    def _on_eos(self, _bus, _message) -> None:
        """The cue finished: close the device, then play what waited."""

        if self._pipeline is None:
            return
        self._pipeline.set_state(_gst.State.NULL)
        self._busy_until = 0.0
        if self._waiting:
            waiting, self._waiting = self._waiting, []
            self._start(GAP.join(waiting))

    def _on_error(self, _bus, message) -> None:
        error, _detail = message.parse_error()
        log.debug(f"cue error: {error.message}")
        if self._pipeline is not None:
            self._pipeline.set_state(_gst.State.NULL)
        self._busy_until = 0.0
        self._waiting.clear()
