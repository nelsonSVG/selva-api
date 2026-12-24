#!/bin/sh
# Build Selva API.app from source. Reproducible on any Mac with swiftc.
#
# The app is self-contained: it embeds the selva-api server files and a
# standalone Python runtime (python-build-standalone) for both Apple Silicon
# and Intel, so a fresh machine does not need Homebrew, Xcode or Terminal.
#
# Usage:
#   sh build.sh                 # build into ../../dist/Selva API.app
#   sh build.sh --install       # build + install to /Applications (with backup)
#   sh build.sh --package       # build + create ../../dist/Selva-API-<ver>.dmg
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
API_DIR="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)"
APP_NAME="Selva API"
OUT_DIR="$API_DIR/dist"
APP_PATH="$OUT_DIR/$APP_NAME.app"

INSTALL=0
PACKAGE=0
for arg in "$@"; do
  case "$arg" in
    --install) INSTALL=1 ;;
    --package) PACKAGE=1 ;;
    *) printf "Opción desconocida: %s\n" "$arg" >&2; exit 2 ;;
  esac
done

if ! command -v swiftc >/dev/null 2>&1; then
  printf "Error: swiftc no encontrado. Instala Xcode Command Line Tools: xcode-select --install\n" >&2
  exit 1
fi

# Pinned runtime for reproducible builds. Both architectures are bundled so
# the same app works on Apple Silicon and Intel Macs.
PYTHON_VERSION="${SELVA_PYTHON_VERSION:-3.12.16}"
PBS_TAG="${SELVA_PBS_TAG:-20261215}"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT INT TERM

rm -rf "$APP_PATH"
mkdir -p "$OUT_DIR" "$APP_PATH/Contents/MacOS" "$APP_PATH/Contents/Resources"

# ---------------------------------------------------------------------------
# 1. Server files (never personal state: no catalog.json, no keys, no logs)
# ---------------------------------------------------------------------------
STAGE="$APP_PATH/Contents/Resources/selva-api"
mkdir -p "$STAGE"
for f in server.py chatgpt_plan.py control.py detect.py discover_radar.py auto_sync.py probe_models.py \
         trackers.py profiles.py hardware.py health.py keychain.py logos.py routing.py \
         youtube_channels.py connect_agents.py refresh_reasoning.py panel.html app.js styles.css \
         catalog.example.json radar-findings.json README.md INSTALL-SELVA.md PRIVACY.md; do
  if [ ! -f "$API_DIR/$f" ]; then
    printf "Error: falta %s\n" "$API_DIR/$f" >&2
    exit 1
  fi
  cp "$API_DIR/$f" "$STAGE/$f"
done
rm -rf "$STAGE/logos"
cp -R "$API_DIR/logos" "$STAGE/logos"

# ---------------------------------------------------------------------------
# 2. Standalone Python runtime (cached under .build/runtime-cache)
# ---------------------------------------------------------------------------
CACHE_DIR="$API_DIR/.build/runtime-cache"
mkdir -p "$CACHE_DIR"
for arch in arm64 x86_64; do
  pbs_arch="$arch"
  [ "$arch" = "arm64" ] && pbs_arch="aarch64"
  tarball="$CACHE_DIR/cpython-${PYTHON_VERSION}-${arch}.tar.gz"
  if [ ! -f "$tarball" ]; then
    url="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/cpython-${PYTHON_VERSION}+${PBS_TAG}-${pbs_arch}-apple-darwin-install_only_stripped.tar.gz"
    printf "Descargando Python %s (%s)…\n" "$PYTHON_VERSION" "$arch"
    curl -fsSL --retry 3 -o "$tarball.tmp" "$url"
    mv "$tarball.tmp" "$tarball"
  fi
  rm -rf "$WORK/python-$arch"
  mkdir -p "$WORK/python-$arch"
  tar -xzf "$tarball" -C "$WORK/python-$arch"
  rm -rf "$APP_PATH/Contents/Resources/python-$arch"
  mv "$WORK/python-$arch/python" "$APP_PATH/Contents/Resources/python-$arch"
  python3 -m pip --isolated install --disable-pip-version-check --no-compile \
    --require-hashes --only-binary=:all: --python-version 3.12 --implementation cp \
    --platform "macosx_11_0_$arch" --abi cp312 --abi abi3 \
    --target "$APP_PATH/Contents/Resources/python-$arch/lib/python3.12/site-packages" \
    -r "$SCRIPT_DIR/plan-requirements.txt"
done

# ---------------------------------------------------------------------------
# 3. Swift app (universal binary)
# ---------------------------------------------------------------------------
printf "Compilando SelvaAPIApp.swift (universal)…\n"
for arch in arm64 x86_64; do
  swiftc -O -target "${arch}-apple-macos12.0" \
    -framework Cocoa -framework WebKit \
    -o "$WORK/$APP_NAME-$arch" \
    "$SCRIPT_DIR/SelvaAPIApp.swift"
done
lipo -create "$WORK/$APP_NAME-arm64" "$WORK/$APP_NAME-x86_64" \
  -output "$APP_PATH/Contents/MacOS/$APP_NAME"

cp "$SCRIPT_DIR/Info.plist" "$APP_PATH/Contents/Info.plist"
if [ -f "$API_DIR/logos/Selva.icns" ]; then
  cp "$API_DIR/logos/Selva.icns" "$APP_PATH/Contents/Resources/Selva.icns"
elif [ -f "/Applications/Selva API.app/Contents/Resources/Selva.icns" ]; then
  cp "/Applications/Selva API.app/Contents/Resources/Selva.icns" "$APP_PATH/Contents/Resources/Selva.icns"
fi

printf "Firmando (adhoc) …\n"
codesign --force --deep -s - "$APP_PATH"
codesign --verify --deep --strict "$APP_PATH" && printf "✓ Firma válida: %s\n" "$APP_PATH"

# ---------------------------------------------------------------------------
# 4. Install / package
# ---------------------------------------------------------------------------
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

if [ "$PACKAGE" = "1" ]; then
  VERSION="$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' "$APP_PATH/Contents/Info.plist")"
  DMG="$OUT_DIR/Selva-API-${VERSION}.dmg"
  rm -rf "$WORK/dmg"
  mkdir -p "$WORK/dmg"
  cp -R "$APP_PATH" "$WORK/dmg/$APP_NAME.app"
  ln -s /Applications "$WORK/dmg/Applications"
  rm -f "$DMG"
  hdiutil create -volname "$APP_NAME" -srcfolder "$WORK/dmg" -ov -format UDZO "$DMG" >/dev/null
  printf "✓ Instalador DMG: %s\n" "$DMG"
fi

printf "\nListo: %s\n" "$APP_PATH"
printf "Probar sin UI:  timeout 5 \"%s/Contents/MacOS/%s\" (no debe crashear)\n" "$APP_PATH" "$APP_NAME"
