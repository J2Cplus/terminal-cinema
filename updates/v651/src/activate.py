#!/usr/bin/env python3
"""Install a complete, immutable generation then switch one symlink atomically."""
import fcntl, os, re, shutil, sys, tempfile
from pathlib import Path
FILES=('app.py','update.py','prerender_v59.py','encoder.c','prerender-v57','buffer-input.conf','verify_v6.py','activate.py')
def sync_dir(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)
def durable_file(path,data,mode=0o600):
    with path.open('xb') as f:
        f.write(data);f.flush();os.fchmod(f.fileno(),mode);os.fsync(f.fileno())
def prune_generations(app,active,retain=4):
    """Keep the active release and its most recent rollback ancestors.

    Never remove a code generation while a playback session is running. Only
    complete generations created by this installer are eligible; leave unknown
    directories and all legacy/user files alone.
    """
    releases=(app/'releases').resolve();active=active.resolve()
    with (app/'session.lock').open('a') as session:
        try:fcntl.flock(session,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return False
        keep=set();cursor=active
        for _ in range(retain):
            if cursor.parent!=releases or not cursor.is_dir() or cursor in keep:break
            keep.add(cursor)
            try:prev=(cursor/'previous-generation.txt').read_text().strip()
            except OSError:break
            if prev in ('none','legacy'):break
            cursor=(app/prev).resolve()
        for d in releases.iterdir():
            if d.is_symlink() or not d.is_dir() or d.resolve() in keep:continue
            if not re.fullmatch(r'v[0-9]+\.[0-9]+(?:\.[0-9]+)?-[a-z0-9_]{6,}',d.name):continue
            if not all((d/f).is_file() and not (d/f).is_symlink() for f in (*FILES,'previous-generation.txt')):continue
            shutil.rmtree(d)
        sync_dir(releases);return True

def install(stage,app,prefix):
    app.mkdir(mode=0o700,parents=True,exist_ok=True)
    releases=app/'releases';releases.mkdir(mode=0o700,exist_ok=True)
    bin_dir=prefix/'bin';bin_dir.mkdir(parents=True,exist_ok=True)
    launcher=bin_dir/'YouTube'
    with (app/'install.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        previous='none'
        try:modern='current/update.py' in launcher.read_text()
        except OSError:modern=False
        if modern:
            prev=(app/'current').resolve()
            if prev.parent!=releases.resolve() or not (prev/'app.py').is_file():raise ValueError('Active installation pointer invalid')
            previous=str(prev.relative_to(app.resolve()))
        elif (app/'app.py').is_file():previous='legacy'
        generation=Path(tempfile.mkdtemp(prefix='v6.5.1-',dir=releases))
        try:
            for f in FILES:
                source=stage/f
                if not source.is_file() or source.is_symlink():raise ValueError('Missing or invalid staged file '+f)
                durable_file(generation/f,source.read_bytes(),0o700 if f=='prerender-v57' else 0o600)
            durable_file(generation/'previous-generation.txt',(previous+'\n').encode())
            sync_dir(generation);sync_dir(releases)
        except BaseException:
            shutil.rmtree(generation);raise
        # Both the old and new launchers are usable across interruption: a legacy
        # launcher still uses the untouched legacy tree until its final replace.
        with tempfile.TemporaryDirectory(prefix='.activate-',dir=app) as tmp:
            link=Path(tmp)/'current';link.symlink_to(generation.relative_to(app))
            os.replace(link,app/'current');sync_dir(app)
        # Stage launcher in the same directory for atomic replacement.
        fd,name=tempfile.mkstemp(prefix='.youtube-',dir=bin_dir)
        try:
            with os.fdopen(fd,'w') as out:
                out.write(f'#!{prefix}/bin/bash\nexec "{prefix}/bin/python" "$HOME/.local/share/youtube-v4/current/update.py" "$@"\n')
                out.flush();os.fchmod(out.fileno(),0o755);os.fsync(out.fileno())
            os.replace(name,launcher);sync_dir(bin_dir)
        finally:
            if os.path.exists(name):os.unlink(name)
        with tempfile.TemporaryDirectory(prefix='.alias-',dir=bin_dir) as tmp:
            link=Path(tmp)/'youtube';link.symlink_to('YouTube');os.replace(link,bin_dir/'youtube')
        sync_dir(bin_dir)
        # Cleanup failure must not invalidate a fully activated generation.
        try:prune_generations(app,generation)
        except OSError as e:print('Generation cleanup deferred:',e,file=sys.stderr)
        return generation
if __name__=='__main__':
    print('Activated generation:',install(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3])))
