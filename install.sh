#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${LDIAG_REPO_URL:-https://github.com/itsadityapidurkar/ldiag.git}"
INSTALL_DIR="${LDIAG_INSTALL_DIR:-$HOME/.local/share/ldiag-src}"
BIN_DIR="${LDIAG_BIN_DIR:-$HOME/.local/bin}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required (3.10 or newer)." >&2
  exit 1
fi

mkdir -p "$BIN_DIR" "$(dirname "$INSTALL_DIR")"

if [ -d "$INSTALL_DIR/.git" ]; then
  echo "Updating ldiag in $INSTALL_DIR"
  git -C "$INSTALL_DIR" pull --ff-only
else
  echo "Cloning ldiag into $INSTALL_DIR"
  git clone --depth 1 "$REPO_URL" "$INSTALL_DIR"
fi

chmod +x "$INSTALL_DIR/ldiag-bin"
ln -sf "$INSTALL_DIR/ldiag-bin" "$BIN_DIR/ldiag"

echo "Installed ldiag to $BIN_DIR/ldiag"
if ! command -v ldiag >/dev/null 2>&1; then
  echo "Add $BIN_DIR to your PATH, then run: ldiag"
else
  echo "Run: ldiag"
fi
