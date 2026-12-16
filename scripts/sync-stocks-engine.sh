#!/usr/bin/env bash
# Sync the shared, unmodified stock engine files from the purocat_ths_signal checkout.
# macOS-specific files (webui.py, paths.py, notify.py, stockd.py, cat_protocol.py, web/*.html,
# web/base.css, web/stocks.js, tests/) are intentionally NOT touched — see STOCKS.md.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="${1:-$ROOT/../purocat_ths_signal}"
DST="$ROOT/stocks"

[ -f "$SRC/monitor.py" ] || { echo "[ERROR] 找不到 purocat_ths_signal 源码：$SRC" >&2; exit 1; }

SHARED=(
    ai.py bars.py explain.py formula.py indicators.py monitor.py narrative.py net.py
    periods.py portfolio.py quotes.py rules.py schedule.py sources.py store.py
)
for f in "${SHARED[@]}"; do
    if [ -f "$SRC/$f" ]; then
        cp "$SRC/$f" "$DST/$f"
        echo "synced $f"
    fi
done

rm -rf "$DST/formula_lang"
cp -R "$SRC/formula_lang" "$DST/formula_lang"
rm -rf "$DST/formula_lang/__pycache__"
cp "$SRC/web/stocks.css" "$DST/web/stocks.css"
cp "$SRC/config.ini" "$DST/config.ini"
cp "$SRC/requirements.txt" "$DST/requirements.txt"
echo "synced formula_lang/, web/stocks.css, config.ini, requirements.txt"
echo "Done. macOS-specific files were left untouched; see STOCKS.md."
