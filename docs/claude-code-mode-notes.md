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
