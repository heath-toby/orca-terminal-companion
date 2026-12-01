"""Deciding what a terminal's new output should actually say.

This is where the pieces meet. Insertions arrive in whatever sizes the
running program chose, are accumulated, and on each flush the accumulated
text is turned into the things a reader should hear:

1. A confirmed progress bar is announced as a percentage, and its repaints
   are *not* read as text.
2. A prompt returning after output means a command finished.
3. Everything else is spoken as lines, summarised when there is too much.

Both the clock and the speech call are injected, so the whole decision can
be tested without a screen reader, a terminal, a timer or a sleep. The only
thing this module does not decide is *when* to flush; that is a timer, and
it lives with the AT-SPI plumbing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .monitor import ProgressMonitor
from .progress import detect
from .output import DEFAULT_MAX_CHARACTERS, collapse_repeats, summarize, to_lines
from .prompts import PromptTracker, compile_patterns, looks_like_prompt


@dataclass
class ReaderSettings:
    """What the reader needs to know. Mirrors the extension's preferences."""

    autoread: bool = True
    speak_progress: bool = True
    announce_finished: bool = True
    collapse_repeats: bool = True
    max_characters: int = DEFAULT_MAX_CHARACTERS
    prompt_patterns: tuple[str, ...] = ()
    prompt_exact: tuple[str, ...] = ()
    allow_bare_sigil: bool = False
    #: Said when a command finishes and we could not tell which it was.
    finished_message: str = "finished"


@dataclass
class Reader:
    """Accumulates a terminal's output and decides what to say about it."""

    settings: ReaderSettings = field(default_factory=ReaderSettings)
    monitor: ProgressMonitor = field(default_factory=ProgressMonitor)
    prompts: PromptTracker = field(default_factory=PromptTracker)
    _buffer: str = field(default="", repr=False)
    _quiet_until_keypress: bool = field(default=False, repr=False)

    # --- the quiet key ---

    def arm_quiet(self) -> None:
        """Stop reading until the reader presses something.

        Fenrir calls this temp_disable_speech. The point is a terminal that
        has started shouting: you want it to stop *now*, and to start again
        when you choose, without having to remember to switch autoread back
        on. Anything buffered is dropped rather than saved up, because a
        backlog delivered later is not what "be quiet" meant.
        """

        self._quiet_until_keypress = True
        self._buffer = ""

    def disarm_quiet(self) -> bool:
        """Resume reading. True if it had actually been armed."""

        was_armed = self._quiet_until_keypress
        self._quiet_until_keypress = False
        return was_armed

    @property
    def quiet(self) -> bool:
        """Whether reading is currently suspended until a keypress."""

        return self._quiet_until_keypress

    # --- taking in output ---

    def add(self, text: str) -> None:
        """Accept an insertion. Nothing is spoken until :meth:`flush`."""

        if not text:
            return
        if self._quiet_until_keypress:
            return
        self._buffer += text

    def discard(self) -> None:
        """Throw away what has accumulated without speaking it."""

        self._buffer = ""

    def reset(self) -> None:
        """Forget everything: a new terminal, or a new session."""

        self._buffer = ""
        self.monitor.reset()
        self.prompts.reset()

    # --- deciding ---

    def flush(self, now: float) -> list[str]:
        """What to say about the output accumulated so far, in order.

        Returns an empty list when there is nothing to say, which is the
        common case: most flushes are a repaint of a progress bar, or
        whitespace, or output while quiet.
        """

        text, self._buffer = self._buffer, ""
        if not text or self._quiet_until_keypress:
            return []

        extra = compile_patterns(self.settings.prompt_patterns)
        exact = tuple(self.settings.prompt_exact)
        spoken: list[str] = []
        plain: list[str] = []

        for line in to_lines(text):
            if not line:
                continue

            # A bar we have already confirmed: announce the value, never the
            # line. Checked before the monitor is fed, so that a repaint
            # which is throttled away still does not get read as text.
            known_bar = self.monitor.is_progress_line(line)
            progress = self.monitor.feed(line, now)
            if progress is not None:
                if self.settings.speak_progress:
                    plain, spoken = self._drain(plain, spoken)
                    spoken.append(progress)
                continue
            if known_bar:
                continue

            is_prompt = looks_like_prompt(
                line, extra, exact, self.settings.allow_bare_sigil
            )
            finished = self.prompts.feed(line, extra, exact, self.settings.allow_bare_sigil)
            if finished is not None and self.settings.announce_finished:
                plain, spoken = self._drain(plain, spoken)
                name = finished.strip()
                spoken.append(
                    f"{name} {self.settings.finished_message}"
                    if name
                    else self.settings.finished_message
                )
            if is_prompt:
                # Never read a prompt line as output. It is either the
                # prompt alone, which says nothing, or the prompt plus what
                # the reader just typed -- and reading their own command
                # back at them is the opposite of helpful.
                continue

            if self.settings.autoread:
                plain.append(self._for_speech(line))

        plain, spoken = self._drain(plain, spoken)
        return spoken

    def _for_speech(self, line: str) -> str:
        """A plain output line, made easier to listen to.

        Runs of one character are collapsed to a count, so a rule under a
        heading does not become eighty separate things to say -- but never
        on a line that looks like progress, because collapsing turns
        ``[##--------] 20%`` into ``[## - 8 times ] 20%``.
        """

        if not self.settings.collapse_repeats or detect(line) is not None:
            return line
        return collapse_repeats(line).strip()

    def _drain(self, plain: list[str], spoken: list[str]) -> tuple[list[str], list[str]]:
        """Move pending plain lines into the spoken list, summarised.

        Kept in order: an announcement that arrives mid-output must be said
        after the lines before it and before the lines after it, or the
        reader is told a build finished before hearing its last warning.
        """

        if plain:
            spoken.extend(summarize(plain, self.settings.max_characters))
        return [], spoken
