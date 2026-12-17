#!/usr/bin/env python3
"""Opt-in GitHub Releases updater for Terminal Cinema."""
import contextlib, fcntl, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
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

def controller_root():
    try:modern='current/update.py' in LAUNCH.read_text()
    except OSError:modern=False
    active=APP/'current'
    if modern:
        target=active.resolve()
        if target.parent!=(APP/'releases').resolve() or not (target/'app.py').is_file():raise ValueError('Active installation pointer invalid')
        return target
    return APP

HOLD_NAME='rollback-player.json'
def rollback_target():
    marker=APP/HOLD_NAME
    if not marker.exists():return None
    d=json.loads(marker.read_text())
    if not isinstance(d,dict) or set(d)!= {'controller','target'} or not all(isinstance(v,str) for v in d.values()):raise ValueError('Invalid rollback hold; refusing automatic updates')
    controller=controller_root()
    if d['controller']!=str(controller.relative_to(APP.resolve())):return None
    target=APP.resolve() if d['target']=='legacy' else (APP/d['target']).resolve()
    if target!=APP.resolve() and target.parent!=(APP/'releases').resolve():raise ValueError('Invalid rollback player location')
    if not (target/'app.py').is_file():raise ValueError('Rollback player missing')
    return target

def active_root():return rollback_target() or controller_root()

def installed():
    source=active_root()/'app.py'
    s=source.read_text()
    m=re.search(r"ArgumentParser\(description=['\"]YouTube V(\d+\.\d+(?:\.\d+)?)",s)
    if not m: raise ValueError('Cannot identify installed app version; update skipped.')
    return m.group(1)

def save(c):
    fd,name=tempfile.mkstemp(dir=APP,prefix='.updater-')
    try:
        with os.fdopen(fd,'w') as f:json.dump(c,f);f.flush();os.fsync(f.fileno())
        os.replace(name,CONFIG)
        sync_dir(APP)
    finally:
        if os.path.exists(name): os.unlink(name)

def load():
    if not CONFIG.exists(): return {}
    config=json.loads(CONFIG.read_text())
    if not isinstance(config,dict):
        raise ValueError('Invalid updater configuration. Reset it with --update-repo OWNER/REPO.')
    for k in ('checked','attempted'):
        if k in config and (type(config[k]) not in (int,float) or not 0<=config[k]<1e12):raise ValueError('Invalid updater timestamp. Reset with --update-repo OWNER/REPO.')
    if 'repo' in config and not isinstance(config['repo'],str):raise ValueError('Invalid updater repository. Reset with --update-repo OWNER/REPO.')
    if 'enabled' in config and type(config['enabled']) is not bool:raise ValueError('Invalid updater flag. Reset with --update-repo OWNER/REPO.')
    return config

def validate_repo(repo):
    if not REPO.fullmatch(repo) or repo.split('/')[1] in ('.','..'): raise ValueError('Use GitHub OWNER/REPO, not a URL.')
    return repo

def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

