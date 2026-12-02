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

from collections import deque
from dataclasses import dataclass, field

from .claude_code import ClaudeCodeFilter
from .monitor import ProgressMonitor
from .progress import detect
from .output import DEFAULT_MAX_CHARACTERS, collapse_repeats, summarize, to_lines
from .prompts import PromptTracker, compile_patterns, looks_like_prompt


#: What an utterance is, which decides whether it may interrupt.
KIND_OUTPUT = "output"
KIND_PROGRESS = "progress"
KIND_FINISHED = "finished"


@dataclass(frozen=True)
class Utterance:
    """One thing to say, and what sort of thing it is.

    The kind matters because of interrupting. In `batch` mode a new burst
    cuts off the one before, which is right for *output* -- the newest
    screenful is the one worth hearing. It is wrong for an announcement:
    "finished" arriving in a later flush than the command's own output
    would cut that output off mid-read, which is exactly what Toby hit
    with ping. An announcement about output must never silence it.
    """

    text: str
    kind: str = KIND_OUTPUT


#: Speak everything, in order. Nothing is cut off, so on fast output the
#: reader hears the past rather than the present.
SPEECH_QUEUE = "queue"
#: Each batch of output cuts off the batch before it. Within a batch the
#: lines still queue, so a burst is heard whole, but a *newer* burst wins.
SPEECH_BATCH = "batch"
#: Every line cuts off the one before. In practice that means hearing only
#: the newest line of any burst -- right for a counter or a status line,
#: wrong for reading a log.
SPEECH_LINE = "line"

SPEECH_MODES = (SPEECH_QUEUE, SPEECH_BATCH, SPEECH_LINE)


def should_interrupt(mode: str, index: int, kind: str = KIND_OUTPUT) -> bool:
    """Whether to cut off current speech before saying this utterance.

    ``index`` counts from 0 within one flush, so "the first message of a
    batch" and "every message" are the two interesting cases.

    **Only output interrupts.** A progress reading or a "finished" is a
    remark *about* the output, and letting it interrupt means the output
    it refers to is cut off before it has been heard.
    """

    if kind != KIND_OUTPUT:
        return False
    if mode == SPEECH_LINE:
        return True
    if mode == SPEECH_BATCH:
        return index == 0
    return False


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
    #: One of SPEECH_QUEUE, SPEECH_BATCH or SPEECH_LINE.
    speech_mode: str = SPEECH_QUEUE
    #: Drop Claude Code's own interface -- spinner, timers, mode line --
    #: when Claude Code is on screen. Inert otherwise.
    filter_claude_chrome: bool = True
    #: Only announce a finish for a command that ran at least this long.
    #: Announcing every `ls` is noise; the point of "finished" is the
    #: command you walked away from. Zero announces every command.
    finished_after: float = 2.0
    #: Seconds within which an identical line is treated as a repaint and
    #: not read again. Measured need: VTE re-emits text it has already sent
    #: when the terminal scrolls or a full-screen program redraws, and Orca
    #: classifies those insertions as UNKNOWN exactly like genuinely new
    #: output -- so the reason filter cannot tell them apart and the same
    #: lines would be read twice. Zero disables the suppression.
    repeat_window: float = 2.0
    #: How many recently spoken lines to remember for that comparison. A
    #: repaint re-sends a screenful, so this wants to be screen-sized.
    repeat_memory: int = 200
    #: Seconds to wait for the rest of an unterminated line before reading
    #: it anyway. Without a limit, a prompt or a bar that never emits a
    #: newline would be held back for ever.
    partial_grace: float = 1.0


