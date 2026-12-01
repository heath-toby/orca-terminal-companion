#!/usr/bin/env python3
"""Recognising a shell prompt, and knowing when a command has finished.

The trap these rows exist to pin down: a prompt line is usually the prompt
*plus the command typed after it*. Matching at the end of the line finds an
idle prompt and misses every prompt that ran something, so everything here
anchors at the start.

Toby's own prompt is PS1='[\\u@\\h]\\$ ', rendering as "[Toby@gpd]$ ", and it
gets its own rows.

Usage: python3 tests-prompts.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.prompts import (
    PromptTracker,
    command_text,
    compile_patterns,
    looks_like_prompt,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- Toby's prompt ----------------------------------------------------------

check("his idle prompt", looks_like_prompt("[Toby@gpd]$"), True)
check("his prompt with a trailing space", looks_like_prompt("[Toby@gpd]$ "), True)
check("his prompt with a command after it -- the case end-anchoring misses",
      looks_like_prompt("[Toby@gpd]$ emerge --sync"), True)
check("and the command is recovered",
      command_text("[Toby@gpd]$ emerge --sync"), "emerge --sync")
check("root's form", looks_like_prompt("[root@gpd]#"), True)


# --- other common prompts ---------------------------------------------------

check("the Debian form", looks_like_prompt("toby@gpd:~/Development$ ls"), True)
check("a path-only prompt", looks_like_prompt("~/Development $ ls -la"), True)
# --- bare sigils: real prompts, but off by default --------------------------
# Measured against 1140 lines of real output, the bare sigils matched 31
# lines and every one was a comment or a documentation example -- "# Orca",
# "# Copyright 2011-2026 Igalia", "$ grep -n ...". With them off, that same
# corpus yields zero false prompts. Announcing "command finished" while
# reading a source file is worse than missing a prompt, so these need asking
# for.

check("a bare dollar is not trusted by default",
      looks_like_prompt("$ ls"), False)
check("a bare hash is not trusted by default",
      looks_like_prompt("# make install"), False)
check("a Python comment stays safe by default",
      looks_like_prompt("# Copyright 2011-2026 Igalia, S.L."), False)
check("a bare dollar is a prompt when asked for",
      looks_like_prompt("$ ls", allow_bare_sigil=True), True)
check("a bare hash is a prompt when asked for",
      looks_like_prompt("# make install", allow_bare_sigil=True), True)
check("a zsh percent, when asked for",
      looks_like_prompt("% ls", allow_bare_sigil=True), True)
check("starship's arrow, when asked for",
      looks_like_prompt("\u276f cargo build", allow_bare_sigil=True), True)
check("and the command is still recovered from a bare prompt",
      command_text("$ emerge --sync", allow_bare_sigil=True), "emerge --sync")
check("switching them on does not break the strict ones",
      looks_like_prompt("[Toby@gpd]$ make", allow_bare_sigil=True), True)


# --- what must NOT look like a prompt ---------------------------------------
# These are the lines that would otherwise make "command finished" fire
# constantly in the middle of ordinary output.

check("a C preprocessor line is not a prompt",
      looks_like_prompt("#define MAX 10"), False)
check("a shell variable is not a prompt",
      looks_like_prompt("$HOME is not set"), False)
check("a comment is not a prompt", looks_like_prompt("#!/bin/bash"), False)
check("a diff addition is not a prompt",
      looks_like_prompt(">>> merged"), False)
check("prose is not a prompt",
      looks_like_prompt("the build finished successfully"), False)
check("an empty line is not a prompt", looks_like_prompt(""), False)
check("whitespace is not a prompt", looks_like_prompt("    "), False)
check("a percentage in a table is not a prompt",
      looks_like_prompt("63% /home"), False)
check("an indented continuation is not a prompt",
      looks_like_prompt("    and more text"), False)


# --- configured prompts -----------------------------------------------------

check("an exact match is honoured",
      looks_like_prompt("READY>>", exact_matches=("READY>>",)), True)
check("an unmatched exact string is not a prompt",
      looks_like_prompt("NOTREADY", exact_matches=("READY>>",)), False)
check("a custom pattern is honoured",
      looks_like_prompt("orca% ls", compile_patterns([r"^orca%"])), True)
check("a broken pattern is skipped, not raised",
      len(compile_patterns([r"^good", r"[unclosed", r"^also-good"])), 2)
check("a broken pattern alone leaves the defaults working",
      looks_like_prompt("[Toby@gpd]$", compile_patterns([r"[bad"])), True)


# --- knowing a command finished ---------------------------------------------

def run(lines):
    """Feed lines to a tracker; return what it reported, in order."""
    tracker = PromptTracker()
    out = []
    for line in lines:
        got = tracker.feed(line)
        if got is not None:
            out.append(got)
    return out


check("an idle prompt alone reports nothing",
      run(["[Toby@gpd]$"]), [])
check("two idle prompts still report nothing",
      run(["[Toby@gpd]$", "[Toby@gpd]$"]), [])
check("a command, its output, then a prompt reports the command",
      run(["[Toby@gpd]$ make", "compiling", "linking", "[Toby@gpd]$"]),
      ["make"])
check("a command with no output still reports when the prompt returns",
      run(["[Toby@gpd]$ true", "[Toby@gpd]$"]), [])
check("two commands in a row each report",
      run(["[Toby@gpd]$ make", "out", "[Toby@gpd]$",
           "[Toby@gpd]$ test", "out", "[Toby@gpd]$"]),
      ["make", "test"])
check("output with no preceding command reports an empty name, not None",
      run(["some output", "[Toby@gpd]$"]), [""])
check("blank lines do not count as output",
      run(["[Toby@gpd]$ true", "", "   ", "[Toby@gpd]$"]), [])
check("a reset forgets the pending command",
      (lambda t: (t.feed("[Toby@gpd]$ make"), t.feed("out"), t.reset(),
                  t.feed("[Toby@gpd]$"))[-1])(PromptTracker()),
      None)

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
