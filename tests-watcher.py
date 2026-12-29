#!/usr/bin/env python3
"""The watcher, driven with fake events.

Written because a review found the add-on was **completely dead on a real
install** and all 272 test rows were green: the extension passed a
`_LiveSettings` object where `TerminalWatcher` expects a callable, every
call raised `TypeError`, the watcher's broad `except` swallowed it, and no
insertion was ever accepted. Nothing constructed a `TerminalWatcher`, so
nothing noticed.

The lesson generalises: a module wrapped in defensive `except` blocks needs
a test that drives it, because its failures are silent by design.

AT-SPI, Orca and GLib are replaced with fakes, so nothing here needs a
screen reader or a display.

Usage: python3 tests-watcher.py
"""

from __future__ import annotations

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- fakes, installed before terminal_companion.watcher is imported --------

class _FakeRole:
    TERMINAL = "terminal"
    LABEL = "label"


class _FakeEventListener:
    def __init__(self, callback):
        self.callback = callback
        self.registered = []

    @staticmethod
    def new(callback):
        return _FakeEventListener(callback)

    def register(self, event_type):
        self.registered.append(event_type)

    def deregister(self, event_type):
        if event_type in self.registered:
            self.registered.remove(event_type)


timers: dict[int, object] = {}
_next_id = [1]


def _timeout_add(_ms, callback):
    ident = _next_id[0]
    _next_id[0] += 1
    timers[ident] = callback
    return ident


def _source_remove(ident):
    timers.pop(ident, None)


fake_atspi = types.SimpleNamespace(Role=_FakeRole, EventListener=_FakeEventListener)
fake_glib = types.SimpleNamespace(
    timeout_add=_timeout_add,
    source_remove=_source_remove,
    get_user_data_dir=lambda: "/tmp",
)
fake_gi = types.ModuleType("gi")
fake_gi.require_version = lambda *a, **k: None
fake_repository = types.ModuleType("gi.repository")
fake_repository.Atspi = fake_atspi
fake_repository.GLib = fake_glib
sys.modules["gi"] = fake_gi
sys.modules["gi.repository"] = fake_repository

# Register a synthetic package so the submodules can be imported without
# running terminal_companion/__init__.py, which imports Orca -- and Orca
# needs the real gi.repository.Gio, which the fake above does not provide.
# Setting __path__ is what lets the relative imports inside the submodules
# resolve.
_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "terminal_companion")]
sys.modules["terminal_companion"] = _package

from terminal_companion.reader import Reader, ReaderSettings  # noqa: E402
from terminal_companion.watcher import TerminalWatcher  # noqa: E402


class _Source:
    def __init__(self, role=_FakeRole.TERMINAL):
        self._role = role

    def get_role(self):
        return self._role


class _Event:
    def __init__(self, text, role=_FakeRole.TERMINAL, offset=0):
        self.source = _Source(role)
        self.any_data = text
        self.detail1 = offset
        self.detail2 = len(text)


class _FakeCues:
    def __init__(self):
        self.sounds = []
        self.level = None

    def play(self, pcm):
        self.sounds.append(pcm)
        return True

    def set_volume(self, level):
        self.level = level

    def close(self):
        self.sounds.append("closed")


def build(**settings):
    """A watcher with Orca's bits stubbed, collecting what it would speak."""
    spoken: list[str] = []
    reader = Reader(settings=ReaderSettings(**settings))
    live = types.SimpleNamespace(
        focused_only=False, flush_ms=10,
        speech_mode=settings.get("speech_mode", "queue"))
    watcher = TerminalWatcher(reader, lambda: live)
    watcher._speak = staticmethod(lambda m: spoken.append(m))  # type: ignore[method-assign]
    watcher._wanted = lambda event: event.source.get_role() == _FakeRole.TERMINAL
    watcher._from_watched_terminal = (
        lambda event: event.source.get_role() == _FakeRole.TERMINAL)
    watcher._just_typed = staticmethod(lambda: False)
    watcher._line_at = staticmethod(lambda source, offset: "")
    watcher._cues = _FakeCues()
    watcher._check_regions = lambda: None  # type: ignore[method-assign]
    watcher._interrupt = staticmethod(  # type: ignore[method-assign]
        lambda: spoken.append("<interrupt>"))
    return watcher, spoken


def run_timers():
    """Fire every armed timer once, as the main loop would."""
    for ident in list(timers):
        callback = timers.pop(ident, None)
        if callback is not None:
            callback()


# --- the finding this file exists for --------------------------------------

