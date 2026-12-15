from pathlib import Path
import sys, tempfile, os, subprocess, shutil, hashlib, importlib.util
from unittest.mock import patch
root=Path(__file__).resolve().parent
src=root/'src'; spec=importlib.util.spec_from_file_location('activate',src/'activate.py');act=importlib.util.module_from_spec(spec);spec.loader.exec_module(act)
with tempfile.TemporaryDirectory(prefix='v65-activate-') as t:
    d=Path(t);home=d/'home';app=home/'.local/share/youtube-v4';app.mkdir(parents=True);prefix=d/'prefix';bindir=prefix/'bin';bindir.mkdir(parents=True)
    for name,path in [('bash',shutil.which('bash')),('python',sys.executable)]: (bindir/name).symlink_to(path)
    for f in ('app.py','update.py','prerender_v59.py','buffer-input.conf'):
        shutil.copyfile(root/'evidence/release/trees/v6.3'/f,app/f)
    shutil.copyfile(src/'prerender-v57',app/'prerender-v57')
    legacy=f'#!{prefix}/bin/bash\nexec "{prefix}/bin/python" "$HOME/.local/share/youtube-v4/update.py" "$@"\n'
    launcher=bindir/'YouTube';launcher.write_text(legacy);launcher.chmod(0o755)
    state=app/'library.json';state.write_text('{"favorites":[{"id":"fixture"}],"history":[],"searches":[]}')
    profile=app/'benchmark-hd-v63.json';profile.write_text('{"schema":2,"columns":112,"w":92,"h":52,"fps":24,"writes":24,"prep_fps":73,"load":0.09,"stable":true}')
    font=home/'.termux/font.ttf';font.parent.mkdir();font.write_bytes(b'original font')
    sentinels={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (state,profile,font,app/'app.py',app/'update.py')}
    env=dict(os.environ,HOME=str(home),PREFIX=str(prefix),PATH=str(bindir)+':'+os.environ['PATH'])
    def cmd(*args):return subprocess.run([str(launcher),*args],env=env,capture_output=True,text=True,check=True).stdout
    assert '6.3' in cmd('--update-status')
    original_replace=os.replace
    def interrupted(a,b):
        if Path(b)==launcher:raise RuntimeError('simulated interrupted activation before launcher swap')
        return original_replace(a,b)
    try:
        with patch.object(act.os,'replace',side_effect=interrupted):act.install(src,app,prefix)
    except RuntimeError:pass
    else:raise AssertionError('interruption not injected')
    assert '6.3' in cmd('--update-status')
    print('PASS legacy launcher survives interruption before switch')
    g1=act.install(src,app,prefix);assert '6.5' in cmd('--update-status');assert (app/'current').resolve()==g1
    print('PASS versioned installation activated without replacing legacy files')
    g2=act.install(src,app,prefix);assert (app/'current').resolve()==g2
    assert '6.5' in cmd('--rollback') and (app/'current').resolve()==g1
    print('PASS atomic rollback to previous complete generation')
    assert '6.3' in cmd('--rollback');assert '6.3' in cmd('--update-status')
    print('PASS rollback to V6.3 legacy launcher')
    for p,digest in sentinels.items():assert hashlib.sha256(p.read_bytes()).hexdigest()==digest,p
    print('PASS user library, V6.3 profile, font and prior application unchanged')
    # Simulate corrupt update configuration in a modern generation.
    g3=act.install(src,app,prefix);(app/'updater.json').write_text('[]')
    error=subprocess.run([str(launcher),'--update-status'],env=env,capture_output=True,text=True)
    assert error.returncode==1 and 'Reset it with --update-repo' in error.stderr and 'Traceback' not in error.stderr
    assert 'Automatic updates enabled' in cmd('--update-repo','J2Cplus/terminal-cinema')
    assert 'Installed: 6.5' in cmd('--update-status')
    print('PASS malformed updater configuration repair')
