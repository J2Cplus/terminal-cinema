from pathlib import Path
import json,sys,tempfile,os,pty,struct,fcntl,termios,zlib
sys.path.insert(0,str(Path(__file__).parent/'src'))
import prerender_v59 as r
from unittest.mock import patch
with tempfile.TemporaryDirectory() as d:
 p=Path(d);profile=dict(schema=2,columns=112,w=92,h=52,fps=24,writes=24.,prep_fps=73.,load=.09,stable=True)
 (p/'benchmark-hd-v65.json').write_text(json.dumps(profile));(p/'adaptive-hd-v63.json').write_text('{"columns":98}')
 assert r.profile_columns(p)==112
 r.save_profile(p,112,[(13.5,.03),(17.4,.04),(12.8,.03)],[False]*3);assert r.profile_columns(p)==112
 r.save_profile(p,112,[(24,.02)]*3,[False]*3);assert r.profile_columns(p)==112
 r.save_profile(p,112,[(24,.09)]*3,[True]*3);assert r.profile_columns(p)==128
 r.save_profile(p,128,[(12,.97)],[True]);assert r.profile_columns(p)<128
 assert r.runtime_level(3,[(8,.02)]*3)==3
 assert json.loads((p/'adaptive-hd-v63.json').read_text())['columns']==98
 print('PASS demand-gated resolution exploration, no low-FPS recovery, rollback profile untouched')
for ratio in (.45,.60):
 w,h,x,y=r.geometry(194,60,16/9,ratio)
 assert abs(w*2*ratio/h-16/9)<.05
 print('PASS geometry',ratio,w,h,w*2*ratio/h)
assert r.decode_record(zlib.compress(b'test'),2,2)==b'test'
for data in (zlib.compress(b'X'*10000),zlib.compress(b'a')+b'junk',zlib.compress(b'a')[:-2],b'not-zlib'):
 try:r.decode_record(data,2,2)
 except ValueError:pass
 else:raise AssertionError('corrupt/oversized record accepted')
print('PASS bounded and exact cache decompression')