check("install registers the insert listener",
      (lambda w: (w.install(), w._listener.registered)[1])(build()[0]),
      ["object:text-changed:insert"])

w, spoken = build()
w.install()
w._on_insert(_Event("hello world\n"))
run_timers()
check("an insertion reaches speech -- the critical path that was dead",
      spoken, ["hello world"])

check("a non-terminal insertion is ignored",
      (lambda: (lambda w, s: (w.install(), w._on_insert(
          _Event("ignore me\n", role=_FakeRole.LABEL)), run_timers(), s)[-1])(
          *build()))(), [])

# A settings source that is an object rather than a callable is exactly the
# bug: this row proves the watcher really does call it.
calls = []
w2, _ = build()
w2._settings = lambda: (calls.append(1), types.SimpleNamespace(
    focused_only=False, flush_ms=10))[1]
w2.install()
w2._on_insert(_Event("x\n"))
run_timers()
check("the settings source is called, not merely held", len(calls) > 0, True)


# --- the one-shot timer re-arming while a fragment is held -----------------

w3, spoken3 = build()
w3.install()
w3._on_insert(_Event("complete\nincomplete-tail"))
run_timers()
check("a complete line is spoken and the fragment held",
      spoken3, ["complete"])
check("the timer re-armed itself, so the fragment is not stranded",
      len(timers) > 0, True)


# --- uninstall --------------------------------------------------------------

w4, _ = build()
w4.install()
check("installed reports true", w4.installed, True)
w4.uninstall()
check("uninstall deregisters", w4._listener, None)
check("and reports not installed", w4.installed, False)
check("installing twice is harmless",
      (lambda w: (w.install(), w.install(), w.installed)[-1])(build()[0]), True)
check("uninstalling twice is harmless",
      (lambda w: (w.install(), w.uninstall(), w.uninstall(), w.installed)[-1])(
          build()[0]), False)


# --- the quiet key ---------------------------------------------------------

w5, spoken5 = build()
w5.install()
w5._keypress_since_quiet = lambda: False
w5.arm_quiet()
w5._on_insert(_Event("while quiet\n"))
run_timers()
# The <interrupt> is the quiet key cutting off the backlog, which is the
# point of it: speak_message queues, so without interrupting, "be quiet"
# would stop new output while the reader went on hearing the old.
check("arming quiet interrupts, and nothing new is spoken",
      spoken5, ["<interrupt>"])
w5._keypress_since_quiet = lambda: True
w5._on_insert(_Event("after a key\n"))
run_timers()
check("and reading resumes after a keypress",
      spoken5, ["<interrupt>", "after a key"])


# --- a broken event must not take the screen reader down -------------------

class _Broken:
    @property
    def source(self):
        raise RuntimeError("boom")


w6, spoken6 = build()
w6.install()
try:
    w6._on_insert(_Broken())
    survived = True
except Exception:
    survived = False
check("an event that raises is swallowed, not propagated", survived, True)
w6._on_insert(_Event("still working\n"))
run_timers()
check("and the watcher still works afterwards", spoken6, ["still working"])

# --- speech modes, where the interrupting actually happens -----------------
# The <interrupt> entries are the stubbed interrupt call, so these rows show
# the real interleaving of cutting off and speaking.

def say(mode):
    w, spoken = build(speech_mode=mode)
    w.install()
    w._on_insert(_Event("one\ntwo\nthree\n"))
    run_timers()
    return spoken


check("queueing speaks all three and interrupts nothing",
      say("queue"), ["one", "two", "three"])
check("batch interrupts once then speaks the burst",
      say("batch"), ["<interrupt>", "one", "two", "three"])
check("line interrupts before each, so only the last survives in practice",
      say("line"),
      ["<interrupt>", "one", "<interrupt>", "two", "<interrupt>", "three"])
check("an unknown mode falls back to queueing",
      say("nonsense"), ["one", "two", "three"])

# --- watched regions, as the watcher announces them ------------------------

import terminal_companion.regions as _regions_mod  # noqa: E402


def with_regions(screen, *marks):
    """A watcher whose terminal shows `screen`, watching the marked spans.

    build() stubs _check_regions to a no-op so the autoread rows do not
    need a terminal; these rows want the real one back, or they test the
    stub and pass while reporting nothing.
    """
    w, spoken = build()
    w._check_regions = lambda: TerminalWatcher._check_regions(w)
    rs = _regions_mod.RegionSet()
    for name, first, last in marks:
        rs.add(_regions_mod.Region(name, first, last), screen)
    w.set_regions(rs)
    w._focused_terminal_lines = staticmethod(  # type: ignore[method-assign]
        lambda: screen)
    return w, spoken, rs