@dataclass
class Reader:
    """Accumulates a terminal's output and decides what to say about it."""

    settings: ReaderSettings = field(default_factory=ReaderSettings)
    monitor: ProgressMonitor = field(default_factory=ProgressMonitor)
    prompts: PromptTracker = field(default_factory=PromptTracker)
    claude: ClaudeCodeFilter = field(default_factory=ClaudeCodeFilter)
    _buffer: str = field(default="", repr=False)
    _quiet_until_keypress: bool = field(default=False, repr=False)
    #: (line, when spoken), newest last.
    _recent: deque = field(default_factory=lambda: deque(maxlen=200), repr=False)
    #: When the buffer first held an unterminated line, for the grace period.
    _partial_since: float | None = field(default=None, repr=False)
    #: Where the next contiguous insertion would start, if we know.
    _next_offset: int | None = field(default=None, repr=False)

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
    def holding(self) -> bool:
        """Whether an unterminated line is waiting for the rest of itself.

        The watcher asks, because its flush timer is one-shot and re-armed
        only when an insertion arrives. A shell writes its prompt with no
        trailing newline and the next insertion is typing echo, which is
        filtered out -- so without this the prompt sits in the buffer and
        the "finished" it would have produced is spliced into the next
        command's output instead.
        """

        return bool(self._buffer)

    @property
    def quiet(self) -> bool:
        """Whether reading is currently suspended until a keypress."""

        return self._quiet_until_keypress

    # --- taking in output ---

    def add(self, text: str, offset: int | None = None) -> None:
        """Accept an insertion. Nothing is spoken until :meth:`flush`.

        ``offset`` is where the text went in the terminal's own text. It
        matters more than it looks: **a terminal is a grid, not a stream.**
        Consecutive insertions are not consecutive text -- a full-screen
        program writes to wherever it pleases -- so a held-back fragment
        may be joined only to an insertion that genuinely continues it.

        Replaying real captured output without this check produced
        "... +4 lines (5######     ] 55%": the tail of a status line
        welded to the middle of a progress bar. Where the offsets say the
        writes are not contiguous, the fragment is dropped instead, which
        loses a partial line but never invents a sentence.
        """

        if not text or self._quiet_until_keypress:
            return
        if (
            offset is not None
            and self._next_offset is not None
            and offset != self._next_offset
            and self._buffer
            and not self._buffer.endswith("\n")
        ):
            kept = self._buffer.rfind("\n")
            self._buffer = self._buffer[: kept + 1] if kept >= 0 else ""
            self._partial_since = None
        self._buffer += text
        self._next_offset = None if offset is None else offset + len(text)

    def discard(self) -> None:
        """Throw away what has accumulated without speaking it."""

        self._buffer = ""

    def reset(self) -> None:
        """Forget everything: a new terminal, or a new session."""

        self._buffer = ""
        self._partial_since = None
        self._next_offset = None
        self._recent.clear()
        self.claude.reset()
        self.monitor.reset()
        self.prompts.reset()

    def _is_repaint(self, line: str, now: float) -> bool:
        """Whether this line was already read moments ago.

        A terminal that scrolls re-sends lines it has already sent, and a
        full-screen program redraws its whole window. Those arrive as
        ordinary insertions with no distinguishing reason, so the only
        thing that separates them from new output is that the text is
        identical and the moment is recent.
        """

        window = self.settings.repeat_window
        if window <= 0:
            return False
        for seen, when in reversed(self._recent):
            if now - when > window:
                break
            if seen == line:
                return True
        return False

    def _remember(self, line: str, now: float) -> None:
        if self.settings.repeat_window > 0:
            if self._recent.maxlen != self.settings.repeat_memory:
                self._recent = deque(self._recent, maxlen=self.settings.repeat_memory)
            self._recent.append((line, now))

    # --- deciding ---

    def flush(self, now: float) -> list[Utterance]:
        """What to say about the output accumulated so far, in order.

        Returns an empty list when there is nothing to say, which is the
        common case: most flushes are a repaint of a progress bar, or
        whitespace, or output while quiet.
        """

        if self._quiet_until_keypress:
            self._buffer = ""
            return []

        # Hold back a trailing fragment. A flush fires on a timer, so it
        # routinely lands mid-line: the first replay of real captured output
        # spoke "###### ] 55%" and "... +4 lines (5", both halves of lines
        # whose other half arrived in the next insertion. Text not ending in
        # a newline stays buffered until it does -- unless it has waited
        # longer than the grace period, which is what stops a prompt with no
        # newline after it from being held for ever.
        text = self._buffer
        if text and not text.endswith("\n"):
            cut = text.rfind("\n")
            if cut < 0:
                if (
                    self._partial_since is not None
                    and now - self._partial_since >= self.settings.partial_grace
                ):
                    self._buffer = ""
                    self._partial_since = None
                else:
                    if self._partial_since is None:
                        self._partial_since = now
                    return []
            else:
                text, self._buffer = text[: cut + 1], text[cut + 1:]
                self._partial_since = now
        else:
            self._buffer = ""
            self._partial_since = None

        if not text:
            return []

        extra = compile_patterns(self.settings.prompt_patterns)
        exact = tuple(self.settings.prompt_exact)
        spoken: list[Utterance] = []
        plain: list[str] = []

        lines = to_lines(text)

        # Settle the Claude Code filter over the *whole* flush before
        # judging any single line. Doing it line by line made the order
        # matter: the marker sits near the bottom of the screen, so chrome
        # printed above it was evaluated while the filter was still
        # asleep, and leaked. Observing everything first removes that.
        if self.settings.filter_claude_chrome:
            for line in lines:
                self.claude.observe(line, now)

        for line in lines:
            if not line:
                continue

            if self.settings.filter_claude_chrome and self.claude.should_drop(line, now):
                continue

            is_prompt = looks_like_prompt(
                line, extra, exact, self.settings.allow_bare_sigil
            )

            # Identical text arriving again moments later is the terminal
            # repainting, and that applies to a bar frame as much as to a
            # line of prose. Prompts are exempt: a prompt is *meant* to
            # recur, being the signal that a command finished.
            #
            # Note what this suppresses and what it does not. It stops the
            # line being *presented* -- spoken, or fed to the progress
            # monitor, where a re-sent frame walks the percentage backwards
            # ("45 percent, 20 percent, 45 percent" on a real build). It
            # does **not** stop the prompt tracker being told, because that
            # tracker only needs to know that output happened, and
            # swallowing that fact loses the "finished" for the second of
            # two identical commands.
            repaint = not is_prompt and self._is_repaint(line, now)
            if not is_prompt and not repaint:
                self._remember(line, now)

            # State first, for every line, repaint or not.
            finished = self.prompts.feed(
                line, extra, exact, self.settings.allow_bare_sigil, now
            )

            if finished is not None and self._worth_announcing():
                plain, spoken = self._drain(plain, spoken)
                name = finished.strip()
                spoken.append(Utterance(
                    f"{name} {self.settings.finished_message}"
                    if name
                    else self.settings.finished_message,
                    KIND_FINISHED,
                ))

            if is_prompt or repaint:
                # A prompt line is never read as output: it is either the
                # prompt alone, which says nothing, or the prompt plus what
                # the reader just typed, and reading their own command back
                # at them is the opposite of helpful.
                continue

            # A bar already confirmed: announce the value, never the line.
            # `known_bar` is read before the monitor is fed so that a
            # repaint throttled away still does not get read as text.
            known_bar = self.monitor.is_progress_line(line)
            progress = self.monitor.feed(line, now)
            if progress is not None:
                if self.settings.speak_progress:
                    plain, spoken = self._drain(plain, spoken)
                    spoken.append(Utterance(progress, KIND_PROGRESS))
                continue
            if known_bar:
                continue

            if not self.settings.autoread:
                continue
            plain.append(self._for_speech(line))

        plain, spoken = self._drain(plain, spoken)
        return spoken

    def _worth_announcing(self) -> bool:
        """Whether this finish is worth saying aloud.

        A command that returned in a blink needs no announcement -- the
        reader heard its output and the prompt came straight back. The
        point of "finished" is the command you walked away from. An
        untimed finish is announced, because not knowing is not a reason
        to stay silent.
        """

        if not self.settings.announce_finished:
            return False
        floor = self.settings.finished_after
        if floor <= 0:
            return True
        duration = self.prompts.last_duration
        return duration is None or duration >= floor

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

    def _drain(
        self, plain: list[str], spoken: list[Utterance]
    ) -> tuple[list[str], list[Utterance]]:
        """Move pending plain lines into the spoken list, summarised.

        Kept in order: an announcement that arrives mid-output must be said
        after the lines before it and before the lines after it, or the
        reader is told a build finished before hearing its last warning.
        """

        if plain:
            spoken.extend(
                Utterance(text, KIND_OUTPUT)
                for text in summarize(plain, self.settings.max_characters)
            )
        return [], spoken
