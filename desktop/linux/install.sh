#!/usr/bin/env bash
set -euo pipefail

# User-local installer for the portable Chavanni Linux bundle (.tar.gz).
# Never requires sudo. Installs into ~/.local/opt/chavanni by default.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${HOME}/.local/opt/chavanni"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix)
      PREFIX="$2"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: install.sh [--prefix DIR]

Installs Chavanni for the current user without requiring sudo.
Default install directory: ~/.local/opt/chavanni
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ ! -x "$SCRIPT_DIR/bin/chavanni-desktop" ]] || [[ ! -d "$SCRIPT_DIR/python" ]]; then
  echo "Error: Run install.sh from the extracted Chavanni portable bundle directory." >&2
  exit 1
fi

XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS_DIR="$XDG_DATA_HOME/applications"
ICONS_DIR="$XDG_DATA_HOME/icons/hicolor"

echo "==> Installing Chavanni to $PREFIX..."
mkdir -p "$(dirname "$PREFIX")"

# Replace previous installation cleanly if upgrading in place
if [[ -d "$PREFIX" ]]; then
  rm -rf "$PREFIX"
fi
mkdir -p "$PREFIX"

cp -a "$SCRIPT_DIR/bin" "$PREFIX/bin"
cp -a "$SCRIPT_DIR/python" "$PREFIX/python"
cp -a "$SCRIPT_DIR/share" "$PREFIX/share"
if [[ -f "$SCRIPT_DIR/uninstall.sh" ]]; then
  cp -a "$SCRIPT_DIR/uninstall.sh" "$PREFIX/uninstall.sh"
  chmod +x "$PREFIX/uninstall.sh"
fi

echo "==> Installing icons to $ICONS_DIR..."
mkdir -p "$ICONS_DIR"
if [[ -d "$SCRIPT_DIR/share/icons/hicolor" ]]; then
  cp -a "$SCRIPT_DIR/share/icons/hicolor/." "$ICONS_DIR/"
fi

echo "==> Installing desktop entry to $APPS_DIR/chavanni.desktop..."
mkdir -p "$APPS_DIR"
EXEC_PATH="$PREFIX/bin/chavanni-desktop"
if [[ -f "$SCRIPT_DIR/share/applications/chavanni.desktop.template" ]]; then
  sed "s|@EXEC_PATH@|$EXEC_PATH|g" \
    "$SCRIPT_DIR/share/applications/chavanni.desktop.template" \
    > "$APPS_DIR/chavanni.desktop"
elif [[ -f "$SCRIPT_DIR/share/applications/chavanni.desktop" ]]; then
  sed -E "s|^(Exec\|TryExec)=.*|\1=$EXEC_PATH|g" \
    "$SCRIPT_DIR/share/applications/chavanni.desktop" \
    > "$APPS_DIR/chavanni.desktop"
else
  cat > "$APPS_DIR/chavanni.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Chavanni
Comment=Local-first Indian stocks and mutual funds portfolio and tax workbench
Exec=$EXEC_PATH
TryExec=$EXEC_PATH
Icon=chavanni
Terminal=false
Categories=Office;Finance;
StartupNotify=true
StartupWMClass=chavanni-desktop
EOF
fi
chmod 0644 "$APPS_DIR/chavanni.desktop"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f -t "$ICONS_DIR" >/dev/null 2>&1 || true
fi

cat <<EOF

Chavanni has been installed!

  Launch from your application menu ("Chavanni"), or run:
    $EXEC_PATH

  To uninstall later (your portfolio data will NOT be deleted):
    $PREFIX/uninstall.sh
EOF