SCREEN = ["reply one", "reply two", "tool: Bash", "status: busy"]

w, spoken, rs = with_regions(SCREEN, ("content", 0, 2))
w._focused_terminal_lines = staticmethod(
    lambda: ["reply two", "tool: Bash", "tool: Read", "status: idle"])
w._check_regions()
check("one region speaks the new line alone, with no name",
      spoken, ["tool: Read"])

w2, spoken2, _ = with_regions(SCREEN, ("content", 0, 2), ("status", 3, 3))
w2._focused_terminal_lines = staticmethod(
    lambda: ["reply two", "tool: Bash", "tool: Read", "status: idle"])
w2._check_regions()
check("two regions are named, so it is clear which spoke",
      spoken2, ["content: tool: Read", "status: status: idle"])

w3, spoken3, _ = with_regions(SCREEN, ("content", 0, 2))
w3._check_regions()
check("an unchanged region says nothing", spoken3, [])

w4, spoken4, _ = with_regions(SCREEN, ("status", 3, 3))
w4._focused_terminal_lines = staticmethod(
    lambda: ["reply one", "reply two", "tool: Bash", ""])
w4._check_regions()
check("a region emptied is reported as cleared", spoken4, ["status cleared"])

w5, spoken5, _ = with_regions(SCREEN, ("content", 0, 2))
w5._focused_terminal_lines = staticmethod(
    lambda: ["reply one", "reply two", "tool: Bash", "status: THRASHING"])
w5._check_regions()
check("churn outside the region is ignored -- the point of marking it",
      spoken5, [])


# --- the spinner sound ------------------------------------------------------

import terminal_companion.watcher as watcher_module  # noqa: E402


class _FakePlayer:
    def __init__(self, playable=True):
        self.playable = playable
        self.log = []

    def play(self, path, volume=1.0):
        self.log.append(("play", path, volume))
        return self.playable

    def pause(self):
        self.log.append(("pause",))

    def close(self):
        self.log.append(("close",))


clock = [100.0]
real_time = watcher_module.time
watcher_module.time = types.SimpleNamespace(
    monotonic=lambda: clock[0], time=lambda: clock[0])


def spinner_watcher(sound="/sounds/modem.ogg", volume=40, playable=True,
                    screen=""):
    """A watcher with a spinner sound chosen and a player that records."""
    watcher, said = build()
    player = _FakePlayer(playable)
    watcher._player = player
    live = types.SimpleNamespace(
        focused_only=False, flush_ms=10, speech_mode="queue",
        spinner_sound=sound, spinner_volume=volume)
    watcher._settings = lambda: live
    watcher._from_watched_terminal = (
        lambda event: event.source.get_role() == _FakeRole.TERMINAL)
    watcher._just_typed = staticmethod(lambda: False)
    watcher._keypress_since_quiet = lambda: False
    lookbacks = []
    watcher._text_before = staticmethod(
        lambda source, offset: (lookbacks.append(offset),
                                screen[offset - 1:offset])[1])
    watcher.install()
    return watcher, player, said, live, lookbacks


def run_repeating():
    """Fire every armed timer once, keeping those that ask to repeat."""
    for ident in list(timers):
        callback = timers.pop(ident, None)
        if callback is not None and callback():
            timers[ident] = callback


def twirl(watcher, frames="/-\\|", offset=25, step=0.08):
    for char in frames:
        watcher._on_insert(_Event(char, offset=offset))
        clock[0] += step


w, player, said, live, _ = spinner_watcher()
twirl(w, "/-")
check("two frames start nothing", player.log, [])
twirl(w, "\\")
check("the third starts the sound, at the chosen volume",
      player.log, [("play", "/sounds/modem.ogg", 0.4)])
twirl(w, "|/-\\|/-\\")
check("it is started once, not once per frame", len(player.log), 1)
check("a timer is watching for the spinner to stop",
      w._spinner_poll_id != 0, True)
clock[0] += 0.5
run_repeating()
check("half a second's stall does not stop it", len(player.log), 1)
clock[0] += 2.0
run_repeating()
check("a spinner that has stopped stops the sound",
      player.log[-1], ("pause",))
check("and the timer retires", w._spinner_poll_id, 0)
clock[0] += 5.0
run_repeating()
check("no frame was ever spoken, however long it stalled", said, [])

