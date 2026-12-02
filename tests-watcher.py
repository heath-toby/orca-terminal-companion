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

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
