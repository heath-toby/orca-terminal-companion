"""Listening to terminals, and saying what the reader decides.

This is the only module that touches AT-SPI, Orca or the main loop, and it
is deliberately thin: it collects insertions, runs a timer, and hands
everything else to :mod:`terminal_companion.reader`.

**Why its own AT-SPI listener rather than a patch of Orca's script.**
Orca already receives these events and decides not to speak them: in
``scripts/default.py`` an insertion is only spoken when a cause can be
attributed to it, and output from a running command has no cause --
"DEFAULT: Not speaking inserted string due to lack of cause". So there is
nothing to intercept and nothing to suppress. An independent listener
hears the same events, speaks the ones Orca drops, and leaves the ones
Orca does present well alone. For reading, nothing is monkeypatched, so
nothing breaks when Orca's internals move.

**The one exception** is that Orca's insertion classifier is wrapped, so
that what this add-on presents in Orca's place -- spinner frames, progress
redraws, and a command's output after Return -- is not also read by Orca.
See :meth:`TerminalWatcher._hush_orca`.

Two classes of event are therefore skipped: the terminal repaints that
Orca *does* speak (arrowing through history, paging in ``less``), and
typing echo, which is the reader's own keystrokes coming back.
"""

from __future__ import annotations

import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402

from . import log
from .progress import EMPTY, FILLED
from .reader import KIND_FLOOD, Reader, should_interrupt
from .spinner import SpinnerTracker, is_frame, wants_lookback

#: The event Orca drops and we want.
_INSERT = "object:text-changed:insert"

#: Reasons Orca itself already speaks, and which this add-on must therefore
#: leave alone or the reader hears everything twice.
#:
#: The list is **Orca's**, not a guess. In ``scripts/default.py`` an
#: insertion is spoken when its reason appears in a local ``reason_messages``
#: dict and is not in ``silent_reasons``; everything else gets "Not speaking
#: inserted string due to lack of cause" and is dropped. So the rule here is
#: simply: read it only if Orca will not.
#:
#: ``UNSPECIFIED_COMMAND`` -- Orca's "due to command" -- is the one that
#: caused real double-reading, and it explains why it was intermittent:
#: the first insertion after Enter is attributed to the command, while later
#: output from the same long-running command falls through to UNKNOWN.
#:
#: `tests-double-read.py` extracts both of Orca's sets from its source and
#: fails if this list stops covering them, so a new reason in a future Orca
#: shows up as a failing test rather than as everything said twice.
_SPOKEN_BY_ORCA = frozenset(
    {
        # From reason_messages, minus the ones in silent_reasons.
        "UNSPECIFIED_COMMAND",
        "MOUSE_MIDDLE_BUTTON",
        "TYPING_ECHOABLE",
        "AUTO_INSERTION_PRESENTABLE",
        "SELECTED_TEXT_INSERTION",
        # Presented by the dedicated terminal branch earlier in the same
        # handler, which speaks the line itself.
        "TERMINAL_LINE_NAVIGATION_REPAINT",
        "TERMINAL_SCROLLING_REPAINT",
    }
)

#: Reasons that are the reader's own editing coming back, which Orca
#: handles through key echo rather than as output.
_ECHO_REASONS = frozenset({"TYPING", "BACKSPACE", "DELETE", "PASTE",
                           "SELECTED_TEXT_RESTORATION", "PAGE_SWITCH"})

#: Everything this add-on must not read, for either reason.
_SKIPPED_REASON_NAMES = _SPOKEN_BY_ORCA | _ECHO_REASONS

#: How long after a keystroke an insertion is assumed to be its echo. Orca's
#: own reason classification catches most echo, but a shell that redraws the
#: whole line on each character (readline with a coloured prompt) produces
#: insertions it attributes to nothing.
ECHO_GRACE_SECONDS = 0.12

