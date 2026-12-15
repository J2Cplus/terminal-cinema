"""Reproduce sparse audio-clock samples and check adaptive quality decisions."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util,sys,time,tempfile,zlib,struct,re
base,root=map(Path,sys.argv[1:3])
def load(name,folder):
    spec=importlib.util.spec_from_file_location(name,folder/'prerender_v59.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
old,new=load('old',base),load('new',root)
assert new.runtime_level(1,[(13.5,.03),(17.4,.04),(12.8,.03)])==0
assert new.next_columns(98,[(13.5,.03),(17.4,.04),(12.8,.03)])==98
assert new.runtime_level(1,[(12,.96)])==3
assert new.next_columns(320,[(0,1.)])<320
assert abs(new.audio_estimate(1,0,.25,False)-1.25)<1e-9
assert abs(new.audio_estimate(1,0,5,False)-1.35)<1e-9
assert new.audio_estimate(1,0,.4,True)==1
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp);cache=folder/'frames.bin'
    # Actual playback loop with a deterministic 250ms notification cadence.
    # No physical display is measured here.
    with cache.open('wb') as f:
        for i in range(72):
            for slot in range(3):
                b=zlib.compress(('frame %d'%i).encode());f.write(struct.pack('<I',len(b)));f.write(b)
    for module in (old,new):
        class Audio:
            def __init__(self):self.started=None;self.proc=SimpleNamespace(poll=self.done)
            def done(self):return 0 if self.started is not None and time.monotonic()-self.started>=3 else None
            def send(self,*args):
                if args==('set_property','pause',False):self.started=time.monotonic()
            def poll(self):
                return 0. if self.started is None else int((time.monotonic()-self.started)*4)/4.
            def close(self):pass
        item=dict(index=module.index_frames(cache),cache=cache,duration=3.,height=1080,audio=True,offset=0.,w=92,h=52,sw=92,sh=52,step=4,media=folder/'fake')
        pipe=SimpleNamespace(fps=24,cols=94,rows=28,sync=False,tune=lambda *a:None)
        stats=folder/(module.__name__+'.log')
        with patch.object(module,'ready_audio',return_value=Audio()),patch.object(module,'draw',return_value=True):
            assert module.playback({'size':lambda:(94,28),'event_key':lambda _:None},pipe,item,1,[100,False],stats)==0
        line=stats.read_text().strip()
        print(module.__name__,line,flush=True)
        rate=float(re.search(r'written=([0-9.]+)',line).group(1))
        if module is old:before=rate
        else:after=rate
    assert before<20 and after>=23,(before,after)
print('Sparse clock regression and low-writer-load quality preservation passed.')
