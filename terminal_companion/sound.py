"""Playing one sound file for as long as something lasts.

Used for the spinner sound: start when a spinner starts, stop when it
stops, loop if the spinner outlasts the file.

**Stopping is a pause, for a few seconds.** A spinner that stalls and
picks up again -- emerge's does, constantly -- would otherwise restart the
sound from its first note each time, and a sound with a beginning (the one
this was written for is a modem dialling) turns into the same half second
over and over. So a stop pauses, a start within :data:`RESUME_SECONDS`
carries on from where it was, and after that the pipeline is taken to NULL:
the next start is from the top, and the audio device is not held open by
something that is not playing.

GStreamer is imported on first use and its absence is survived: the rest
of the add-on must load on a system without it.
"""

from __future__ import annotations

import os

from gi.repository import GLib

from . import log

#: Seconds a paused sound may still be resumed rather than restarted.
RESUME_SECONDS = 5

_gst = None
_gst_failed = False


def _load_gst():
    """The Gst module, initialised, or None if it cannot be had."""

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


def to_uri(path: str) -> str | None:
    """A playable URI for a path the user typed, or None if no such file."""

    if not path:
        return None
    if "://" in path:
        return path
    full = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(full):
        return None
    return GLib.filename_to_uri(full, None)


class LoopPlayer:
    """Plays one file, looping, between :meth:`play` and :meth:`pause`."""

    def __init__(self, audio_sink=None) -> None:
        """
        Args:
            audio_sink: a GStreamer element to play into instead of the
                default output. For tests, which must not make a noise.
        """

        self._audio_sink = audio_sink
        self._pipeline = None
        self._bus = None
        self._uri: str | None = None
        self._path: str | None = None
        self._paused = False
        self._release_id = 0
        #: A path that would not play, so it is not retried on every frame
        #: of every spinner. Cleared when the path changes.
        self._refused: str | None = None

    def play(self, path: str, volume: float = 1.0) -> bool:
        """Start or resume the sound. False if it cannot be played."""

        if path == self._refused:
            return False
        gst = _load_gst()
        uri = to_uri(path) if gst is not None else None
        if uri is None:
            self._refused = path
            log.debug(f"spinner sound not playable: {path!r}")
            return False
        self._refused = None

        self._cancel_release()
        try:
            if self._pipeline is None or uri != self._uri:
                self._build(gst, uri)
            self._path = path
            self._pipeline.set_property("volume", max(0.0, min(1.0, volume)))
            self._pipeline.set_state(gst.State.PLAYING)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"spinner sound failed: {type(error).__name__}: {error}")
            self.close()
            self._refused = path
            return False
        self._paused = False
        return True

    def pause(self) -> None:
        """Stop sounding, staying resumable for :data:`RESUME_SECONDS`."""

        if self._pipeline is None or self._paused:
            return
        self._pipeline.set_state(_gst.State.PAUSED)
        self._paused = True
        self._cancel_release()
        self._release_id = GLib.timeout_add_seconds(RESUME_SECONDS, self._release)

    def close(self) -> None:
        """Stop and let go of everything."""

        self._cancel_release()
        if self._pipeline is not None:
            try:
                self._bus.remove_signal_watch()
                self._pipeline.set_state(_gst.State.NULL)
            except Exception as error:  # pylint: disable=broad-exception-caught
                log.debug(f"spinner sound close: {type(error).__name__}: {error}")
        self._pipeline = None
        self._bus = None
        self._uri = None
        self._paused = False

    # --- internals ---

    def _build(self, gst, uri: str) -> None:
        self.close()
        pipeline = gst.ElementFactory.make("playbin", None)
        if pipeline is None:
            raise RuntimeError("no playbin element")
        pipeline.set_property("uri", uri)
        # Audio only: a file with a cover image must not open a window.
        pipeline.set_property("video-sink", gst.ElementFactory.make("fakesink", None))
        if self._audio_sink is not None:
            pipeline.set_property("audio-sink", self._audio_sink)
        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::eos", self._on_eos)
        bus.connect("message::error", self._on_error)
        self._pipeline, self._bus, self._uri = pipeline, bus, uri

    def _on_eos(self, _bus, _message) -> None:
        """The file ran out while the spinner had not: go round again."""

        if self._pipeline is not None:
            self._pipeline.seek_simple(
                _gst.Format.TIME, _gst.SeekFlags.FLUSH | _gst.SeekFlags.KEY_UNIT, 0
            )

    def _on_error(self, _bus, message) -> None:
        error, _detail = message.parse_error()
        log.debug(f"spinner sound error: {error.message}")
        refused = self._path
        self.close()
        self._refused = refused

    def _release(self) -> bool:
        """The pause outlived the resume window: back to NULL."""

        self._release_id = 0
        if self._pipeline is not None and self._paused:
            self._pipeline.set_state(_gst.State.NULL)
        return False

    def _cancel_release(self) -> None:
        if self._release_id:
            GLib.source_remove(self._release_id)
            self._release_id = 0
