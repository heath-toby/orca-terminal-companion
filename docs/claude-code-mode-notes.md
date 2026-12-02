# Claude Code mode: notes (idea stage, 2026-12-01)

These notes come from the Wayterm session. Nothing here is built yet. The
direction Toby favours is a **hook**; that still needs investigating.

## The idea

- Jump to the start of the previous or next message, by message rather than by
  line.
- A "just Claude" view showing Claude's replies with tool calls and their
  output filtered out, plus a key to expand one tool result on demand.
- Jump straight to your own last prompt.
- Optionally, speak each reply once it finishes.

## Why not read the screen

- Claude Code is a TUI that redraws in place.
- VTE exposes only the visible screen to AT-SPI, never the scrollback (see
  `wayterm-rs/NOTES.md`). Message boundaries would have to be guessed from
  glyphs.
- The structure is already written down elsewhere, labelled.

## The source: the session transcript

- Location: `~/.claude/projects/<cwd with / turned into ->/<session-id>.jsonl`,
  e.g. `~/.claude/projects/-home-Toby-Development/<id>.jsonl`.
- Format: one JSON object per line, appended as the session goes.
- **Undocumented internal format.** It can change between Claude Code
  versions, so parse it defensively and ignore unknown fields.
- Entries that matter, by `type` and then `message.content[].type`:
  - `user`, content is a plain string: a prompt you typed.
  - `user` / `tool_result`: tool output. Skip it in "just Claude" mode.
  - `assistant` / `text`: what Claude said. This is the bit to keep.
  - `assistant` / `thinking`: reasoning. Probably hidden by default.
  - `assistant` / `tool_use`: a tool call (`name`, `input`). Could be
    summarised to one line, e.g. "Bash: cargo build".
- Useful fields: `uuid` and `parentUuid` (they chain the conversation),
  `timestamp`, `isSidechain` (subagent traffic), `isMeta`, and
  `isCompactSummary` (written after a compaction).
- Many other `type`s turn up too (`attachment`, `permission-mode`,
  `custom-title`, …): ignore them.
- One assistant turn is often **several entries** (text, then tool_use, then
  text again). Group by turn when jumping "by message".
- Scale: this one session held ~2,800 tool calls, so "just Claude" filters
  away a lot.

## Matching a terminal tab to its session

Option A works today with no hook, but uses undocumented files:

1. Wayterm already knows each tab's foreground process. It publishes the
   *name* as the terminal's accessible ID, `wayterm-terminal:<comm>`. That ID
   could easily carry the pid as well, e.g. `wayterm-terminal:claude:902381`.
2. `~/.claude/sessions/<pid>.json` holds `sessionId` and `cwd` for each running
   Claude Code (checked: pid 902381 led to the right session).
3. Build the transcript path from `cwd` and `sessionId`.

Option B, a hook (the preferred direction), uses the documented interface:

- Claude Code hooks receive JSON on stdin that includes `session_id`,
  `transcript_path`, `cwd` and `hook_event_name`.
- Likely useful events:
  - `SessionStart`: register the session.
  - `UserPromptSubmit`: a new turn has begun.
  - `Stop`: Claude finished a reply (the moment to speak it, or refresh the
    view).
  - `PostToolUse`
  - `SessionEnd`: clean up.
- The hook could write `transcript_path` to a runtime file the companion
  watches, e.g. `$XDG_RUNTIME_DIR/orca-terminal-companion/claude/<key>.json`.
- **To investigate:** what key ties a hook run to a terminal tab. Candidates:
  - the hook's controlling tty, which should be Claude's pty;
  - walking up from `$PPID` to the `claude` process and keying by its pid
    (the hook may be run through a shell, so `$PPID` itself may not be
    Claude).
  Then match against what Wayterm publishes.
- A hook still hands over the transcript path, not the content. Reading the
  file is unavoidable either way; the hook only makes *finding* it, and
  knowing *when* to re-read it, official.

## Presentation

- Use a separate review window (the Review and Select pattern: a read-only
  GtkTextView), not navigation inside the live terminal. Orca's position in a
  VTE terminal follows VTE's caret, which is pinned to the shell cursor. That
  limit is why Wayterm's flat review fix had to become an Orca extension.
- A text view gives caret movement, word jumps, selection and Orca's reading
  for free. Message jumps become simple caret moves to known offsets, so Orca
  reads the line it lands on, with no announce() needed.
- Follow the file as it grows (Gio file monitor, or a re-read triggered by the
  hook) and keep the caret where it is unless it is already at the end, as
  Review and Select does.

## Open questions

- Hide `thinking` blocks, or offer them behind a toggle?
- Include subagent (`isSidechain`) traffic, or keep the main thread only?
- How to show a tool call collapsed: one line with the tool name and a short
  summary of its input?

---

# Verified against the docs and this machine (2026-12-02)

