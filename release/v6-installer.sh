#!/usr/bin/env bash
set -euo pipefail
# Terminal Cinema — Version 6 Beta Public Release.
# The release builder appends the compressed application payload below.
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
awk 'found {print} /^__TERMINAL_CINEMA_PAYLOAD__$/{found=1}' "$0" | base64 -d | tar -xz -C "$stage"
verify=no
if [[ "${1:-}" == --verify-only ]]; then verify=yes
elif [[ $# -gt 0 ]]; then echo 'Usage: bash youtube-update.sh [--verify-only]' >&2; exit 2
fi
if [[ "$verify" == no ]]; then
    if [[ -z "${PREFIX:-}" ]] || ! command -v pkg >/dev/null; then
        echo 'Install inside Termux, not a ChromeOS host shell.' >&2; exit 1
    fi
    echo 'Terminal Cinema | Version 6 Beta Public Release'
    missing=()
    for tool in python ffmpeg mpv clang; do
        command -v "$tool" >/dev/null || missing+=("$tool")
    done
    if (( ${#missing[@]} )); then pkg install -y "${missing[@]}" zlib; fi
    if [[ ! -f "$PREFIX/include/zlib.h" ]]; then pkg install -y zlib; fi
    if ! python -c 'import yt_dlp' >/dev/null 2>&1; then
        pkg install -y python-yt-dlp yt-dlp-ejs
    fi
    if ! command -v deno >/dev/null && ! command -v node >/dev/null; then
        pkg install -y deno
    fi
fi
python -m py_compile "$stage/app.py" "$stage/update.py" "$stage/prerender_v59.py"
compiler=$(command -v clang || command -v cc)
"$compiler" -O3 -std=c11 "$stage/encoder.c" -lz -o "$stage/prerender-v57"
chmod 700 "$stage/prerender-v57"
if [[ "$verify" == yes ]]; then
    python "$stage/prerender_v59.py" "$stage/prerender-v57"
    python "$stage/verify_v6.py" "$stage"
    echo 'Standalone Version 6 validation passed.'
    exit 0
fi
APP="$HOME/.local/share/youtube-v4"
mkdir -p "$APP" "$HOME/.termux"
# Font calibration is optional; never replace the user's active font here.
if [[ ! -f "$HOME/.termux/youtube-mini.ttf" ]]; then
    if ! find "$PREFIX/share/fonts" -name DejaVuSansMono.ttf -print -quit 2>/dev/null | grep -q .; then
        pkg install -y ttf-dejavu || true
    fi
    if ! python -c 'import fontTools' >/dev/null 2>&1; then
        python -m pip install fonttools || true
    fi
    python - <<'FONT' || echo 'Optional font calibration unavailable; using current terminal font.'
import os
from pathlib import Path
from fontTools.ttLib import TTFont
source=next((Path(os.environ['PREFIX'])/'share/fonts').rglob('DejaVuSansMono.ttf'))
font=TTFont(source)
font['glyf'].removeHinting()
font['head'].unitsPerEm *= 2
for tag in ('fpgm','prep','cvt ','hdmx','VDMX','LTSH','DSIG'):
    if tag in font:del font[tag]
out=Path.home()/'.termux/youtube-mini.ttf'
temp=out.with_suffix('.tmp');font.save(temp);temp.replace(out)
FONT
fi
backup="$APP/pre-v6-$(date +%Y%m%d-%H%M%S)-$$"
mkdir "$backup"
files=(app.py update.py prerender_v59.py prerender-v57 buffer-input.conf)
for f in "${files[@]}"; do
    if [[ -e "$APP/$f" ]]; then cp -p "$APP/$f" "$backup/$f"; fi
done
if [[ -e "$PREFIX/bin/YouTube" ]]; then cp -p "$PREFIX/bin/YouTube" "$backup/launcher"; fi
printf '#!%s/bin/bash\nexec "%s/bin/python" "$HOME/.local/share/youtube-v4/update.py" "$@"\n' "$PREFIX" "$PREFIX" > "$stage/launcher"
chmod 755 "$stage/launcher"
for f in "${files[@]}"; do
    cp -p "$stage/$f" "$APP/.$f.v6-new"
done
# Stage all files before replacing the app entry point; library and calibration are untouched.
for f in update.py prerender_v59.py prerender-v57 buffer-input.conf app.py; do
    mv -f "$APP/.$f.v6-new" "$APP/$f"
done
cp -p "$stage/launcher" "$PREFIX/bin/.YouTube-v6-new"
mv -f "$PREFIX/bin/.YouTube-v6-new" "$PREFIX/bin/YouTube"
ln -sf "$PREFIX/bin/YouTube" "$PREFIX/bin/youtube"
echo 'Version 6 Beta Public Release installed.'
echo "Backup: $backup"
echo 'Run YouTube to launch. Your first successful launch calibrates the device.'
echo 'Run YouTube --benchmark-status to view calibration.'
exit 0
__TERMINAL_CINEMA_PAYLOAD__
