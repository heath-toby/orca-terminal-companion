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
6. **A sound while a spinner spins.** Off until you choose a sound file. A
   spinner has nothing to say but "still working", so it says it with a
   sound instead of a word: the file plays for as long as the spinner
   turns and stops when it does. See [A sound for a spinner](#a-sound-for-a-spinner).

## Keys

All with the Orca modifier. These were checked free against Orca's own
bindings and against the other installed add-ons; a clash is silent and
would shadow one of Orca's commands.

1. `Orca+Ctrl+R` — toggle reading new terminal output
2. `Orca+Ctrl+Q` — be quiet until the next keypress
3. `Orca+Ctrl+W` — watch the terminal's last line
4. `Orca+Ctrl+B` — mark the start, then the end, of an area to watch
5. `Orca+Ctrl+E` — list the watched regions, and any pending mark
6. `Orca+Ctrl+T` — stop watching every region, and drop a pending mark

### Marking an area

Move flat review to the first line and press `Orca+Ctrl+B`; move to the
last line and press it again. Pressing it twice on the same line watches
that one line, which is the common case. Marking bottom-up works as well
as top-down. `Orca+Ctrl+E` tells you if a start is marked and waiting.

Flat review has to be running, and it has to be reviewing the terminal
itself — if review has been moved into a menu bar or the window title,
marking refuses and says so, because its line offsets are relative to
whatever is being reviewed and converting them against the terminal's text
would silently mark the wrong line.

**A region is a screen position, not a piece of content.** AT-SPI exposes
only the visible screen, so "line 12" means "the twelfth row of the
terminal". That is exactly right for a status line, a build percentage or a
clock, which stay put while their text changes — and it is *not* what you
want for a line of output that will scroll away, because the region then
watches whatever row that becomes.

Marks keep the lines you pointed at. Anchoring a bottom-edge mark to
"whatever the last line is" was tried and reverted: it turns a one-line
mark into a growing range, so marking the status line and letting the
screen grow reported two lines joined together. `Orca+Ctrl+W` is the preset
for "the last line, whatever it is".

Regions can only be cleared all at once. With one or two being watched at a
time that has not been worth more keys.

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

### Read it only if Orca will not

Orca speaks an insertion whose reason appears in a local `reason_messages`
dict in `scripts/default.py` and is not in `silent_reasons`; everything
else gets "Not speaking inserted string due to lack of cause" and is
dropped. So this add-on skips every reason in that first set, plus the
terminal repaints Orca presents in its own branch, plus typing echo.

Getting that list wrong by hand caused real double-reading:
`UNSPECIFIED_COMMAND` — Orca's *"due to command"* — was missing, which is
why **short commands were doubled and long ones were not.** The first
insertion after Enter is attributed to the command and spoken by Orca,
while later output from the same long-running command falls through to
`UNKNOWN`, which Orca drops and this add-on reads.

`tests-double-read.py` therefore reads Orca's own `reason_messages` and
`silent_reasons` out of its source with the AST and fails if the skip-list
stops covering them, so a reason added in a future Orca shows up as a
failing test rather than as everything said twice.

### Not reading your own typing back

Beyond those reasons, a shell that redraws its whole line on each
keystroke produces insertions Orca attributes to nothing, so a short
insertion within 120 ms of a keypress is treated as echo too.

### Why its own AT-SPI listener

Orca drops these events, so there is nothing to intercept and nothing to
suppress. An independent `Atspi.EventListener` hears the same events,
speaks the ones Orca drops, and leaves the rest alone. Nothing is
monkeypatched, so nothing breaks when Orca's internals move.

Speech goes through `speak_message`, not `present_message`: the latter also
flashes the text in braille, and flashing every chunk of build output would
destroy the braille line you are reading.

### Why offsets, not just text

A terminal is a **grid, not a stream**. Consecutive insertions are not
consecutive text: a full-screen program writes wherever it pleases. A
flush fires on a timer, so it routinely lands mid-line and the remainder
of that line arrives in the next insertion — but only sometimes. Joining
blindly produced `... +4 lines (5######     ] 55%`, the tail of a status
line welded to the middle of a progress bar. So each insertion's offset is
recorded, and a held-back fragment is joined only to an insertion that
genuinely continues it. Where the offsets disagree the fragment is
dropped: that loses a partial line but never invents a sentence.

### Repaints

A terminal re-sends text it has already sent, when it scrolls or when a
full-screen program redraws, and Orca classifies those insertions as
`UNKNOWN` exactly like genuinely new output — so the event reason cannot
tell them apart. Identical text arriving again within `repeat_window`
seconds is therefore treated as a repaint.

That guard covers progress bars as well as prose: without it, re-sent
frames walk the percentage backwards, and a real build announced "45
percent, 20 percent, 45 percent". Prompts are exempt, because a prompt is
*meant* to recur. And suppression stops a line being **presented** without
stopping state being **tracked** — the prompt tracker still needs to know
that output happened, or the second of two identical commands loses its
"finished".

### Watching the content and ignoring the chrome

A watched region reports **only the lines that are new in it**, not its
whole text, and the comparison is a multiset rather than positional. That
matters because a terminal region scrolls: add one line at the bottom and
every line above it shifts up, which a positional diff calls a total
rewrite. Asking instead "which lines are here that were not here before"
reports only what arrived.

Together with marking, that gives a quieter way to follow a full-screen
program than autoread. Mark the content area and leave the status line
*outside* the region: new content is announced, and the spinner, timer and
status churn below it are ignored entirely — because they are not in the
region, not because anything filters them.

The region's name is spoken only when more than one region is being
watched. With a single region you know what you marked, and "lines 1 to
40:" before every new line would be noise.

### Interrupting, rather than queueing

Orca's `speak_message` **queues**, so by default a fast terminal has you
hearing the past rather than the present. `speech_mode` chooses:

1. **`queue`** (default) — nothing is cut off. You hear everything, in
   order, which on a busy terminal means falling behind.
2. **`batch`** — a new burst of output cuts off the burst before it.
   Within a burst the lines still queue, so you hear that batch whole, but
   a newer one always wins. This is the one to try first.
3. **`line`** — every line cuts off the one before. In practice that means
   hearing only the newest line of any burst: right for a counter, a clock
   or a status line, wrong for reading a log, because most of it is cut off
   before it is said.

**Only output interrupts.** A progress reading or a "finished" is a remark
*about* the output, so letting it cut in would silence the very thing it
refers to — stopping a `ping` once meant the statistics were lost to the
announcement that the command had ended.

Nor does every command get announced. `finished_after` (default 2 seconds)
keeps "finished" for the command you walked away from rather than every
`ls`; zero announces everything.

The quiet key interrupts too, whatever the mode — it has to, or "be quiet"
would stop new output arriving while you went on hearing the backlog.

### Claude Code mode

Claude Code is a full-screen program, so autoread hears its interface as
well as its content. Measured on a live screen, the chrome outnumbered the
replies. `filter_claude_chrome` (on by default) drops it: the spinner, the
elapsed-time counter, the mode line, the hints, the status rows, the
expansion notices.

Why a filter and not a marked region. Marking the content area nearly
works, and reply length is not the obstacle — a region is a fixed window
and content scrolls through it, which the multiset diff handles. What
defeats it is the boundary: three samples of a live screen four seconds
apart had the volatile block between content and chrome two rows deep in
one and three in the others. A region ending at a fixed row therefore has
about a row of slack, and when the block shrinks the last line of a reply
falls outside the region and is lost with no indication. A filter has no
geometry to get wrong.

**It is inert unless Claude Code is actually on screen.** These patterns
would eat legitimate output elsewhere — a line of prose reading
`(see above)`, a bare path, a lone `$`. So the filter sleeps until it sees
Claude Code's mode line, which that program redraws constantly, and sleeps
again twenty seconds after it stops appearing. Nothing needs to know a pid
or a session id.

The spinner is matched by **shape** — one capitalised word ending in an
ellipsis, optionally with an elapsed time — rather than by listing the
verbs, because Cogitating, Polishing, Hyperspacing and Running are a long
and changing set. A verb never seen before is still caught.

On a real captured screen the filter took 21 utterances down to 12, and
the dozen that remain are the build output, the progress readings and the
warning — the things actually worth hearing.

### Hearing when Claude Code has finished a reply

Claude Code's `Stop` hook fires when a reply is complete and its payload
carries `last_assistant_message` — the finished text. The documentation
says to use that rather than reading the transcript, which is written
asynchronously and whose format is explicitly internal.

A command hook cannot speak: it runs without a controlling terminal. So
the hook drops a small payload in `$XDG_RUNTIME_DIR/orca-terminal-companion/claude/`
and the add-on notices it with a file monitor and says what it contains.
That keeps one speaker, one voice and one set of settings — `Orca+Ctrl+Q`
silences this as it silences everything else.

Install the hook:

```
install -m 0755 hooks/orca-terminal-companion-stop ~/.local/bin/
```

then add it to `~/.claude/settings.json` **alongside** any Stop hook you
already have, as a second entry in the list rather than replacing the
first:

```json
{ "hooks": { "Stop": [
    { "hooks": [{ "type": "command", "command": "your-existing-hook" }] },
    { "hooks": [{ "type": "command",
                  "command": "/home/you/.local/bin/orca-terminal-companion-stop",
                  "timeout": 5 }] }
] } }
```

`claude_on_reply` chooses what happens, and **it is `off` by default on
purpose**:

1. **`off`** — nothing. With autoread on, the reply has *already* been read
   as it streamed, so announcing it again would simply repeat it.
2. **`announce`** — "Claude has replied", without reading it. For when you
   have walked away. Note that if you already have a Stop hook that beeps,
   this is saying the same thing in words.
3. **`read`** — read the reply out. This is the one that earns its place
   when autoread is **off**: it gives you the finished reply and none of
   the streaming, the tool calls or the chrome.

`claude_reply_max` (default 1200) cuts a long reply at a line boundary and
says "and more"; the terminal still has the whole thing on screen.

**The hook can never break Claude Code.** It swallows every error and
always exits 0 — a broken accessibility helper that stops Claude Code
working would be worse than one that says nothing.

### A sound for a spinner

Set **Sound file to play while a spinner is spinning** in the preferences
to any audio file GStreamer can play, and it plays while a spinner is on
screen: emerge calculating dependencies, a package manager resolving, a
`| / - \` twirl of any kind, or one drawn in braille dots, circles or
arrows. Leave it empty and nothing changes. There is a volume beside it.

**What counts as a spinner** is a spinner character replaced by a
different one, at the same place on screen, three times running. Position
is what makes that safe with `-` and `|` in the set: output is full of
both, but output moves on and a spinner is the thing that does not.

**It stops by pausing.** emerge's twirl advances with the work rather than
the clock, and stalls for a second at a time. So the sound runs on through
a stall of up to a second and a half, and when it does stop it pauses: a
spinner that resumes within five seconds carries on from where the sound
was, rather than from its first note. After that it starts from the top.
Ordinary output ends it sooner -- a spinner usually finishes by being
overwritten, so `... done!` stops the sound within a third of a second.

**A file shorter than the spinner loops.** `Orca+Ctrl+Q` silences it along
with everything else.

**Spinner frames are not read while a sound is chosen** -- by this add-on
or by Orca. Orca treats any visible text arriving in a terminal as worth
presenting when the last key pressed was Return, however long ago, so on
its own it reads a spinner aloud frame by frame for as long as the command
runs. With a sound chosen, Orca's insertion classifier is wrapped to
overrule that verdict for a spinner frame, and only for that: typing, real
output and everything outside a terminal are answered by Orca as before.
It is the one place this add-on patches Orca, and with no sound chosen it
does nothing.

**VTE misreports spinners drawn outside ASCII**, which is why this reads
the screen. It compares the old and new contents as bytes, and two braille
patterns differ only in the last byte of three, so the change it announces
is the character *after* the spinner, unchanged -- a space, every frame.
The spinner itself has to be read back from the terminal, one character
per frame, and only for the one- and two-character insertions that could
be this.

No sound file is shipped: the choice is the point.

## Known limits

1. **A full-screen program is noisy.** This reads what the terminal says,
   and in a TUI that includes its own status line, spinners and timers.
   Autoread suits a shell session; `Orca+Ctrl+Q` exists for the rest.
2. **A bar is read as text until it is confirmed.** The first sighting
   cannot be told from a line of `df` output, so one or two frames are
   read before the redraw check kicks in.
3. **Two progress shapes are tracked separately**, up to sixteen. More
   than that and the oldest are forgotten.
4. **Claude Code's session title is not filtered.** It is arbitrary text —
   yours is the name you gave the session — so there is no pattern for it.
   It changes rarely, so the repaint suppression means you hear it once
   rather than repeatedly.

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

Most of it is pure — no AT-SPI, no display, no sleeping, with the clock
injected — but the suites import the package, and the package imports Orca,
so **Orca must be installed to run them**. CI therefore checks only what
can be checked without it: that everything compiles, that the installer
scripts are valid shell, and that the Stop hook exits 0 whatever it is fed,
which is the one failure that would break Claude Code rather than merely
this add-on.

`tests-spinner.py` replays insertions recorded from a real VTE terminal
drawing three kinds of spinner, and `tests-sound.py` drives the player with
real GStreamer into a sink that makes no noise; it passes vacuously where
GStreamer is absent, as the add-on itself must.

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
