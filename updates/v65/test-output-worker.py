"""Real PTY and deterministic output state contracts for the V6.5 worker."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys, tempfile, os, tty, pty, select, threading, time, struct, zlib, re, random, subprocess, json
sys.path.insert(0,str(Path(__file__).resolve().parent/'src'))
import prerender_v59 as r
# Exercise real production worker selection when a failed write corrupts its base.
records=[[(0,1),(0,1),(0,1)]]*10
calls=[];enter=threading.Event();release=threading.Event()
def paint(i,slot):
    calls.append((i,slot))
    if i==0:enter.set();assert release.wait(2)
    return i!=0
w=r.FrameOutput(records,paint)
w.submit(0);assert enter.wait(1)
for i in range(1,9):w.submit(i)
release.set();w.close(drain=True)
assert calls==[(0,0),(8,0)],calls
assert w.coalesced==7 and w.last_completed==8 and w.max_pending==1
print('PASS bounded queue, stale offers coalesced, failed base forces full recovery',flush=True)
# Exact playback through production worker with actual native frame cache and PTY.
with tempfile.TemporaryDirectory() as t:
    d=Path(t);rng=random.Random(6502);width,height,fps=112,62,24
    n=72;cache=d/'cache.bin'
    subprocess.run([str(Path(r.__file__).parent/'prerender-v57'),str(width),str(height),'1','1','4',str(cache)],input=b''.join(rng.randbytes(width*height*3) for _ in range(n)),check=True)
    item=dict(index=r.index_frames(cache),cache=cache,duration=n/fps,height=1080,audio=False,offset=0,w=width,h=height,sw=width,sh=height,step=4)
    for case in ('healthy','stall','quit'):
        master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
        stop=threading.Event();started=time.monotonic();drained=[0];tick_times=[];quit_at=[None]
        def drain():
            while not stop.is_set():
                elapsed=time.monotonic()-started
                if case in ('stall','quit') and .5<=elapsed<1.15:
                    stop.wait(.005);continue
                if not select.select([master],[],[],.02)[0]:continue
                try:drained[0]+=len(os.read(master,32768))
                except (BlockingIOError,OSError):pass
        thread=threading.Thread(target=drain);thread.start()
        def key(_):
            now=time.monotonic();tick_times.append(now)
            if case=='quit' and now-started>=.65:
                quit_at[0]=now;return 'q'
        p=SimpleNamespace(fps=fps,cols=width+2,rows=height//2+2,sync=False,tune=lambda *a:None,async_output=True)
        try:
            stats=d/(case+'.stats');rc=r.playback({'size':lambda:(p.cols,p.rows),'event_key':key},p,item,slave,[100,False],stats)
            elapsed=time.monotonic()-started;line=stats.read_text();gap=max((b-a for a,b in zip(tick_times,tick_times[1:])),default=0.)
            parsed={k:float(v) for k,v in re.findall(r'(\w+)=([\d.]+)',line)}
            if case=='quit':
                assert rc==3 and quit_at[0] and time.monotonic()-quit_at[0]<.3,(rc,elapsed,line)
            else:
                assert rc==0 and parsed['last_completed']==n-1,(rc,line)
                if case=='healthy':assert parsed['written']>=23 and parsed['incomplete']==0,line
                else:assert parsed['coalesced']>0 and gap<.15,(gap,line)
            print(json.dumps(dict(case=case,rc=rc,elapsed=elapsed,max_input_gap=gap,drained=drained[0],stats=line.strip())),flush=True)
            assert not any(th.name=='terminal-output' for th in threading.enumerate())
        finally:
            stop.set();thread.join(2);os.close(master);os.close(slave)
print('PASS real PTY worker playback, backpressure and responsive cancellation',flush=True)
