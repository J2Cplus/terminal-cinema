#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/payload" dist-v601
gh release download v6.0 --repo J2Cplus/terminal-cinema --pattern terminal-cinema-v6-source.tar.gz --dir "$work"
printf '%s  %s\n' '042f42a22c00c7fcd476352152d37942974e841cd37af486cf8697071f02ec37' "$work/terminal-cinema-v6-source.tar.gz" | sha256sum -c -
tar -xzf "$work/terminal-cinema-v6-source.tar.gz" -C "$work/payload"
python release/v601/patch.py "$work/payload"
cp release/v601/verify.py "$work/payload/verify_v6.py"
tar -czf dist-v601/terminal-cinema-v6.0.1-source.tar.gz -C "$work/payload" app.py update.py prerender_v59.py encoder.c buffer-input.conf verify_v6.py
sed -e 's/Version 6 Beta Public Release/Version 6.0.1 Test Release/g' -e 's/Standalone Version 6 validation/Standalone Version 6.0.1 validation/g' -e 's/pre-v6-/pre-v601-/g' release/v6-installer.sh > dist-v601/youtube-update.sh
base64 dist-v601/terminal-cinema-v6.0.1-source.tar.gz >> dist-v601/youtube-update.sh
bash -n dist-v601/youtube-update.sh
bash dist-v601/youtube-update.sh --verify-only
(
    cd dist-v601
    sha256sum youtube-update.sh terminal-cinema-v6.0.1-source.tar.gz > SHA256SUMS
)
echo '6.0.1 standalone test release built and validated.'
