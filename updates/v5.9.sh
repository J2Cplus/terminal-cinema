#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
python - "$APP" <<'PATCH'
from pathlib import Path
import os,sys,re,shutil,tempfile
app=Path(sys.argv[1]);p=app/'app.py';s=p.read_text()
if 'YouTube V5.9 Terminal Cinema' in s:
    print('V5.9 already installed.');sys.exit(0)
if 'YouTube V5.8 Terminal Cinema' not in s:raise SystemExit('Install V5.8 first.')
t=(app/'prerender_v58.py').read_text()
if not (app/'prerender-v57').is_file():raise SystemExit('Existing native encoder missing.')
def change(a,b):
    global t
    if t.count(a)!=1:raise ValueError('Unexpected V5.8 source: '+a[:100])
    t=t.replace(a,b,1)
a=t.index('def profile_columns(');b=t.index('\ndef next_columns',a)
t=t[:a]+r'''def benchmark_profile(app):
    try:
        d=json.loads((app/'benchmark-hd-v59.json').read_text())
        if d['schema']!=1 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()
        return d
    except (OSError,ValueError,TypeError,KeyError):return None

def profile_columns(app):
    d=benchmark_profile(app)
    cap=int(d['columns']) if d else 144
    try:return max(min(96,cap),min(cap,int(json.loads((app/'adaptive-hd-v59.json').read_text())['columns'])))
    except (OSError,ValueError,TypeError,KeyError):return cap

def profile_fps(app):
    d=benchmark_profile(app)
    return int(d['fps']) if d else 24

def benchmark_status(app):
    d=benchmark_profile(app)
    if not d:return 'Not calibrated. Launch YouTube in Termux to begin.'
    return (f"Adaptive HD | source 1080p | target {d['fps']} FPS\n"
            f"Calibrated font target: {d['columns']} columns | current target: {profile_columns(app)}\n"
            f"Measured samples: {d['w']} x {d['h']} | completed writes: {d['writes']:.1f} FPS\n"
            f"Pre-render throughput: {d['prep_fps']:.1f} FPS | writer load: {100*d['load']:.0f}%\n"
            f"Calibration: {'stable candidate' if d['stable'] else 'limited throughput; conservative fallback'}\n"
            "Measurements are terminal writes, not physical display refresh. Run YouTube --benchmark to recalibrate.")

def choose_candidate(results):
    good=[r for r in results if r['stable']]
    smooth=[r for r in good if r['fps']>=24]
    if smooth:
        # Maximize spatial detail while sustaining at least 24 FPS.
        return max(smooth,key=lambda r:(r['w']*r['h'],r['fps'],r['writes']))
    if good:return max(good,key=lambda r:(r['fps'],r['w']*r['h']))
    if not results:raise ValueError('No completed calibration trials')
    # Never pretend an unsupported target passed. Favor the least demanding
    # trial with the highest fraction of successful on-time writes.
    return max(results,key=lambda r:(min(r['writes'],r['prep_fps']),-r['w']*r['h']))

def prepare_benchmark_frames(source,encoder,folder,cols,rows):
    w,h,x,y=geometry(cols,rows,16/9)
    path=folder/'calibration.bin';start=time.monotonic()
    cmd=['ffmpeg','-nostdin','-v','error','-threads','2','-i',str(source),'-an','-filter_threads','2','-vf',f'fps=30,scale={w}:{h}:flags=lanczos+accurate_rnd,setsar=1','-pix_fmt','rgb24','-f','rawvideo','pipe:1']
    # The clip is short and bounded; no network or external content involved.
    raw=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=30).stdout
    subprocess.run([str(encoder),str(w),str(h),str(x),str(y),'4',str(path)],input=raw,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=30)
    idx=index_frames(path);return path,idx,w,h,len(idx)/max(.001,time.monotonic()-start)

def measure_draw(g,fd,path,idx,fps):
    # Test native full and delta frame writes at realistic playback deadlines.
    # Each trial uses the same 30 FPS footage; select frames using source time.
    total=max(1,int(len(idx)*fps/30));written=0;busy=0.;last=-2;ok=False
    draw(fd,b'\x18\x1b[0m\x1b[2J',.25)
    start=time.monotonic()
    with path.open('rb') as f:
        for i in range(total):
            if g['event_key'](0) in ('q','esc'):raise KeyboardInterrupt()
            due=start+i/fps;remaining=due-time.monotonic()
            if remaining>0:time.sleep(remaining)
            if time.monotonic()>due+1/fps:ok=False;continue
            j=min(len(idx)-1,int(i*30/fps));delta=ok and j==last+1
            off,n=idx[j][int(delta)];f.seek(off);data=zlib.decompress(f.read(n))
            if not delta:data=b'\x18\x1b[0m'+data
            ts=time.monotonic();ok=draw(fd,data,max(.002,due+1/fps-ts));busy+=time.monotonic()-ts
            written+=int(ok);last=j
    remaining=start+total/fps-time.monotonic()
    if remaining>0:time.sleep(remaining)
    elapsed=max(total/fps,time.monotonic()-start)
    return written/elapsed,min(1.,busy/elapsed),written/total

def ensure_benchmark(g,no_zoom=False,force=False):
    app=g['APP']
    if benchmark_profile(app) and not force:return
    encoder=app/'prerender-v57';results=[];seen=set()
    if not encoder.is_file():raise ValueError('Native pre-render encoder unavailable')
    old=g['preferred_columns']
    print('\nYouTube | ONE-TIME DEVICE CALIBRATION\nTesting local HD decoding, pre-rendering and terminal drawing. Q cancels.',flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix='calibration-',dir=app) as tmp:
            folder=Path(tmp);source=folder/'sample.mp4'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=1.4,noise=alls=8:allf=t+u','-an','-threads','2','-c:v','libx264','-preset','ultrafast',str(source)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=45)
            for goal in (112,144,192,240,288,320):
                g['preferred_columns']=lambda q,l=False,goal=goal:goal
                with g['zoom'](not no_zoom,'balanced',False):
                    cols,rows=g['size']()
                    if (cols,rows) in seen:continue
                    seen.add((cols,rows))
                    g['clear']();print(f'Calibrating {cols} x {rows} characters · candidate {goal} columns',flush=True)
                    path,idx,w,h,prep=prepare_benchmark_frames(source,encoder,folder,cols,rows)
                    fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)
                    try:
                        with g['raw_ui']():
                            for fps in (30,24,20,15,12):
                                if prep<fps*.90 and fps!=12:continue
                                writes,load,ratio=measure_draw(g,fd,path,idx,fps)
                                stable=ratio>=.92 and writes>=fps*.90 and load<=.72 and prep>=fps*1.25
                                # Persist the requested zoom target, together with the
                                # actual sampled viewport and measured throughput.
                                results.append(dict(columns=goal,fps=fps,w=w,h=h,writes=writes,load=load,prep_fps=prep,stable=stable,actual_columns=cols,actual_rows=rows))
                                if stable:break
                    finally:
                        try:draw(fd,b'\x18\x1b[0m\x1b[2J\x1b[H\x1b[?25h',.25)
                        finally:os.close(fd)
                    path.unlink(missing_ok=True)
                    # If zoom is unavailable, all further goals would be identical.
                    if no_zoom:break
            chosen=choose_candidate(results)
            # If no trial met the headroom threshold, avoid advertising 30 FPS.
            if not chosen['stable']:
                possible=[r for r in results if r['fps']<=24 and r['writes']>=r['fps']*.75]
                if possible:chosen=choose_candidate(possible)
                else:
                    chosen=dict(chosen)
                    chosen['fps']=12
            chosen=dict(chosen,schema=1,source='1080',trials=results,calibrated_at=int(time.time()))
            path=app/'benchmark-hd-v59.json';tmpfile=path.with_suffix('.tmp')
            tmpfile.write_text(json.dumps(chosen,indent=2));tmpfile.replace(path)
            (app/'adaptive-hd-v59.json').unlink(missing_ok=True)
    finally:
        g['preferred_columns']=old;g['clear']()
    print(benchmark_status(app),flush=True)
    time.sleep(1.1)
''' + t[b:]
change("path=app/'adaptive-hd.json'\n    target=next_columns(cols,observations)","path=app/'adaptive-hd-v59.json'\n    d=benchmark_profile(app);cap=int(d['columns']) if d else 144\n    target=min(cap,next_columns(cols,observations))")
change("self.observations.append((rate,busy))","self.observations.append((rate*24/self.fps,busy))")
change("cols,rows=g['size']();fps=24;step=4","cols,rows=g['size']();fps=profile_fps(app);step=4")
change("V5.8 Adaptive HD:","V5.9 Adaptive HD:")
change("def selftest(encoder):\n    global SEG\n    handoff_test()",r'''def calibration_test():
    def r(w,f,stable=True):
        return dict(columns=w,w=w,h=w//2,fps=f,writes=f,prep_fps=50,load=.4,stable=stable)
    assert choose_candidate([r(144,30),r(240,24),r(320,20)])['w']==240
    assert choose_candidate([r(144,20),r(240,15)])['fps']==20
    assert choose_candidate([r(240,24,False),r(144,24)])['w']==144
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);assert profile_columns(p)==144 and profile_fps(p)==24
        d=dict(r(240,30),schema=1)
        (p/'benchmark-hd-v59.json').write_text(json.dumps(d))
        assert profile_fps(p)==30 and profile_columns(p)==240
        save_profile(p,240,[(10,.95),(10,.95)])
        assert profile_columns(p)<240
        save_profile(p,240,[(24,.2),(24,.2)])
        assert profile_columns(p)==240
    print('Calibration selection, persistence, adaptive cap and safe defaults passed.')

def selftest(encoder):
    global SEG
    handoff_test();calibration_test()''')
