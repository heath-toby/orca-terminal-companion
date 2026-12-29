# Changelog

## 1.8.1

**Meant to run on released Orca (51) as well as 52.** Every Orca call this
add-on makes was compared, by reading the source, between the 51.2 release
and Orca's development branch. One differs: the class that classifies text
events is `event_utilities.EventUtilities` in 52 and
`ax_utilities_event.AXUtilitiesEvent` in 51 -- the same class, with the
same methods and the same Return rule, under another name. The add-on now
takes whichever is there.

Checked against 51.2's source, not on a running 51.2.

## 1.8.0

**Sounds in place of speech**, for the three things a terminal says most
and means least. Six cues, synthesised here; `python3 demo-sounds.py` plays
them.

1. **Progress is a rising note.** A bar plays a short note whose pitch
   climbs two octaves from nothing to done, and speaks the figure at each
   quarter. *How progress is announced* can put it back to speech.
2. **A flood becomes a heartbeat.** A command that prints more than thirty
   lines over three seconds, at two a second or more, stops being read and
   ticks instead. Errors still break through, and the last three lines are
   read when the prompt returns.
3. **emerge's jobs line becomes four sounds**: started, waiting to merge,
   complete, failed.

**This add-on now reads a command's output itself.** Orca presents any text
that follows Return, with no time limit, so it read everything a command
printed until another key was pressed -- and nothing above could work while
it did. Orca's insertion classifier is wrapped to hand that output over,
and its braille refresh is asked for explicitly, since silencing Orca skips
it. *Read a command's output here rather than leaving it to Orca after
Enter* switches this off.

**Three faults in progress detection, all found on a real terminal.**

1. A redraw arrives as a fragment. A bar reaching 100 per cent was reported
   as `###] 10`. The whole line is now read back from the screen.
2. A full bar had a different shape from a part-filled one, so the frame
   that says a bar has finished was the one never recognised.
3. Build steps such as ninja's `[25/109]` never redraw, so they were never
   progress. A leading counter is now its own shape.

**Lines printed before the screen scrolls were dropped.** A terminal that
is not yet full already holds its empty rows, so each line arrives without
a newline, one offset on from the last -- which the reader took for a
fragment and discarded. After `clear`, the first screenful of any output
was silent.

## 1.7.0

