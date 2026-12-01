# Terminal Companion for Orca

Brings to a graphical terminal the things a TTY screen reader like
[Fenrir](https://github.com/chrys87/fenrir) does and Orca does not: reading
new output as it arrives, going quiet on demand, announcing progress bars
that were drawn in text, telling you when a command has finished, and
watching a chosen part of the screen.

No TTY switching, no second screen reader, no second voice. One Orca, one
braille display.

## Why this is needed

Orca already receives a terminal's output and decides not to speak it. In
`scripts/default.py`, an insertion is spoken only when Orca can attribute a
cause to it, and output from a running command has none:

```python
else:
    msg = "DEFAULT: Not speaking inserted string due to lack of cause"
    speak_string = False
```

So command output is silently dropped by design. What Orca *does* present
is terminal **repaints** — arrowing through shell history, paging in
`less` — and this add-on leaves those alone, so nothing is said twice.

## What it does

1. **Autoread.** New output is read as it arrives, coalesced into lines so
   a build log does not stutter, and summarised when there is more than you
   would want to sit through.
2. **Quiet until the next keypress.** For a terminal that has started
   shouting. Anything buffered is dropped rather than saved up, because a
   backlog delivered later is not what "be quiet" meant.
3. **Progress bars drawn in text.** Orca presents progress bars, but only
   ones a toolkit exposes as a widget. A bar made of hashes is not a
   widget, so nothing throttles it. This recognises percentages,
   fractions, drawn bars and spinners, and announces the value instead of
   reading the bar.
4. **Command finished.** A prompt returning after output means whatever was
   running has stopped, and the command's name is said with it.
5. **Watched regions.** Fenrir's live regions: mark part of the screen and
   be told when it changes — a build percentage, a connection count, a
   status line.

## Keys

All with the Orca modifier. These were checked free against Orca's own
bindings and against the other installed add-ons; a clash is silent and
would shadow one of Orca's commands.

1. `Orca+Ctrl+R` — toggle reading new terminal output
2. `Orca+Ctrl+Q` — be quiet until the next keypress
3. `Orca+Ctrl+W` — watch the terminal's last line
4. `Orca+Ctrl+E` — list the watched regions
5. `Orca+Ctrl+T` — stop watching every region

## Install

```
./install.sh
```

Then restart Orca. **Note that your terminal will start talking**: autoread
is on by default, since that is the point of the add-on. `Orca+Ctrl+R`
turns it off.

Settings live in Orca Preferences → Terminal Companion.

## How the hard parts work

### Telling a progress bar from a table of numbers

A line-at-a-time recogniser cannot. Measured against 1140 lines of real
terminal output — source files, man pages, `emerge`, `df`, `ps` — the
recogniser flagged 19 lines, and every one was a column of percentages
from `df -h` or `ps aux`.

What separates a bar from a table is that **a bar redraws itself**. `df`
prints each row once; a bar rewrites one line with a different number
several times a second. So a reading is only announced on the second
sighting of the same line *shape* carrying a different value, where the
shape is the line with its digits and bar fill blanked out. That takes the
false positives on that corpus to zero.

### Prompts

Matched at the **start** of a line, not the end. An idle prompt is
`[Toby@gpd]$` with nothing after it, but the moment a command is typed the
same line reads `[Toby@gpd]$ emerge --sync`. Anchoring at the end finds the
first and misses every prompt that ever ran anything.

The bare sigils — a lone `$`, `#`, `%` or `>` — are **off by default**.
They are real prompts for some people, but on that same corpus they matched
34 lines and every one was a comment or a documentation example: `# Orca`,
`# Copyright 2011-2026 Igalia`, `$ grep -n ...`. Announcing "command
finished" while reading a source file is worse than missing a prompt. Turn
them on with `allow_bare_sigil` if your `PS1` really is `$ `.

### Not reading your own typing back

Two guards. Orca's own event classification already labels typing echo, and
those reasons are skipped along with the repaints Orca presents itself. For
a shell that redraws the whole line on each keystroke, a short insertion
within 120 ms of a keypress is treated as echo too.

### Why its own AT-SPI listener

Orca drops these events, so there is nothing to intercept and nothing to
suppress. An independent `Atspi.EventListener` hears the same events,
speaks the ones Orca drops, and leaves the rest alone. Nothing is
monkeypatched, so nothing breaks when Orca's internals move.

Speech goes through `speak_message`, not `present_message`: the latter also
flashes the text in braille, and flashing every chunk of build output would
destroy the braille line you are reading.

## What it does not do

1. Braille output of its own. The braille line follows Orca as usual.
2. Anything in a TTY. This is for terminals that expose text through
   AT-SPI; for a real console, use Fenrir.
3. Replace flat review. Orca's review commands already cover reading by
   line, word and character, and they are not reimplemented here.

## Tests

```
for t in tests-*.py; do python3 "$t"; done
```

Everything except `tests-orca-api.py` and `tests-bindings.py` is pure: no
Orca, no AT-SPI, no display, no sleeping. The clock is injected.

`tests-orca-api.py` asserts that every Orca attribute the package names
actually exists, including a row that extracts every `AXText.<name>` from
the source and checks it against the real class. It exists because a
sister project shipped a call to `AXText.get_text`, which has never existed
— the method is `get_all_text` — inside a `try/except` that logged the
error and carried on, leaving a released feature a silent no-op. Run it
after every Orca upgrade, because these names move.

## License

GPL-3.0-or-later; see [LICENSE](LICENSE).

## Credits

The feature set is Fenrir's, by Chrys and contributors. Nothing is copied
from it — Fenrir reads a TTY and this reads AT-SPI, so the mechanics have
nothing in common — but the list of what a console reader ought to do is
theirs.
