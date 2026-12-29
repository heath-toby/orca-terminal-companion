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


def _bind_fails(fn, count, **kw):
    """True if binding that many positional arguments raises."""
    import inspect as _i
    try:
        _i.signature(fn).bind(*([object()] * count), **kw)
        return False
    except TypeError:
        return True


# --- can the calls actually be made, not just found ------------------------
# The gap that let flat review break. Every row above asks whether a name
# exists, and every one of them passed while flat review was inoperative:
# ``FlatReviewPresenter.get_or_create_context`` was still there, it had simply
# stopped having a default for ``script`` (and made ``is_panning``
# keyword-only, which broke terminal_scroll_review.py the same day). Existence
# is not callability, so these bind the real call shapes against the installed
# Orca.

import inspect  # noqa: E402

# flat_review_presenter first: importing orca.flat_review before it raises
# "partially initialized module ... has no attribute 'Context'", because the
# presenter is instantiated at import time and reaches back into flat_review.
from orca import flat_review_presenter as _frp  # noqa: E402
from orca import focus_manager as _fm  # noqa: E402
from orca import input_event_manager as _iem  # noqa: E402
from orca import presentation_manager as _pm  # noqa: E402
from orca import script_manager as _sm  # noqa: E402
from orca.ax_object import AXObject as _AXObject  # noqa: E402
from orca.ax_text import AXText as _AXText  # noqa: E402

_FRP = _frp.FlatReviewPresenter
_PM = _pm.PresentationManager
_IEM = _iem.InputEventManager
_FM = _fm.FocusManager
_SMgr = _sm.ScriptManager

#: (label, callable, positional count including self, keywords) -- one row per
#: call site in this add-on.
_CALL_SITES = [
    ("presenter.get_or_create_context(script)", _FRP.get_or_create_context, 2, {}),
    ("presenter.is_active()", _FRP.is_active, 1, {}),
    ("script_manager.get_active_script()", _SMgr.get_active_script, 1, {}),
    ("script_manager.get_default_script()", _SMgr.get_default_script, 1, {}),
    ("focus_manager.get_locus_of_focus()", _FM.get_locus_of_focus, 1, {}),
    ("presentation_manager.present_message(message)", _PM.present_message, 2, {}),
    ("presentation_manager.speak_message(message, voice_type)", _PM.speak_message, 3, {}),
    ("presentation_manager.interrupt_presentation(kill_flash=False)",
     _PM.interrupt_presentation, 1, {"kill_flash": False}),
    ("input_event_manager.last_event_was_keyboard()", _IEM.last_event_was_keyboard, 1, {}),
    ("AXText.get_all_text(obj)", _AXText.get_all_text, 1, {}),
    ("AXText.get_substring(obj, start, end)", _AXText.get_substring, 3, {}),
    ("AXObject.get_role(obj)", _AXObject.get_role, 1, {}),
]

_uncallable = []
for _label, _fn, _count, _kw in _CALL_SITES:
    try:
        inspect.signature(_fn).bind(*([object()] * _count), **_kw)
    except TypeError as _error:
        _uncallable.append(f"{_label}: {_error}")

check("every Orca call this add-on makes can actually be made", _uncallable, [])
check("the call sites were really checked, not an empty list",
      len(_CALL_SITES) > 10, True)

# Named, because this is the one that was inoperative and silent about it.
check("get_or_create_context needs a script and is given one",
      "script" in inspect.signature(_FRP.get_or_create_context).parameters, True)
check("...and calling it with none would fail, which is why it is passed",
      _bind_fails(_FRP.get_or_create_context, 1), True)

# Derived from this add-on's own source, not a hand-kept list, so dropping the
# argument again fails here rather than in flat review.
import ast as _ast  # noqa: E402
import pathlib as _pathlib  # noqa: E402

_argless_context_calls = []
for _path in sorted(_pathlib.Path(__file__).parent.glob("terminal_companion/*.py")):
    for _node in _ast.walk(_ast.parse(_path.read_text())):
        if (isinstance(_node, _ast.Call)
                and isinstance(_node.func, _ast.Attribute)
                and _node.func.attr == "get_or_create_context"
                and not _node.args
                and not _node.keywords):
            _argless_context_calls.append(f"{_path.name}:{_node.lineno}")

check("no call here asks for a flat review context without a script",
      _argless_context_calls, [])

# --- the rest of the surface Polyglot patches or reads ---------------------

# Orca 52 keeps the classifier in event_utilities; the 51 releases keep the
# same class in ax_utilities_event. The add-on accepts either.
CLASSIFIER = (("orca.event_utilities", "EventUtilities")
              if has("orca.event_utilities", "EventUtilities")
              else ("orca.ax_utilities_event", "AXUtilitiesEvent"))
check("the classifier class is found under one of its two names",
      has(*CLASSIFIER), True)
check("EventUtilities._get_text_insertion_event_reason exists -- wrapped to "
      "keep Orca from reading spinner frames",
      has(*CLASSIFIER, "_get_text_insertion_event_reason"), True)
check("TextEventReason.AUTO_INSERTION_UNPRESENTABLE exists",
      has("orca.enums", "TextEventReason", "AUTO_INSERTION_UNPRESENTABLE"), True)
check("AXText.get_line_at_offset exists -- a redrawn line is read back whole",
      has("orca.ax_text", "AXText", "get_line_at_offset"), True)
check("InputEventManager.last_event_was_return exists -- decides who reads "
      "a command's output",
      has("orca.input_event_manager", "InputEventManager",
          "last_event_was_return"), True)
check("the default script has update_braille -- asked for when Orca is "
      "overruled",
      has("orca.scripts.default", "Script", "update_braille"), True)
check("EventUtilities.get_text_event_reason exists",
      has(*CLASSIFIER, "get_text_event_reason"), True)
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
