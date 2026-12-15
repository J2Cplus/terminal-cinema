#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/payload" dist-v63
gh release download v6.2 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6.2-source.tar.gz --dir "$work"
printf '%s  %s\n' '4ba0a8553fd6a20bc91dc38204d90d2a9c63f3a5220bb1169f4d2a1dd685fe92' "$work/terminal-cinema-v6.2-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6.2-source.tar.gz" -C "$work/payload"
(cd "$work/payload"; sha256sum encoder.c buffer-input.conf update.py) > "$work/unchanged"
python updates/v63/patch.py "$work/payload"
(cd "$work/payload"; sha256sum -c "$work/unchanged")
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/payload/prerender-v57"
python -u updates/v63/regress.py "$work/payload" | tee dist-v63/REGRESSION-TESTS.txt
# Preserve the immutable V6.2 baseline stress suite. For the improved writer,
# test the desired invariant rather than requiring a deliberately failed frame.
python - "$work" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])/'stress_v63.py'
s=Path('tests/v62/stress.py').read_text()
a='            else:assert int(m.group(1))>=1'
assert s.count(a)==1
s=s.replace(a,'''            else:
                # A blocked consumer must recover; a completed frame is better
                # than an incomplete write. Bound failures and retain throughput.
                assert int(m.group(1))<=1,line
                completed=re.search(r'written=([0-9.]+)',line)
                assert completed and float(completed.group(1))>=18.,line''')
p.write_text(s)
PY
python -u "$work/stress_v63.py" "$work/payload" dist-v63/stress.json
python -u tests/v62/audio_queue.py "$work/payload" dist-v63/audio-queue.json
# Repeat the exact transport experiment with known-duration metadata passed
# through the production Pipeline constructor, as it is during playback.
python - "$work" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1])/'network.py'
s=Path('tests/v62/network_resource.py').read_text()
a="p=r.Pipeline(folder,root/'prerender-v57',inputs,['-map','0:v:0','-map','0:a:0'],192,60,24,1080,4)"
assert s.count(a)==1
s=s.replace(a,a[:-1]+',expected_duration=30)')
s=s.replace("if cut:result['silent_incomplete_transfer']=bool(result['media_s']<29 and not result['error'] and not result['timed_out'])","if cut:\n                assert result['error'] and 'Incomplete media transfer' in result['error'],result\n                result['silent_incomplete_transfer']=False")
p.write_text(s)
PY
python -u "$work/network.py" "$work/payload" dist-v63/network-resource.json
tar -czf dist-v63/terminal-cinema-v6.3-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.3 Reliability Test/g' -e 's/Standalone Version 6 validation/Standalone Version 6.3 validation/g' -e 's/pre-v6-/pre-v63-/g' release/v6-installer.sh > dist-v63/youtube-update.sh
base64 dist-v63/terminal-cinema-v6.3-source.tar.gz >> dist-v63/youtube-update.sh
bash -n dist-v63/youtube-update.sh
bash dist-v63/youtube-update.sh --verify-only
(cd dist-v63; sha256sum youtube-update.sh terminal-cinema-v6.3-source.tar.gz REGRESSION-TESTS.txt stress.json audio-queue.json network-resource.json > SHA256SUMS)
echo 'V6.3 measured regression gates and standalone installer passed.'
