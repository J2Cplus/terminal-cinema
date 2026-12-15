#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/base" "$work/payload" dist-v64
gh release download v6.3 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6.3-source.tar.gz --dir "$work"
printf '%s  %s\n' 'da2663a24da46046b073d3918315a327eb41a6f08f2a8cf82c80a64fad317ae4' "$work/terminal-cinema-v6.3-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6.3-source.tar.gz" -C "$work/base"
cp -a "$work/base/." "$work/payload/"
(cd "$work/payload"; sha256sum encoder.c buffer-input.conf update.py) > "$work/unchanged"
python updates/v64/clock.py "$work/payload"
python updates/v64/quality.py "$work/payload"
(cd "$work/payload"; sha256sum -c "$work/unchanged")
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/payload/prerender-v57"
python -u updates/v64/test_clock.py "$work/base" "$work/payload" | tee dist-v64/CLOCK-TESTS.txt
python -u updates/v64/test_quality.py "$work/payload" | tee dist-v64/QUALITY-TESTS.txt
python -u tests/v62/audio_queue.py "$work/payload" dist-v64/audio-queue.json
python - "$work" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])/'stress_v64.py'
s=Path('tests/v62/stress.py').read_text()
a='            else:assert int(m.group(1))>=1'
assert s.count(a)==1
s=s.replace(a,'''            else:
                assert int(m.group(1))<=1,line
                completed=re.search(r'written=([0-9.]+)',line)
                assert completed and float(completed.group(1))>=18.,line''')
p.write_text(s)
PY
python -u "$work/stress_v64.py" "$work/payload" dist-v64/stress.json
# Include a complete source archive, actual tests and a line-by-line diff for audit.
diff -u --label v6.3/prerender_v59.py --label v6.4/prerender_v59.py "$work/base/prerender_v59.py" "$work/payload/prerender_v59.py" > dist-v64/RENDERER.diff || test "$?" -eq 1
cp updates/v64/AUDIT.md dist-v64/AUDIT.md
tar -czf dist-v64/terminal-cinema-v6.4-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.4 Prerelease Test/g' -e 's/Standalone Version 6 validation/Standalone Version 6.4 validation/g' -e 's/pre-v6-/pre-v64-/g' release/v6-installer.sh > dist-v64/youtube-update.sh
base64 dist-v64/terminal-cinema-v6.4-source.tar.gz >> dist-v64/youtube-update.sh
bash -n dist-v64/youtube-update.sh
bash dist-v64/youtube-update.sh --verify-only
(cd dist-v64; sha256sum youtube-update.sh terminal-cinema-v6.4-source.tar.gz CLOCK-TESTS.txt QUALITY-TESTS.txt audio-queue.json stress.json RENDERER.diff AUDIT.md > SHA256SUMS)
echo 'V6.4 clock, quality, audio, stress and standalone release gates passed.'
