# Changelog

## 1.0.0

First release. Reads a graphical terminal the way a console screen reader
would, without a TTY and without a second screen reader.

- **Autoread** of new output, coalesced into lines and summarised when
  there is too much. This is the gap it exists to fill: Orca receives
  terminal output and drops it, because it can attribute no cause to it.
- **Quiet until the next keypress**, with the buffer discarded rather than
  saved up.
- **Progress bars drawn in text**, announced by value. A reading counts
  only on the second sighting of the same line shape with a different
  value, which takes the false-positive rate on 1140 lines of real
  terminal output from 19 to zero.
- **"Command finished"**, from prompts matched at the start of a line.
  Bare `$` and `#` prompts are off by default: on that same corpus they
  matched 34 lines, all of them comments or examples.
- **Watched regions**, Fenrir-style: mark part of the screen and hear when
  it changes.
- 254 test rows. Everything but the API and keybinding guards is pure,
  with the clock injected.