# Exercise the actual benchmark encoder on the existing generated 1080p test clip.
change("        p=Pipeline(d,encoder,",r'''        sample,idx,w,h,rate=prepare_benchmark_frames(src,encoder,d,144,50)
        assert len(idx)>=90 and w>0 and h>0 and rate>0
        sample.unlink()
        p=Pipeline(d,encoder,''')
s=s.replace('import prerender_v58','import prerender_v59').replace('prerender_v58.','prerender_v59.')
if 'prerender_v59.run(globals()' not in s:raise ValueError('Existing renderer entry point missing.')
a=';args=p.parse_args()'
if s.count(a)!=1:raise ValueError('Unexpected command parser')
s=s.replace(a,";p.add_argument('--benchmark',action='store_true',help='Recalibrate this device');p.add_argument('--benchmark-status',action='store_true',help='Show saved calibration');args=p.parse_args()",1)
a='    APP.mkdir(parents=True,exist_ok=True);b=Browser(args)'
if s.count(a)!=1:raise ValueError('Unexpected browser startup')
s=s.replace(a,r'''    if args.benchmark_status:print(prerender_v59.benchmark_status(APP));return
    APP.mkdir(parents=True,exist_ok=True)
    try:prerender_v59.ensure_benchmark(globals(),getattr(args,'no_zoom',False),args.benchmark)
    except KeyboardInterrupt:
        print('Calibration cancelled. Launch again to retry.');return
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        print('Calibration could not finish:',str(e)[:180],'\nUsing safe Adaptive HD defaults; next launch will retry.')
    if args.benchmark:return
    b=Browser(args)''',1)