#: Characters whose presence makes an in-place change worth reading the
#: whole line back for. Progress moves by changing a digit or a bar; a
#: fragment with neither cannot be progress, and is not paid for.
_BAR_CHARACTERS = frozenset(FILLED + EMPTY)

#: Seconds for which a redraw this add-on dealt with is remembered, so
#: that Orca asking about the same event need not read the screen again.
CLAIM_SECONDS = 1.0

#: How often, in milliseconds, a sounding spinner is checked for having
#: stopped. Nothing else would notice: a spinner ends by no longer sending
#: anything, and no event announces an absence.
SPINNER_POLL_MS = 150


def _event_utilities():
    """Orca's text-event classifier class, wherever this Orca keeps it.

    Orca 52 has it as ``event_utilities.EventUtilities``. The 51 releases
    have the same class, with the same methods, as
    ``ax_utilities_event.AXUtilitiesEvent``. Nothing else this add-on
    calls differs between the two, so this is the whole of what running
    on a released Orca takes.
    """

    try:
        from orca.event_utilities import EventUtilities

        return EventUtilities
    except ImportError:
        from orca.ax_utilities_event import AXUtilitiesEvent

        return AXUtilitiesEvent


class TerminalWatcher:
    """Watches terminals and speaks what the reader decides to say."""

    def __init__(self, reader: Reader, settings_source=None, player=None,
                 cues=None) -> None:
        """
        Args:
            reader: decides what the collected output should say.
            settings_source: called with no arguments for the live settings;
                read afresh each time so a changed preference takes effect
                without a reload.
            player: plays the spinner sound; anything with ``play(path,
                volume)``, ``pause()`` and ``close()``. Made on first use
                when not given, so GStreamer is never touched unless a
                sound has been chosen.
            cues: plays the short synthesised cues; anything with
                ``play(pcm)``, ``set_volume(level)`` and ``close()``. Made
                on first use when not given.
        """

        self._reader = reader
        self._settings = settings_source or (lambda: None)
        self._spinner = SpinnerTracker()
        self._player = player
        self._cues = cues
        #: The last in-place change dealt with here: (offset, text, when).
        self._claimed: tuple | None = None
        self._sounding = False
        self._spinner_poll_id = 0
        #: Orca's own insertion classifier, while ours is in its place.
        self._orca_classifier = None
        self._listener = None
        self._flush_id = 0
        self._quiet_armed_at = 0.0
        self._regions = None
        self._installed = False

    # --- installation ---

    def install(self) -> bool:
        """Start listening. True if the listener was registered."""

        if self._installed:
            return True
        try:
            self._listener = Atspi.EventListener.new(self._on_insert)
            self._listener.register(_INSERT)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"install failed: {type(error).__name__}: {error}")
            self._listener = None
            return False
        self._installed = True
        self._hush_orca()
        log.debug("listening for terminal output")
        return True

    def uninstall(self) -> None:
        """Stop listening and cancel any pending flush."""

        self._cancel_flush()
        self._unhush_orca()
        self._silence_spinner()
        if self._player is not None:
            self._player.close()
        if self._cues is not None:
            self._cues.close()
        self._spinner.reset()
        if self._listener is not None:
            try:
                self._listener.deregister(_INSERT)
            except Exception as error:  # pylint: disable=broad-exception-caught
                log.debug(f"deregister failed: {type(error).__name__}: {error}")
            self._listener = None
        self._installed = False
        self._reader.reset()
        log.debug("stopped listening")

    @property
    def installed(self) -> bool:
        """Whether the listener is registered."""

        return self._installed

    def set_regions(self, regions) -> None:
        """Give the watcher the set of watched regions to check on flush."""

        self._regions = regions

    # --- the quiet key ---

    def arm_quiet(self) -> None:
        """Go quiet until the next keypress, and stop talking now.

        Interrupting matters as much as the flag does. Output is spoken
        with ``speak_message``, which *queues* rather than interrupts, so a
        terminal that has dumped a few screenfuls has a backlog waiting.
        Setting the flag alone would stop new output being added while the
        reader went on listening to the old -- which is not what anyone
        means by "be quiet".
        """

        self._quiet_armed_at = time.time()
        self._reader.arm_quiet()
        self._interrupt()
        self._silence_spinner()
        log.debug("quiet until next keypress")

    @staticmethod
    def _interrupt() -> None:
        """Stop whatever is being spoken right now."""

        try:
            from orca import presentation_manager

            # kill_flash=False: this module goes out of its way not to
            # disturb braille (hence speak_message rather than
            # present_message), and dismissing the flash would undo that.
            presentation_manager.get_manager().interrupt_presentation(kill_flash=False)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"interrupt failed: {type(error).__name__}: {error}")

    def _keypress_since_quiet(self) -> bool:
        """Whether a key has been pressed since quiet was armed.

        Asked rather than listened for: Orca already tracks the last input
        event, and adding a second keystroke listener to a screen reader
        that grabs keys is a good way to break typing.
        """

        # last_event_was_keyboard rather than get_last_input_event: the
        # latter is wrapped in Orca's _ensure_allowed_call, which raises
        # PermissionError unless the calling file is inside Orca's own
        # package. A user extension is not, so that call always failed --
        # and the except below returned True, disarming quiet on the first
        # insertion after arming. This one carries no such guard.
        try:
            from orca import input_event_manager

            elapsed = max(0.0, time.time() - self._quiet_armed_at)
            return input_event_manager.get_manager().last_event_was_keyboard(
                within=elapsed
            )
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"keyboard check failed: {type(error).__name__}: {error}")
            # Fail towards speaking: a reader left permanently silent by a
            # failed check is worse than one that resumes too early.
            return True

    # --- events ---

    def _on_insert(self, event) -> None:
        """An AT-SPI text insertion arrived."""

        try:
            # Before the filter below, not after it. That filter drops what
            # Orca speaks itself, and Orca attributes whatever follows
            # Return to the command -- which is exactly when a spinner or a
            # progress bar starts. Neither is read here, so there is no
            # double-speaking to avoid; both are taken *from* Orca instead.
            if self._from_watched_terminal(event):
                if self._spinner_sound():
                    self._resume_after_keypress()
                    if self._watch_spinner(event):
                        return
                if self._watch_redraw(event):
                    return
            if not self._wanted(event):
                return
            text = self._inserted_text(event)
            if not text:
                return
            self._resume_after_keypress()
            self._reader.add(text, getattr(event, "detail1", None))
            self._schedule_flush()
        except Exception as error:  # pylint: disable=broad-exception-caught
            # An exception here would fire on every character of output.
            log.debug(f"_on_insert: {type(error).__name__}: {error}")

    def _resume_after_keypress(self) -> None:
        """End the quiet the reader asked for, once they have pressed a key."""

        if self._reader.quiet and self._keypress_since_quiet():
            self._reader.disarm_quiet()
            log.debug("resumed after keypress")

    def _wanted(self, event) -> bool:
        """Whether this event is terminal output we should read."""

        if not self._from_watched_terminal(event):
            return False
        if self._is_echo_or_already_spoken(event):
            return False
        return True

    def _from_watched_terminal(self, event) -> bool:
        """Whether this event came from a terminal we are attending to."""

        from orca.ax_object import AXObject

        if AXObject.get_role(event.source) != Atspi.Role.TERMINAL:
            return False

        settings = self._settings()
        if settings is not None and getattr(settings, "focused_only", True):
            from orca import focus_manager

            focus = focus_manager.get_manager().get_locus_of_focus()
            if focus is not None and focus != event.source:
                return False
        return True

    def _is_echo_or_already_spoken(self, event) -> bool:
        """Whether Orca speaks this already, or it is the reader's own typing."""

        try:
            EventUtilities = _event_utilities()

            reason = EventUtilities.get_text_event_reason(event)
            if getattr(reason, "name", "") in _SKIPPED_REASON_NAMES:
                return True
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"reason unavailable: {type(error).__name__}: {error}")

        # A short insertion hard on the heels of a keystroke is echo that
        # Orca did not classify as such.
        try:
            from orca import input_event_manager

            length = getattr(event, "detail2", 0) or 0
            if length <= 2 and input_event_manager.get_manager().last_event_was_keyboard(
                within=ECHO_GRACE_SECONDS
            ):
                return True
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"echo check failed: {type(error).__name__}: {error}")
        return False

    @staticmethod
    def _inserted_text(event) -> str:
        """The text this event inserted."""

        text = getattr(event, "any_data", None)
        if isinstance(text, str) and text:
            return text
        # Some implementations leave any_data empty; read it back instead.
        try:
            from orca.ax_text import AXText

            start = getattr(event, "detail1", 0) or 0
            length = getattr(event, "detail2", 0) or 0
            if length <= 0:
                return ""
            return AXText.get_substring(event.source, start, start + length) or ""
        except Exception:  # pylint: disable=broad-exception-caught
            return ""

    # --- lines redrawn in place ---

    @staticmethod
    def _could_be_progress(text: str) -> bool:
        """Whether an in-place change is worth reading its line back for."""

        return "\n" not in text and any(
            c.isdigit() or c in _BAR_CHARACTERS for c in text
        )

    def _watch_redraw(self, event) -> bool:
        """Give the reader the whole line an in-place change belongs to.

        True when the reader took it as progress, in which case the
        fragment must go no further. See :meth:`Reader.redraw` for why the
        fragment alone will not do.
        """

        text = self._inserted_text(event)
        offset = getattr(event, "detail1", None)
        if not text or offset is None or not self._could_be_progress(text):
            return False
        if self._just_typed():
            return False
        line = self._line_at(event.source, offset)
        if not line:
            return False
        self._resume_after_keypress()
        taken, utterances = self._reader.redraw(line, time.monotonic())
        if taken:
            self._claimed = (offset, text, time.monotonic())
            self._present(utterances)
        return taken

    @staticmethod
    def _line_at(source, offset: int) -> str:
        """The whole line of the terminal that ``offset`` is on."""

        try:
            from orca.ax_text import AXText

            return AXText.get_line_at_offset(source, offset)[0] or ""
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"line read-back failed: {type(error).__name__}: {error}")
            return ""

    def _is_claimed_redraw(self, event) -> bool:
        """Whether Orca is asking about progress this add-on presents."""

        text = getattr(event, "any_data", None)
        offset = getattr(event, "detail1", None)
        if not isinstance(text, str) or offset is None:
            return False
        claimed = self._claimed
        if (
            claimed is not None
            and claimed[0] == offset
            and claimed[1] == text
            and time.monotonic() - claimed[2] <= CLAIM_SECONDS
        ):
            return True
        # Orca may ask before our own listener has heard the event, so the
        # memory above cannot be relied on; ask the reader directly.
        if not self._could_be_progress(text) or not self._from_watched_terminal(event):
            return False
        line = self._line_at(event.source, offset)
        return bool(line) and self._reader.claims(line)

    # --- cues ---

    def _cue(self, sound: tuple) -> None:
        """Play one of the add-on's synthesised cues."""

        try:
            if self._cues is None:
                from .cues import CuePlayer

                self._cues = CuePlayer()
            from .tones import render

            percent = getattr(self._settings(), "sound_volume", 60)
            self._cues.set_volume(max(0, min(100, int(percent))) / 100.0)
            self._cues.play(render(*sound))
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"cue failed: {type(error).__name__}: {error}")

    def _present(self, utterances, mode: str = "queue") -> None:
        """Say and sound what the reader decided."""

        for index, utterance in enumerate(utterances):
            if utterance.kind == KIND_FLOOD or should_interrupt(
                mode, index, utterance.kind
            ):
                self._interrupt()
            if utterance.sound:
                self._cue(utterance.sound)
            if utterance.text:
                self._speak(utterance.text)

    # --- the spinner sound ---

    def _spinner_sound(self) -> str:
        """The file to play while a spinner spins, or "" for none."""

        return str(getattr(self._settings(), "spinner_sound", "") or "").strip()

    def _watch_spinner(self, event) -> bool:
        """Show this insertion to the spinner tracker, and act on it.

        True when the insertion was a spinner frame and nothing else, in
        which case it has been dealt with and must not go on to be read.
        Left to the reader, a frame sits in its buffer as an unfinished
        line, and the first time the spinner stalls for a second it is
        read out -- "slash" -- over the sound that is already saying so.
        """

        text = self._inserted_text(event)
        offset = getattr(event, "detail1", None)
        if not text or offset is None:
            return False
        if len(text) <= 2 and self._just_typed():
            # Deleting a character and typing another puts a different
            # one at the same offset, which is what a spinner does.
            return False
        before = ""
        if offset > 0 and wants_lookback(text):
            before = self._text_before(event.source, offset)
        framed = self._spinner.observe(text, offset, time.monotonic(), before)
        self._sync_spinner_sound()
        # Two characters at most: a longer redraw that merely starts with
        # the spinner ("|] working 2") carries text of its own.
        return framed and len(text) <= 2

    @staticmethod
    def _just_typed() -> bool:
        """Whether a key was pressed a moment ago."""

        try:
            from orca import input_event_manager

            return input_event_manager.get_manager().last_event_was_keyboard(
                within=ECHO_GRACE_SECONDS
            )
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"keyboard check failed: {type(error).__name__}: {error}")
            return False

    @staticmethod
    def _text_before(source, offset: int) -> str:
        """The character on screen immediately before ``offset``.

        Needed because VTE misreports a spinner drawn outside ASCII: the
        event names the character after the spinner, so the spinner itself
        has to be read off the screen. See :mod:`.spinner`.
        """

        try:
            from orca.ax_text import AXText

            return AXText.get_substring(source, offset - 1, offset) or ""
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"lookback failed: {type(error).__name__}: {error}")
            return ""

    def _hush_orca(self) -> None:
        """Take from Orca what this add-on presents itself.

        Orca's ``_get_text_insertion_event_reason`` answers
        ``AUTO_INSERTION_PRESENTABLE`` for any visible text arriving in a
        terminal when the last key pressed was Return -- with no limit on
        how long ago. So from the moment a command is run until another
        key is pressed, Orca reads everything the command prints: every
        frame of a spinner, every redraw of a bar, every line of a
        compilation. That is why a build had to be silenced by hand, and
        it is why nothing here that replaces reading with a sound could
        work while Orca was the one reading.

        Wrapping the classifier is the narrowest place to say otherwise:
        the answer is cached per event and every consumer in Orca reads
        it from there. The wrapper asks Orca first and overrules it in
        three cases only, each of them something this add-on is presenting
        in Orca's place:

        1. a spinner frame, while a spinner sound is chosen;
        2. a redraw of a progress line the reader has taken;
        3. a command's output after Return, while autoread is on and
           ``own_command_output`` has not been switched off -- which the
           add-on then reads, because it asks this same classifier and is
           told the same thing.

        Typing is never touched, nor Tab completion, nor history, nor
        anything outside a terminal.

        **Braille.** The only answer that silences Orca's terminal script
        is "unpresentable", and Orca returns from an unpresentable
        insertion before refreshing braille. So each time Orca is
        overruled its braille refresh is asked for here instead; the
        terminal script throttles those itself.
        """

        if self._orca_classifier is not None:
            return
        try:
            from orca.enums import TextEventReason
            EventUtilities = _event_utilities()

            original = EventUtilities._get_text_insertion_event_reason
            unpresentable = TextEventReason.AUTO_INSERTION_UNPRESENTABLE
            presentable = TextEventReason.AUTO_INSERTION_PRESENTABLE
            overruled = (presentable, TextEventReason.UNSPECIFIED_COMMAND)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"cannot hush Orca: {type(error).__name__}: {error}")
            return

        def classify(event):
            reason = original(event)
            try:
                if (
                    reason in overruled
                    and (self._is_claimed_frame(event)
                         or self._is_claimed_redraw(event))
                ) or (reason == presentable and self._owns_output(event)):
                    self._refresh_braille(event.source)
                    return unpresentable
            except Exception as error:  # pylint: disable=broad-exception-caught
                log.debug(f"classify: {type(error).__name__}: {error}")
            return reason

        self._orca_classifier = (EventUtilities, original, classify)
        EventUtilities._get_text_insertion_event_reason = staticmethod(classify)

    def _unhush_orca(self) -> None:
        """Give Orca its classifier back, if ours is still the one in place."""

        if self._orca_classifier is None:
            return
        utilities, original, ours = self._orca_classifier
        self._orca_classifier = None
        try:
            if utilities._get_text_insertion_event_reason is ours:
                utilities._get_text_insertion_event_reason = staticmethod(original)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"cannot unhush Orca: {type(error).__name__}: {error}")

    def _owns_output(self, event) -> bool:
        """Whether this add-on, not Orca, is to read this command output."""

        settings = self._settings()
        if not getattr(settings, "own_command_output", True):
            return False
        if not getattr(settings, "autoread", True):
            # Nothing here would read it, so Orca must.
            return False
        if not self._last_key_was_return():
            # Tab completion and history recall are Orca's to present.
            return False
        return self._from_watched_terminal(event)

    @staticmethod
    def _last_key_was_return() -> bool:
        try:
            from orca import input_event_manager

            return input_event_manager.get_manager().last_event_was_return()
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"return check failed: {type(error).__name__}: {error}")
            return False

    @staticmethod
    def _refresh_braille(source) -> None:
        """Ask Orca for the braille refresh an overruled insertion skips."""

        try:
            from orca import script_manager

            script = script_manager.get_manager().get_active_script()
            if script is not None:
                script.update_braille(source)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"braille refresh failed: {type(error).__name__}: {error}")

    def _is_claimed_frame(self, event) -> bool:
        """Whether Orca is asking about a frame of the spinner now running."""

        if not self._spinner_sound():
            return False
        text = getattr(event, "any_data", None)
        offset = getattr(event, "detail1", None)
        if not isinstance(text, str) or offset is None:
            return False
        # A lone frame character is a frame whether or not the tracker has
        # met it yet. Which listener hears an event first is not ours to
        # choose -- measured, the other one did -- and without this the
        # first frame of every spinner is read before the rest fall quiet.
        if not (
            (len(text) == 1 and is_frame(text))
            or self._spinner.claims(text, offset, time.monotonic())
        ):
            return False
        return self._from_watched_terminal(event)

    def _sync_spinner_sound(self) -> None:
        """Make the sound match whether a spinner is spinning."""

        path = self._spinner_sound()
        wanted = (
            bool(path)
            and not self._reader.quiet
            and self._spinner.spinning(time.monotonic())
        )
        if wanted and not self._sounding:
            if self._player is None:
                from .sound import LoopPlayer

                self._player = LoopPlayer()
            percent = getattr(self._settings(), "spinner_volume", 100)
            if self._player.play(path, max(0, min(100, int(percent))) / 100.0):
                self._sounding = True
                log.debug("spinner: sound on")
                if not self._spinner_poll_id:
                    self._spinner_poll_id = GLib.timeout_add(
                        SPINNER_POLL_MS, self._poll_spinner
                    )
        elif not wanted and self._sounding:
            self._silence_spinner()

    def _poll_spinner(self) -> bool:
        """Stop the sound once the spinner has. Runs on the main loop."""

        try:
            self._sync_spinner_sound()
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"_poll_spinner: {type(error).__name__}: {error}")
            self._silence_spinner()
        if self._sounding:
            return True
        self._spinner_poll_id = 0
        return False

    def _silence_spinner(self) -> None:
        """Stop the spinner sound, if it is sounding."""

        if self._sounding and self._player is not None:
            self._player.pause()
            log.debug("spinner: sound off")
        self._sounding = False

    # --- flushing ---

    def _flush_delay_ms(self) -> int:
        settings = self._settings()
        return max(20, int(getattr(settings, "flush_ms", 150) or 150))

    def _schedule_flush(self) -> None:
        """Arm the flush timer, if it is not already armed.

        One-shot and re-armed from its own callback rather than a repeating
        interval, so a quiet terminal costs nothing.
        """

        if self._flush_id:
            return
        self._flush_id = GLib.timeout_add(self._flush_delay_ms(), self._flush)

    def _cancel_flush(self) -> None:
        if self._flush_id:
            try:
                GLib.source_remove(self._flush_id)
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            self._flush_id = 0

    def _flush(self) -> bool:
        """Speak what the reader decided. Runs on the main loop."""

        self._flush_id = 0
        try:
            mode = getattr(self._settings(), "speech_mode", "queue")
            self._present(self._reader.flush(time.monotonic()), mode)
            self._check_regions()
            if self._reader.holding:
                # An unterminated line is still waiting. Nothing else will
                # re-arm the timer: a shell writes its prompt without a
                # newline and the next insertion is typing echo, which is
                # filtered out, so the prompt would sit in the buffer and
                # its "finished" would surface inside the next command's
                # output.
                self._schedule_flush()
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"_flush: {type(error).__name__}: {error}")
        return False

    def _check_regions(self) -> None:
        """Report any watched region whose text has changed."""

        if self._regions is None or not self._regions.names():
            return
        lines = self._focused_terminal_lines()
        if lines is None:
            return
        changes = self._regions.changes(lines)
        # The region's name is only worth saying when more than one is
        # being watched: with a single region the reader knows what they
        # marked, and "lines 1 to 40:" before every new line of content is
        # just noise. Orca+Ctrl+E names them on demand either way.
        name_them = len(self._regions.names()) > 1
        for name, added in changes:
            if not added:
                self._speak(f"{name} cleared")
                continue
            for index, line in enumerate(added):
                self._speak(
                    f"{name}: {line}" if name_them and index == 0 else line
                )

    @staticmethod
    def _focused_terminal_lines() -> list[str] | None:
        """The focused terminal's text as lines, or None if there is none."""

        try:
            from orca import focus_manager
            from orca.ax_object import AXObject
            from orca.ax_text import AXText

            obj = focus_manager.get_manager().get_locus_of_focus()
            if obj is None or AXObject.get_role(obj) != Atspi.Role.TERMINAL:
                return None
            whole = AXText.get_all_text(obj)
            return whole.split("\n") if whole else []
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"terminal text unreadable: {type(error).__name__}: {error}")
            return None

    def speak(self, message: str) -> None:
        """Say something through the same path as terminal output.

        Public so that the Claude Code reply watcher can use it: one
        speaker, one voice, and Orca's own settings.
        """

        self._speak(message)

    @staticmethod
    def _speak(message: str) -> None:
        """Say one thing, without touching braille.

        ``speak_message`` rather than ``present_message``: the latter also
        flashes the text in braille, and flashing every chunk of build
        output would destroy the braille line the reader is reading.
        """

        if not message:
            return
        try:
            from orca import presentation_manager
            from orca.enums import VoiceType

            presentation_manager.get_manager().speak_message(message, VoiceType.DEFAULT)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"speak failed: {type(error).__name__}: {error}")
