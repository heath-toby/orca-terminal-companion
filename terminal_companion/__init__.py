"""Terminal Companion for Orca.

Brings to a graphical terminal the things a TTY screen reader like Fenrir
does and Orca does not: reading new output as it arrives, going quiet on
demand, announcing progress bars that were drawn in text, telling you when
a command has finished, and watching a chosen part of the screen.

Why any of this is needed: Orca receives a terminal's output and decides
not to speak it. In ``scripts/default.py`` an insertion is spoken only when
a cause can be attributed to it, and output from a running command has no
cause -- "DEFAULT: Not speaking inserted string due to lack of cause". The
repaints Orca *does* present (arrowing through history, paging in a pager)
are left to it; this add-on speaks the rest.

Orca user extension, for Orca 51 and later. Install to $XDG_DATA_HOME/orca/extensions/ and
approve with ``orca --approve-extension terminal_companion``; Orca re-checks
the hash of every file in the package on each start, so re-approve after
editing. The debug log lives outside the package for exactly that reason --
see ``log.DIRECTORY``.

Copyright (C) Toby Heath and contributors.

This program is free software: you can redistribute it and/or modify it
under the terms of the GNU General Public License as published by the Free
Software Foundation, either version 3 of the License, or (at your option)
any later version. It is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY, without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General
Public License for more details. You should have received a copy of it
along with this program; if not, see <https://www.gnu.org/licenses/>.
"""

__version__ = "1.8.1"

from typing import Any

from orca import gsettings_registry
from orca.extension import Extension
from orca.extension_preferences import ExtensionPreference, ExtensionPreferenceKind as Kind

from . import log
from .claude_hook import (
    DEFAULT_REPLY_MAX,
    ON_REPLY_ANNOUNCE,
    ON_REPLY_OFF,
    ON_REPLY_READ,
    ReplyWatcher,
)
from .monitor import (
    DEFAULT_ANNOUNCE_DELTA,
    DEFAULT_ANNOUNCE_INTERVAL,
    DEFAULT_REDRAW_WINDOW,
    ProgressMonitor,
)
from .output import DEFAULT_MAX_CHARACTERS
from .reader import (
    PROGRESS_BEEP,
    PROGRESS_BOTH,
    PROGRESS_SPEAK,
    SPEECH_BATCH,
    SPEECH_LINE,
    SPEECH_QUEUE,
    Reader,
    ReaderSettings,
)
from .regions import (
    Region,
    RegionSet,
    describe_span,
    line_index_for_offset,
    region_from_marks,
)
from .watcher import TerminalWatcher

_NAMESPACE = gsettings_registry.GSettingsRegistry.sanitize_gsettings_path(
    "terminal_companion"
)


class _LiveSettings:
    """The settings the watcher and reader read, refreshed from dconf.

    A plain object rather than the extension itself, so the pure modules
    never import Orca.
    """

    def __init__(self, extension: "TerminalCompanion") -> None:
        self._extension = extension

    def __getattr__(self, name: str) -> Any:
        value = self._extension.setting(name)
        if value is None:
            # Raise rather than return None, so that the watcher's
            # getattr(settings, "flush_ms", 150) falls back to its own
            # default. Returning None would make every such default
            # unreachable and quietly disable the check it guards.
            raise AttributeError(name)
        return value


