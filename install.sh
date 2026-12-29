#!/usr/bin/env bash
#
# Install Terminal Companion as an Orca user extension (Orca 51 or later).
#
# Orca hashes every file in the package and compares the hashes at startup,
# so the extension must be approved after every install. The debug log is
# deliberately written outside the package for the same reason.

set -euo pipefail

ADDON_NAME="terminal_companion"
ORCA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/orca"
EXTENSIONS_DIR="$ORCA_DIR/extensions"
ADDON_DIR="$EXTENSIONS_DIR/$ADDON_NAME"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SOURCE_DIR="$SCRIPT_DIR/$ADDON_NAME"

info() { printf '  %s\n' "$1"; }
error() { printf '  %s\n' "$1" >&2; }

if [ ! -d "$SOURCE_DIR" ]; then
    error "Cannot find $SOURCE_DIR. Run this from the repository."
    exit 1
fi

for module in output progress prompts monitor regions reader watcher spinner sound tones cues emerge log __init__; do
    if [ ! -f "$SOURCE_DIR/$module.py" ]; then
        error "Missing $module.py -- the package is incomplete."
        exit 1
    fi
done

if ! python3 -m compileall -q "$SOURCE_DIR" >/dev/null 2>&1; then
    error "The package does not compile. Not installing."
    exit 1
fi

mkdir -p "$ADDON_DIR"
# Only the code. __pycache__ would change the hashes Orca checks.
find "$ADDON_DIR" -maxdepth 1 -name '*.py' -delete
rm -rf "$ADDON_DIR/__pycache__"
cp "$SOURCE_DIR"/*.py "$ADDON_DIR/"
info "Installed to $ADDON_DIR"

if orca --approve-extension "$ADDON_NAME" >/dev/null 2>&1; then
    info "Approved."
else
    error "Could not approve. Run: orca --approve-extension $ADDON_NAME"
fi

cat <<EOF

  Terminal Companion installed. Restart Orca to load it.

  Keys (all with the Orca modifier):
    Orca+Ctrl+R   toggle reading new terminal output
    Orca+Ctrl+Q   be quiet until the next keypress
    Orca+Ctrl+W   watch the terminal's last line
    Orca+Ctrl+E   list the watched regions
    Orca+Ctrl+T   stop watching every region

  Settings: Orca Preferences -> Terminal Companion.
    To hear a sound while a spinner spins, choose a sound file there.
  To hear the cues: python3 "$SCRIPT_DIR/demo-sounds.py"
  Debug log: $ORCA_DIR/terminal-companion/debug.log
    (set ORCA_TERMINAL_COMPANION_DEBUG=1 for the running Orca first)
EOF
