#!/bin/sh
# Build Selva API.app from source. Reproducible on any Mac with swiftc.
# Usage:
#   sh build.sh                 # build into ../../dist/Selva API.app
#   sh build.sh --install       # build + install to /Applications (with backup)
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
API_DIR="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)"
APP_NAME="Selva API"
OUT_DIR="$API_DIR/dist"
APP_PATH="$OUT_DIR/$APP_NAME.app"

if [ "${1:-}" = "--install" ]; then
  INSTALL=1
else
  INSTALL=0
fi

if ! command -v swiftc >/dev/null 2>&1; then
  printf "Error: swiftc no encontrado. Instala Xcode Command Line Tools: xcode-select --install\n" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT INT TERM

mkdir -p "$OUT_DIR" "$APP_PATH/Contents/MacOS" "$APP_PATH/Contents/Resources"

printf "Compilando SelvaAPIApp.swift …\n"
swiftc -O \
  -framework Cocoa -framework WebKit \
  -o "$WORK/$APP_NAME" \
  "$SCRIPT_DIR/SelvaAPIApp.swift"

cp "$WORK/$APP_NAME" "$APP_PATH/Contents/MacOS/$APP_NAME"
cp "$SCRIPT_DIR/Info.plist" "$APP_PATH/Contents/Info.plist"

# Icon: reuse the bundled Selva.icns when present (same artwork as 1.0).
if [ -f "$API_DIR/logos/Selva.icns" ]; then
  cp "$API_DIR/logos/Selva.icns" "$APP_PATH/Contents/Resources/Selva.icns"
elif [ -f "/Applications/Selva API.app/Contents/Resources/Selva.icns" ]; then
  cp "/Applications/Selva API.app/Contents/Resources/Selva.icns" "$APP_PATH/Contents/Resources/Selva.icns"
fi

printf "Firmando (adhoc) …\n"
codesign --force --deep -s - "$APP_PATH"
codesign --verify --deep --strict "$APP_PATH" && printf "✓ Firma válida: %s\n" "$APP_PATH"

if [ "$INSTALL" = "1" ]; then
  DEST="/Applications/$APP_NAME.app"
  if [ -d "$DEST" ]; then
    BAK="/Applications/${APP_NAME}.app.bak-$(date +%Y%m%d%H%M%S)"
    printf "Respaldo de la app anterior en %s\n" "$BAK"
    mv "$DEST" "$BAK"
  fi
  cp -R "$APP_PATH" "$DEST"
  printf "✓ Instalado en %s\n" "$DEST"
fi

printf "\nListo: %s\n" "$APP_PATH"
printf "Probar sin UI:  timeout 5 \"%s/Contents/MacOS/%s\" (no debe crashear)\n" "$APP_PATH" "$APP_NAME"