class TerminalCompanion(Extension):
    """Reads a terminal the way a console screen reader would."""

    NAME = "Terminal Companion"
    DESCRIPTION = (
        "Reads new terminal output as it arrives, announces progress bars drawn in "
        "text, says when a command has finished, and can watch part of the screen."
    )
    VERSION = "1.8.1"  # keep in sync with __version__; read by AST, must be a literal
    AUTHOR = "Toby Heath"
    WEBSITE = "https://github.com/heath-toby/orca-terminal-companion"
    GROUP_LABEL = "Terminal Companion"

    #: Defaults, and the order they appear in Orca's preferences dialog.
    _PREFERENCES: tuple[tuple[str, str, Any, Any], ...] = (
        ("autoread", "Read new terminal output as it arrives", True, Kind.BOOLEAN),
        ("focused_only", "Only read the terminal that has focus", True, Kind.BOOLEAN),
        ("speak_progress", "Announce progress bars drawn in text", True, Kind.BOOLEAN),
        ("progress_mode", "How progress is announced", PROGRESS_BEEP, Kind.ENUM),
        ("emerge_sounds", "Play sounds for emerge's jobs line instead of reading it",
         True, Kind.BOOLEAN),
        ("heartbeat",
         "Tick instead of reading when a command floods the terminal", True,
         Kind.BOOLEAN),
        ("heartbeat_interval", "Seconds between ticks", 3.0, Kind.FLOAT),
        ("sound_volume", "Volume of progress, job and tick sounds (percent)", 60,
         Kind.INTEGER),
        ("own_command_output",
         "Read a command's output here rather than leaving it to Orca after Enter",
         True, Kind.BOOLEAN),
        ("announce_finished", "Say when a command has finished", True, Kind.BOOLEAN),
        ("finished_after", "Only for commands that ran at least this long (seconds)",
         2.0, Kind.FLOAT),
        ("spinner_sound",
         "Sound file to play while a spinner is spinning (empty for none)", "",
         Kind.PATH),
        ("spinner_volume", "Volume of the spinner sound (percent)", 100,
         Kind.INTEGER),
        ("collapse_repeats", "Shorten runs of a repeated character", True, Kind.BOOLEAN),
        ("filter_claude_chrome",
         "Ignore Claude Code's own interface when it is on screen", True,
         Kind.BOOLEAN),
        ("claude_on_reply", "When Claude Code finishes a reply",
         ON_REPLY_OFF, Kind.ENUM),
        ("claude_reply_max", "Cut a read reply after this many characters",
         DEFAULT_REPLY_MAX, Kind.INTEGER),
        ("allow_bare_sigil", "Treat a bare $ or # as a prompt", False, Kind.BOOLEAN),
        ("speech_mode", "How new output meets speech already in progress",
         SPEECH_QUEUE, Kind.ENUM),
        ("flush_ms", "Wait this many milliseconds before reading", 150, Kind.INTEGER),
        ("max_characters", "Summarise output longer than this", DEFAULT_MAX_CHARACTERS,
         Kind.INTEGER),
        ("announce_interval", "Seconds between progress announcements",
         DEFAULT_ANNOUNCE_INTERVAL, Kind.FLOAT),
        ("announce_delta", "Percentage points of change worth announcing",
         DEFAULT_ANNOUNCE_DELTA, Kind.FLOAT),
        ("redraw_window", "Seconds within which a redraw counts as a bar",
         DEFAULT_REDRAW_WINDOW, Kind.FLOAT),
        ("repeat_window", "Seconds within which a repeated line is a repaint",
         2.0, Kind.FLOAT),
        ("prompt_patterns", "Extra prompt patterns (regular expressions)", [],
         Kind.STRING_LIST),
        ("debug", "Log diagnostics to terminal-companion/debug.log", False, Kind.BOOLEAN),
    )

    def __init__(self) -> None:
        super().__init__()
        self._reader: Reader | None = None
        self._watcher: TerminalWatcher | None = None
        self._regions = RegionSet()
        self._replies: ReplyWatcher | None = None
        #: The first line of an area being marked, or None.
        self._pending_mark: int | None = None

    # --- settings ---

    def setting(self, name: str) -> Any:
        """One preference's live value, or its default."""

        for key, _label, default, _kind in self._PREFERENCES:
            if key == name:
                try:
                    value = self.settings.get(key, default)
                except Exception:  # pylint: disable=broad-exception-caught
                    return default
                return default if value is None else value
        return None

    def get_preferences(self) -> list[ExtensionPreference]:
        """Orca's generated dialog renders all of these kinds well.

        Unlike Clock, this add-on has nothing to preview or test, so there
        is no reason to hand-write a dialog: every setting here is a
        boolean, a number or a list of strings.
        """

        options = {
            "claude_on_reply": (
                (ON_REPLY_OFF, "Nothing -- autoread has already read it"),
                (ON_REPLY_ANNOUNCE, "Say that a reply has arrived"),
                (ON_REPLY_READ, "Read the reply out"),
            ),
            "progress_mode": (
                (PROGRESS_BEEP, "A tone, and the figure at each quarter"),
                (PROGRESS_SPEAK, "The figure, spoken"),
                (PROGRESS_BOTH, "A tone and the figure"),
            ),
            "speech_mode": (
                (SPEECH_QUEUE, "Queue it, so nothing is cut off"),
                (SPEECH_BATCH, "Let a new burst cut off the one before"),
                (SPEECH_LINE, "Let every line cut off the one before"),
            ),
        }
        return [
            ExtensionPreference(
                key=key, label=label, default=default, kind=kind,
                options=options.get(key, ()),
            )
            for key, label, default, kind in self._PREFERENCES
        ]

    def _reader_settings(self) -> ReaderSettings:
        return ReaderSettings(
            autoread=bool(self.setting("autoread")),
            speak_progress=bool(self.setting("speak_progress")),
            announce_finished=bool(self.setting("announce_finished")),
            collapse_repeats=bool(self.setting("collapse_repeats")),
            max_characters=max(80, int(self.setting("max_characters"))),
            prompt_patterns=tuple(self.setting("prompt_patterns") or ()),
            allow_bare_sigil=bool(self.setting("allow_bare_sigil")),
            speech_mode=str(self.setting("speech_mode")),
            finished_after=max(0.0, float(self.setting("finished_after"))),
            filter_claude_chrome=bool(self.setting("filter_claude_chrome")),
            repeat_window=max(0.0, float(self.setting("repeat_window"))),
            progress_mode=str(self.setting("progress_mode")),
            emerge_sounds=bool(self.setting("emerge_sounds")),
            heartbeat=bool(self.setting("heartbeat")),
            heartbeat_interval=max(0.5, float(self.setting("heartbeat_interval"))),
        )

    def _refresh(self) -> None:
        """Push current settings into the reader, its monitor and the log."""

        log.set_enabled(bool(self.setting("debug")))
        if self._reader is None:
            return
        self._reader.settings = self._reader_settings()
        self._reader.monitor.redraw_window = float(self.setting("redraw_window"))
        self._reader.monitor.announce_interval = float(self.setting("announce_interval"))
        self._reader.monitor.announce_delta = float(self.setting("announce_delta"))

    # --- lifecycle ---

    def on_ready(self) -> None:
        """Start watching once Orca is up."""

        self._start()

    def on_enabled(self) -> None:
        self._start()

    def on_disabled(self) -> None:
        self._stop()

    def on_shutdown(self) -> None:
        # Deliberately minimal: orca --replace SIGKILLs the outgoing
        # instance, so on_shutdown may never run and nothing may depend on
        # it for correctness.
        self._stop()

    def _start(self) -> None:
        if self._watcher is not None and self._watcher.installed:
            self._refresh()
            return
        self._reader = Reader(
            settings=self._reader_settings(),
            monitor=ProgressMonitor(
                redraw_window=float(self.setting("redraw_window")),
                announce_interval=float(self.setting("announce_interval")),
                announce_delta=float(self.setting("announce_delta")),
            ),
        )
        # A *callable*, not the object. TerminalWatcher's contract is
        # settings_source() -- it calls it to get fresh settings on every
        # event. Passing the object itself raised TypeError on the first
        # insertion ("_LiveSettings is not callable"; implicit
        # special-method lookup bypasses __getattr__), the watcher's broad
        # except swallowed it, and nothing was ever read: autoread,
        # progress, finished and regions were all dead on a real install.
        live = _LiveSettings(self)
        self._watcher = TerminalWatcher(self._reader, lambda: live)
        self._watcher.set_regions(self._regions)
        log.set_enabled(bool(self.setting("debug")))
        if self._watcher.install():
            log.debug(f"terminal companion {self.VERSION} started")

        # The Claude Code Stop hook's drop directory. Watched whatever the
        # setting says, so that switching the setting on takes effect
        # without a reload; what to *say* is decided when a payload lands.
        self._replies = ReplyWatcher(self._speak_reply, live)
        self._replies.install()

    def _stop(self) -> None:
        if self._replies is not None:
            self._replies.uninstall()
        self._replies = None
        if self._watcher is not None:
            self._watcher.uninstall()
        self._watcher = None
        self._reader = None
        log.close()

    def _speak_reply(self, message: str) -> None:
        """Say a finished reply, unless the reader has asked for quiet.

        Routed through the watcher rather than spoken directly so that
        Orca+Ctrl+Q silences this as it silences everything else -- a
        reply announced at someone who has just asked for silence is the
        opposite of helpful.
        """

        if self._reader is not None and self._reader.quiet:
            log.debug("finished reply not spoken: quiet")
            return
        if self._watcher is not None:
            self._watcher.speak(message)

    # --- commands ---

    def _get_commands(self) -> list:
        """This extension's keyboard commands.

        The one hook Orca does not wrap in a try/except, so it must not be
        able to raise: everything it touches is a literal or an import.
        """

        from orca import command_manager, keybindings

        def binding(key: str):
            return keybindings.KeyBinding(key, keybindings.ORCA_CTRL_MODIFIER_MASK)

        def command(name: str, key: str, description: str, function):
            return command_manager.KeyboardCommand(
                name=name,
                function=function,
                group_label=self.GROUP_LABEL,
                description=description,
                desktop_keybinding=binding(key),
                laptop_keybinding=binding(key),
            )

        # Orca itself binds Orca+Ctrl with j, k, l, m, o, s, u, the arrows,
        # Return, space and bracketright; Toby's other add-ons hold a, c
        # and i. These five were checked free against all of that -- a
        # clash would silently shadow one of Orca's own commands.
        return [
            command("terminalCompanionToggleAutoread", "r",
                    "Toggle reading new terminal output", self._toggle_autoread),
            command("terminalCompanionQuiet", "q",
                    "Be quiet until the next keypress", self._quiet),
            command("terminalCompanionWatchLine", "w",
                    "Watch the terminal's last line for changes", self._watch_last_line),
            command("terminalCompanionMarkArea", "b",
                    "Mark the start, then the end, of an area to watch",
                    self._mark_area),
            command("terminalCompanionListRegions", "e",
                    "List the watched regions", self._list_regions),
            command("terminalCompanionClearRegions", "t",
                    "Stop watching every region", self._clear_regions),
        ]

    # --- what the commands do ---

    @staticmethod
    def _say(message: str) -> None:
        from orca import presentation_manager

        presentation_manager.get_manager().present_message(message)

    def _toggle_autoread(self, _script=None, _event=None) -> bool:
        wanted = not bool(self.setting("autoread"))
        self.settings.set("autoread", wanted)
        self._refresh()
        self._say("Terminal autoread on" if wanted else "Terminal autoread off")
        return True

    def _quiet(self, _script=None, _event=None) -> bool:
        if self._watcher is None:
            self._say("Terminal Companion is not running")
            return True
        self._watcher.arm_quiet()
        self._say("Quiet until you press a key")
        return True

    def _watch_last_line(self, _script=None, _event=None) -> bool:
        """Watch the focused terminal's last line -- usually its status line."""

        lines = self._terminal_lines()
        if lines is None:
            self._say("Not in a terminal")
            return True
        if not lines:
            self._say("The terminal is empty")
            return True
        name = f"line {len(lines)}"
        self._regions.add(Region(name, len(lines) - 1, -1), lines)
        self._say(f"Watching {name}")
        return True

    def _review_line_index(self) -> int | None:
        """Which line of the focused terminal the review cursor is on.

        None when it cannot be determined, and the caller says why rather
        than guessing: marking the wrong line would be worse than refusing.

        Flat review must already be running. `get_or_create_context` will
        *build* a context when it cannot reuse one, which rebuilds the
        review model -- so it is only called once `is_active()` says there
        is a live one to return.
        """

        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            from orca import flat_review_presenter, focus_manager, script_manager
            from orca.ax_object import AXObject
            from orca.ax_text import AXText

            presenter = flat_review_presenter.get_presenter()
            if not presenter.is_active():
                return None

            obj = focus_manager.get_manager().get_locus_of_focus()
            if obj is None or AXObject.get_role(obj) != Atspi.Role.TERMINAL:
                return None

            # The script has to be handed over now. It used to default to
            # None -- ``get_or_create_context(script=None, is_panning=False)``
            # -- and upstream made it required, so calling this with no
            # arguments became "missing a required argument: 'script'". Flat
            # review is already active by this point, so the context exists
            # and the script only has to satisfy the parameter.
            script = script_manager.get_manager().get_active_script()
            if script is None:
                script = script_manager.get_manager().get_default_script()
            context = presenter.get_or_create_context(script)

            # The offset is into whatever flat review is *reviewing*, which
            # is not necessarily the focused terminal -- review can be
            # moved into a menu bar or the window title. Converting that
            # offset against the terminal's text would mark a wrong line
            # and say nothing about it, so the two must be the same object.
            reviewed = context.get_current_object()
            if reviewed is None or reviewed != obj:
                return None

            offset = context.get_current_line_start_offset()
            if offset is None:
                # The line is not a single text zone, so there is no offset
                # to convert. Refuse rather than mark something arbitrary.
                return None
            return line_index_for_offset(AXText.get_all_text(obj) or "", offset)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"_review_line_index: {type(error).__name__}: {error}")
            return None

    def _mark_area(self, _script=None, _event=None) -> bool:
        """Mark the start of an area, then its end, and watch what is between.

        Two presses rather than two keys: the first marks, the second
        closes. Pressing twice on the same line watches that one line,
        which is the common case.
        """

        line = self._review_line_index()
        if line is None:
            self._say(
                "Move flat review to the line first, inside a terminal"
            )
            return True

        if self._pending_mark is None:
            self._pending_mark = line
            self._say(f"Start marked at line {line + 1}")
            return True

        first, self._pending_mark = self._pending_mark, None
        name = describe_span(first, line)
        lines = self._terminal_lines() or []
        # Absolute line indices, deliberately. Anchoring a bottom-edge
        # mark to "the end" was tried and reverted: it turns a one-line
        # mark into a growing range, so marking the status line and then
        # letting the screen grow reported "status: ok\nstatus: busy".
        # A mark means the lines that were pointed at. "The last line,
        # whatever it is" is what the Orca+Ctrl+W preset is for.
        self._regions.add(region_from_marks(name, first, line), lines)
        self._say(f"Watching {name}")
        return True

    @staticmethod
    def _terminal_lines() -> list[str] | None:
        """The focused terminal's text as lines, trailing blanks removed."""

        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            from orca import focus_manager
            from orca.ax_object import AXObject
            from orca.ax_text import AXText

            obj = focus_manager.get_manager().get_locus_of_focus()
            if obj is None or AXObject.get_role(obj) != Atspi.Role.TERMINAL:
                return None
            lines = (AXText.get_all_text(obj) or "").split("\n")
            while lines and not lines[-1].strip():
                lines.pop()
            return lines
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"_terminal_lines: {type(error).__name__}: {error}")
            return None

    def _list_regions(self, _script=None, _event=None) -> bool:
        described = self._regions.describe_all()
        parts = list(described)
        if self._pending_mark is not None:
            parts.append(f"start marked at line {self._pending_mark + 1}, waiting for the end")
        self._say("; ".join(parts) if parts else "No regions are being watched")
        return True

    def _clear_regions(self, _script=None, _event=None) -> bool:
        count = len(self._regions.names())
        had_mark = self._pending_mark is not None
        self._pending_mark = None
        self._regions.clear()
        message = f"Stopped watching {count} region{'' if count == 1 else 's'}"
        if had_mark:
            message += ", and dropped the pending mark"
        self._say(message)
        return True
