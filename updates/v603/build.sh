#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/payload" dist-v603
gh release download v6.0.2 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6.0.2-source.tar.gz --dir "$work"
printf '%s  %s\n' '076a7e7f04a466156fb0f104454d4a4a641659414eb0c1bc0b9a055ccc2ddd09' "$work/terminal-cinema-v6.0.2-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6.0.2-source.tar.gz" -C "$work/payload"
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/baseline"
python updates/v603/patch.py "$work/payload"
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/payload/prerender-v57"
python updates/v603/test_frames.py "$work/baseline" "$work/payload/prerender-v57" | tee dist-v603/FRAME-TESTS.txt
sed -i 's/6\.0\.2/6.0.3/g' "$work/payload/verify_v6.py"
tar -czf dist-v603/terminal-cinema-v6.0.3-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.0.3 Presentation Test/g' -e 's/Standalone Version 6 validation/Standalone Version 6.0.3 validation/g' -e 's/pre-v6-/pre-v603-/g' release/v6-installer.sh > dist-v603/youtube-update.sh
base64 dist-v603/terminal-cinema-v6.0.3-source.tar.gz >> dist-v603/youtube-update.sh
bash -n dist-v603/youtube-update.sh
bash dist-v603/youtube-update.sh --verify-only
(cd dist-v603; sha256sum youtube-update.sh terminal-cinema-v6.0.3-source.tar.gz FRAME-TESTS.txt > SHA256SUMS)
echo 'V6.0.3 pixel integrity, presentation recovery, original HD calibration and standalone release verified.'