# Existing noninteractive --stats remains unaffected. The only profile is Adaptive HD.
s=s.replace("s.put(8,left,'Source: 1080p · 24 FPS target',INK)","s.put(8,left,f'Source: 1080p · {prerender_v59.profile_fps(APP)} FPS target',INK)")
s=s.replace("s.put(15,left,'No manual quality selection required.',INK)","s.put(15,left,'Calibrated automatically · YouTube --benchmark to retest',INK)")
s=s.replace('YouTube V5.8 Terminal Cinema','YouTube V5.9 Terminal Cinema').replace("VERSION='5.8'","VERSION='5.9'")
compile(s,str(p),'exec');compile(t,'prerender_v59.py','exec')
scope={'__name__':'v59_test'};exec(compile(t,'prerender_v59.py','exec'),scope)
scope['calibration_test']();scope['handoff_test']()
backup=app/'app.py.pre-v59'
if not backup.exists():shutil.copy2(p,backup)
def atomic(path,data):
    fd,tmp=tempfile.mkstemp(dir=app,prefix='.v59-')
    try:
        with os.fdopen(fd,'w') as f:f.write(data)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
atomic(app/'prerender_v59.py',t);atomic(p,s)
print('V5.9 installed. One-time local device calibration on next interactive launch. Existing rolling buffer and seamless handoffs preserved.')
PATCH
