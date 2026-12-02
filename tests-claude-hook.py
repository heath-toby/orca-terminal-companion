#!/usr/bin/env python3
"""Hearing from Claude Code's Stop hook that a reply has finished.

The hook cannot speak -- command hooks run without a controlling terminal
-- so it drops a payload in a runtime directory and the add-on says what it
contains. These rows cover the parsing (defensive, because the format is
another program's and is documented as internal), what to say in each mode,
and the end-to-end path from a real payload file to the words spoken.

Usage: python3 tests-claude-hook.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from terminal_companion.claude_hook import (
    ANNOUNCE_MESSAGE,
    DEFAULT_REPLY_MAX,
    ON_REPLY_ANNOUNCE,
    ON_REPLY_OFF,
    ON_REPLY_READ,
    parse_payload,
    reply_text,
    what_to_say,
)

rows, fails = [], 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    rows.append((name, repr(want), repr(got), "ok" if ok else "FAIL"))


# --- parsing, defensively --------------------------------------------------

check("a normal payload parses",
      parse_payload('{"session_id":"abc"}'), {"session_id": "abc"})
check("malformed JSON gives nothing, not an exception",
      parse_payload("{not json"), {})
check("empty input gives nothing", parse_payload(""), {})
check("a JSON list is not a payload", parse_payload("[1,2,3]"), {})
check("a JSON string is not a payload", parse_payload('"hello"'), {})
check("null is not a payload", parse_payload("null"), {})


# --- the documented field, in both shapes ----------------------------------

check("a string message is taken as is",
      reply_text({"last_assistant_message": "  the reply  "}), "the reply")
check("a list of blocks is joined",
      reply_text({"last_assistant_message": [
          {"type": "text", "text": "first"}, {"type": "text", "text": "second"}]}),
      "first\nsecond")
check("a list of plain strings works too",
      reply_text({"last_assistant_message": ["a", "b"]}), "a\nb")
check("blocks without text are skipped",
      reply_text({"last_assistant_message": [
          {"type": "tool_use", "name": "Bash"}, {"type": "text", "text": "kept"}]}),
      "kept")
check("a missing field gives nothing", reply_text({}), "")
check("a null field gives nothing",
      reply_text({"last_assistant_message": None}), "")
check("a numeric field gives nothing",
      reply_text({"last_assistant_message": 42}), "")


# --- what to say, per mode -------------------------------------------------

PAYLOAD = {"last_assistant_message": "The build finished with one warning."}

check("off says nothing", what_to_say(PAYLOAD, ON_REPLY_OFF), "")
check("announce says a fixed phrase",
      what_to_say(PAYLOAD, ON_REPLY_ANNOUNCE), ANNOUNCE_MESSAGE)
check("read says the reply",
      what_to_say(PAYLOAD, ON_REPLY_READ),
      "The build finished with one warning.")
check("announce says nothing when there was no reply",
      what_to_say({}, ON_REPLY_ANNOUNCE), "")
check("read says nothing when there was no reply",
      what_to_say({}, ON_REPLY_READ), "")
check("an unknown mode says nothing", what_to_say(PAYLOAD, "nonsense"), "")
check("the default maximum is generous but finite", DEFAULT_REPLY_MAX, 1200)


# --- a long reply is cut, and says so --------------------------------------

long_reply = {"last_assistant_message": "\n".join(
    f"line {i} of a very long reply indeed" for i in range(200))}
cut = what_to_say(long_reply, ON_REPLY_READ, 200)
check("a long reply is cut short", len(cut) < 300, True)
check("and says that there is more", cut.endswith("and more"), True)
check("and is cut at a line boundary where it can be",
      "line 4 of a very long reply indeed" in cut, True)
check("a maximum of zero means no limit",
      len(what_to_say(long_reply, ON_REPLY_READ, 0)) > 1000, True)


# --- the hook script itself, end to end ------------------------------------
# Run the real script with a real payload in a temporary runtime directory.

def run_hook(payload_text, runtime):
    env = dict(os.environ, XDG_RUNTIME_DIR=runtime)
    result = subprocess.run(
        [os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "hooks", "orca-terminal-companion-stop")],
        input=payload_text, capture_output=True, text=True, env=env, timeout=20,
    )
    drop = os.path.join(runtime, "orca-terminal-companion", "claude")
    files = sorted(os.listdir(drop)) if os.path.isdir(drop) else []
    return result.returncode, files, drop


with tempfile.TemporaryDirectory() as runtime:
    code, files, drop = run_hook(json.dumps({
        "session_id": "abc-123", "cwd": "/home/Toby",
        "hook_event_name": "Stop",
        "last_assistant_message": "All done.",
    }), runtime)
    check("the hook exits 0", code, 0)
    check("and writes one payload named for the session",
          files, ["abc-123.json"])
    written = parse_payload(open(os.path.join(drop, files[0])).read())
    check("carrying the reply", reply_text(written), "All done.")
    check("and the session id", written.get("session_id"), "abc-123")
    check("no temporary files are left behind",
          [f for f in files if f.endswith(".tmp")], [])

# It must never fail Claude Code, whatever it is fed.
with tempfile.TemporaryDirectory() as runtime:
    check("garbage on stdin still exits 0", run_hook("not json at all", runtime)[0], 0)
with tempfile.TemporaryDirectory() as runtime:
    check("empty stdin still exits 0", run_hook("", runtime)[0], 0)
with tempfile.TemporaryDirectory() as runtime:
    check("a JSON list still exits 0", run_hook("[1,2]", runtime)[0], 0)
with tempfile.TemporaryDirectory() as runtime:
    code, files, _ = run_hook(json.dumps({"session_id": "../../escape"}), runtime)
    check("a session id that tries to escape the directory is sanitised",
          files, ["escape.json"])

width = max(len(r[0]) for r in rows)
print()
for name, want, got_, status in rows:
    print(f"  {status:4s} {name:<{width}}  want={want}  got={got_}")
print(f"\n{len(rows) - fails}/{len(rows)} rows green")
sys.exit(1 if fails else 0)
