"""Hearing from Claude Code when it has finished a reply.

Claude Code's ``Stop`` hook fires when a reply is complete, and its payload
carries ``last_assistant_message`` -- the finished text. The documentation
says to use that rather than reading the transcript, which is written
asynchronously and whose format is explicitly internal.

The hook cannot speak. Command hooks run without a controlling terminal and
are told to return ``systemMessage`` rather than write anywhere. So the
hook drops a small file into a runtime directory and this module, running
inside Orca, notices it and says what it contains. That keeps one speaker,
one voice and one set of settings: quiet mode silences this as it silences
everything else.

The parsing and the deciding are pure, so they are tested without a hook,
a terminal or a screen reader. Only the watching needs a main loop.
"""

from __future__ import annotations

import json
import os

#: Where the hook leaves its payloads. Under the runtime directory, which
#: is already private to the user and cleared on logout.
SUBDIRECTORY = os.path.join("orca-terminal-companion", "claude")

#: Do nothing when a reply finishes.
ON_REPLY_OFF = "off"
#: Say that a reply has arrived, without reading it.
ON_REPLY_ANNOUNCE = "announce"
#: Read the reply out.
ON_REPLY_READ = "read"

ON_REPLY_MODES = (ON_REPLY_OFF, ON_REPLY_ANNOUNCE, ON_REPLY_READ)

#: Beyond this many characters, a read reply is cut short. A long reply
#: read in full cannot be interrupted usefully, and the terminal still has
#: it on screen to review.
DEFAULT_REPLY_MAX = 1200

#: Said in `announce` mode.
ANNOUNCE_MESSAGE = "Claude has replied"


def drop_directory() -> str:
    """The directory the hook writes into."""

    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(runtime, SUBDIRECTORY)


def parse_payload(raw: str) -> dict:
    """What the hook wrote, as a dictionary, or {} if it is unusable.

    Defensive by design: the payload is produced by another program whose
    format is not ours, and a malformed one must leave the reader's speech
    working rather than raise inside a file monitor.
    """

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def reply_text(payload: dict) -> str:
    """The finished reply from a payload, or "".

    ``last_assistant_message`` is the documented field. Claude Code may
    send it as a plain string or as a list of content blocks, so both are
    accepted and anything else is ignored.
    """

    message = payload.get("last_assistant_message")
    if isinstance(message, str):
        return message.strip()
    if isinstance(message, list):
        parts = []
        for block in message:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts).strip()
    return ""


def what_to_say(payload: dict, mode: str, maximum: int = DEFAULT_REPLY_MAX) -> str:
    """What to speak for this payload, or "" to stay silent."""

    if mode == ON_REPLY_OFF:
        return ""
    text = reply_text(payload)
    if mode == ON_REPLY_ANNOUNCE:
        return ANNOUNCE_MESSAGE if text else ""
    if mode != ON_REPLY_READ:
        return ""
    if not text:
        return ""
    if maximum > 0 and len(text) > maximum:
        # Cut at a line boundary where there is one nearby, so the reader
        # is not left mid-sentence.
        cut = text.rfind("\n", 0, maximum)
        head = text[: cut if cut > maximum // 2 else maximum]
        return f"{head.rstrip()} and more"
    return text


class ReplyWatcher:
    """Notices the hook's payloads and hands the text to a callback.

    A Gio file monitor on the drop directory, so nothing polls and nothing
    blocks Orca's main loop. Each payload is read once and deleted, which
    doubles as the record of having handled it -- a file left behind would
    be announced again on the next change.
    """

    def __init__(self, say, settings_source=None) -> None:
        """
        Args:
            say: called with one string to speak.
            settings_source: called with no arguments for live settings.
        """

        self._say = say
        self._settings = settings_source or (lambda: None)
        self._monitor = None
        self._directory = drop_directory()

    @property
    def directory(self) -> str:
        """Where payloads are expected."""

        return self._directory

    def install(self) -> bool:
        """Start watching. True if the monitor was created."""

        from gi.repository import Gio

        from . import log

        if self._monitor is not None:
            return True
        try:
            os.makedirs(self._directory, mode=0o700, exist_ok=True)
            handle = Gio.File.new_for_path(self._directory)
            self._monitor = handle.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self._monitor.connect("changed", self._on_changed)
        except Exception as error:  # pylint: disable=broad-exception-caught
            log.debug(f"reply watcher install failed: {type(error).__name__}: {error}")
            self._monitor = None
            return False
        # Anything already waiting, from a reply that finished while Orca
        # was starting.
        self.drain()
        log.debug(f"watching {self._directory} for finished replies")
        return True

    def uninstall(self) -> None:
        """Stop watching."""

        from . import log

        if self._monitor is not None:
            try:
                self._monitor.cancel()
            except Exception as error:  # pylint: disable=broad-exception-caught
                log.debug(f"reply watcher cancel failed: {type(error).__name__}: {error}")
            self._monitor = None

    def _on_changed(self, _monitor, handle, _other, event_type) -> None:
        from gi.repository import Gio

        if event_type not in (
            Gio.FileMonitorEvent.CREATED,
            Gio.FileMonitorEvent.CHANGES_DONE_HINT,
            Gio.FileMonitorEvent.MOVED_IN,
        ):
            return
        self._handle(handle.get_path())

    def drain(self) -> None:
        """Handle every payload currently waiting."""

        try:
            names = sorted(os.listdir(self._directory))
        except OSError:
            return
        for name in names:
            if name.endswith(".json"):
                self._handle(os.path.join(self._directory, name))

    def _handle(self, path: str | None) -> None:
        """Read one payload, say what it calls for, and remove it."""

        from . import log

        if not path or not path.endswith(".json"):
            return
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                raw = handle.read()
        except OSError:
            return
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

        settings = self._settings()
        mode = getattr(settings, "claude_on_reply", ON_REPLY_OFF)
        maximum = getattr(settings, "claude_reply_max", DEFAULT_REPLY_MAX)
        message = what_to_say(parse_payload(raw), mode, maximum)
        if message:
            log.debug(f"finished reply: saying {len(message)} characters")
            self._say(message)
