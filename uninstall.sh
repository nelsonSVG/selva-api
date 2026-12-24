#!/bin/sh
set -eu

LABEL="com.svgvisual.selva-api"
INSTALL_DIR="${SELVA_INSTALL_DIR:-$HOME/Library/Application Support/Selva API/selva-api}"
BIN_PATH="$HOME/.local/bin/selva-api"
OS_NAME="$(uname -s)"

if [ "$OS_NAME" = "Darwin" ]; then
  USER_UID="$(id -u)"
  launchctl bootout "gui/$USER_UID/$LABEL" >/dev/null 2>&1 || true
  rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
elif [ "$OS_NAME" = "Linux" ] && command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now selva-api.service >/dev/null 2>&1 || true
  rm -f "$HOME/.config/systemd/user/selva-api.service"
  systemctl --user daemon-reload >/dev/null 2>&1 || true
fi

rm -f "$BIN_PATH"
rm -rf "$INSTALL_DIR"
rm -f "$HOME/Library/Application Support/Selva API/com.svgvisual.selva-api.plist"
rm -rf "$HOME/.local/share/selva-api"

printf "Selva API Gateway desinstalado. Tus claves locales no fueron borradas.\n"
