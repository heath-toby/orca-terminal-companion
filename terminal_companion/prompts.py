"""Recognising a shell prompt, so we can tell when a command has finished.

Knowing where the prompt is answers the question autoread cannot: has the
thing I started actually stopped? Output going quiet means nothing -- a
compiler can think for a minute -- but a fresh prompt means the shell has
control again.

**Prompts are matched at the start of a line, not the end.** This is the
mistake worth avoiding: an idle prompt is ``[Toby@gpd]$`` with nothing
after it, but the moment a command is typed the same line reads
``[Toby@gpd]$ emerge --sync``. Anchoring at the end finds the first and
misses the second, which is every prompt that ever ran anything. Anchoring
at the start finds both.

Pure functions: no Orca, no AT-SPI, no display.
"""

from __future__ import annotations

import re

#: Prompt shapes recognised without configuration, and trusted by default.
#: Each is anchored at the start of the line and must be followed by
#: end-of-line or a space, so a prompt with a command after it matches.
#: Every one of these carries something a prompt has and ordinary text does
#: not: a user and host, or a real filesystem path.
DEFAULT_PATTERNS: tuple[str, ...] = (
    # [user@host]$ and [user@host dir]# -- Toby's own, and the Gentoo default
    r"^\[[^\]\s]+@[^\]]+\][$#%]",
    # user@host:~/dir$ -- the Debian and Ubuntu default
    r"^[\w.-]+@[\w.-]+:[^\s$#]*[$#%]",
    # ~/dir $ or /abs/path $ -- a path-only prompt. The path is required and
    # must start with ~ or /: allowing any word before the sigil makes
    # "63% /home" from df a prompt, which resets the command tracker on
    # every line of a disk-usage table.
    # No ">" in this sigil class: with it, an ordinary line containing a
    # shell redirect -- "/usr/bin/foo > /tmp/out" in a build log or a
    # catted script -- reads as a prompt, is never spoken, and resets the
    # command tracker so the genuine "finished" is lost.
    r"^(?:~[\w./~-]*|/[\w./-]*)\s*[$#%]",
)

#: Prompt shapes that are real but indistinguishable from ordinary text, so
#: they are **off unless asked for**. A bare "#" at the start of a line is a
#: comment in Python, shell, TOML, ini and most config files; a bare "$" is
#: how documentation writes an example command. Measured against 1140 lines
#: of real terminal output -- source files, man pages, emerge output -- the
#: bare sigils matched 34 lines, every one of them a comment or an example,
#: and none of them a prompt. Someone whose PS1 really is "$ " can switch
#: these on and accept the noise.
LOOSE_PATTERNS: tuple[str, ...] = (
    r"^[$#%>\u276f\u279c\u00bb]",
)

#: Compiled once; these are hot, being tried on every line of output.
_DEFAULTS = tuple(re.compile(p) for p in DEFAULT_PATTERNS)
_LOOSE = tuple(re.compile(p) for p in LOOSE_PATTERNS)

#: After the sigil there must be a space or the end of the line. Without
#: this, "#define FOO" and "$HOME is unset" read as prompts.
_FOLLOWED_BY = re.compile(r"^(?:\s|$)")


def _matches(pattern: re.Pattern[str], line: str) -> bool:
    match = pattern.match(line)
    if match is None:
        return False
    return bool(_FOLLOWED_BY.match(line[match.end():]))


def looks_like_prompt(
    line: str,
    extra_patterns: tuple[re.Pattern[str], ...] = (),
    exact_matches: tuple[str, ...] = (),
    allow_bare_sigil: bool = False,
) -> bool:
    """Whether ``line`` begins with something that looks like a prompt.

    ``exact_matches`` are compared against the stripped line, for a prompt
    too unusual to describe with a pattern. ``extra_patterns`` are tried
    before the built-in ones, so a configured prompt wins.
    """

    if not line:
        return False
    stripped = line.strip()
    if not stripped:
        return False
    if stripped in exact_matches:
        return True
    for pattern in extra_patterns:
        if _matches(pattern, line):
            return True
    if any(_matches(pattern, line) for pattern in _DEFAULTS):
        return True
    if allow_bare_sigil:
        return any(_matches(pattern, line) for pattern in _LOOSE)
    return False


def compile_patterns(patterns: tuple[str, ...] | list[str]) -> tuple[re.Pattern[str], ...]:
    """``patterns`` compiled, with the unusable ones dropped.

    A user-supplied pattern is not allowed to break autoread: a bad regex
    is skipped rather than raised, because the alternative is a screen
    reader that stops reading the terminal because of a typo in a setting.
    """

    compiled = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern))
        except re.error:
            continue
    return tuple(compiled)


def command_text(
    line: str,
    allow_bare_sigil: bool = False,
    extra_patterns: tuple[re.Pattern[str], ...] = (),
    exact_matches: tuple[str, ...] = (),
) -> str:
    """What was typed after the prompt on ``line``, or "" if nothing was.

    Used to say *which* command finished, which is the difference between
    "finished" and "emerge finished" when several terminals are busy.
    """

    if not looks_like_prompt(
        line, extra_patterns, exact_matches, allow_bare_sigil
    ):
        return ""
    stripped = line.strip()
    # The configured patterns must be scanned too, and first. Without them
    # a line matched *only* by a user's prompt_patterns yields "", which
    # PromptTracker then reads as a bare prompt -- reporting "finished" the
    # moment the command is typed, and never naming it.
    for pattern in (
        extra_patterns + _DEFAULTS + (_LOOSE if allow_bare_sigil else ())
    ):
        match = pattern.match(stripped)
        if match and _FOLLOWED_BY.match(stripped[match.end():]):
            return stripped[match.end():].strip()
    return ""


class PromptTracker:
    """Decides when a command has finished, from the lines going past.

    A prompt on its own is not news: sitting at an idle shell produces one
    and nothing has happened. What is news is a prompt arriving *after*
    output, which means whatever was running has stopped. So the tracker
    only reports a finish when it has seen real output since the last
    prompt.
    """

    def __init__(self) -> None:
        self._saw_output = False
        self._last_command = ""
        self._started_at: float | None = None
        #: How long the command that last finished had been running, or
        #: None when it could not be timed. Read after feed() reports a
        #: finish, so a caller can decline to announce a trivial command.
        self.last_duration: float | None = None

    def reset(self) -> None:
        """Forget what has been seen -- on a new terminal, or a new session."""

        self._saw_output = False
        self._last_command = ""
        self._started_at = None
        self.last_duration = None

    def feed(
        self,
        line: str,
        extra_patterns: tuple[re.Pattern[str], ...] = (),
        exact_matches: tuple[str, ...] = (),
        allow_bare_sigil: bool = False,
        now: float | None = None,
    ) -> str | None:
        """Report the finished command when ``line`` ends one, else None.

        The empty string is a meaningful return: a command finished, but we
        could not tell which. Callers must test for None, not falsiness.
        """

        if looks_like_prompt(line, extra_patterns, exact_matches, allow_bare_sigil):
            command = command_text(
                line, allow_bare_sigil, extra_patterns, exact_matches
            )
            if command:
                # A prompt with a command after it is the *start* of that
                # command, not the end of it.
                self._last_command = command
                self._saw_output = False
                self._started_at = now
                return None
            if self._saw_output:
                finished, self._last_command = self._last_command, ""
                self._saw_output = False
                self.last_duration = (
                    None
                    if now is None or self._started_at is None
                    else max(0.0, now - self._started_at)
                )
                self._started_at = None
                return finished
            return None
        if line.strip():
            self._saw_output = True
        return None
