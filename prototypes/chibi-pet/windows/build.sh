#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROTO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$PROTO_DIR/../.." && pwd)"

MINGW_CXX="${MINGW_CXX:-/opt/homebrew/bin/x86_64-w64-mingw32-g++}"
HOST_CXX="${HOST_CXX:-c++}"
BUILD_DIR="$SCRIPT_DIR/build"
STAGE_DIR="$BUILD_DIR/package"
OUT_EXE="$BUILD_DIR/ChibiPet.exe"
OUT_ZIP="$REPO_ROOT/homepage/chibi-preview/downloads/ChibiPet-Windows-x64.zip"

if [ ! -x "$MINGW_CXX" ]; then
    echo "Error: MinGW x86_64 compiler not found at $MINGW_CXX" >&2
    exit 1
fi

mkdir -p "$BUILD_DIR" "$(dirname "$OUT_ZIP")"

echo "==> [1/4] Running C++17 host unit tests (rig.json + 2D arm solver + physics)..."
"$HOST_CXX" -std=c++17 -O2 -Wall -Wextra -I"$SCRIPT_DIR" \
    "$SCRIPT_DIR/chibi_rig_test.cpp" -o "$BUILD_DIR/chibi_rig_test"
"$BUILD_DIR/chibi_rig_test" "$PROTO_DIR/characters/xhs-gold-oc/rig.json"

echo "==> [2/4] Cross-compiling native Windows x64 ChibiPet.exe..."
"$MINGW_CXX" -std=c++17 -O2 -s -Wall -Wextra \
    -mwindows -municode -DUNICODE -D_UNICODE -D_WIN32_WINNT=0x0601 \
    -static -static-libgcc -static-libstdc++ \
    "$SCRIPT_DIR/main.cpp" -o "$OUT_EXE" \
    -lgdiplus -lgdi32 -luser32 -lshell32 -lole32

file "$OUT_EXE"

echo "==> [3/4] Staging portable package..."
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR/characters/xhs-gold-oc/layers"

cp "$OUT_EXE" "$STAGE_DIR/ChibiPet.exe"
cp "$PROTO_DIR/characters/xhs-gold-oc/rig.json" "$STAGE_DIR/characters/xhs-gold-oc/rig.json"
cp "$PROTO_DIR/characters/xhs-gold-oc/layers/"*.png "$STAGE_DIR/characters/xhs-gold-oc/layers/"

# Write 使用说明.txt with UTF-8 BOM + CRLF so Windows Notepad renders Chinese cleanly
python3 - "$SCRIPT_DIR/使用说明.txt" "$STAGE_DIR/使用说明.txt" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
with open(src, 'r', encoding='utf-8') as f:
    text = f.read().replace('\r\n', '\n').replace('\r', '\n')
with open(dst, 'wb') as f:
    f.write(b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode('utf-8'))
PY

echo "==> [4/4] Creating $OUT_ZIP (UTF-8 flag 0x800 for Windows Explorer compatibility)..."
rm -f "$OUT_ZIP"
python3 - "$STAGE_DIR" "$OUT_ZIP" <<'PY'
import os, sys, zipfile

stage_dir, out_zip = sys.argv[1], sys.argv[2]
entries = []
for root, dirs, files in os.walk(stage_dir):
    dirs.sort()
    files.sort()
    for name in files:
        if name == '.DS_Store':
            continue
        full = os.path.join(root, name)
        rel = os.path.relpath(full, stage_dir).replace(os.sep, '/')
        entries.append((full, rel))

# Keep top-level files first, then characters/
entries.sort(key=lambda item: ('/' in item[1], item[1]))

with zipfile.ZipFile(out_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
    for full, rel in entries:
        zf.write(full, arcname=rel)

# Verify UTF-8 filename flag on non-ASCII entries
with zipfile.ZipFile(out_zip, 'r') as zf:
    assert zf.testzip() is None, "ZIP integrity check failed"
    for info in zf.infolist():
        if not info.filename.isascii():
            assert (info.flag_bits & 0x800) != 0, f"Missing UTF-8 flag on {info.filename}"
        print(f"  {info.file_size:8d}  (deflated {info.compress_size:7d})  flag=0x{info.flag_bits:04x}  {info.filename}")
PY

unzip -tq "$OUT_ZIP"

echo ""
echo "==> Build summary:"
ls -la "$OUT_EXE" "$OUT_ZIP"
shasum -a 256 "$OUT_EXE" "$OUT_ZIP"
