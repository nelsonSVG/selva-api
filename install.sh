#!/bin/sh
set -eu

REPO_URL="${SELVA_REPO_URL:-https://github.com/svgvisual/selva-api.git}"
INSTALL_DIR="${SELVA_INSTALL_DIR:-$HOME/Library/Application Support/Selva API/selva-api}"
BIN_DIR="$HOME/.local/bin"
DATA_DIR="$HOME/.config/svgvisual/selva/data"
PORT="${SELVA_PORT:-8768}"
LABEL="com.svgvisual.selva-api"

printf "\n  Selva API Gateway — Instalador\n"
printf "  ==============================\n\n"

if ! command -v python3 >/dev/null 2>&1; then
  printf "Error: se requiere Python 3 (3.9 o superior).\n" >&2
  exit 1
fi

PY_BIN="$(command -v python3)"
PY_OK="$("$PY_BIN" -c 'import sys; print(int(sys.version_info >= (3, 10)))')"
if [ "$PY_OK" != "1" ]; then
  printf "Error: actualiza Python a 3.10 o superior.\n" >&2
  exit 1
fi

# Si se ejecuta desde un clon local del repositorio, instala desde esa carpeta;
# si se ejecuta vía curl | sh, clona o actualiza desde GitHub.
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/server.py" ] && [ -f "$SCRIPT_DIR/panel.html" ]; then
  SRC_DIR="$SCRIPT_DIR"
else
  if ! command -v git >/dev/null 2>&1; then
    printf "Error: se requiere git para descargar desde %s.\n" "$REPO_URL" >&2
    exit 1
  fi
  mkdir -p "$(dirname "$INSTALL_DIR")"
  if [ -d "$INSTALL_DIR/.git" ]; then
    git -C "$INSTALL_DIR" pull --ff-only
  else
    git clone "$REPO_URL" "$INSTALL_DIR"
  fi
  SRC_DIR="$INSTALL_DIR"
fi

if [ "$SRC_DIR" != "$INSTALL_DIR" ]; then
  mkdir -p "$INSTALL_DIR"
  for item in server.py control.py detect.py discover_radar.py auto_sync.py probe_models.py trackers.py profiles.py hardware.py health.py keychain.py logos.py routing.py connect_agents.py refresh_reasoning.py panel.html app.js styles.css catalog.example.json radar-findings.json README.md INSTALL-SELVA.md PRIVACY.md; do
    if [ -f "$SRC_DIR/$item" ]; then
      cp "$SRC_DIR/$item" "$INSTALL_DIR/$item"
    fi
  done
  rm -rf "$INSTALL_DIR/logos"
  cp -R "$SRC_DIR/logos" "$INSTALL_DIR/logos"
  chmod 600 "$INSTALL_DIR/catalog.json" 2>/dev/null || true
fi

if [ ! -f "$INSTALL_DIR/catalog.json" ] && [ -f "$INSTALL_DIR/catalog.example.json" ]; then
  cp "$INSTALL_DIR/catalog.example.json" "$INSTALL_DIR/catalog.json"
fi

mkdir -p "$BIN_DIR" "$DATA_DIR"

cat > "$BIN_DIR/selva-api" <<EOF
#!/bin/sh
exec "$PY_BIN" "$INSTALL_DIR/server.py" --port "$PORT" "\$@"
EOF
chmod +x "$BIN_DIR/selva-api"

OS_NAME="$(uname -s)"
if [ "$OS_NAME" = "Darwin" ]; then
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY_BIN</string>
    <string>$INSTALL_DIR/server.py</string>
    <string>--port</string>
    <string>$PORT</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$INSTALL_DIR</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$DATA_DIR/selva-api.log</string>
  <key>StandardErrorPath</key>
  <string>$DATA_DIR/selva-api.log</string>
</dict>
</plist>
EOF
  USER_UID="$(id -u)"
  launchctl bootout "gui/$USER_UID/$LABEL" >/dev/null 2>&1 || true
  launchctl bootstrap "gui/$USER_UID" "$PLIST"
  launchctl kickstart -k "gui/$USER_UID/$LABEL" >/dev/null 2>&1 || true
  printf "✓ Servicio macOS activo (%s)\n" "$LABEL"
elif [ "$OS_NAME" = "Linux" ] && command -v systemctl >/dev/null 2>&1 && systemctl --user status >/dev/null 2>&1; then
  UNIT_DIR="$HOME/.config/systemd/user"
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT_DIR/selva-api.service" <<EOF
[Unit]
Description=Selva API Gateway (local OpenAI-compatible proxy)
After=network.target

[Service]
Type=simple
WorkingDirectory=$INSTALL_DIR
ExecStart=$PY_BIN $INSTALL_DIR/server.py --port $PORT
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now selva-api.service
  printf "✓ Servicio systemd activo (selva-api.service)\n"
else
  printf "✓ Instalado en %s\n" "$INSTALL_DIR"
  printf "  Inicia el servidor con: %s/selva-api\n" "$BIN_DIR"
fi

printf "\n  Panel local:  http://127.0.0.1:%s\n" "$PORT"
printf "  Endpoint API: http://127.0.0.1:%s/v1\n" "$PORT"
printf "  Ejecutable:   %s/selva-api\n\n" "$BIN_DIR"
