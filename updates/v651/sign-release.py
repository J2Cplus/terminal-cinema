"""Create an independently signed manifest on a trusted maintainer machine."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--commit', required=True)
    p.add_argument('--tag', required=True)
    p.add_argument('--repo', default='J2Cplus/terminal-cinema')
    p.add_argument('--private-key', required=True, type=Path)
    p.add_argument('--dist', required=True, type=Path)
    a = p.parse_args()
    if not re.fullmatch(r'[0-9a-f]{40}', a.commit) or not re.fullmatch(r'v\d+\.\d+(?:\.\d+)?', a.tag):
        p.error('Require a full commit SHA and numeric v-prefixed release tag')
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', a.repo):
        p.error('Invalid repository')
    names = ['youtube-update.sh','terminal-cinema-'+a.tag+'-source.tar.gz']
    assets = {}
    for name in names:
        data = (a.dist/name).read_bytes()
        if not 0 < len(data) <= 16*1024*1024:
            raise ValueError('Unexpected asset size')
        assets[name] = {'sha256':hashlib.sha256(data).hexdigest(),'size':len(data)}
    manifest = {'schema':1,'repo':a.repo,'tag':a.tag,'commit':a.commit,'assets':assets,
                'payload_members':['app.py','update.py','prerender_v59.py','encoder.c','buffer-input.conf','verify_v6.py','activate.py']}
    m = a.dist/'release-manifest.json'
    sig = a.dist/'release-manifest.sig'
    m.write_text(json.dumps(manifest,sort_keys=True,separators=(',',':'))+'\n')
    sig.unlink(missing_ok=True)
    subprocess.run(['openssl','dgst','-sha256','-sign',str(a.private_key),'-out',str(sig),str(m)],check=True)
    print('Signed manifest and signature created. Verify against the separately distributed public key before publication.')
if __name__ == '__main__':
    main()
