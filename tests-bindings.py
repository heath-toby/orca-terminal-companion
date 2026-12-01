#!/usr/bin/env python3
"""The keybindings must not shadow Orca's own, or another add-on's.

A clash is silent: the add-on's command wins and one of Orca's stops working,
with nothing said about it. The first draft of this add-on took Orca+Ctrl+L
and Orca+Ctrl+K, which are Orca's own.

Usage: python3 tests-bindings.py
"""

from __future__ import annotations

import glob
import os
import re
import sys

sys.path.insert(0, "/usr/lib/python3.14/site-packages")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


def orca_ctrl_keys() -> set[str]:
    """Every key Orca itself binds with the Orca+Ctrl modifier."""

    taken = set()
    for path in (
        glob.glob("/usr/lib/python3.14/site-packages/orca/*.py")
        + glob.glob("/usr/lib/python3.14/site-packages/orca/scripts/*.py")
    ):
        source = open(path, errors="replace").read()
        for match in re.finditer(
            r'"([a-zA-Z0-9]+)"[^)]{0,80}ORCA_CTRL_MODIFIER_MASK', source
        ):
            taken.add(match.group(1).lower())
    return taken


#: A KeyBinding call, with its key and the whole modifier expression. The
#: modifiers must be captured in full: CapitalBeep binds
#: ORCA_CTRL_MODIFIER_MASK | SHIFT_MODIFIER_MASK, which is Orca+Ctrl+Shift+C
#: and does not clash with Clock's Orca+Ctrl+C. An earlier version of this
#: test stopped at the first mask name and reported a clash that was not
#: there -- a test that cries wolf is worse than no test.
_BINDING = re.compile(
    r"KeyBinding\(\s*\n?\s*\"([a-zA-Z0-9]+)\"\s*,\s*\n?\s*([^)]*?)\s*,?\s*\)",
    re.MULTILINE,
)


def _is_plain_orca_ctrl(modifiers: str) -> bool:
    """Whether the modifier expression is exactly Orca+Ctrl, nothing more."""

    names = {n.strip() for n in modifiers.split("|")}
    return names == {"keybindings.ORCA_CTRL_MODIFIER_MASK"}


def installed_addon_keys() -> dict[str, set[str]]:
    """Every *plain* Orca+Ctrl key the other installed add-ons bind."""

    found: dict[str, set[str]] = {}
    base = os.path.expanduser("~/.local/share/orca/extensions")
    for path in glob.glob(f"{base}/*/*.py"):
        package = os.path.basename(os.path.dirname(path))
        if package == "terminal_companion":
            continue
        source = open(path, errors="replace").read()
        for match in _BINDING.finditer(source):
            if _is_plain_orca_ctrl(match.group(2)):
                found.setdefault(package, set()).add(match.group(1).lower())
    return found


def our_keys() -> set[str]:
    """The keys this add-on binds, read from its source."""

    source = open("terminal_companion/__init__.py", encoding="utf-8").read()
    return {m.group(1).lower() for m in re.finditer(r'command\("\w+",\s*"(\w+)"', source)}


ORCA = orca_ctrl_keys()
ADDONS = installed_addon_keys()
OURS = our_keys()

check("the add-on binds some keys", len(OURS) > 0, True)
check("none of our keys is one of Orca's own",
      sorted(OURS & ORCA), [])
check("Orca really does own l and k, so this test can fail",
      {"l", "k"} <= ORCA, True)

for package, keys in sorted(ADDONS.items()):
    check(f"no clash with {package}", sorted(OURS & keys), [])

check("every binding is a single character, as Orca expects",
      sorted({k for k in OURS if len(k) != 1}), [])

# The row that catches a mis-written clash test rather than a clash:
# CapitalBeep's Ctrl+Shift+C must not be read as a plain Ctrl+C.
check("a Ctrl+Shift binding is not mistaken for a plain Ctrl one",
      "c" not in ADDONS.get("capitalbeep", set()), True)
check("but Clock's genuine plain Ctrl+C is still seen",
      "c" in ADDONS.get("clock", set()), True)

width = max(len(r[0]) for r in rows)
print()
print(f"  ours: {' '.join(sorted(OURS))}")
print(f"  orca: {' '.join(sorted(ORCA))}")
print(f"  other add-ons: {ADDONS}")
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
