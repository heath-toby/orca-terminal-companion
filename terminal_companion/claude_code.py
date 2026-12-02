"""Recognising Claude Code's own interface, so it is not read as output.

Claude Code is a full-screen program, so autoread hears its chrome as well
as its content: the spinner, the elapsed-time counter, the mode line, the
hints. Measured on a live screen, that chrome outnumbered the actual
replies.

**Why a filter rather than a marked region.** Marking the content area was
the obvious answer and it nearly works -- a region is a fixed window and
content scrolls through it, which the multiset diff handles, so reply
length does not matter. What defeats it is the boundary. Three samples of
a live screen four seconds apart showed the volatile block between content
and chrome being two rows deep in one and three in the others. A region
ending at a fixed row therefore has about a row of slack, and when the
block shrinks the last line of a reply falls outside the region and is
silently lost. A filter has no geometry to get wrong.

**Why it only runs when Claude Code is on screen.** These patterns would
eat legitimate output elsewhere: a line of a file reading ``(see above)``,
or a shell script's ``/usr/bin``. So the filter is inert until it has seen
Claude Code's mode line, which that program redraws constantly, and goes
inert again shortly after it stops appearing. Nothing has to know a pid or
a session id.

Pure except for that timer, and the clock is passed in.
"""

from __future__ import annotations

import re

#: The line that says we are looking at Claude Code. It redraws whenever
#: anything happens, so seeing it is a reliable "this is Claude Code now".
MARKER = re.compile(
    r"auto mode on|shift\+tab to cycle|esc to interrupt", re.IGNORECASE
)

#: How long the marker keeps the filter awake. Long enough to span a quiet
#: moment while Claude thinks, short enough that leaving Claude Code stops
#: the filtering before the reader notices output going missing.
DEFAULT_LINGER = 20.0

#: A spinner: one capitalised word ending in an ellipsis, optionally with
#: an elapsed time. Matched by *shape*, because the verbs are a long and
#: changing list -- Cogitating, Polishing, Hyperspacing, Running.
_SPINNER = re.compile(r"^[A-Z][a-z]+(?:…|\.\.\.)(?:\s*\(\d+s\))?$")

#: A parenthesised hint or timer, alone on its line. Deliberately narrow:
#: it must mention a key, a duration or an interrupt, so that ordinary
#: parenthesised prose is not swallowed.
_HINT = re.compile(
    r"^\((?=.*(?:ctrl\+|shift\+|esc\b|\d+s\b|tab\b))[^)]*\)$", re.IGNORECASE
)

#: "... +9 lines (ctrl+o to expand)" and its relatives.
_MORE_LINES = re.compile(r"(?:…|\.\.\.)?\s*\+\d+\s+lines?\b", re.IGNORECASE)

#: The mode line itself, and the other fixed furniture.
_MODE_LINE = re.compile(
    r"auto mode on|shift\+tab to cycle|esc to interrupt|"
    r"ctrl\+b to run in background|ctrl\+o to expand",
    re.IGNORECASE,
)

#: A tip, which Claude Code shows while idle.
_TIP = re.compile(r"^Tip:\s", re.IGNORECASE)

#: A bare slash command echoed on its own line, such as "/rc".
_SLASH = re.compile(r"^/[a-z][a-z0-9-]{0,24}$")

#: A spinner verb with a timer and nothing else, e.g. "Running...  (8s)".
_ELAPSED = re.compile(r"^\(\s*\d+s(?:\s*[^)]*)?\)$")

#: A status row: one of Claude Code's indicator glyphs at the start of the
#: line. The filled circle prefixes the git branch, the hollow one a
#: running task. Measured from a live screen: "\u25cf main" and
#: "\u25cb  code-review Reading Orca's command.py running".
#: U+25EF LARGE CIRCLE is the one Claude Code actually uses for a running
#: task -- measured, not guessed; U+25CB was the obvious wrong assumption.
_STATUS_ROW = re.compile(
    r"^[\u25cf\u25cb\u25ef\u25c9\u25ce\u2713\u2717\u23fa\u2022]\s"
)

#: A bare sigil alone on a line: Claude Code's own input prompt. Safe to
#: drop only because this whole filter is inert unless Claude Code is on
#: screen -- elsewhere a lone "$" is the shell prompt, and the prompt
#: detection in prompts.py is what handles that.
_BARE_SIGIL = re.compile(r"^[$>#%\u276f\u279c]$")

_PATTERNS = (
    _SPINNER, _HINT, _MORE_LINES, _MODE_LINE, _TIP, _SLASH, _ELAPSED,
    _BARE_SIGIL, _STATUS_ROW,
)


def is_chrome(line: str) -> bool:
    """Whether ``line`` is Claude Code's interface rather than its content.

    Pattern matching only; it does not ask whether Claude Code is running.
    :meth:`ClaudeCodeFilter.should_drop` is the one to call.
    """

    stripped = line.strip()
    if not stripped:
        return False
    return any(pattern.search(stripped) for pattern in _PATTERNS)


class ClaudeCodeFilter:
    """Drops Claude Code's chrome, but only while Claude Code is on screen."""

    def __init__(self, linger: float = DEFAULT_LINGER) -> None:
        self.linger = linger
        self._last_marker: float | None = None

    def observe(self, line: str, now: float) -> None:
        """Notice the marker. Must be called for *every* line, chrome
        included, or the filter falls asleep while it is working."""

        if MARKER.search(line):
            self._last_marker = now

    def active(self, now: float) -> bool:
        """Whether Claude Code has been seen recently enough to filter."""

        if self._last_marker is None:
            return False
        return (now - self._last_marker) <= self.linger

    def should_drop(self, line: str, now: float) -> bool:
        """Whether to say nothing about this line."""

        return self.active(now) and is_chrome(line)

    def reset(self) -> None:
        """Forget having seen Claude Code."""

        self._last_marker = None
