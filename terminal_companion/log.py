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

ENABLED = os.environ.get("ORCA_TERMINAL_COMPANION_DEBUG", "").lower() in (
    "1",
    "true",
    "yes",
)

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

    if not ENABLED:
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
