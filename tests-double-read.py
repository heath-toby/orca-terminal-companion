#!/usr/bin/env python3
"""This add-on must never read what Orca reads.

Toby found output being read twice. The cause: Orca speaks an insertion
whose reason appears in a local `reason_messages` dict in
`scripts/default.py` and is not in `silent_reasons`, and the skip-list here
had missed three of them -- notably `UNSPECIFIED_COMMAND`, Orca's "due to
command". That explains why it was intermittent: the first insertion after
Enter is attributed to the command, while later output from the same
long-running command falls through to UNKNOWN and is dropped by Orca.

Hand-maintaining that list is exactly how the bug happened, so these rows
read Orca's own sets **out of its source with the AST** and fail if the
skip-list stops covering them. A new reason in a future Orca then shows up
as a failing test rather than as everything being said twice.

Usage: python3 tests-double-read.py
"""

from __future__ import annotations

import ast
import os
import sys
import types

sys.path.insert(0, "/usr/lib/python3.14/site-packages")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gi  # noqa: E402

gi.require_version("Atspi", "2.0")

_package = types.ModuleType("terminal_companion")
_package.__path__ = [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "terminal_companion")]
sys.modules["terminal_companion"] = _package

from terminal_companion.watcher import (  # noqa: E402
    _ECHO_REASONS,
    _SKIPPED_REASON_NAMES,
    _SPOKEN_BY_ORCA,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


DEFAULT_SCRIPT = "/usr/lib/python3.14/site-packages/orca/scripts/default.py"


def orca_reason_sets() -> tuple[set[str], set[str]]:
    """(reasons Orca has a message for, reasons it stays silent about).

    Read from Orca's source rather than imported, because both are locals
    inside `_on_text_inserted` and cannot be reached any other way.
    """

    tree = ast.parse(open(DEFAULT_SCRIPT, encoding="utf-8").read())
    spoken: set[str] = set()
    silent: set[str] = set()

    def names_in(node) -> set[str]:
        found = set()
        for item in ast.walk(node):
            if (
                isinstance(item, ast.Attribute)
                and isinstance(item.value, ast.Name)
                and item.value.id == "TextEventReason"
            ):
                found.add(item.attr)
        return found

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if not isinstance(target, ast.Name) or node.value is None:
                continue
            # Both spellings. Orca renamed these -- ``reason_messages`` ->
            # ``_INSERTION_DESCRIPTIONS`` and ``silent_reasons`` ->
            # ``_SILENT_INSERTION_REASONS``, moved from locals to class
            # attributes -- with the logic unchanged: a reason with a
            # description is spoken unless it is also in the silent tuple.
            # Looking for one spelling only is what rotted this guard; it
            # found nothing, reported no reasons at all, and would have
            # happily passed the load-bearing row below on an empty set.
            if target.id in ("reason_messages", "_INSERTION_DESCRIPTIONS"):
                spoken |= names_in(node.value)
            elif target.id in ("silent_reasons", "_SILENT_INSERTION_REASONS"):
                silent |= names_in(node.value)
    return spoken, silent


SPOKEN, SILENT = orca_reason_sets()

check("Orca's insertion-description table was found in its source",
      len(SPOKEN) > 0, True)
check("and its silent-insertion reasons too", len(SILENT) > 0, True)

# The load-bearing row. Anything Orca speaks, we must not.
speaks = SPOKEN - SILENT
check("every reason Orca speaks is skipped here",
      sorted(speaks - _SKIPPED_REASON_NAMES), [])

check("UNSPECIFIED_COMMAND is one of them -- the bug Toby found",
      "UNSPECIFIED_COMMAND" in speaks and "UNSPECIFIED_COMMAND" in _SKIPPED_REASON_NAMES,
      True)
check("so is MOUSE_MIDDLE_BUTTON",
      "MOUSE_MIDDLE_BUTTON" in _SKIPPED_REASON_NAMES, True)
check("so is AUTO_INSERTION_PRESENTABLE",
      "AUTO_INSERTION_PRESENTABLE" in _SKIPPED_REASON_NAMES, True)

# Orca presents terminal repaints in a separate branch of the same handler,
# so they are not in reason_messages but must still be skipped.
check("the terminal repaint reasons are skipped",
      {"TERMINAL_LINE_NAVIGATION_REPAINT",
       "TERMINAL_SCROLLING_REPAINT"} <= _SKIPPED_REASON_NAMES, True)
check("and Orca's handler really does present them itself",
      all(name in open(DEFAULT_SCRIPT, encoding="utf-8").read()
          for name in ("TERMINAL_SCROLLING_REPAINT", "say_line")), True)

# Every name we skip must be a real enum member, or the comparison against
# `reason.name` silently never matches.
from orca.enums import TextEventReason  # noqa: E402

real = {member.name for member in TextEventReason}
check("every skipped name is a real TextEventReason",
      sorted(_SKIPPED_REASON_NAMES - real), [])
check("UNKNOWN is NOT skipped -- it is what terminal output classifies as",
      "UNKNOWN" in _SKIPPED_REASON_NAMES, False)
check("and UNKNOWN is a real member we rely on",
      "UNKNOWN" in real, True)

# The two halves of the list are about different things; neither is empty.
check("the Orca-speaks half is populated", len(_SPOKEN_BY_ORCA) > 0, True)
check("the echo half is populated", len(_ECHO_REASONS) > 0, True)
check("and together they are the skip-list",
      _SPOKEN_BY_ORCA | _ECHO_REASONS, _SKIPPED_REASON_NAMES)

print()
print(f"  Orca speaks:        {sorted(speaks)}")
print(f"  Orca stays silent:  {sorted(SILENT)}")
print(f"  this add-on skips:  {len(_SKIPPED_REASON_NAMES)} reasons")

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
