#!/usr/bin/env bash
# Build the standalone stock engine helper (stocks/bin/stockd) with PyInstaller.
# Requires: python3 with numpy + pyinstaller installed in the active environment.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
OUT_DIR="$ROOT/stocks/bin"
BUILD_DIR="${TMPDIR:-/tmp}/kurocat-stockd-build"

"$PY" -c "import numpy, PyInstaller" 2>/dev/null || {
    echo "[ERROR] $PY 需要同时安装 numpy 和 pyinstaller：$PY -m pip install numpy pyinstaller" >&2
    exit 1
}

rm -rf "$BUILD_DIR" "$OUT_DIR"
mkdir -p "$OUT_DIR" "$BUILD_DIR"

"$PY" -m PyInstaller \
    --noconfirm --clean --onefile \
    --name stockd \
    --distpath "$OUT_DIR" \
    --workpath "$BUILD_DIR/work" \
    --specpath "$BUILD_DIR" \
    --paths "$ROOT/stocks" \
    --collect-submodules numpy \
    --add-data "$ROOT/stocks/web:web" \
    --add-data "$ROOT/stocks/config.ini:." \
    "$ROOT/stocks/stockd.py"

chmod +x "$OUT_DIR/stockd"
echo "==> Built $OUT_DIR/stockd ($(du -h "$OUT_DIR/stockd" | cut -f1))"
echo "==> Run ./build.sh to embed it into KuroCat.app/Contents/Resources/stocks/bin/"