twirl(w, "/-\\")
check("the next spinner starts it again",
      player.log[-1], ("play", "/sounds/modem.ogg", 0.4))

w.arm_quiet()
check("the quiet key silences the sound too", player.log[-1], ("pause",))
before = len(player.log)
twirl(w, "|/-\\")
check("and it stays silent while quiet", len(player.log), before)
w._keypress_since_quiet = lambda: True
twirl(w, "/-\\|")
check("a keypress brings it back, with no other output needed",
      player.log[-1], ("play", "/sounds/modem.ogg", 0.4))

w, player, said, _, _ = spinner_watcher()
twirl(w, "/-\\|")
w._on_insert(_Event("... done!\n", offset=24))
clock[0] += 0.4
run_repeating()
check("output replacing the spinner ends the sound promptly",
      player.log[-1], ("pause",))
check("and the output itself is still read", said, ["... done!"])

w, player, _, _, _ = spinner_watcher(sound="")
twirl(w, "/-\\|/-\\|")
check("with no sound chosen, nothing plays", player.log, [])
check("and the tracker is never fed", w._spinner._count, 0)

w, player, _, live, _ = spinner_watcher()
twirl(w, "/-\\|")
live.spinner_sound = ""
clock[0] += 0.1
run_repeating()
check("clearing the setting mid-spin stops the sound",
      player.log[-1], ("pause",))

w, player, _, _, _ = spinner_watcher(playable=False)
twirl(w, "/-\\|/-")
check("an unplayable file leaves no timer running", w._spinner_poll_id, 0)

w, player, _, _, _ = spinner_watcher()
w._just_typed = staticmethod(lambda: True)
twirl(w, "/-\\|/-")
check("characters swapped by typing are not a spinner", player.log, [])

w, player, _, _, _ = spinner_watcher()
w._wanted = lambda event: False
twirl(w, "/-\\|")
check("frames Orca would attribute to the command still count",
      player.log, [("play", "/sounds/modem.ogg", 0.4)])

# A braille spinner as VTE reports it: the event says " " at offset 1 every
# time, and only the screen shows the glyph.
w, player, _, _, lookbacks = spinner_watcher()
for glyph in "\u2819\u2839\u2838":
    w._text_before = staticmethod(
        lambda source, offset, glyph=glyph: (lookbacks.append(offset), glyph)[1])
    w._on_insert(_Event(" ", offset=1))
    clock[0] += 0.08
check("a glyph spinner is found by reading the screen back",
      player.log, [("play", "/sounds/modem.ogg", 0.4)])
check("one read-back per frame", lookbacks, [1, 1, 1])
check("and VTE's phantom space is not passed on to be read",
      w._reader.holding, False)

w, player, said, _, _ = spinner_watcher()
w._on_insert(_Event("[|] working 1s", offset=44))
twirl(w, "/-\\", offset=45)
w._on_insert(_Event("|] working 2\n", offset=45))
clock[0] += 0.1
run_repeating()
check("a redraw carrying text of its own still reaches the reader",
      said, ["|] working 2"])

w, player, _, _, lookbacks = spinner_watcher()
for text in ("a line of output\n", "7", "/"):
    w._on_insert(_Event(text, offset=30))
check("ordinary output, digits and ASCII frames cost no read-back",
      lookbacks, [])

w, player, _, _, _ = spinner_watcher()
twirl(w, "/-\\|")
w.uninstall()
check("uninstall stops the sound and closes the player",
      player.log[-2:], [("pause",), ("close",)])

# What Orca's wrapped classifier asks. Orca itself is absent here, so the
# wrapping is exercised in tests-orca-api.py; this is the question it puts.
w, player, _, live, _ = spinner_watcher()
w._on_insert(_Event("/", offset=25))
check("the frame just heard is claimed from Orca",
      w._is_claimed_frame(_Event("/", offset=25)), True)
check("so is a first frame the tracker has not met yet",
      w._is_claimed_frame(_Event("-", offset=90)), True)
check("ordinary output is not",
      w._is_claimed_frame(_Event("hello\n", offset=25)), False)
check("nor a frame in something that is not a terminal",
      w._is_claimed_frame(_Event("/", role=_FakeRole.LABEL, offset=25)), False)
live.spinner_sound = ""
check("and with no sound chosen Orca is left entirely alone",
      w._is_claimed_frame(_Event("/", offset=25)), False)
check("without Orca to wrap, installing still succeeded",
      (w.installed, w._orca_classifier), (True, None))


# --- 1.8.0: redraws, cues and taking output from Orca -----------------------

