#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
out="$ROOT/dist"
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# The initial V5.2 release contains the full historical application.
# Verify it against the exact original installer used to build this release.
gh release download v5.2 --repo J2Cplus/terminal-cinema --pattern youtube-update.sh --dir "$work"
printf '%s  %s\n' '46d52273e694d475c081bc63b84fd5d5bf362c99bda969897384b797c5e935c4' "$work/youtube-update.sh" | sha256sum -c -
export HOME="$work/home" PREFIX="$work/prefix"
app="$HOME/.local/share/youtube-v4"
mkdir -p "$app" "$PREFIX/bin"
ln -s "$(command -v python)" "$PREFIX/bin/python"
ln -s "$(command -v bash)" "$PREFIX/bin/bash"
# The V5.2 installer checks for a prior app before installing its full source.
# This placeholder is only in the isolated Linux build directory.
touch "$app/app.py"
bash "$work/youtube-update.sh"
for ver in 5.4 5.5 5.6 5.7.1 5.8 5.9; do
    bash "$ROOT/updates/v$ver.sh"
done
payload="$work/payload"
mkdir "$payload"
python - "$app" "$payload" "$ROOT" <<'PY'
from pathlib import Path
import sys,shutil,re
app,out,root=map(Path,sys.argv[1:])
s=(app/'app.py').read_text()
assert 'YouTube V5.9 Terminal Cinema' in s
assert "VERSION='5.9'" in s
s=s.replace('YouTube V5.9 Terminal Cinema','YouTube V6.0 Terminal Cinema — Beta Public Release')
s=s.replace("VERSION='5.9'","VERSION='6.0'")
s=s.replace('Space pause  ·  arrows seek  ·  Q return  ·  9/0 volume','Space pause  ·  M mute  ·  Q return  ·  9/0 volume')
s=s.replace("p.add_argument('--quality',choices=['fast','balanced','detail'])","p.add_argument('--quality',choices=['fast','balanced','detail'],help=argparse.SUPPRESS)")
s=s.replace("help='Use Ultra Cinema buffered mode'","help=argparse.SUPPRESS")
s=s.replace("p.add_argument('--fallback',action='store_true')","p.add_argument('--fallback',action='store_true',help=argparse.SUPPRESS)")
# Status is a read-only command and should work even outside an interactive tty.
status="    if args.benchmark_status:print(prerender_v59.benchmark_status(APP));return\n"
assert s.count(status)==1
s=s.replace(status,'')
needle="    if not sys.stdin.isatty() or not sys.stdout.isatty():p.error('An interactive terminal is required.')"
assert s.count(needle)==1
s=s.replace(needle,status+needle)
compile(s,'app.py','exec')
(out/'app.py').write_text(s)
for name in ('update.py','prerender_v59.py','buffer-input.conf'):
    shutil.copy2(app/name,out/name)
source=(root/'updates/v5.7.1.sh').read_text()
c=source.split('cat > "$stage/prerender.c" <<\'C\'\n',1)[1].split('\nC\ncat',1)[0]
(out/'encoder.c').write_text(c+'\n')
shutil.copy2(root/'release/verify_v6.py',out/'verify_v6.py')
PY
tar -czf "$out/terminal-cinema-v6-source.tar.gz" -C "$payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
cat "$ROOT/release/v6-installer.sh" > "$out/youtube-update.sh"
base64 "$out/terminal-cinema-v6-source.tar.gz" >> "$out/youtube-update.sh"
bash -n "$out/youtube-update.sh"
bash "$out/youtube-update.sh" --verify-only
(
    cd "$out"
    sha256sum youtube-update.sh terminal-cinema-v6-source.tar.gz > SHA256SUMS
)
echo "Built and tested standalone release in $out"