Added by the terminal-companion session. The notes above are substantially
correct; this section records what was checked, three corrections, and one
finding that makes the headline feature far easier than planned.

## Confirmed

- `~/.claude/sessions/<pid>.json` holds `sessionId`, `cwd`, `pid`. Checked:
  pid 951214 led to the right session.
- Transcript at `~/.claude/projects/-home-Toby-Development/<id>.jsonl`.
- The entry taxonomy: `assistant/text`, `assistant/thinking`,
  `assistant/tool_use`, `user/tool_result`, plus `uuid`, `parentUuid`,
  `timestamp`, `isMeta`, `isCompactSummary`.
- The scale estimate. One session held **2,899** tool calls against the
  "~2,800" guessed above.

## Correction 1: a duplication trap

The transcript also carries `api-request` and `api-request-blob` entries,
and **the blobs contain copies of the message content**:
`api-request-blob/text` numbered **1,742** against **1,210** genuine
`assistant/text`. A parser that walks every `message.content[]` without
first filtering `type` to `user`/`assistant` reads each reply about 2.4
times over. The notes list these types as ignorable but do not say they
hold duplicates.

## Correction 2: `isSidechain` is not a subagent marker

Present on 14,003 entries in a session that spawned several subagents, and
its value was `False` on **every one**. Subagent traffic is not in the main
transcript, so the open question "include sidechain traffic?" has no
subject. It must live elsewhere.

## Correction 3: there is a proper source for "your last prompt"

The `last-prompt` entry type carries `lastPrompt` (the text) and
`leafUuid`. Authoritative, where inferring from `user` entries with string
content is not: there were 184 of those against roughly thirty prompts
actually typed, because injected context arrives in the same shape.

## The headline feature needs no transcript parsing at all

The hook payload **is** as hoped — `session_id`, `transcript_path`, `cwd`
and `hook_event_name` are documented common fields. But better than that:

> **`Stop` carries `last_assistant_message`**, and the docs explicitly say
> that a hook needing the final assistant text of the turn should use it
> *rather than reading the transcript*.

So "speak each reply once it finishes" is a `Stop` hook and a string. No
parsing, no file watching, no duplication trap, no version fragility. That
is the most valuable item on the list and it becomes nearly trivial.

The transcript is still wanted for the review window — history, jumping by
message — but take its path from the hook, never rebuild it: it moves with
`CLAUDE_CONFIG_DIR` and `CLAUDE_CODE_PROJECT_DIR_NAME`, and a path over 200
characters is truncated and hashed.

Two further documented cautions:

1. The transcript "is written asynchronously and **may lag** the in-memory
   conversation", so a file monitor can read a stale file.
2. "The entry format is internal to Claude Code and changes between
   versions, so scripts that parse these files directly can break on any
   release." The *location* is documented; the *format* is not. And
   `sessions/<pid>.json` is not documented at all — the directory is
   described only as "one small file per running session, used to detect
   concurrent sessions and crashes", with no filename scheme and no fields.

## The preferred mapping route is closed

The plan above was to key a hook run to a terminal tab by "the hook's
controlling tty, which should be Claude's pty". That cannot work:

> "On macOS and Linux, command hooks run in their own session **without a
> controlling terminal**. The hook process and any child processes can't
> open `/dev/tty`."

And no documented payload field or environment variable carries a pid, tty
or terminal identifier. `CLAUDE_PROJECT_DIR` is the project root, not a
terminal.

So matching a tab to a session needs something else. Three candidates,
worst to best:

1. **`sessions/<pid>.json`** — works today, wholly undocumented, and the
   file is removed on exit.
2. **`session_id` + `cwd` as the key** — documented, but the companion only
   knows the terminal's pid, so something must still bridge pid to session.
3. **Have the hook find its own `claude` ancestor.** The hook inherits the
   parent environment and runs as a child process, so it can walk `/proc`
   up from its own ppid to the nearest `claude` process and write that pid
   into its runtime file beside `session_id` and `transcript_path`. Wayterm
   already knows each tab's foreground pid. That uses only `/proc` plus the
   documented payload, and needs no internal Claude files.
   **Unverified:** whether the hook's ancestry actually reaches the `claude`
   process — the command-hook execution details were not read. Check before
   relying on it.

Simplest fallback, probably right for one person at one keyboard: if exactly
one `claude` is running, use it; with more than one, say so and let the
reader pick.

## Event names, confirmed

`SessionStart` (with `source`: startup, resume, clear, compact, fork),
`UserPromptSubmit` (with `prompt`), `Stop` (and `StopFailure` when the turn
ends on an API error), `SessionEnd`. Also `Notification`, and
`UserPromptExpansion` when a typed command expands.

Hooks cannot write to the terminal; to say something they return
`systemMessage`, or `terminalSequence` for a notification, title or bell.
