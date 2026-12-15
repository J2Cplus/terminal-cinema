#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/payload" dist-v62
gh release download v6.0.2 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6.0.2-source.tar.gz --dir "$work"
printf '%s  %s\n' '076a7e7f04a466156fb0f104454d4a4a641659414eb0c1bc0b9a055ccc2ddd09' "$work/terminal-cinema-v6.0.2-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6.0.2-source.tar.gz" -C "$work/payload"
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/baseline"
python updates/v62/patch.py "$work/payload"
cc -O3 -std=c11 "$work/payload/encoder.c" -lz -o "$work/payload/prerender-v57"
python updates/v62/test_frames.py "$work/baseline" "$work/payload/prerender-v57" | tee dist-v62/FRAME-TESTS.txt
sed -i 's/6\.0\.2/6.2/g' "$work/payload/verify_v6.py"
tar -czf dist-v62/terminal-cinema-v6.2-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.2 Prerelease Test/g' -e 's/Standalone Version 6 validation/Standalone Version 6.2 validation/g' -e 's/pre-v6-/pre-v62-/g' release/v6-installer.sh > dist-v62/youtube-update.sh
base64 dist-v62/terminal-cinema-v6.2-source.tar.gz >> dist-v62/youtube-update.sh
bash -n dist-v62/youtube-update.sh
bash dist-v62/youtube-update.sh --verify-only
(cd dist-v62; sha256sum youtube-update.sh terminal-cinema-v6.2-source.tar.gz FRAME-TESTS.txt > SHA256SUMS)
echo 'V6.2 pixel integrity, presentation recovery, original HD calibration and standalone release verified.'
