#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/payload" dist-v602
gh release download v6.0 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6-source.tar.gz --dir "$work"
printf '%s  %s\n' '042f42a22c00c7fcd476352152d37942974e841cd37af486cf8697071f02ec37' "$work/terminal-cinema-v6-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6-source.tar.gz" -C "$work/payload"
# Keep every playback, calibration, native encoder, and update-engine byte
# identical to the published V6.0 payload.
(cd "$work/payload"; sha256sum prerender_v59.py encoder.c buffer-input.conf update.py) > "$work/baseline"
python - "$work/payload" <<'PY'
from pathlib import Path
import ast,sys
p=Path(sys.argv[1])/'app.py'
base=p.read_text()
source=Path('release/v601/patch.py').read_text()
tree=ast.parse(source)
tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('replace','app_patch')]
scope={}
exec(compile(tree,'browser-only-patch','exec'),scope)
s=scope['app_patch'](base)
s=s.replace('6.0.1','6.0.2')
s=s.replace('   I Info bar','').replace('  ·  I info','')
s=s.replace('Volume, mute and info bar are remembered.','Playback uses the original Version 6.0 renderer.')
assert 'I Info bar' not in s and 'I info' not in s
compile(s,str(p),'exec')
p.write_text(s)
PY
(cd "$work/payload"; sha256sum -c "$work/baseline")
# Retest the browser fixes, excluding the reverted renderer/updater additions.
python - "$work/payload" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])/'verify_v6.py'
s=Path('release/v601/verify.py').read_text()
s=s[:s.index('    # Settings and controls persist')]+s[s.index('    # Browser settings,'): ]
s=s[:s.index('    update.CONFIG.write_text')]+s[s.index('    # Doctor/status'): ]
s=s.replace('6.0.1','6.0.2')
s=s.replace('preferences, HUD, frame budget, corrupt settings, browser cache','original playback engine, browser cache')
p.write_text(s)
PY
tar -czf dist-v602/terminal-cinema-v6.0.2-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.0.2 Recovery Test/g' -e 's/Standalone Version 6 validation/Standalone Version 6.0.2 validation/g' -e 's/pre-v6-/pre-v602-/g' release/v6-installer.sh > dist-v602/youtube-update.sh
base64 dist-v602/terminal-cinema-v6.0.2-source.tar.gz >> dist-v602/youtube-update.sh
bash -n dist-v602/youtube-update.sh
bash dist-v602/youtube-update.sh --verify-only
(cd dist-v602; sha256sum youtube-update.sh terminal-cinema-v6.0.2-source.tar.gz > SHA256SUMS)
echo 'Recovery test verified: V6.0 renderer, encoder, playback configuration and updater are unchanged.'
