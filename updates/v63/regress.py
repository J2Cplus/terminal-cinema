"""Regression gates derived from the archived V6.2 performance audit."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import ast,json,math,os,pty,random,re,resource,select,subprocess,sys,tempfile,threading,time,tty

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import prerender_v59 as r

tree=ast.parse(Path('tests/v62/matrix.py').read_text())
tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('percentile','make_frames','encode','playback')]
scope=dict(globals());scope.update(rng=random.Random(63001),DURATION=1.5)
exec(compile(tree,'matrix-harness','exec'),scope)

def log(key,values):print(key,json.dumps(values,sort_keys=True),flush=True)

with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp)
    # Stress the exact V6.2 worst case: 320 columns, 2 MB/s, all frames
    # previously timed out. This is a recovery test, not a 30 FPS claim.
    scope.update(cols=320,w=320,h=180)
    raw,n=scope['make_frames']('noise',30)
    dest=d/'large.bin';scope['encode'](root/'prerender-v57',raw,dest,4)
    result=scope['playback'](dest,30,n,2000000)
    assert result['successful_nonempty_writes']>=2,result
    assert result['incomplete']==0,result
    log('bounded_frame_completion',result)

    # An entirely nonresponsive terminal must never report an invented frame.
    pipe=SimpleNamespace(fps=30,cols=322,rows=92,sync=False,tune=lambda *a:None)
    item=dict(index=r.index_frames(dest),cache=dest,duration=n/30,height=1080,audio=False,offset=0.,w=320,h=180,sw=320,sh=180,step=4)
    stats=d/'failure.log'
    with patch.object(r,'draw',return_value=False):
        try:r.playback({'size':lambda:(pipe.cols,pipe.rows),'event_key':lambda _:None},pipe,item,1,[100,False],stats)
        except ValueError as e:assert 'cannot finish frames' in str(e)
        else:raise AssertionError('nonresponsive terminal was not detected')
    line=stats.read_text()
    assert 'written=0.0' in line and 'incomplete=3' in line,line
    log('zero_frame_accuracy',dict(stats=line.strip(),failed_terminal_stopped=True))
    assert r.runtime_level(1,[(8,.98)])==3
    assert r.runtime_level(3,[(24,.2)])==3
    assert r.runtime_level(3,[(24,.2),(23,.3),(24,.2)])==2
    assert r.next_columns(320,[(0,1.)])<320

    # Reject the optimistic low-motion-only profile.
    with patch.object(r,'measure_draw',side_effect=[(30,.2,1.),(9,.92,.3)]):
        mixed=r.calibration_trial({},1,(None,[]),(None,[]),30,100)
    assert not mixed['stable'] and mixed['writes']==9 and mixed['load']==.92
    with patch.object(r,'measure_draw',side_effect=[(30,.2,1.),(29,.4,.97)]):
        assert r.calibration_trial({},1,(None,[]),(None,[]),30,100)['stable']
    log('calibration_gate',dict(optimistic_profile_rejected=True,valid_profile_accepted=True))
    # Exercise real high-motion calibration encoding and the actual terminal
    # measurement at two capacity limits, plus a contrasting validation clip.
    src=d/'cal.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=1.4,noise=alls=8:allf=t+u','-an','-threads','2','-c:v','libx264','-preset','ultrafast',str(src)],check=True,timeout=45)
    for limit in (2000000,5000000):
        trials=[]
        for goal in (80,112,144,192,240,320):
            cols,rows=goal+2,math.ceil(goal*9/32)+2
            normal,idx,w,h,prep=r.prepare_benchmark_frames(src,root/'prerender-v57',d,cols,rows)
            _,_,x,y=r.geometry(cols,rows,16/9)
            high,hidx,hprep=r.motion_benchmark(root/'prerender-v57',d,w,h,x,y)
            prep=min(prep,hprep)
            master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
            stop=threading.Event()
            def drain():
                allowance=0.;last=time.monotonic()
                while not stop.is_set():
                    now=time.monotonic();allowance=min(limit*.035,allowance+(now-last)*limit);last=now
                    if allowance<512:time.sleep(.002);continue
                    if not select.select([master],[],[],.005)[0]:continue
                    try:data=os.read(master,min(32768,int(allowance)))
                    except (BlockingIOError,OSError):continue
                    allowance-=len(data)
            worker=threading.Thread(target=drain,daemon=True);worker.start()
            try:
                for fps in (30,24,20,15,12):
                    m=r.calibration_trial({'event_key':lambda _:None},slave,(normal,idx),(high,hidx),fps,prep)
                    row=dict(columns=goal,fps=fps,w=w,h=h,prep_fps=prep,**m);trials.append(row);log('CALIBRATION_V63',dict(limit_MB_s=limit/1e6,**row))
                    if row['stable']:break
            finally:
                stop.set();worker.join(1);os.close(master);os.close(slave)
            normal.unlink();high.unlink()
        chosen=r.choose_candidate(trials)
        assert chosen['stable'],chosen
        scope.update(cols=chosen['columns'],w=chosen['w'],h=chosen['h'])
        for scene in ('scroll','noise'):
            raw,n=scope['make_frames'](scene,chosen['fps'])
            path=d/'validation.bin';scope['encode'](root/'prerender-v57',raw,path,4)
            result=scope['playback'](path,chosen['fps'],n,limit)
            log('PROFILE_V63',dict(limit_MB_s=limit/1e6,columns=chosen['columns'],target=chosen['fps'],scene=scene,**result))
            # Measured healthy targets must generalize to unseen high motion.
            assert result['reported_fps']>=chosen['fps']*.75 and result['incomplete']==0,result
        log('CALIBRATION_SELECTED',dict(limit_MB_s=limit/1e6,**chosen))
print('V6.3 AUDIT REGRESSION GATES PASSED',flush=True)
