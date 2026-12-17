"""Offline checks of security policy and benign encoder inputs."""
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
import app
import update

def test_policy():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        with patch.object(update, 'APP', root):
            try:
                update.verify_signed_manifest({}, 'J2Cplus/terminal-cinema', 'v6.5.2', '0'*64, 1)
            except ValueError:
                pass
            else:
                raise AssertionError('Unsigned update was accepted')
    fixture = 'Authorization: sample-only\nCookie: sample-only\nURL HTTPS://example.invalid/video?secret=sample-only\nOK'
    redacted = app.redact_log(fixture)
    assert 'sample-only' not in redacted and 'example.invalid' not in redacted
    assert 'OK' in redacted
    with tempfile.TemporaryDirectory() as d:
        log=Path(d)/'playback.log'
        log.write_text(fixture)
        app.sanitize_playback_log(log)
        assert 'sample-only' not in log.read_text()
        assert log.stat().st_mode & 0o077 == 0

def test_signature():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        key = root / 'test-private.pem'
        pub = root / 'release-public-key.pem'
        subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(key)],check=True,capture_output=True)
        subprocess.run(['openssl','pkey','-in',str(key),'-pubout','-out',str(pub)],check=True,capture_output=True)
        (root / 'youtube-update.sh').write_bytes(b'test installer only')
        (root / 'terminal-cinema-v6.5.2-source.tar.gz').write_bytes(b'test archive only')
        commit = 'a'*40
        script = Path(__file__).with_name('sign-release.py')
        subprocess.run([sys.executable,str(script),'--commit',commit,'--tag','v6.5.2','--private-key',str(key),'--dist',str(root)],check=True,capture_output=True)
        manifest = json.loads((root / update.MANIFEST).read_text())
        installer = manifest['assets'][update.ASSET]
        archive = manifest['assets']['terminal-cinema-v6.5.2-source.tar.gz']
        with patch.object(update,'APP',root), patch.object(update,'get_asset',side_effect=lambda release,repo,tag,name,limit:(root/name).read_bytes()), patch.object(update,'checked_asset',return_value=('',archive['sha256'],archive['size'])):
            assert update.verify_signed_manifest({'target_commitish':commit},'J2Cplus/terminal-cinema','v6.5.2',installer['sha256'],installer['size'])
            (root/update.MANIFEST).write_bytes(b'{}')
            try:
                update.verify_signed_manifest({'target_commitish':commit},'J2Cplus/terminal-cinema','v6.5.2',installer['sha256'],installer['size'])
            except ValueError:
                pass
            else:
                raise AssertionError('Modified manifest accepted')

def test_encoder(binary):
    rng = random.Random(651)
    with tempfile.TemporaryDirectory() as d:
        for w, h in [(2,2), (8,4), (64,32), (127,62), (320,100)]:
            frame = rng.randbytes(w*h*3)
            data = frame + frame + rng.randbytes(w*h*3)
            dest = Path(d) / 'frames.bin'
            proc = subprocess.run([str(binary),str(w),str(h),'1','1','4',str(dest)],
                                  input=data, capture_output=True, timeout=20)
            assert proc.returncode == 0, 'Encoder regression'
            assert dest.stat().st_size > 0
    print('Benign generated frame checks passed')

if __name__ == '__main__':
    test_policy()
    test_signature()
    if len(sys.argv) == 2:
        test_encoder(Path(sys.argv[1]).resolve())
    print('Security policy checks passed')
