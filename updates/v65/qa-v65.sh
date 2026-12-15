#!/usr/bin/env bash
# Fail closed on missing tools and any failed case; never publish.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p qa-results
# Build the deterministic candidate before tests that inspect its assets.
python3 build-local.py
for t in python3 ffmpeg ffprobe cc mpv; do command -v "$t" >/dev/null || { echo "Required tool missing: $t" >&2; exit 1; }; done
{ python3 --version; ffmpeg -version; mpv --version; cc --version; uname -a; } >qa-results/toolchain.txt
cc -O3 -std=c11 src/encoder.c -lz -o src/prerender-v57
python3 src/prerender_v59.py src/prerender-v57 | tee qa-results/selftest.log
python3 src/verify_v6.py src | tee qa-results/verify.log
python3 test-new-contracts.py | tee qa-results/contracts.log
python3 test-activation.py | tee qa-results/activation.log
python3 test-updater-retry.py | tee qa-results/updater-retry.log
python3 evidence/clock/test_eof_patch.py src | tee qa-results/eof.log
python3 evidence/clock/clock_matrix.py src --out qa-results/clock | tee qa-results/clock.log
python3 evidence/workflow/browser_unit.py src | tee qa-results/browser-unit.log
python3 browser_pty_v65.py src qa-results/browser-pty | tee qa-results/browser-pty.log
python3 evidence/pipeline/pipeline_audit.py src qa-results/pipeline | tee qa-results/pipeline.log
python3 evidence/native/native_bench.py evidence/release/trees/v6.4/encoder.c src/encoder.c --out qa-results/native | tee qa-results/native.log
python3 stress-v65.py src qa-results/stress.json | tee qa-results/stress.log
python3 test-output-worker.py | tee qa-results/output-worker.log
python3 test-security-recheck.py | tee qa-results/security-recheck.log
python3 test-recovery-budget.py | tee qa-results/recovery-budget.log
python3 test-run-resume.py | tee qa-results/run-resume.log
# Keep original audit fixtures intact; explicitly exercise the production worker too.
python3 evidence/repo-source/tests/v62/audio_queue.py src qa-results/audio-queue.json | tee qa-results/audio-queue.log
sed 's/p.sync=False;stats=/p.async_output=True;p.sync=False;stats=/' evidence/repo-source/tests/v62/audio_queue.py >qa-results/audio-queue-worker.py
python3 qa-results/audio-queue-worker.py src qa-results/audio-queue-worker.json | tee qa-results/audio-queue-worker.log
sed 's/        pipe.start()/        pipe.async_output=True;pipe.start()/' evidence/pipeline/audio_tail.py >qa-results/audio-tail-worker.py
for seconds in 2 13; do
  PYTHONPATH="$PWD/evidence/pipeline" python3 qa-results/audio-tail-worker.py src "qa-results/audio-tail-$seconds.json" --audio-seconds "$seconds" | tee "qa-results/audio-tail-$seconds.log"
done
python3 - <<'PY'
from pathlib import Path
import csv,json,collections
r=Path('qa-results')
unit=[json.loads(l) for l in (r/'browser-unit.log').read_text().splitlines() if l.startswith('{')]
assert len(unit)==13 and all(x['status']=='pass' for x in unit),unit
for file,n,status in [('browser-pty/browser-pty.json',19,'pass'),('pipeline/pipeline.json',20,'PASS')]:
    rows=json.loads((r/file).read_text());assert len(rows)==n and all(x['status']==status for x in rows),file
rows=list(csv.DictReader((r/'clock/clock-matrix.csv').open()));assert len(rows)==59
fixed=[x for x in rows if x['scenario']=='fixed' and x['cadence_ms']=='250' and x['target']=='24'];assert len(fixed)==1 and int(fixed[0]['unique_frames'])==192 and int(fixed[0]['rewinds'])==0,fixed
for sec in (2,13):
    d=json.loads((r/f'audio-tail-{sec}.json').read_text());assert d['transfer_error'] is None and len(d['segments'])>=2,d
    for x in d['segments']:assert x['error'] is None and x['rc']==0 and x['last_offered_frame']>=x['frame_count']-2,x
print('Required integration checks passed. Physical device gate remains.')
PY
python3 build-local.py | tee qa-results/build.log
bash dist/youtube-v65-audit-candidate.sh --verify-only | tee qa-results/installer.log
sha256sum dist/* >qa-results/SHA256SUMS