@contextlib.contextmanager
def config_lock():
    APP.mkdir(parents=True,exist_ok=True)
    with (APP/'updater.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield

DOWNLOAD_HOSTS=frozenset(('github.com','api.github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'))
def validate_download_url(url):
    u=urlsplit(url)
    if u.scheme!='https' or u.hostname not in DOWNLOAD_HOSTS or u.username or u.password or u.port not in (None,443):
        raise ValueError('Unexpected download host or credentials.')
    return url

class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        validate_download_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def read_url(url,limit,timeout):
    req=Request(validate_download_url(url),headers={'User-Agent':'Terminal-Cinema-Updater/1','Accept':'application/vnd.github+json' if urlsplit(url).hostname=='api.github.com' else 'application/octet-stream'})
    with build_opener(ReleaseRedirect()).open(req,timeout=timeout) as r:
        validate_download_url(r.geturl())
        data=r.read(limit+1)
        if len(data)>limit: raise ValueError('Update exceeds size limit.')
        return data

MANIFEST='release-manifest.json';SIGNATURE='release-manifest.sig'
PAYLOAD_MEMBERS=frozenset(('app.py','update.py','prerender_v59.py','encoder.c','buffer-input.conf','verify_v6.py','activate.py'))
def checked_asset(release,repo,tag,name,max_size):
    matches=[a for a in release.get('assets',[]) if a.get('name')==name and a.get('state')=='uploaded']
    if len(matches)!=1:raise ValueError('Release must contain exactly one '+name+' asset.')
    a=matches[0];digest=a.get('digest') or '';url=a.get('browser_download_url','')
    if not re.fullmatch(r'sha256:[0-9a-fA-F]{64}',digest):raise ValueError('Release has no valid SHA-256 digest.')
    if url!=f'https://github.com/{repo}/releases/download/{tag}/{name}':raise ValueError('Asset URL does not match configured repository and tag.')
    if not 0<int(a.get('size',0))<=max_size:raise ValueError('Invalid release asset size.')
    return url,digest[7:].lower(),int(a['size'])

def get_asset(release,repo,tag,name,limit):
    url,digest,size=checked_asset(release,repo,tag,name,limit)
    data=read_url(url,limit,15)
    if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest:raise ValueError('Release asset integrity verification failed.')
    return data

def verify_signed_manifest(release,repo,tag,installer_digest,installer_size):
    pin=APP/'release-public-key.pem'
    if not pin.exists():raise ValueError('Updates require an independently trusted pinned release key. Use a verified manual installation until one is available.')
    if not pin.is_file() or pin.is_symlink() or not 0<pin.stat().st_size<=16384:raise ValueError('Invalid pinned release key')
    if not shutil.which('openssl'):raise ValueError('OpenSSL required for pinned signature verification')
    manifest=get_asset(release,repo,tag,MANIFEST,65536)
    signature=get_asset(release,repo,tag,SIGNATURE,16384)
    with tempfile.TemporaryDirectory(dir=APP,prefix='.manifest-') as td:
        m=Path(td)/'manifest';sig=Path(td)/'signature';m.write_bytes(manifest);sig.write_bytes(signature)
        proc=subprocess.run(['openssl','dgst','-sha256','-verify',str(pin),'-signature',str(sig),str(m)],capture_output=True,timeout=10)
        if proc.returncode:raise ValueError('Release manifest signature rejected')
    d=json.loads(manifest)
    if not isinstance(d,dict) or d.get('schema')!=1 or d.get('repo')!=repo or d.get('tag')!=tag:raise ValueError('Manifest identity mismatch')
    commit=d.get('commit')
    if not isinstance(commit,str) or not re.fullmatch(r'[0-9a-f]{40}',commit) or commit!=release.get('target_commitish'):raise ValueError('Manifest commit mismatch')
    if set(d.get('payload_members',[]))!=PAYLOAD_MEMBERS or len(d['payload_members'])!=len(PAYLOAD_MEMBERS):raise ValueError('Manifest payload inventory mismatch')
    assets=d.get('assets',{})
    if not isinstance(assets,dict) or assets.get(ASSET)!={'sha256':installer_digest,'size':installer_size}:raise ValueError('Manifest installer mismatch')
    # The actual release asset convention includes the leading v.
    source='terminal-cinema-v'+tag.removeprefix('v')+'-source.tar.gz'
    _,source_digest,source_size=checked_asset(release,repo,tag,source,16*1024*1024)
    if assets.get(source)!={'sha256':source_digest,'size':source_size}:raise ValueError('Manifest source mismatch')
    return True

def pin_release_key(source):
    key=Path(source).expanduser()
    if not key.is_file() or not 0<key.stat().st_size<=16384:raise ValueError('Invalid release public key file')
    data=key.read_bytes()
    if b'PRIVATE KEY' in data or b'BEGIN PUBLIC KEY' not in data:raise ValueError('Only a public key may be pinned')
    if not shutil.which('openssl'):raise ValueError('OpenSSL required to pin release key')
    APP.mkdir(parents=True,exist_ok=True)
    with config_lock():
        fd,name=tempfile.mkstemp(dir=APP,prefix='.public-key-')
        try:
            with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
            result=subprocess.run(['openssl','pkey','-pubin','-in',name,'-noout'],capture_output=True,timeout=10)
            if result.returncode:raise ValueError('Invalid PEM public key')
            os.replace(name,APP/'release-public-key.pem');sync_dir(APP)
        finally:
            if os.path.exists(name):os.unlink(name)
    print('Pinned release public key. Future updates require its signed manifest.')


def choose(release,repo,current):
    if release.get('draft') or release.get('prerelease'): return None
    tag=release['tag_name']
    if version(tag)<=version(current): return None
    url,digest,size=checked_asset(release,repo,tag,ASSET,MAX)
    return tag,url,digest,size

def launcher(legacy=False):
    location='update.py' if legacy else 'current/update.py'
    return f'#!{PREFIX}/bin/bash\nexec "{PREFIX}/bin/python" "$HOME/.local/share/youtube-v4/{location}" "$@"\n'

def restore_launcher(legacy=False):
    fd,name=tempfile.mkstemp(dir=LAUNCH.parent,prefix='.youtube-launch-')
    try:
        with os.fdopen(fd,'w') as f: f.write(launcher(legacy))
        os.chmod(name,0o755);os.replace(name,LAUNCH)
    finally:
        if os.path.exists(name):os.unlink(name)

def check(force=False):
    c=load();repo=c.get('repo')
    if not repo:
        if force: print('No repository configured. Use YouTube --update-repo OWNER/REPO when ready.')
        return
    if not force and rollback_target() is not None:return
    if not force and (not c.get('enabled') or (time.time()-c.get('checked',0)<3600 or time.time()-c.get('attempted',0)<60)):return
    validate_repo(repo)
    with open(APP/'updater.lock','a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        c=load()
        if not force and rollback_target() is not None:return
        if c.get('repo')!=repo or (not force and (not c.get('enabled') or (time.time()-c.get('checked',0)<3600 or time.time()-c.get('attempted',0)<60))):return
        c['attempted']=time.time();save(c)
        current=installed()
        release=json.loads(read_url(f'https://api.github.com/repos/{repo}/releases/latest',2*1024*1024,5))
        asset=choose(release,repo,current)
        if not asset:
            c['checked']=time.time();save(c)
            if force:print(f'YouTube {current} is up to date.')
            return
        tag,url,digest,size=asset
        if not verify_signed_manifest(release,repo,tag,digest,size):
            raise ValueError('Release signature verification is mandatory.')
        print('Verified independently pinned release signature.',flush=True)
        print(f'YouTube: downloading {tag} from {repo}...',flush=True)
        data=read_url(url,MAX,15)
        if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest: raise ValueError('Update integrity verification failed.')
        with tempfile.TemporaryDirectory(dir=APP,prefix='.release-') as d:
            f=Path(d)/ASSET;f.write_bytes(data)
            subprocess.run(['bash','-n',str(f)],check=True)
            subprocess.run(['bash',str(f)],check=True)
            if version(installed())!=version(tag):raise ValueError('Installer did not report the release version.')
        c['checked']=time.time();save(c)
        print(f'YouTube {tag} installed.',flush=True)

def rollback():
    # Never change the updater executable when rolling back player code.
    # The marker also blocks automatic updates until an explicit --update.
    with config_lock():
        with (APP/'install.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            controller=controller_root();active=active_root()
            if controller==APP.resolve() or active==APP.resolve():raise ValueError('No previous versioned player available')
            previous=(active/'previous-generation.txt').read_text().strip()
            if previous=='none':raise ValueError('No previous installation to roll back to')
            target=APP.resolve() if previous=='legacy' else (APP/previous).resolve()
            releases=(APP/'releases').resolve()
            if target!=APP.resolve() and target.parent!=releases:raise ValueError('Invalid rollback player location')
            if not all((target/f).is_file() for f in ('app.py','prerender_v59.py','prerender-v57')):raise ValueError('Previous player unavailable or outside retention')
            fd,name=tempfile.mkstemp(dir=APP,prefix='.rollback-player-')
            try:
                with os.fdopen(fd,'w') as f:
                    json.dump({'controller':str(controller.relative_to(APP.resolve())),'target':'legacy' if target==APP.resolve() else str(target.relative_to(APP.resolve()))},f)
                    f.flush();os.fsync(f.fileno())
                os.replace(name,APP/HOLD_NAME);sync_dir(APP)
            finally:
                if os.path.exists(name):os.unlink(name)
        print('Rolled back player to Terminal Cinema',installed(),'; automatic updates held. Run YouTube --update to explicitly upgrade.')

def main():
    args=sys.argv[1:]
    try:
        if args==['--rollback']:rollback();return
        if args and args[0]=='--pin-release-key':
            if len(args)!=2:raise ValueError('Usage: YouTube --pin-release-key PUBLIC_KEY.pem')
            pin_release_key(args[1]);return
        if args and args[0]=='--update-repo':
            if len(args)!=2:raise ValueError('Usage: YouTube --update-repo OWNER/REPO')
            repo=validate_repo(args[1])
            with config_lock():save({'repo':repo,'enabled':True,'checked':0})
            print(f'Automatic updates enabled from {repo}. Only use a repository you trust to run code.');return
        if args==['--updates-off']:
            with config_lock():
                c=load();c['enabled']=False;save(c)
            print('Automatic checks disabled.');return
        if args==['--updates-on']:
            with config_lock():
                c=load()
                if not c.get('repo'):raise ValueError('Configure a trusted repository first.')
                c['enabled']=True;c['checked']=0;c['attempted']=0;save(c)
            print('Automatic checks enabled.');return
        if args==['--update-status']:
            c=load();print('Installed:',installed());print('Repository:',c.get('repo','not configured'));print('Automatic:', 'on' if c.get('enabled') else 'off');print('Release signature:', 'pinned / required' if (APP/'release-public-key.pem').exists() else 'not pinned / updates blocked');print('Rollback hold:', 'active' if rollback_target() is not None else 'off');return
        if args==['--update']:
            check(True);return
        if not args or not args[0].startswith('--'):
            check()
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
        print('YouTube updater:',e,file=sys.stderr)
        if args and args[0] in ('--update','--update-repo','--updates-on','--updates-off','--update-status','--rollback','--pin-release-key'):return 1
    try:code=active_root()
    except (OSError,ValueError) as e:
        print('YouTube:',e,file=sys.stderr);return 1
    if not (code/'app.py').is_file():code=Path(__file__).resolve().parent
    os.execv(sys.executable,[sys.executable,str(code/'app.py'),*args])
if __name__=='__main__':sys.exit(main())
