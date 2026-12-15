"""Regression tests for trusted signatures, pre-request redirects and retention."""
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request
import tempfile,subprocess,sys,os,json,hashlib,shutil,fcntl,threading,concurrent.futures,socket,time
root=Path(__file__).resolve().parent;sys.path.insert(0,str(root/'src'))
import update as u, app, activate as a, prerender_v59 as r
for handler,origin,targets in [(u.ReleaseRedirect(),'https://github.com/J2Cplus/terminal-cinema',[('https://release-assets.githubusercontent.com/asset',True),('http://github.com/a',False),('https://example.com/a',False),('https://user@github.com/a',False),('https://github.com:81/a',False)]),(app.ThumbnailRedirect(),'https://i.ytimg.com/vi/abcdefghijk/mqdefault.jpg',[('https://i.ytimg.com/vi/abcdefghijk/sddefault.jpg',True),('https://example.com/a',False),('http://i.ytimg.com/a',False)])]:
 for url,ok in targets:
  try:req=handler.redirect_request(Request(origin),None,302,'Moved',{},url)
  except ValueError:assert not ok,url
  else:assert ok and req.full_url==url,url
print('PASS strict redirect destinations checked before HTTP requests',flush=True)
with tempfile.TemporaryDirectory() as td:
 p=Path(td);repo='J2Cplus/terminal-cinema';tag='v6.5';commit='a'*40
 # Ephemeral test key only; never persisted or included in the candidate package.
 private=p/'private.pem';public=p/'public.pem'
 subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(private)],check=True,capture_output=True)
 subprocess.run(['openssl','pkey','-in',str(private),'-pubout','-out',str(public)],check=True,capture_output=True)
 dist=p/'dist';dist.mkdir();shutil.copyfile(root/'dist/youtube-v65-audit-candidate.sh',dist/'youtube-update.sh');shutil.copyfile(root/'dist/terminal-cinema-v6.5-source.tar.gz',dist/'terminal-cinema-v6.5-source.tar.gz')
 subprocess.run([sys.executable,str(root/'make-signed-manifest.py'),str(dist),'--repo',repo,'--tag',tag,'--commit',commit,'--private-key',str(private)],check=True)
 data={f.name:f.read_bytes() for f in dist.iterdir()};assets=[dict(name=k,state='uploaded',digest='sha256:'+hashlib.sha256(v).hexdigest(),size=len(v),browser_download_url=f'https://github.com/{repo}/releases/download/{tag}/{k}') for k,v in data.items()]
 release=dict(tag_name=tag,target_commitish=commit,assets=assets);installer=data['youtube-update.sh'];digest=hashlib.sha256(installer).hexdigest()
 appdir=p/'app';appdir.mkdir()
 def download(url,limit,timeout):return data[url.rsplit('/',1)[1]]
 with patch.object(u,'APP',appdir),patch.object(u,'read_url',side_effect=download):
  assert u.verify_signed_manifest(release,repo,tag,digest,len(installer)) is False
  u.pin_release_key(public);assert u.verify_signed_manifest(release,repo,tag,digest,len(installer))
  for bad in (dict(release,target_commitish='b'*40),dict(release,assets=[x for x in assets if x['name']!='release-manifest.sig'])):
   try:u.verify_signed_manifest(bad,repo,tag,digest,len(installer))
   except ValueError:pass
   else:raise AssertionError('bad manifest accepted')
  # Change manifest bytes and its same-authority digest together; pinned signature must still reject.
  name='release-manifest.json';data[name]+=b' ';asset=next(x for x in assets if x['name']==name);asset.update(digest='sha256:'+hashlib.sha256(data[name]).hexdigest(),size=len(data[name]))
  try:u.verify_signed_manifest(release,repo,tag,digest,len(installer))
  except ValueError as e:assert 'signature rejected' in str(e)
  else:raise AssertionError('tampered manifest accepted')
  try:u.pin_release_key(private)
  except ValueError:pass
  else:raise AssertionError('private key accepted')
 print('PASS signed manifest, commit identity, missing signature, same-authority tampering and private-key refusal',flush=True)
 # Real install function, active session lock, rollback retention and unrelated data.
 home=p/'home';appdir=home/'.local/share/youtube-v4';prefix=p/'prefix';prefix.mkdir();appdir.mkdir(parents=True)
 old=[]
 for _ in range(4):old.append(a.install(root/'src',appdir,prefix))
 unknown=appdir/'releases'/'user-owned';unknown.mkdir();(unknown/'data').write_text('preserve')
 with (appdir/'session.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX)
  g=a.install(root/'src',appdir,prefix)
  assert all(x.exists() for x in old)
 newest=a.install(root/'src',appdir,prefix)
 generations=[x for x in (appdir/'releases').iterdir() if x.name.startswith('v6.5-')]
 assert len(generations)==4 and newest in generations and g in generations and unknown.exists()
 assert not old[0].exists() and not old[1].exists()
 print('PASS bounded four-generation retention; active session and unrelated data protected',flush=True)
# A malformed wire response must not terminate the playback clock; only fresh
# authoritative large backward replies can establish a discontinuity.
from types import SimpleNamespace
client,peer=socket.socketpair()
try:
 aobj=r.Audio.__new__(r.Audio);aobj.sock=client;aobj.proc=SimpleNamespace();aobj.eof_at=None;aobj.ipc_ended=False;aobj.next_clock_query=1e12;aobj.buf=b'';aobj.pos=5.;aobj.request_pending=None;aobj.cache_paused=False
 peer.sendall(b'[]\nnull\n{"event":"property-change","name":"time-pos","data":true}\n{"event":"property-change","name":"time-pos","data":NaN}\n{"event":"property-change","name":"time-pos","data":4}\n'+b'{"event":"property-change","name":"time-pos","data":'+b'9'*1000+b'}\n')
 assert aobj.poll()==5.
 for i in range(3):
  aobj.request_pending=(6304+i,time.monotonic());peer.sendall(json.dumps(dict(request_id=6304+i,error='success',data=3+i*.1)).encode()+b'\n')
  try:aobj.poll()
  except RuntimeError:assert i==2
  else:assert i<2
 print('PASS malformed clock JSON, stale events and confirmed discontinuity',flush=True)
finally:client.close();peer.close()
