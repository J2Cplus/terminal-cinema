#!/usr/bin/env python3
"""Opt-in GitHub Releases updater for Terminal Cinema."""
import contextlib, fcntl, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
APP=Path.home()/'.local/share/youtube-v4'
PREFIX=Path(os.environ.get('PREFIX',sys.prefix))
CONFIG=APP/'updater.json'; LAUNCH=PREFIX/'bin/YouTube'
REPO=re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}\Z')
TAG=re.compile(r'v?(\d{1,5})\.(\d{1,5})(?:\.(\d{1,5}))?\Z')
ASSET='youtube-update.sh'; MAX=16*1024*1024

def version(s):
    m=TAG.fullmatch(s)
    if not m: raise ValueError('Expected a numeric release tag such as v5.2')
    return tuple(int(x or 0) for x in m.groups())

def installed():
    s=(APP/'app.py').read_text()
    m=re.search(r"ArgumentParser\(description=['\"]YouTube V(\d+\.\d+(?:\.\d+)?)",s)
    if not m: raise ValueError('Cannot identify installed app version; update skipped.')
    return m.group(1)

def save(c):
    fd,name=tempfile.mkstemp(dir=APP,prefix='.updater-')
    try:
        with os.fdopen(fd,'w') as f: json.dump(c,f)
        os.replace(name,CONFIG)
    finally:
        if os.path.exists(name): os.unlink(name)

def load():
    if not CONFIG.exists(): return {}
    return json.loads(CONFIG.read_text())

def validate_repo(repo):
    if not REPO.fullmatch(repo) or repo.split('/')[1] in ('.','..'): raise ValueError('Use GitHub OWNER/REPO, not a URL.')
    return repo

def read_url(url,limit,timeout):
    req=Request(url,headers={'User-Agent':'Terminal-Cinema-Updater/1','Accept':'application/vnd.github+json' if 'api.github.com/' in url else 'application/octet-stream'})
    with urlopen(req,timeout=timeout) as r:
        host=urlsplit(r.geturl())
        if host.scheme!='https' or not (host.hostname in ('github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com') or (host.hostname or '').endswith('.githubusercontent.com')): raise ValueError('Unexpected download host.')
        data=r.read(limit+1)
        if len(data)>limit: raise ValueError('Update exceeds size limit.')
        return data

def choose(release,repo,current):
    if release.get('draft') or release.get('prerelease'): return None
    tag=release['tag_name']
    if version(tag)<=version(current): return None
    matches=[a for a in release.get('assets',[]) if a.get('name')==ASSET and a.get('state')=='uploaded']
    if len(matches)!=1: raise ValueError('Release must contain exactly one youtube-update.sh asset.')
    a=matches[0]; digest=a.get('digest') or ''; url=a.get('browser_download_url','')
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}',digest): raise ValueError('Release has no valid SHA-256 digest.')
    expected=f'https://github.com/{repo}/releases/download/{tag}/{ASSET}'
    if url.lower()!=expected.lower(): raise ValueError('Asset URL does not match configured repository and tag.')
    if not 0<int(a.get('size',0))<=MAX: raise ValueError('Invalid release asset size.')
    return tag,url,digest[7:].lower(),int(a['size'])

def launcher():
    return f'#!{PREFIX}/bin/bash\nexec "{PREFIX}/bin/python" "$HOME/.local/share/youtube-v4/update.py" "$@"\n'

def restore_launcher():
    fd,name=tempfile.mkstemp(dir=LAUNCH.parent,prefix='.youtube-launch-')
    try:
        with os.fdopen(fd,'w') as f: f.write(launcher())
        os.chmod(name,0o755);os.replace(name,LAUNCH)
    finally:
        if os.path.exists(name):os.unlink(name)

def check(force=False):
    c=load();repo=c.get('repo')
    if not repo:
        if force: print('No repository configured. Use YouTube --update-repo OWNER/REPO when ready.')
        return
    if not force and (not c.get('enabled') or time.time()-c.get('checked',0)<3600):return
    validate_repo(repo)
    with open(APP/'updater.lock','a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        c=load()
        if c.get('repo')!=repo or (not force and (not c.get('enabled') or time.time()-c.get('checked',0)<3600)):return
        c['checked']=time.time();save(c)
        current=installed()
        release=json.loads(read_url(f'https://api.github.com/repos/{repo}/releases/latest',2*1024*1024,5))
        asset=choose(release,repo,current)
        if not asset:
            if force:print(f'YouTube {current} is up to date.')
            return
        tag,url,digest,size=asset
        print(f'YouTube: downloading {tag} from {repo}...',flush=True)
        data=read_url(url,MAX,15)
        if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest: raise ValueError('Update integrity verification failed.')
        with tempfile.TemporaryDirectory(dir=APP,prefix='.release-') as d:
            f=Path(d)/ASSET;f.write_bytes(data)
            subprocess.run(['bash','-n',str(f)],check=True)
            try:
                subprocess.run(['bash',str(f)],check=True)
                if version(installed())!=version(tag):raise ValueError('Installer did not report the release version.')
            finally:restore_launcher()
        print(f'YouTube {tag} installed.',flush=True)

def main():
    args=sys.argv[1:]
    try:
        if args and args[0]=='--update-repo':
            if len(args)!=2:raise ValueError('Usage: YouTube --update-repo OWNER/REPO')
            repo=validate_repo(args[1]);save({'repo':repo,'enabled':True,'checked':0});print(f'Automatic updates enabled from {repo}. Only use a repository you trust to run code.');return
        if args==['--updates-off']:
            c=load();c['enabled']=False;save(c);print('Automatic checks disabled.');return
        if args==['--updates-on']:
            c=load()
            if not c.get('repo'):raise ValueError('Configure a trusted repository first.')
            c['enabled']=True;c['checked']=0;save(c);print('Automatic checks enabled.');return
        if args==['--update-status']:
            c=load();print('Installed:',installed());print('Repository:',c.get('repo','not configured'));print('Automatic:', 'on' if c.get('enabled') else 'off');return
        if args==['--update']:
            check(True);return
        if not args or not args[0].startswith('--'):
            check()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
        print('YouTube updater:',e,file=sys.stderr)
        if args and args[0] in ('--update','--update-repo','--updates-on','--updates-off','--update-status'):return 1
    os.execv(sys.executable,[sys.executable,str(APP/'app.py'),*args])
if __name__=='__main__':sys.exit(main())
