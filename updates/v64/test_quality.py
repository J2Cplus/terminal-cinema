"""Quality exploration policy, state isolation, and audio EOF regression checks."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json,subprocess,sys,tempfile
root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import prerender_v59 as r
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)
    profile=dict(schema=2,columns=112,w=92,h=52,fps=24,writes=24.,prep_fps=73.,load=.09,stable=True)
    (p/'benchmark-hd-v63.json').write_text(json.dumps(profile))
    old=p/'adaptive-hd-v63.json';old.write_text('{"columns":98}')
    assert r.profile_columns(p)==128
    r.save_profile(p,128,[(13.5,.03),(17.4,.04),(12.8,.03)])
    assert r.profile_columns(p)==128
    r.save_profile(p,128,[(24,.09),(24,.1),(24,.08)])
    assert r.profile_columns(p)==144
    r.save_profile(p,144,[(24,.06),(24,.06)])
    assert r.profile_columns(p)==144
    r.save_profile(p,144,[(8,.97)])
    assert r.profile_columns(p)<=112
    assert json.loads(old.read_text())['columns']==98
    assert json.loads((p/'benchmark-hd-v63.json').read_text())==profile
    (p/'adaptive-hd-v64.json').write_text('{"columns":999999}')
    assert r.profile_columns(p)==320
    (p/'adaptive-hd-v64.json').write_text('{"columns":"invalid"}')
    assert r.profile_columns(p)==128
    print('QUALITY_POLICY: initial 128 vs V6.3 learned 98, clock-limited detail held, healthy 144, overload backoff, rollback state preserved.')
# The process-exit race is tested independently of real mpv, which also runs
# in the release gate. A disconnected live process must not be ignored.
class Socket:
    def sendall(self,_):raise BrokenPipeError()
class Process:
    def __init__(self,exited):self.exited=exited
    def wait(self,timeout):
        if not self.exited:raise subprocess.TimeoutExpired('mpv',timeout)
        return 0
def audio(exited):
    a=r.Audio.__new__(r.Audio);a.sock=Socket();a.proc=Process(exited);a.next_clock_query=0.;a.pos=5.
    return a
assert audio(True).poll()==5.
try:audio(False).poll()
except ValueError as e:assert 'running' in str(e)
else:raise AssertionError('live disconnected audio was ignored')
print('Audio IPC shutdown-race tests passed.')
