"""Turning a terminal's text insertions into something worth speaking.

This module is deliberately free of Orca and AT-SPI imports: everything
here is a pure function of the text that arrived, so it can be tested
without a screen reader, a terminal or a display.

The job is harder than "speak what appeared". A terminal emits text in
whatever sized pieces the program happened to write, so a single line of
build output can arrive as a dozen insertions, and a progress bar can
arrive as hundreds. Speaking each piece as it lands gives stutter;
speaking everything gives a flood that cannot be interrupted usefully.
So insertions are accumulated, split into lines, and the lines are
filtered before any of it reaches speech.
"""

from __future__ import annotations

import re

#: Collapse runs of this many identical characters or more. Terminals draw
#: rules and bars out of repeated glyphs, and "light horizontal" said two
#: hundred times is both useless and uninterruptible.
REPEAT_THRESHOLD = 4

#: Beyond this many characters in one flush, speak a summary instead. A
#: command that dumps a file should not commit the reader to minutes of
#: speech they then have to interrupt.
DEFAULT_MAX_CHARACTERS = 1000

#: Control characters that carry no meaning once the terminal has acted on
#: them. Backspace and carriage return are handled separately, since they
#: change what the line *says*.
_STRIPPED = str.maketrans(
    {c: None for c in range(0x20) if c not in (0x09, 0x0A, 0x0D)} | {0x7F: None}
)

#: An ANSI escape sequence. VTE normally acts on these rather than putting
#: them in the accessible text, but a program that writes a malformed one,
#: or text piped from a file, can leave them behind.
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")

_WHITESPACE_ONLY = re.compile(r"^[\s⠀]*$")


def strip_control(text: str) -> str:
    """``text`` without escape sequences or meaningless control characters."""

    return _ANSI.sub("", text).translate(_STRIPPED)


def apply_overwrites(line: str) -> str:
    """What a line reads as once its own backspaces and carriage returns
    have been applied.

    A progress bar redraws itself by returning to the start of the line and
    writing over it, so the earlier text was never meant to be read. The
    same goes for a backspace: the character before it is gone. Applying
    them here means the rest of the module only ever sees final text.
    """

    # A CRLF line arrives here as "text\r", because to_lines splits on \n
    # first. Without dropping that one trailing carriage return, the \r
    # clears the whole line and every CRLF-terminated line is silently
    # discarded -- to_lines("hello\r\nworld\r\n") returned [].
    if line.endswith("\r"):
        line = line[:-1]
    out: list[str] = []
    for char in line:
        if char == "\r":
            out.clear()
        elif char == "\b":
            if out:
                out.pop()
        else:
            out.append(char)
    return "".join(out)


def collapse_repeats(text: str, threshold: int = REPEAT_THRESHOLD) -> str:
    """Replace a run of one repeated character with a spoken count.

    ``----------`` becomes ``10 hyphen-minus``-ish once the speech layer
    names the character; what matters here is that it stops being 10
    separate things to say. Spaces are left alone: they are word
    separators, not content.
    """

    if threshold < 2:
        return text

    def _replace(match: re.Match[str]) -> str:
        run = match.group(0)
        # The character first, then the count: "equals sign 80 times" is
        # English, "80 times equals sign" is not.
        return f" {run[0]} {len(run)} times "

    return re.sub(r"([^\s⠀])\1{%d,}" % (threshold - 1), _replace, text)


def is_speakable(line: str) -> bool:
    """Whether a line has anything in it worth saying."""

    return not _WHITESPACE_ONLY.match(line)


def to_lines(text: str) -> list[str]:
    """``text`` as the lines a reader should hear, in order.

    Trailing newlines do not create an empty final line, and a run of
    blank lines becomes one break rather than several silences.
    """

    cleaned = strip_control(text)
    lines = [apply_overwrites(line) for line in cleaned.split("\n")]
    kept: list[str] = []
    for line in lines:
        if is_speakable(line):
            kept.append(line.strip())
        elif kept and kept[-1] != "":
            kept.append("")
    while kept and kept[-1] == "":
        kept.pop()
    return kept


def summarize(lines: list[str], max_characters: int) -> list[str]:
    """``lines``, or a shorter stand-in when there is too much to speak.

    The first line is kept, because it is usually the one that says what
    happened; the count that follows tells the reader how much they are
    not hearing, so they can review it if they want it.
    """

    total = sum(len(line) + 1 for line in lines)
    if total <= max_characters:
        return lines
    head = next((line for line in lines if line), "")
    remaining = len([line for line in lines if line]) - (1 if head else 0)
    if remaining <= 0:
        return [head[:max_characters]]
    plural = "line" if remaining == 1 else "lines"
    return [head[:max_characters], f"and {remaining} more {plural}"]
