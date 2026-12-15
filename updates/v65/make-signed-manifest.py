#!/usr/bin/env python3
"""Owner-only offline manifest signing. Never distribute the private key."""
import argparse,hashlib,json,re,subprocess,tarfile,base64
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('dist',type=Path);p.add_argument('--repo',required=True);p.add_argument('--tag',required=True);p.add_argument('--commit',required=True);p.add_argument('--private-key',type=Path,required=True);a=p.parse_args()
if not re.fullmatch(r'[0-9a-f]{40}',a.commit) or not re.fullmatch(r'v\d+\.\d+(?:\.\d+)?',a.tag):p.error('Expected immutable SHA and numeric v-tag')
installer=a.dist/'youtube-update.sh';source=a.dist/f'terminal-cinema-{a.tag}-source.tar.gz'
with tarfile.open(source,'r:gz') as t:
 members=t.getmembers();expected={'app.py','update.py','prerender_v59.py','encoder.c','buffer-input.conf','verify_v6.py','activate.py'}
 if len(members)!=len(expected) or {x.name for x in members}!=expected or not all(x.isfile() for x in members):raise ValueError('Invalid source inventory')
embedded=base64.b64decode(installer.read_bytes().split(b'\n__TERMINAL_CINEMA_PAYLOAD__\n',1)[1])
if embedded!=source.read_bytes():raise ValueError('Installer and source differ')
assets={x.name:{'sha256':hashlib.sha256(x.read_bytes()).hexdigest(),'size':x.stat().st_size} for x in (installer,source)}
manifest=a.dist/'release-manifest.json';manifest.write_text(json.dumps(dict(schema=1,repo=a.repo,tag=a.tag,commit=a.commit,assets=assets,payload_members=sorted(expected)),sort_keys=True,separators=(',',':'))+'\n')
subprocess.run(['openssl','dgst','-sha256','-sign',str(a.private_key),'-out',str(a.dist/'release-manifest.sig'),str(manifest)],check=True,timeout=30)
print('Signed manifest created. Independently distribute and pin the corresponding public key.')
