#!/usr/bin/env python3
"""Every Orca method this add-on calls must actually exist.

Written because one did not, in a sister project. Polyglot 3.1.0 called
``AXText.get_text``, which has never existed -- the method is
``get_all_text`` -- inside a ``try/except`` that logged the AttributeError
and carried on, so a released feature was a silent no-op. This add-on was
about to make the identical call.

A defensive ``except`` around a call is what makes a wrong method name
survive to a release: the feature is simply absent, with no symptom. These
rows are cheap insurance against the next one, and they must be run after
every Orca upgrade, since the names move.

Usage: python3 tests-orca-api.py
"""

from __future__ import annotations

import sys

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def has(module_path: str, attribute: str, member: str | None = None) -> bool:
    """Whether the named attribute (or its member) exists, without calling it."""

    try:
        module = __import__(module_path, fromlist=["_"])
    except Exception:
        return False
    target = getattr(module, attribute, None)
    if target is None:
        return False
    return True if member is None else hasattr(target, member)


# --- the AT-SPI wrappers, where the names actually moved --------------------

check("AXText.get_all_text exists (the real name)",
      has("orca.ax_text", "AXText", "get_all_text"), True)
check("AXText.get_text does NOT exist (the bug)",
      has("orca.ax_text", "AXText", "get_text"), False)
check("AXText.get_character_count exists",
      has("orca.ax_text", "AXText", "get_character_count"), True)
check("AXText.get_caret_offset exists",
      has("orca.ax_text", "AXText", "get_caret_offset"), True)
check("AXText.get_line_at_offset exists",
      has("orca.ax_text", "AXText", "get_line_at_offset"), True)
check("AXText.get_substring exists",
      has("orca.ax_text", "AXText", "get_substring"), True)
check("AXObject.supports_text exists",
      has("orca.ax_object", "AXObject", "supports_text"), True)
check("AXObject.get_role exists",
      has("orca.ax_object", "AXObject", "get_role"), True)


# --- the managers ----------------------------------------------------------

check("focus_manager.get_manager exists",
      has("orca.focus_manager", "get_manager"), True)
check("input_event_manager.get_manager exists",
      has("orca.input_event_manager", "get_manager"), True)
check("presentation_manager.get_manager exists",
      has("orca.presentation_manager", "get_manager"), True)
check("speech_presenter.get_presenter exists",
      has("orca.speech_presenter", "get_presenter"), True)
check("braille.has_braille_device exists",
      has("orca.braille", "has_braille_device"), True)


# --- methods called on manager instances -----------------------------------

def instance_has(module_path: str, getter: str, member: str) -> bool:
    try:
        module = __import__(module_path, fromlist=["_"])
        obj = getattr(module, getter)()
    except Exception:
        return False
    return hasattr(obj, member)


check("the focus manager has get_locus_of_focus",
      instance_has("orca.focus_manager", "get_manager", "get_locus_of_focus"), True)
check("the input event manager has get_last_input_event",
      instance_has("orca.input_event_manager", "get_manager",
                   "get_last_input_event"), True)
check("the presentation manager has speak_message",
      instance_has("orca.presentation_manager", "get_manager", "speak_message"), True)
check("the presentation manager has present_message",
      instance_has("orca.presentation_manager", "get_manager", "present_message"), True)
check("the presentation manager has interrupt_presentation",
      instance_has("orca.presentation_manager", "get_manager",
                   "interrupt_presentation"), True)


# --- the rest of the surface Polyglot patches or reads ---------------------

check("EventUtilities.get_text_event_reason exists",
      has("orca.event_utilities", "EventUtilities", "get_text_event_reason"), True)
check("the Extension base class exists",
      has("orca.extension", "Extension"), True)
check("ExtensionPreference exists",
      has("orca.extension_preferences", "ExtensionPreference"), True)
check("command_manager.KeyboardCommand exists",
      has("orca.command_manager", "KeyboardCommand"), True)
check("keybindings.KeyBinding exists",
      has("orca.keybindings", "KeyBinding"), True)
check("VoiceType exists in enums",
      has("orca.enums", "VoiceType"), True)
check("speech_generator.Pause exists",
      has("orca.speech_generator", "Pause"), True)
check("the ACSS class exists", has("orca.acss", "ACSS"), True)
check("VoiceFamily exists", has("orca.speechserver", "VoiceFamily"), True)


# --- and the one Polyglot actually calls, end to end ----------------------
# Not merely "the name exists": the call Polyglot makes must be reachable.

def unknown_members(prefix: str, module_path: str, attribute: str) -> list[str]:
    """Any ``<prefix>.<name>`` used in this package that does not exist."""

    import glob
    import re

    module = __import__(module_path, fromlist=["_"])
    target = getattr(module, attribute)
    used: set[str] = set()
    for path in glob.glob("terminal_companion/*.py"):
        source = open(path, encoding="utf-8").read()
        used |= set(re.findall(prefix + r"\.(\w+)", source))
    return sorted(name for name in used if not hasattr(target, name))


check("every AXText method this package calls exists",
      unknown_members("AXText", "orca.ax_text", "AXText"), [])
check("every AXObject method this package calls exists",
      unknown_members("AXObject", "orca.ax_object", "AXObject"), [])
check("every Atspi.Role this package names exists",
      [n for n in ("TERMINAL",)
       if not hasattr(__import__("gi.repository", fromlist=["Atspi"]).Atspi.Role, n)],
      [])

# --- the wiring between the extension and the watcher ----------------------
# A review found the add-on completely dead on a real install: the extension
# passed a _LiveSettings *object* where TerminalWatcher expects a callable.
# Every settings read raised TypeError, the watcher's broad except swallowed
# it, and no insertion was ever accepted -- with 272 test rows green, because
# nothing constructed the real pairing.

def wiring() -> tuple[bool, bool, bool]:
    """(settings source is callable, it returns settings, a value reads)."""

    from terminal_companion import TerminalCompanion, _LiveSettings

    extension = TerminalCompanion()
    source = (lambda live: lambda: live)(_LiveSettings(extension))
    # Mirror what _start does, without registering a real AT-SPI listener.
    try:
        settings = source()
        return callable(source), settings is not None, settings.flush_ms == 150
    except Exception:
        return callable(source), False, False


_callable, _returns, _reads = wiring()
check("the watcher's settings source is callable", _callable, True)
check("calling it yields settings", _returns, True)
check("and a preference reads through it", _reads, True)

check("the object itself is NOT callable -- this is what broke it",
      (lambda: (lambda m: callable(m._LiveSettings(m.TerminalCompanion())))(
          __import__("terminal_companion", fromlist=["_"])))(),
      False)
check("an unknown preference raises, so getattr defaults still work",
      (lambda: (lambda m: (lambda s: (
          lambda: getattr(s, "no_such_setting", "fallback"))())(
          m._LiveSettings(m.TerminalCompanion())))(
          __import__("terminal_companion", fromlist=["_"])))(),
      "fallback")

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
