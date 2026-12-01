"""The extension's debug log.

The log lives in Orca's data directory, **not** in the extension package:
Orca hashes every file in a package and compares the hashes at startup, so
a log written beside the code would un-approve the extension the first time
it was written to.

Off unless ``ORCA_TERMINAL_COMPANION_DEBUG`` is set, read once at import.
Stamps carry the date as well as the time, because an append-only log with
only clock times makes a time-window search match the wrong day.
"""

from __future__ import annotations

import os
import time

from gi.repository import GLib

#: Where the log goes. Outside the package, deliberately.
DIRECTORY = os.path.join(GLib.get_user_data_dir(), "orca", "terminal-companion")
PATH = os.path.join(DIRECTORY, "debug.log")

#: Roll at this size, keeping one previous file.
MAX_BYTES = 2 * 1024 * 1024

#: True when the environment asked for logging. Read once at import.
FROM_ENVIRONMENT = os.environ.get("ORCA_TERMINAL_COMPANION_DEBUG", "").lower() in (
    "1",
    "true",
    "yes",
)

#: True when the extension's own `debug` preference asks for it. Separate
#: from the environment so that ticking the box in Orca Preferences works
#: without a restart -- an env var read at import cannot.
_from_preference = False


def set_enabled(enabled: bool) -> None:
    """Switch logging on or off from the extension's preference."""

    global _from_preference
    _from_preference = bool(enabled)


def enabled() -> bool:
    """Whether anything would be written."""

    return FROM_ENVIRONMENT or _from_preference

_handle = None


def _open():
    """The log file, opening and rolling it if needed. None if unusable."""

    global _handle
    if _handle is not None:
        return _handle
    try:
        os.makedirs(DIRECTORY, exist_ok=True)
        if os.path.exists(PATH) and os.path.getsize(PATH) >= MAX_BYTES:
            os.replace(PATH, PATH + ".1")
        _handle = open(PATH, "a", encoding="utf-8", errors="replace")
        _handle.write(
            f"{time.strftime('%Y-%m-%d %H:%M:%S')} "
            f"--- terminal companion log opened (rolls at {MAX_BYTES:,} bytes) ---\n"
        )
        _handle.flush()
    except OSError:
        # A log that cannot be written must never stop the screen reader.
        _handle = None
    return _handle


def debug(message: str) -> None:
    """Append one stamped line, if logging was asked for."""

    if not enabled():
        return
    handle = _open()
    if handle is None:
        return
    try:
        handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
        handle.flush()
    except OSError:
        pass


def close() -> None:
    """Close the log, if it is open."""

    global _handle
    if _handle is not None:
        try:
            _handle.close()
        except OSError:
            pass
        _handle = None