**A sound while a spinner spins.** Choose an audio file in the preferences
and it plays for as long as a spinner is turning -- emerge calculating
dependencies, or any `| / - \`, braille, circle or arrow spinner -- and
stops when the spinner does. Off until a file is chosen; there is a volume
setting beside it. A file shorter than the spinner loops.

**A spinner is recognised by position, not by line.** The same place on
screen, a different spinner character, three times running. Recorded from a
real terminal first, which is how two things came to light that guessing
would have missed:

1. VTE misreports a spinner drawn outside ASCII. It announces the character
   *after* the spinner, unchanged, on every frame, so the frame has to be
   read back off the screen.
2. A frame left in the reader's buffer through a stall of a second was read
   out as text -- "slash" -- or, on the next stall, announced as "working".
   With a sound chosen, frames go to the sound and are not read.

**Orca no longer reads the spinner aloud while a sound is chosen.** It was
Orca, not this add-on, saying "slash, dash, backslash, bar": Orca treats
any visible text arriving in a terminal as worth presenting when the last
key pressed was Return, with no limit on how long ago, and a spinner
started by a command is exactly that. Orca's insertion classifier is now
wrapped -- the first thing this add-on has ever patched -- to overrule that
one verdict for a spinner frame and nothing else. Typing is untouched, real
output is untouched, and with no sound chosen the wrapper does nothing.

**Stopping is a pause.** emerge's twirl stalls with the work, so the sound
runs on through a short stall, and a spinner that resumes within five
seconds carries on from where the sound was rather than restarting it.
Ordinary output overwriting the spinner ends it within a third of a second.
`Orca+Ctrl+Q` silences it with everything else.

GStreamer is loaded only once a sound has been chosen, and the add-on loads
without it.

## 1.6.2

**Fixes marking the reviewed line on Orca master.** Orca made
`FlatReviewPresenter.get_or_create_context`'s `script` argument required --
it used to default to `None` -- so calling it with no arguments raised
`TypeError: missing a required argument: 'script'`. This add-on now passes the
active script, falling back to the default script.

**The guard that should have caught it was asking the wrong question.**
`tests-orca-api.py` checked that each Orca name *exists*, and every row passed
while this was broken: `get_or_create_context` was still there, it had simply
stopped being callable the way it was being called. Existence is not
callability. Every Orca call this add-on makes is now bound against the
installed Orca, and the flat review call is additionally checked against this
add-on's own source, so dropping the argument fails the suite rather than flat
review.

**A rotted double-read guard, repaired.** `tests-double-read.py` derived
Orca's spoken-insertion reasons by scanning `scripts/default.py` for
`reason_messages` and `silent_reasons`. Orca renamed them to
`_INSERTION_DESCRIPTIONS` and `_SILENT_INSERTION_REASONS` and moved them to
class attributes, with the logic unchanged. The scan found neither, reported
no reasons at all, and the load-bearing row -- "every reason Orca speaks is
skipped here" -- was passing against an empty set. It now accepts both
spellings and fails if it finds no table at all. The skip-list itself was
still correct, which the repaired guard confirms.

## 1.6.1

**Output was being read twice.** Orca does speak some command output, and
the skip-list here had missed three of the reasons it speaks — above all
`UNSPECIFIED_COMMAND`, Orca's own "due to command".

That is why it was intermittent: the first insertion after Enter is
attributed to the command and spoken by Orca, while later output from the
same long-running command falls through to `UNKNOWN`, which Orca drops and
this add-on reads. Short commands were therefore doubled and long ones were
not.

`MOUSE_MIDDLE_BUTTON` and `AUTO_INSERTION_PRESENTABLE` were missing too.

The rule is now stated the right way round — **read it only if Orca will
not** — and `tests-double-read.py` enforces it by reading Orca's own
`reason_messages` and `silent_reasons` **out of its source with the AST**
and failing if the skip-list stops covering them. Hand-maintaining that
list is how the bug happened, so a reason added in a future Orca now shows
up as a failing test rather than as everything being said twice.

## 1.6.0

**Hearing when Claude Code has finished a reply**, via its `Stop` hook.

The hook payload carries `last_assistant_message`, and the documentation
says to use it rather than reading the transcript — which is written
asynchronously and whose format is explicitly internal. So no transcript
parsing, no session-to-terminal mapping, no scrollback.

A command hook cannot speak: it runs without a controlling terminal. So
`hooks/orca-terminal-companion-stop` drops a payload in the runtime
directory and the add-on notices it with a Gio file monitor. One speaker,
one voice, Orca's settings — and `Orca+Ctrl+Q` silences it like anything
else.

`claude_on_reply` is **`off` by default**, deliberately: with autoread on
the reply has already been read as it streamed, so announcing it again
would repeat it. `announce` says a reply has arrived; `read` reads it out,
which is the mode that earns its place with autoread *off* — the finished
reply without the streaming, the tool calls or the chrome.
`claude_reply_max` (1200) cuts a long one at a line boundary.

The hook swallows every error and always exits 0. A broken accessibility
helper that stopped Claude Code working would be worse than one that said
nothing — and the tests feed it garbage, empty input and a session id that
tries to escape the directory to prove it.

## 1.5.0

**Claude Code mode.** Autoread in a full-screen program hears its
interface as well as its content, and on a live screen the chrome
outnumbered the replies. `filter_claude_chrome`, on by default, drops the
spinner, the elapsed-time counter, the mode line, the hints, the status
rows and the expansion notices. On a real captured screen it took 21
utterances down to 12.

A filter rather than a marked region, because marking has a boundary and
the boundary moves: measured three times four seconds apart, the volatile
block between content and chrome was two rows deep once and three twice,
so a region ending at a fixed row silently drops the last line of a reply
whenever the block shrinks.

**Inert unless Claude Code is on screen.** The patterns would eat
legitimate output elsewhere, so the filter sleeps until it sees Claude
Code's mode line and sleeps again twenty seconds after that stops
appearing. No pid, no session id, no transcript.

Three things measurement changed:

1. The spinner is matched by **shape** — a capitalised word ending in an
   ellipsis — not by listing verbs, so one never seen before is caught.
2. The filter settles over the **whole flush** before judging any line.
   Doing it line by line made order matter: the mode line sits near the
   bottom of the screen, so chrome printed above it was judged while the
   filter was still asleep, and leaked.
3. The running-task glyph is **U+25EF LARGE CIRCLE**, not U+25CB WHITE
   CIRCLE. The obvious guess matched nothing on the real screen; the test
   now carries both code points.

## 1.4.0

Two faults Toby hit in real use, both in the "command finished"
announcement.

**It cut off the output it was talking about.** With `speech_mode` set to
`batch`, "finished" arrived in a later flush than the command's own output
and interrupted it mid-read: stopping a `ping` meant the statistics were
silenced by the announcement that the command had ended. An utterance now
carries its **kind**, and only *output* may interrupt. A progress reading
or a finish is a remark *about* output, and letting it interrupt silences
what it refers to.

**It fired for every command, ever.** `ls` does not need announcing: the
reader heard its output and the prompt came straight back. New setting
`finished_after`, default **2 seconds** — only a command that ran at least
that long is announced, which is the one you walked away from. Zero
restores the old behaviour. A finish that could not be timed is still
announced, because not knowing is no reason to stay silent.

Verified by replaying the ping case: the statistics are spoken whole, and
"ping 1.1.1.1 finished" follows them instead of cutting them off.

## 1.3.0

**A watched region now reports only the lines that are new in it**, rather
than its whole text. Toby asked whether he could mark the content area of
a full-screen program and have *that* announced instead of the status line,
and the honest answer was that the engine would have re-spoken all forty
lines of it every time one arrived.

The comparison is a **multiset, not positional**, which is the part that
makes it work: a terminal region scrolls, so adding one line at the bottom
shifts every line above it, and a positional diff calls that a total
rewrite. Asking "which lines are here that were not here before" reports
only the arrival. A line that genuinely repeats is still reported, because
the comparison counts rather than collapses.

So marking the content area and leaving the status line outside the region
now gives a quieter way to follow a TUI than autoread: new content is
announced, and the spinner and timer churn are ignored because they are
not in the region.

The region's name is spoken only when more than one is watched.

## 1.2.0

**`speech_mode`: let new output interrupt rather than queue.** Orca's
`speak_message` queues, so until now a fast terminal had you hearing the
past rather than the present, with no way to change it.

1. `queue` (default) — nothing is cut off, as before.
2. `batch` — a new burst cuts off the one before it; within a burst, lines
   still queue, so a batch is heard whole but a newer batch wins.
3. `line` — every line cuts off the one before, so you hear only the
   newest line of a burst. Right for a counter or a status line; wrong for
   reading a log.

An unrecognised value falls back to queueing rather than failing.

## 1.1.0

**Marking an area to watch**, on `Orca+Ctrl+B`. The region engine always
supported arbitrary rectangles — line and column ranges, clamped across a
resize — but the only command wired to it watched the last line, so the
capability was unreachable. Toby noticed.

Move flat review to the first line, press the key, move to the last line,
press it again. Twice on one line watches that line. Bottom-up works.
`Orca+Ctrl+E` reports a pending mark; `Orca+Ctrl+T` drops one.

Two things found while reviewing it:

1. Flat review's line offsets are relative to **whatever is being
   reviewed**, which is not necessarily the focused terminal — review can
   be moved into a menu bar or the window title. Converting such an offset
   against the terminal's text marks a wrong line and says nothing about
   it, so the reviewed object is now checked against the terminal and
   marking refuses when they differ.
2. Anchoring a bottom-edge mark to "whatever the last line is" was tried
   and reverted. It turns a one-line mark into a growing range: marking the
   status line and letting the screen grow reported `status: ok` and
   `status: busy` joined together. A mark now means the lines that were
   pointed at, and `Orca+Ctrl+W` remains the preset for the moving last
   line.

333 test rows.

## 1.0.0

First release. Reads a graphical terminal the way a console screen reader
would, without a TTY and without a second screen reader.

- **Autoread** of new output, coalesced into lines and summarised when
  there is too much. This is the gap it exists to fill: Orca receives
  terminal output and drops it, because it can attribute no cause to it.
- **Quiet until the next keypress**, with the buffer discarded rather than
  saved up.
- **Progress bars drawn in text**, announced by value. A reading counts
  only on the second sighting of the same line shape with a different
  value, which takes the false-positive rate on 1140 lines of real
  terminal output from 19 to zero.
- **"Command finished"**, from prompts matched at the start of a line.
  Bare `$` and `#` prompts are off by default: on that same corpus they
  matched 34 lines, all of them comments or examples.
- **Watched regions**, Fenrir-style: mark part of the screen and hear when
  it changes.
- 254 test rows. Everything but the API and keybinding guards is pure,
  with the clock injected.