from terminal_companion import tones as tones_module  # noqa: E402
from terminal_companion.reader import Utterance as _Utterance  # noqa: E402

BAR_LINES = ["[#         ] 10%", "[##        ] 25%", "[####      ] 40%",
             "[##########] 100%"]
# The insertions a real terminal sent for those redraws.
BAR_FRAGMENTS = ["[#         ] 10%\n", "#        ] 25", "##      ] 40", "###] 10"]


def redraw_watcher(**settings):
    watcher, said = build(**settings)
    screen = {"line": ""}
    reads = []
    watcher._line_at = staticmethod(
        lambda source, offset: (reads.append(offset), screen["line"])[1])
    live = types.SimpleNamespace(
        focused_only=False, flush_ms=10, speech_mode="queue", spinner_sound="",
        sound_volume=45, autoread=True, own_command_output=True)
    watcher._settings = lambda: live
    watcher._last_key_was_return = staticmethod(lambda: True)
    watcher.install()
    return watcher, said, screen, reads, live


def draw(watcher, screen, pairs):
    for line, fragment in pairs:
        screen["line"] = line
        watcher._on_insert(_Event(fragment, offset=2))
        clock[0] += 0.3
        run_repeating()


w, said, screen, reads, live = redraw_watcher()
draw(w, screen, zip(BAR_LINES, BAR_FRAGMENTS))
check("a bar is followed by notes rising with it",
      w._cues.sounds, [tones_module.render("progress", f) for f in (0.25, 0.4, 1.0)])
check("at the volume set", w._cues.level, 0.45)
check("with the figure spoken at its quarters, and never the fragments",
      said, ["[#         ] 10%", "25 percent", "100 percent"])
check("the whole line is read back once per redraw, not for the first "
      "line that arrived with its newline", len(reads), 3)

w, said, screen, reads, _ = redraw_watcher()
for text in ("plain words", "more words here"):
    w._on_insert(_Event(text, offset=5))
check("a change with no digit or bar in it costs no read-back", reads, [])
w._just_typed = staticmethod(lambda: True)
w._on_insert(_Event("12", offset=5))
check("nor does anything just typed", reads, [])

w, said, screen, reads, _ = redraw_watcher()
draw(w, screen, zip(BAR_LINES[:2], BAR_FRAGMENTS[:2]))
event = _Event(BAR_FRAGMENTS[1], offset=2)
before = len(reads)
check("the redraw just dealt with is claimed from Orca",
      w._is_claimed_redraw(event), True)
check("from memory, without reading the screen again", len(reads), before)
screen["line"] = BAR_LINES[2]
check("one Orca asks about first is claimed by reading the line",
      (w._is_claimed_redraw(_Event("##      ] 40", offset=3)), len(reads)),
      (True, before + 1))
screen["line"] = "an ordinary line 12"
check("an ordinary line with a number in it is not claimed",
      w._is_claimed_redraw(_Event("12", offset=17)), False)

# Who reads a command's output after Return.
w, _, _, _, live = redraw_watcher()
event = _Event("compiling\n")
check("after Return, with autoread on, the output is this add-on's",
      w._owns_output(event), True)
w._last_key_was_return = staticmethod(lambda: False)
check("after Tab or an arrow it stays Orca's", w._owns_output(event), False)
w._last_key_was_return = staticmethod(lambda: True)
live.autoread = False
check("with autoread off it stays Orca's -- nothing here would read it",
      w._owns_output(event), False)
live.autoread = True
live.own_command_output = False
check("and the setting hands it back to Orca", w._owns_output(event), False)
live.own_command_output = True
check("output from something that is not a terminal is never taken",
      w._owns_output(_Event("x\n", role=_FakeRole.LABEL)), False)

# Presenting: sounds, speech and the flood's interruption.
w, said, _, _, _ = redraw_watcher()
w._present([_Utterance("", "flood", ("tick",)),
            _Utterance("50 percent", "progress", ("progress", 0.5)),
            _Utterance("", "progress", ("done", 0.25))])
check("a flood beginning drops the backlog; sounds and words both go out",
      (said, w._cues.sounds),
      (["<interrupt>", "50 percent"],
       [tones_module.render("tick"), tones_module.render("progress", 0.5),
        tones_module.render("done", 0.25)]))

w, _, _, _, _ = redraw_watcher()
cues = w._cues
w.uninstall()
check("uninstall closes the cue player", cues.sounds[-1], "closed")

watcher_module.time = real_time

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
