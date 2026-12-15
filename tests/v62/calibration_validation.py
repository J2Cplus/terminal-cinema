"""Check the actual calibration logic against more demanding playback workloads."""
from pathlib import Path
from types import SimpleNamespace
import ast, json, math, os, pty, random, re, select, subprocess, sys, tempfile, threading, time, tty
root=Path(sys.argv[1]).resolve();limit=int(sys.argv[2])*1000000
sys.path.insert(0,str(root))
import prerender_v59 as r
# Reuse the identical PTY playback measurement harness from matrix.py.
tree=ast.parse(Path('tests/v62/matrix.py').read_text())
tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('percentile','make_frames','encode','playback')]
import resource
from unittest.mock import patch
scope=dict(globals());scope.update(rng=random.Random(62201),DURATION=1.5)
exec(compile(tree,'matrix-harness','exec'),scope)
def test_calibration(path,idx,fps):
    master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
    stop=threading.Event();count=[0]
    def drain():
        allowance=0.;last=time.monotonic()
        while not stop.is_set():
            now=time.monotonic();allowance=min(limit*.035,allowance+(now-last)*limit);last=now
            if allowance<512:time.sleep(.002);continue
            if not select.select([master],[],[],.005)[0]:continue
            try:data=os.read(master,min(32768,int(allowance)))
            except (BlockingIOError,OSError):continue
            allowance-=len(data);count[0]+=len(data)
    worker=threading.Thread(target=drain,daemon=True);worker.start()
    try:
        start=time.monotonic();writes,load,ratio=r.measure_draw({'event_key':lambda _:None},slave,path,idx,fps)
        return dict(writes=writes,load=load,ratio=ratio,wall_s=round(time.monotonic()-start,3),drained_bytes=count[0])
    finally:
        stop.set();worker.join(1);os.close(master);os.close(slave)
trials=[]
with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp);src=d/'calibration.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=1.4,noise=alls=8:allf=t+u','-an','-threads','2','-c:v','libx264','-preset','ultrafast',str(src)],check=True,timeout=45)
    for goal in (112,144,192,240,288,320):
        cols,rows=goal+2,math.ceil(goal*9/32)+2
        path,idx,w,h,prep=r.prepare_benchmark_frames(src,root/'prerender-v57',d,cols,rows)
        for fps in (30,24,20,15,12):
            if prep<fps*.90 and fps!=12:continue
            m=test_calibration(path,idx,fps)
            stable=m['ratio']>=.92 and m['writes']>=fps*.90 and m['load']<=.72 and prep>=fps*1.25
            row=dict(columns=goal,fps=fps,w=w,h=h,prep_fps=prep,stable=stable,**m)
            trials.append(row);print('CALIBRATION '+json.dumps(row),flush=True)
            if stable:break
        path.unlink(missing_ok=True)
    chosen=r.choose_candidate(trials)
    if not chosen['stable']:
        possible=[t for t in trials if t['fps']<=24 and t['writes']>=t['fps']*.75]
        if possible:chosen=r.choose_candidate(possible)
        else:chosen=dict(chosen);chosen['fps']=12
    print('CHOSEN '+json.dumps(chosen),flush=True)
    scope.update(cols=chosen['columns'],w=chosen['w'],h=chosen['h'])
    checks=[]
    for scene in ('sparse','scroll','noise'):
        raw,n=scope['make_frames'](scene,chosen['fps'])
        dest=d/'validation.bin'
        enc=scope['encode'](root/'prerender-v57',raw,dest,4)
        m=scope['playback'](dest,chosen['fps'],n,limit)
        result=dict(scene=scene,target_fps=chosen['fps'],columns=chosen['columns'],stable_calibration=chosen['stable'],**m)
        checks.append(result);print('PROFILE_VALIDATION '+json.dumps(result),flush=True)
    Path(sys.argv[3]).write_text(json.dumps(dict(terminal_MB_s=limit/1e6,trials=trials,chosen=chosen,validation=checks),indent=2))
print('CALIBRATION VALIDATION COMPLETE',flush=True)
