"""Stress the exact release payload. No network media, physical display or credentials needed."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import ast, json, os, pty, queue, random, re, select, shutil, statistics, struct, subprocess, sys, tempfile, threading, time, tty, zlib

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import prerender_v59 as r
encoder=root/'prerender-v57'
# Use only the independent ANSI interpreter from the earlier test, not its fixtures.
tree=ast.parse((Path(__file__).resolve().parent/'evidence/repo-source/updates/v62/test_frames.py').read_text())
tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('apply','expected','frames','encode')]
ns=dict(globals())
exec(compile(tree,'reference-terminal','exec'),ns)
apply,expected,frames,encode=(ns[n] for n in ('apply','expected','frames','encode'))
rng=random.Random(62011)
report={}
def log(name,data):
    report[name]=data
    print(name,json.dumps(data,sort_keys=True),flush=True)

with tempfile.TemporaryDirectory() as temp:
    d=Path(temp);checked=0;presentations=0;bridges=0;total_pixels=0;skips=0
    # Vary geometry, precision, sparse changes, checkerboards, scene cuts and noise.
    for w,h,step in [(40,22,1),(112,62,2),(144,80,4),(192,108,6),(240,134,8),(320,180,4)]:
        raw=[];base=bytes(rng.randrange(256) for _ in range(w*h*3))
        for i in range(20):
            if i in (0,8,9):buf=bytearray(rng.randbytes(w*h*3))
            elif i in (1,2,3):buf=bytearray(base)
            else:
                buf=bytearray(raw[-1])
                for _ in range(max(3,w*h//30)):
                    j=rng.randrange(w*h)*3;buf[j:j+3]=rng.randbytes(3)
            raw.append(bytes(buf))
        dest=d/'frames.bin';encode(encoder,dest,raw,w,h,step)
        rows=frames(dest,3);idx=r.index_frames(dest);reference=[expected(x,step) for x in raw];blank=[None]*(w*h)
        assert len(rows)==20 and len(idx)==20
        for i,rec in enumerate(rows):
            assert apply(blank,rec[0],w,h)==reference[i];checked+=1
            assert apply(reference[i-1] if i else blank,rec[1],w,h)==reference[i];checked+=1
            if rec[2] is not None:
                assert i>=2 and apply(reference[i-2],rec[2],w,h)==reference[i];checked+=1;bridges+=1
        # Random missed frames and invalidation after an interrupted write.
        for _ in range(8):
            screen=blank;last=-9;valid=False
            for i in range(len(rows)):
                if rng.random()<.32:skips+=1;continue
                slot=r.select_record(idx,i,last,valid)
                if rng.random()<.13:
                    screen=blank;valid=False;last=i;continue
                if not valid:assert slot==0
                screen=apply(screen,rows[i][slot],w,h);assert screen==reference[i]
                last=i;valid=True;presentations+=1
        total_pixels+=w*h*len(raw)
        # Reject truncation, broken header, invalid mandatory record.
        good=dest.read_bytes()
        for bad in (good[:-1],b'\x01\x00',b'\x00\x00\x00\x00',b'\xff\xff\xff\x7f'):
            dest.write_bytes(bad)
            try:r.index_frames(dest)
            except ValueError:pass
            else:raise AssertionError('malformed frame cache accepted')
    log('pixel_stress',dict(source_frames=120,color_samples=total_pixels,verified_records=checked,bridge_records=bridges,random_presentations=presentations,skipped_opportunities=skips,invalid_caches_rejected=24))

    # Real nonblocking pseudo-terminal backpressure; deliberately halt its consumer.
    master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
    stop=threading.Event();received=bytearray();gate=threading.Event();gate.set()
    def consume():
        while not stop.is_set():
            if not gate.wait(.02):continue
            if not select.select([master],[],[],.03)[0]:continue
            try:part=os.read(master,8192)
            except (BlockingIOError,OSError):continue
            if part:received.extend(part)
    worker=threading.Thread(target=consume,daemon=True);worker.start()
    try:
        payload=b'x'*300000
        t=time.monotonic();assert r.draw(slave,payload,1.5)
        while len(received)<len(payload) and time.monotonic()-t<2:time.sleep(.01)
        assert bytes(received)==payload
        gate.clear();time.sleep(.08)
        t=time.monotonic();assert not r.draw(slave,b'y'*1000000,.12)
        blocked=time.monotonic()-t;assert .08<=blocked<.6
        gate.set();time.sleep(.15)
        # A healthy next write succeeds after the reader resumes.
        assert r.draw(slave,b'\x18\x1b[0mRECOVERED',.5)
        time.sleep(.08);assert bytes(received).endswith(b'RECOVERED')
        log('pty_backpressure',dict(healthy_bytes=len(payload),timeout_seconds=round(blocked,3),recovered=True))
    finally:
        stop.set();gate.set();worker.join(1);os.close(master);os.close(slave)

    # Actual playback loop, real clock and real terminal FD. Simulated drain
    # stalls deliberately induce skipped frames; this is not a GPU/display test.
    w,h=112,62;fps=24;length=72
    raw=[rng.randbytes(w*h*3) for _ in range(length)]
    dest=d/'motion.bin';encode(encoder,dest,raw,w,h,4)
    item=dict(index=r.index_frames(dest),cache=dest,duration=length/fps,height=1080,audio=False,offset=0.,w=w,h=h,sw=w,sh=h,step=4)
    for stall in (False,True):
        master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
        stop=threading.Event();counts=[0];start=time.monotonic()
        def drain():
            while not stop.is_set():
                elapsed=time.monotonic()-start
                if stall and .7<elapsed<1.22:time.sleep(.01);continue
                if not select.select([master],[],[],.02)[0]:continue
                try:counts[0]+=len(os.read(master,32768))
                except (BlockingIOError,OSError):pass
        worker=threading.Thread(target=drain,daemon=True);worker.start()
        p=SimpleNamespace(fps=fps,cols=w+2,rows=h//2+2,sync=False,tune=lambda *a:None)
        stats=d/('stalled.log' if stall else 'healthy.log')
        try:
            rc=r.playback({'size':lambda:(p.cols,p.rows),'event_key':lambda _:None},p,item,slave,[100,False],stats)
            elapsed=time.monotonic()-start
            assert rc==0 and 2.8<=elapsed<=5.0
            line=stats.read_text();m=re.search(r'incomplete=(\d+)',line);assert m
            log('playback_stalled' if stall else 'playback_healthy',dict(seconds=round(elapsed,2),bytes_drained=counts[0],stats=line.strip()))
            if not stall:assert int(m.group(1))==0
            else:
                assert int(m.group(1))<=1,line
                assert float(re.search(r'written=([0-9.]+)',line).group(1))>=18.,line
        finally:
            stop.set();worker.join(1);os.close(master);os.close(slave)

    # Offline HD soak: verify actual segment download/remux/decode/cache pipeline,
    # backpressure on ready queue, and repeated cancellation/child cleanup.
    src=d/'soak.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=66','-f','lavfi','-i','sine=frequency=440:duration=66','-threads','2','-c:v','libx264','-preset','ultrafast','-g','60','-c:a','aac','-shortest',str(src)],check=True,timeout=180)
    for cols,rows,fps in [(144,50,24),(240,75,30)]:
        folder=d/f'pipeline-{cols}';folder.mkdir()
        p=r.Pipeline(folder,encoder,['-i',str(src)],['-map','0:v:0','-map','0:a:0'],cols,rows,fps,1080,4)
        p.start();start=time.monotonic();segments=total_frames=0;duration=0.;peak_ready=0;peak_cache=0;first=None
        try:
            while not p.done.is_set() or not p.ready.empty():
                assert time.monotonic()-start<180,'HD soak timed out'
                peak_ready=max(peak_ready,p.ready.qsize())
                peak_cache=max(peak_cache,sum(x.stat().st_size for x in folder.glob('frames-*.bin')))
                try:it=p.ready.get(timeout=.2)
                except queue.Empty:continue
                if first is None:first=time.monotonic()-start
                assert it['audio'] and it['height']==1080
                with it['cache'].open('rb') as f:
                    for pair in it['index']:
                        for off,n in pair:
                            if n:f.seek(off);zlib.decompress(f.read(n))
                total_frames+=len(it['index']);duration+=it['duration'];segments+=1
                it['cache'].unlink();it['media'].unlink()
            assert not p.error,p.error
            assert duration>=65 and segments>=10 and total_frames>=fps*64
            assert peak_ready<=r.MAX_READY
            log(f'hd_soak_{cols}',dict(media_seconds=round(duration,2),segments=segments,frames=total_frames,first_ready_seconds=round(first,2),wall_seconds=round(time.monotonic()-start,2),peak_ready=peak_ready,observed_cache_mib=round(peak_cache/1048576,2)))
        finally:p.close()
        assert all(child.poll() is not None for child in p.children)
        assert not p.worker.is_alive() and not p.monitor.is_alive()
    for i in range(4):
        folder=d/f'cancel-{i}';folder.mkdir()
        p=r.Pipeline(folder,encoder,['-i',str(src)],['-map','0:v:0','-map','0:a:0'],144,50,24,1080,4)
        p.start();time.sleep(.08+i*.10);p.close()
        assert all(child.poll() is not None for child in p.children)
        assert not p.worker.is_alive() and not p.monitor.is_alive()
    log('cancel_cleanup',dict(repeated_interruptions=4,orphan_workers=0))
Path(sys.argv[2]).write_text(json.dumps(report,indent=2)+'\n')
print('HEAVY STRESS TESTS PASSED',flush=True)
