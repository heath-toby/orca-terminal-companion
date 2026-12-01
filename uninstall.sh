#!/usr/bin/env bash
#
# Remove Terminal Companion. With --purge, also remove its settings.

set -euo pipefail

ADDON_NAME="terminal_companion"
# Orca's sanitize_gsettings_path turns the underscore into a dash, so the
# dconf path is terminal-companion, not terminal_companion. Getting this
# wrong once wiped a different add-on's settings, and `dconf reset -f`
# exits 0 on a path that does not exist, so it reports success either way.
SETTINGS_NAME="terminal-companion"
ORCA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/orca"
ADDON_DIR="$ORCA_DIR/extensions/$ADDON_NAME"
DATA_DIR="$ORCA_DIR/$SETTINGS_NAME"

PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

info() { printf '  %s\n' "$1"; }

if [ -d "$ADDON_DIR" ]; then
    rm -rf "$ADDON_DIR"
    info "Removed $ADDON_DIR"
else
    info "Not installed at $ADDON_DIR"
fi

purge_dconf() {
    local path="$1" what="$2"
    if [ -n "$(dconf list "$path" 2>/dev/null)" ]; then
        dconf reset -f "$path" 2>/dev/null && info "Removed $what." \
            || info "Could not remove $what."
    else
        info "No $what to remove."
    fi
}

if [ "$PURGE" -eq 1 ]; then
    purge_dconf "/org/gnome/orca/default/extensions/$SETTINGS_NAME/" "the extension settings"
    if [ -d "$DATA_DIR" ]; then
        rm -rf "$DATA_DIR"
        info "Removed the debug log directory."
    else
        info "No debug log directory to remove."
    fi
else
    info "Settings and logs kept. Use --purge to remove them."
fi

info "Restart Orca to finish."
