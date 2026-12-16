#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="KuroCat"
APP_BUNDLE="$ROOT/${APP_NAME}.app"
CONTENTS="$APP_BUNDLE/Contents"
MACOS_DIR="$CONTENTS/MacOS"
RES_DIR="$CONTENTS/Resources"

echo "==> Building ${APP_NAME}.app..."
mkdir -p "$MACOS_DIR" "$RES_DIR"

cp "$ROOT/Resources/Info.plist" "$CONTENTS/Info.plist"
# Localized Info.plist strings (permission prompt text) for zh-Hans / en / ru.
for lproj in "$ROOT"/Resources/*.lproj; do
    [ -d "$lproj" ] && cp -R "$lproj" "$RES_DIR/"
done

cp "$ROOT/Resources/AppIcon.icns" "$RES_DIR/AppIcon.icns"

# Headless stock engine + web panel assets (Python; runs as a local sidecar).
if [ -d "$ROOT/stocks" ]; then
    rm -rf "$RES_DIR/stocks"
    mkdir -p "$RES_DIR/stocks"
    rsync -a --exclude '.venv' --exclude '__pycache__' --exclude 'data' \
        --exclude '*.pyc' --exclude '.DS_Store' "$ROOT/stocks"/ "$RES_DIR/stocks/"
fi

SWIFT_SOURCES=(
    "$ROOT/Sources/KeyMap.swift"
    "$ROOT/Sources/InputEngine.swift"
    "$ROOT/Sources/CatPhysics.swift"
    "$ROOT/Sources/PluginSpec.swift"
    "$ROOT/Sources/AssetDrop.swift"
    "$ROOT/Sources/PluginManager.swift"
    "$ROOT/Sources/PluginHost.swift"
    "$ROOT/Sources/StockBridge.swift"
    "$ROOT/Sources/StockEngine.swift"
    "$ROOT/Sources/StockPanel.swift"
    "$ROOT/Sources/BeagleAtlas.swift"
    "$ROOT/Sources/CatRenderer.swift"
    "$ROOT/Sources/KeySound.swift"
    "$ROOT/Sources/CoatPatterns.swift"
    "$ROOT/Sources/OverlayWindow.swift"
    "$ROOT/Sources/NowPlayingMonitor.swift"
    "$ROOT/Sources/AppDelegate.swift"
    "$ROOT/Sources/main.swift"
)

COMMON_FLAGS=(
    -swift-version 5
    -Osize
    -framework AppKit
    -framework CoreGraphics
    -framework QuartzCore
    -framework IOKit
    -framework CoreAudio
    -framework AVFoundation
    -framework GameController
    -framework ApplicationServices
    -framework Carbon
    -framework WebKit
)

TMP_BIN_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_BIN_DIR"' EXIT

echo "==> Compiling arm64 slice (macOS 11.0+)..."
swiftc "${COMMON_FLAGS[@]}" -target arm64-apple-macos11.0 "${SWIFT_SOURCES[@]}" -o "$TMP_BIN_DIR/${APP_NAME}_arm64"

echo "==> Compiling x86_64 (Intel) slice (macOS 11.0+)..."
swiftc "${COMMON_FLAGS[@]}" -target x86_64-apple-macos11.0 "${SWIFT_SOURCES[@]}" -o "$TMP_BIN_DIR/${APP_NAME}_x86_64"

echo "==> Creating Universal binary (arm64 + x86_64)..."
lipo -create "$TMP_BIN_DIR/${APP_NAME}_arm64" "$TMP_BIN_DIR/${APP_NAME}_x86_64" -output "$MACOS_DIR/$APP_NAME"
strip -x "$MACOS_DIR/$APP_NAME"
lipo -info "$MACOS_DIR/$APP_NAME"

# Now Playing reader (third_party/mediaremote-adapter, BSD-3). /usr/bin/perl loads the
# framework, which still reads MediaRemote on macOS 15.4+. The app also checks its
# music-player list, so it still works when the adapter doesn't.
MRA_SRC="$ROOT/third_party/mediaremote-adapter"
MRA_BUILD="$TMP_BIN_DIR/mediaremote-adapter"
FRAMEWORKS_DIR="$CONTENTS/Frameworks"
if ! command -v cmake >/dev/null 2>&1; then
    echo "[ERROR] cmake is required to build the Now Playing adapter (brew install cmake)." >&2
    exit 1
fi
echo "==> Building MediaRemoteAdapter (universal, macOS 11.0+)..."
cmake -S "$MRA_SRC" -B "$MRA_BUILD" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_OSX_DEPLOYMENT_TARGET=11.0 >/dev/null
cmake --build "$MRA_BUILD" -j 4 >/dev/null
rm -rf "$FRAMEWORKS_DIR/MediaRemoteAdapter.framework"
mkdir -p "$FRAMEWORKS_DIR"
cp -R "$MRA_BUILD/MediaRemoteAdapter.framework" "$FRAMEWORKS_DIR/"
cp "$MRA_BUILD/MediaRemoteAdapterTestClient" "$MACOS_DIR/"
cp "$MRA_SRC/bin/mediaremote-adapter.pl" "$RES_DIR/"
cp "$MRA_SRC/LICENSE" "$RES_DIR/mediaremote-adapter-LICENSE.txt"  # BSD-3: notice ships with the binaries

# Keep a consistent signing identity across builds so macOS can match privacy grants.
# Switching identities can require granting Input Monitoring again. Order of preference:
#   1. $KUROCAT_SIGN_IDENTITY (CI imports the shared certificate and sets this)
#   2. Developer ID Application / Apple Development certificate in the keychain
#   3. Self-signed "KuroCat Code Signing" certificate (create once: scripts/create-macos-signing-cert.sh)
#   4. Ad-hoc (last resort — permission will be lost on every update)
SIGN_IDENTITY="${KUROCAT_SIGN_IDENTITY:-}"
if [ -z "$SIGN_IDENTITY" ]; then
    SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' '/Developer ID Application:/{print $2; exit}')"
fi
if [ -z "$SIGN_IDENTITY" ]; then
    # Prefer the long-lived shared "KuroCat Code Signing" cert (matches CI so permissions survive updates)
    if security find-identity -p codesigning 2>/dev/null | grep -q '"KuroCat Code Signing"'; then
        SIGN_IDENTITY="KuroCat Code Signing"
    fi
fi
if [ -z "$SIGN_IDENTITY" ]; then
    SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | awk -F'"' '/Apple Development:/{print $2; exit}')"
fi

# Sign nested code first with its own identifier, then the app itself. (`--deep` with
# `--identifier` would stamp com.chanke.kurocat onto the nested framework too.)
sign_bundle() {
    local identity="$1"
    codesign --force --sign "$identity" "$FRAMEWORKS_DIR/MediaRemoteAdapter.framework"
    codesign --force --sign "$identity" --identifier "com.chanke.kurocat.mediaremote-testclient" \
        "$MACOS_DIR/MediaRemoteAdapterTestClient"
    codesign --force --sign "$identity" --identifier "com.chanke.kurocat" "$APP_BUNDLE"
}

if [ -n "$SIGN_IDENTITY" ]; then
    echo "==> Signing with stable certificate: $SIGN_IDENTITY"
    sign_bundle "$SIGN_IDENTITY"
else
    echo "==> WARNING: no stable signing certificate found — signing ad-hoc." >&2
    echo "    Users will have to re-enable Input Monitoring after EVERY update." >&2
    echo "    Run scripts/create-macos-signing-cert.sh once to fix this." >&2
    if [ -n "${KUROCAT_REQUIRE_STABLE_SIGNATURE:-}" ]; then
        echo "[ERROR] KUROCAT_REQUIRE_STABLE_SIGNATURE is set: refusing to ship an ad-hoc build." >&2
        exit 1
    fi
    sign_bundle -
fi
echo "==> Designated requirement (what macOS uses to recognise KuroCat across updates):"
codesign -d -r- "$APP_BUNDLE" 2>&1 | grep -i designated || true

echo "==> Built successfully: $APP_BUNDLE"
