"""Measure the released renderer with repeatable content and PTY throughput limits."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json, math, os, pty, random, re, resource, select, statistics, subprocess, sys, tempfile, threading, time, tty

root, baseline = map(Path, sys.argv[1:3])
cols = int(sys.argv[3])
sys.path.insert(0,str(root))
import prerender_v59 as r

w,h,_,_=r.geometry(cols+2,math.ceil(cols*9/32)+2,16/9)
rng=random.Random(62000+cols)
DURATION=1.5
results=[]
def percentile(a,p):
    if not a:return None
    a=sorted(a);return round(a[min(len(a)-1,math.ceil(len(a)*p)-1)],3)

def make_frames(scene,fps):
    # Stable colored texture with a moving object, scrolling texture, or
    # independent RGB noise (worst case for compression/delta coding).
    bg=bytes(v for y in range(h) for x in range(w) for v in (x*5%256,y*7%256,(x//10+y//8)*17%256))
    output=[]
    for i in range(round(DURATION*fps)):
        if scene=='noise':raw=rng.randbytes(w*h*3)
        elif scene=='sparse':
            buf=bytearray(bg)
            x=(i*3)%max(1,w-12);y=(i*2)%max(1,h-8)
            for row in range(y,min(y+8,h)):
                k=(row*w+x)*3;buf[k:k+12*3]=bytes((240,38,90))*12
            raw=bytes(buf)
        else:
            shift=(i*3%w)*3
            raw=b''.join(bg[y*w*3+shift:(y+1)*w*3]+bg[y*w*3:y*w*3+shift] for y in range(h))
        output.append(raw)
    return b''.join(output),len(output)

def encode(bin,raw,dest,step):
    wall=time.monotonic()
    cpu=resource.getrusage(resource.RUSAGE_CHILDREN)
    subprocess.run([str(bin),str(w),str(h),'2','2',str(step),str(dest)],input=raw,check=True,timeout=60)
    end=resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(wall_s=round(time.monotonic()-wall,4),cpu_s=round(end.ru_utime+end.ru_stime-cpu.ru_utime-cpu.ru_stime,4),cache_bytes=dest.stat().st_size,child_peak_rss_kib=end.ru_maxrss)

def playback(dest, fps, n, limit, mode='normal'):
    master,slave=pty.openpty()
    tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
    stop=threading.Event()
    consumed=[0];complete=[];failed=[];durations=[];start=time.monotonic()
    def drain():
        allowance=0.;last=time.monotonic()
        while not stop.is_set():
            now=time.monotonic()
            if limit:
                allowance=min(limit*.035,allowance+(now-last)*limit);last=now
                if allowance<512:time.sleep(.002);continue
                size=min(32768,int(allowance))
            else:size=32768
            if not select.select([master],[],[],.005)[0]:continue
            try:b=os.read(master,size)
            except (BlockingIOError,OSError):continue
            consumed[0]+=len(b)
            if limit:allowance-=len(b)
    worker=threading.Thread(target=drain,daemon=True);worker.start()
    original=r.draw
    def measured(fd,data,timeout=.35):
        before=time.monotonic();ok=original(fd,data,timeout);after=time.monotonic()
        # Exclude the tiny initial erase; track real nonempty frame writes.
        if len(data)>20:
            durations.append((after-before)*1000)
            (complete if ok else failed).append(after-start)
        return ok
    keys=set()
    def event(_):
        age=time.monotonic()-start
        if mode=='pause':
            if age>=.3 and 'pause' not in keys:keys.add('pause');return ' '
            if age>=.65 and 'resume' not in keys:keys.add('resume');return ' '
            if age>=.8 and 'mute' not in keys:keys.add('mute');return 'm'
            if age>=.9 and 'volume' not in keys:keys.add('volume');return '9'
        elif mode=='quit' and age>=.3:return 'q'
        return None
    pipe=SimpleNamespace(fps=fps,cols=w+2,rows=h//2+2,sync=False,tune=lambda *a:None)
    item=dict(index=r.index_frames(dest),cache=dest,duration=n/fps,height=1080,audio=False,offset=0.,w=w,h=h,sw=w,sh=h,step=4)
    stats=dest.with_suffix('.log');stats.unlink(missing_ok=True)
    setting=[100,False]
    try:
        with patch.object(r,'draw',measured):
            rc=r.playback({'size':lambda:(pipe.cols,pipe.rows),'event_key':event},pipe,item,slave,setting,stats)
        wall=time.monotonic()-start
        assert rc==(3 if mode=='quit' else 0),(rc,mode)
        assert wall<5.5,wall
        if mode=='pause':
            assert keys=={'pause','resume','mute','volume'} and setting==[95,True],(keys,setting)
            assert wall>=n/fps+.25
        line=stats.read_text().strip()
        def val(key):
            m=re.search(r'(?:^| \| )'+key+r'=([0-9.]+)',line)
            return float(m.group(1)) if m else None
        intervals=[1000*(b-a) for a,b in zip(complete,complete[1:])]
        if not limit and mode=='normal':assert not failed,(cols,fps,line)
        return dict(limit_mbps=limit/1e6 if limit else None,mode=mode,wall_s=round(wall,3),
                    offered_fps=val('offered'),reported_fps=val('written'),incomplete=val('incomplete'),
                    successful_nonempty_writes=len(complete),failed_nonempty_writes=len(failed),
                    writer_pct=val('writer'),drained_bytes=consumed[0],full=val('full'),delta=val('delta'),bridge=val('bridge'),
                    p95_write_ms=percentile(durations,.95),p95_gap_ms=percentile(intervals,.95),max_gap_ms=round(max(intervals),3) if intervals else None)
    finally:
        stop.set();worker.join(1);os.close(master);os.close(slave)

with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    for scene in ('sparse','scroll','noise'):
        for fps in (24,30):
            raw,n=make_frames(scene,fps);before=folder/'baseline.bin';after=folder/'release.bin'
            enc_old=encode(baseline,raw,before,4);enc_new=encode(root/'prerender-v57',raw,after,4)
            for limit in (0,2000000,5000000):
                result=dict(columns=cols,width=w,height=h,scene=scene,target_fps=fps,frames=n,baseline=enc_old,release=enc_new)
                result.update(playback(after,fps,n,limit))
                results.append(result);print('MATRIX '+json.dumps(result,sort_keys=True),flush=True)
            if scene=='sparse' and fps==24:
                for mode in ('pause','quit'):
                    result=dict(columns=cols,scene=scene,target_fps=fps)
                    result.update(playback(after,fps,n,0,mode));print('CONTROL '+json.dumps(result,sort_keys=True),flush=True)
            before.unlink();after.unlink()
Path(sys.argv[4]).write_text(json.dumps(results,indent=2))
print('MATRIX COMPLETE',cols,len(results),flush=True)
