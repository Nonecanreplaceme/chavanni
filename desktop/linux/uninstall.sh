#!/usr/bin/env bash
set -euo pipefail

# User-local uninstaller for the portable Chavanni Linux bundle.
# Removes ONLY the application files, desktop entry, autostart entry, and icons.
# NEVER touches ~/.local/share/chavanni or ~/.config/chavanni.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${HOME}/.local/opt/chavanni"

# If invoked from inside an installed prefix (e.g., ~/.local/opt/chavanni/uninstall.sh),
# default to uninstalling that prefix unless --prefix is explicitly given.
if [[ -x "$SCRIPT_DIR/bin/chavanni-desktop" && ! -f "$SCRIPT_DIR/install.sh" ]]; then
  PREFIX="$SCRIPT_DIR"
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix)
      PREFIX="$2"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: uninstall.sh [--prefix DIR]

Removes the user-local Chavanni application, desktop entry, autostart entry,
and icons. Personal portfolio data in ~/.local/share/chavanni and
~/.config/chavanni is NEVER touched.
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
APPS_DIR="$XDG_DATA_HOME/applications"
ICONS_DIR="$XDG_DATA_HOME/icons/hicolor"
AUTOSTART_FILE="$XDG_CONFIG_HOME/autostart/chavanni.desktop"

DATA_DIR="${CHAVANNI_DATA_DIR:-$XDG_DATA_HOME/chavanni}"
CONFIG_DIR="${CHAVANNI_CONFIG_DIR:-$XDG_CONFIG_HOME/chavanni}"

echo "==> Removing Chavanni desktop entry and autostart entry..."
rm -f "$APPS_DIR/chavanni.desktop"
rm -f "$AUTOSTART_FILE"

echo "==> Removing user-installed Chavanni icons..."
for sz in 16 32 48 128 256 512; do
  rm -f "$ICONS_DIR/${sz}x${sz}/apps/chavanni.png"
done
rm -f "$ICONS_DIR/scalable/apps/chavanni.svg"

if [[ -d "$PREFIX" ]]; then
  # Guard against accidentally deleting $HOME or /
  RESOLVED_PREFIX="$(cd "$PREFIX" && pwd)"
  if [[ "$RESOLVED_PREFIX" == "/" || "$RESOLVED_PREFIX" == "$HOME" ]]; then
    echo "Error: Refusing to remove unsafe prefix: $RESOLVED_PREFIX" >&2
    exit 1
  fi
  echo "==> Removing application directory: $RESOLVED_PREFIX"
  rm -rf "$RESOLVED_PREFIX"
else
  echo "==> Application directory not found ($PREFIX); skipping."
fi

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$ICONS_DIR" >/dev/null 2>&1 || true
fi

cat <<EOF

Chavanni has been uninstalled.

Your personal portfolio data, backups, and settings were NOT touched and remain safely at:
  Data & backups: $DATA_DIR
  Configuration:  $CONFIG_DIR
EOF
