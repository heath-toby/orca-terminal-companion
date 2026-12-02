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
Orca does present well alone. Nothing is monkeypatched, so nothing breaks
when Orca's internals move.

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
from .reader import Reader, should_interrupt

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


class TerminalWatcher:
    """Watches terminals and speaks what the reader decides to say."""

    def __init__(self, reader: Reader, settings_source=None) -> None:
        """
        Args:
            reader: decides what the collected output should say.
            settings_source: called with no arguments for the live settings;
                read afresh each time so a changed preference takes effect
                without a reload.
        """

        self._reader = reader
        self._settings = settings_source or (lambda: None)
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
        log.debug("listening for terminal output")
        return True

    def uninstall(self) -> None:
        """Stop listening and cancel any pending flush."""

        self._cancel_flush()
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
            if not self._wanted(event):
                return
            text = self._inserted_text(event)
            if not text:
                return
            if self._reader.quiet and self._keypress_since_quiet():
                self._reader.disarm_quiet()
                log.debug("resumed after keypress")
            self._reader.add(text, getattr(event, "detail1", None))
            self._schedule_flush()
        except Exception as error:  # pylint: disable=broad-exception-caught
            # An exception here would fire on every character of output.
            log.debug(f"_on_insert: {type(error).__name__}: {error}")

    def _wanted(self, event) -> bool:
        """Whether this event is terminal output we should read."""

        from orca.ax_object import AXObject

        if AXObject.get_role(event.source) != Atspi.Role.TERMINAL:
            return False

        settings = self._settings()
        if settings is not None and getattr(settings, "focused_only", True):
            from orca import focus_manager

            focus = focus_manager.get_manager().get_locus_of_focus()
            if focus is not None and focus != event.source:
                return False

        if self._is_echo_or_already_spoken(event):
            return False
        return True

    def _is_echo_or_already_spoken(self, event) -> bool:
        """Whether Orca speaks this already, or it is the reader's own typing."""

        try:
            from orca.event_utilities import EventUtilities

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
            for index, utterance in enumerate(self._reader.flush(time.monotonic())):
                if should_interrupt(mode, index, utterance.kind):
                    self._interrupt()
                self._speak(utterance.text)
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
