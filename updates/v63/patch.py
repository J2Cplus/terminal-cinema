"""V6.3: measured reliability and calibration changes, applied to published V6.2."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def rep(s,a,b):
    if s.count(a)!=1:raise ValueError('Unexpected source: '+a[:100])
    return s.replace(a,b,1)
p=root/'prerender_v59.py';s=p.read_text()
# Keep previous calibrations intact for rollback; use a new one-time profile.
s=s.replace('benchmark-hd-v59.json','benchmark-hd-v63.json').replace('adaptive-hd-v59.json','adaptive-hd-v63.json')
s=rep(s,"        if d['schema']!=1 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()","        if d['schema']!=2 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()\n        for k in ('w','h','writes','prep_fps','load'):\n            if not isinstance(d[k],(int,float)) or not math.isfinite(d[k]) or d[k]<0:raise ValueError()\n        if not isinstance(d['stable'],bool):raise ValueError()")
s=s.replace("except (OSError,ValueError,TypeError,KeyError):return None","except (OSError,ValueError,TypeError,KeyError,OverflowError):return None",1)
s=rep(s,'    if not results:raise ValueError(\'No completed calibration trials\')','    if not results:raise ValueError(\'No completed calibration trials\')')
# Choose actual measured fallback, not an invented untested FPS.
s=rep(s,"    return max(results,key=lambda r:(min(r['writes'],r['prep_fps']),-r['w']*r['h']))","    return max(results,key=lambda r:(min(r['writes'],r['fps']),-r['load'],-r['w']*r['h']))")
s=rep(s,'def ensure_benchmark(g,no_zoom=False,force=False):',r'''def motion_benchmark(encoder,folder,w,h,x,y):
    # A moving textured field stresses terminal traffic independently of
    # downsampling a high-resolution noise pattern into near-uniform colors.
    path=folder/'motion-calibration.bin';count=30
    bg=bytes(v for yy in range(h) for xx in range(w) for v in ((xx*5+yy*3)%256,(yy*7+xx*2)%256,((xx//5+yy//4)*17)%256))
    frames=[]
    for i in range(count):
        shift=(i*3%w)*3
        frames.append(b''.join(bg[yy*w*3+shift:(yy+1)*w*3]+bg[yy*w*3:yy*w*3+shift] for yy in range(h)))
    start=time.monotonic()
    subprocess.run([str(encoder),str(w),str(h),str(x),str(y),'4',str(path)],input=b''.join(frames),stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=30)
    idx=index_frames(path)
    return path,idx,len(idx)/max(.001,time.monotonic()-start)

def calibration_trial(g,fd,normal,high,fps,prep):
    measurements=[]
    for path,idx in (normal,high):
        writes,load,ratio=measure_draw(g,fd,path,idx,fps)
        measurements.append(dict(writes=writes,load=load,ratio=ratio))
    writes=min(x['writes'] for x in measurements)
    load=max(x['load'] for x in measurements)
    ratio=min(x['ratio'] for x in measurements)
    stable=ratio>=.90 and writes>=fps*.88 and load<=.78 and prep>=fps*1.20
    return dict(writes=writes,load=load,ratio=ratio,stable=stable,scenes=measurements)

def ensure_benchmark(g,no_zoom=False,force=False):''')
s=rep(s,'for goal in (112,144,192,240,288,320):','for goal in (80,112,144,192,240,288,320):')
s=rep(s,"                    fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)","                    _,_,x,y=geometry(cols,rows,16/9)\n                    high,hidx,hprep=motion_benchmark(encoder,folder,w,h,x,y);prep=min(prep,hprep)\n                    fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)")
s=rep(s,"                                writes,load,ratio=measure_draw(g,fd,path,idx,fps)\n                                stable=ratio>=.92 and writes>=fps*.90 and load<=.72 and prep>=fps*1.25","                                measured=calibration_trial(g,fd,(path,idx),(high,hidx),fps,prep)\n                                stable=measured['stable']")
s=rep(s,"results.append(dict(columns=goal,fps=fps,w=w,h=h,writes=writes,load=load,prep_fps=prep,stable=stable,actual_columns=cols,actual_rows=rows))","results.append(dict(columns=goal,fps=fps,w=w,h=h,prep_fps=prep,actual_columns=cols,actual_rows=rows,**measured))")
s=rep(s,'                    path.unlink(missing_ok=True)\n                    # If zoom','                    path.unlink(missing_ok=True);high.unlink(missing_ok=True)\n                    # If zoom')
s=rep(s,"                else:\n                    chosen=dict(chosen)\n                    chosen['fps']=12\n            chosen=dict(chosen,schema=1","                else:\n                    chosen=choose_candidate([r for r in results if r['fps']==12] or results)\n            chosen=dict(chosen,schema=2")
s=rep(s,"d=dict(r(240,30),schema=1)","d=dict(r(240,30),schema=2)")
# Use the same record selection as real playback. Avoid invalidating the
# previous committed frame merely because a deadline passed without writing.
s=rep(s,'            if time.monotonic()>due+1/fps:ok=False;continue','            if time.monotonic()>due+1/fps:continue')
s=rep(s,"            j=min(len(idx)-1,int(i*30/fps));delta=ok and j==last+1\n            off,n=idx[j][int(delta)];f.seek(off);data=zlib.decompress(f.read(n))\n            if not delta:data=b'\\x18\\x1b[0m'+data","            j=min(len(idx)-1,int(i*30/fps));slot=select_record(idx,j,last,ok)\n            off,n=idx[j][slot];f.seek(off);data=zlib.decompress(f.read(n))\n            if not slot:data=b'\\x18\\x1b[0m'+data")
# Recovery: finish the current frame while bytes are progressing, rather than
# discarding it at 350 ms and starting a full redraw again. Keep a hard bound
# and an idle bound so a nonresponsive terminal cannot hang indefinitely.
s=rep(s,'def draw(fd,data,timeout=.35):\n    deadline=time.monotonic()+timeout;v=memoryview(data)\n    while v:\n        left=deadline-time.monotonic()\n        if left<=0 or not select.select([], [fd], [], left)[1]:return False\n        try:n=os.write(fd,v[:32768])\n        except BlockingIOError:continue\n        if n<=0:return False\n        v=v[n:]\n    return True',r'''def draw(fd,data,timeout=.35):
    start=time.monotonic();deadline=start+timeout;v=memoryview(data)
    progressive=timeout==1.25
    idle=start+.35 if progressive else deadline
    while v:
        left=min(deadline,idle)-time.monotonic()
        if left<=0 or not select.select([], [fd], [], left)[1]:return False
        try:n=os.write(fd,v[:32768])
        except (BlockingIOError,InterruptedError):continue
        if n<=0:return False
        v=v[n:]
        if progressive:idle=time.monotonic()+.35
    return True''')
s=rep(s,'    if not sync:return draw(fd,data),False','    if not sync:return draw(fd,data,1.25),False')
s=rep(s,'        ok=draw(fd,SYNC_BEGIN+data+SYNC_END)','        ok=draw(fd,SYNC_BEGIN+data+SYNC_END,1.25)')
s=rep(s,"    a=None;frames=item['index'];fps=pipe.fps;counts=[0,0,0];failed=0;bytes_written=0","    a=None;frames=item['index'];fps=pipe.fps;counts=[0,0,0];failed=0;bytes_written=0;consecutive=0;first_ok=False")
s=rep(s,"                nonlocal failed,bytes_written","                nonlocal failed,bytes_written,consecutive")
s=rep(s,"                if good:counts[int(slot)]+=1;bytes_written+=len(data)\n                else:failed+=1","                if good:counts[int(slot)]+=1;bytes_written+=len(data);consecutive=0\n                else:failed+=1;consecutive+=1")
s=rep(s,"ok=first_picture(fd,display,clear_first);last=0","ok=first_picture(fd,display,clear_first);first_ok=ok;last=0")
s=rep(s,"                    if ok:written+=1\n                    busy+=time.monotonic()-t;last=i","                    if ok:written+=1\n                    busy+=time.monotonic()-t;last=i\n                    if consecutive>=3:\n                        if hasattr(pipe,'tune'):pipe.tune(0.,1.)\n                        raise ValueError('Terminal cannot finish frames. Adaptive HD will lower its next-session target; reopen video.')")
s=rep(s,"rate=min(fps,(written+int(last>=0))/elapsed)","rate=min(fps,(written+int(first_ok))/elapsed)")
# Runtime hysteresis uses normalized FPS and reacts to serious pressure promptly;
# keep color quantization and spatial resolution at full quality in easy scenes.
s=rep(s,'def next_level(level,fps,busy):','''def runtime_level(level,observations):
    recent=observations[-3:]
    fps,busy=recent[-1]
    if fps<12 or busy>.92:return min(4,level+2)
    if fps<19 or busy>.82:return min(4,level+1)
    if len(recent)>=3 and all(f>=22 and b<.52 for f,b in recent):return max(0,level-1)
    return level

def next_level(level,fps,busy):''')
s=rep(s,"        # Two observations avoid reacting to a single segment boundary.\n        if len(self.observations)%2==0:\n            recent=self.observations[-2:]\n            self.level=next_level(self.level,sum(r[0] for r in recent)/2,max(r[1] for r in recent))","        self.level=runtime_level(self.level,self.observations)")
s=rep(s,"level=self.level;step=(2,4,6,8)[level]","level=self.level;step=(2,4,6,8,8)[level]")
s=rep(s,"sample=0.85 if level==3 else 1.0","sample=(1.,1.,1.,.72,.50)[level]")
s=rep(s,"        if len(observations)<2:return cols" if False else "    if len(observations)<2:return cols","    if not observations:return cols\n    if observations[-1][0]<10 or observations[-1][1]>.94:return max(80,int(cols*.72))\n    if len(observations)<2:return cols")
s=rep(s,"return max(112,int(cols*.88))","return max(80,int(cols*.88))")
s=rep(s,"return max(min(96,cap),min(cap,int(json.loads((app/'adaptive-hd-v63.json').read_text())['columns'])))","return max(min(80,cap),min(cap,int(json.loads((app/'adaptive-hd-v63.json').read_text())['columns'])))")
# Known duration guards: ffmpeg can exit 0 after a truncated network transfer.
s=rep(s,"def __init__(self,folder,encoder,inputs,maps,cols,rows,fps,height,step):","def __init__(self,folder,encoder,inputs,maps,cols,rows,fps,height,step,expected_duration=None):")
s=rep(s,"self.error=None;self.children=set();self.lock=threading.Lock();self.log=(folder/'pipeline.log').open('wb');self.seconds=0","self.error=None;self.children=set();self.lock=threading.Lock();self.log=(folder/'pipeline.log').open('wb');self.seconds=0;self.expected_duration=expected_duration")
s=rep(s,"                self.seconds+=item['duration'];i+=1\n        except","                self.seconds+=item['duration'];i+=1\n            if not self.stop.is_set() and self.expected_duration is not None and self.seconds<self.expected_duration-max(.75,min(2.,self.expected_duration*.01)):\n                self.error=f'Incomplete media transfer: {self.seconds:.1f}s of {self.expected_duration:.1f}s prepared. Reopen to retry.'\n        except")
s=rep(s,"local=Path(url).resolve();title=local.name;inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?'];height=None","local=Path(url).resolve();title=local.name;inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?'];height=None;expected=probe(local)[0]")
s=rep(s,"height=int(info['height'])\n                try:inputs","height=int(info['height']);expected=float(info['duration'])\n                try:inputs")
s=rep(s,"pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step);pipe.start()","pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step,expected);pipe.start()")
s=rep(s,"pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step);pipe.start();continue","pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step,expected);pipe.start();continue")
# Poll frequently enough to bound typical local bursts; the media-file count is
# a soft high-water mark, not a guaranteed hard limit for arbitrary muxers.
s=rep(s,'while not self.stop.wait(.25):','while not self.stop.wait(.025):')
s=rep(s,"if count>=8 and not stopped:","if count>=6 and not stopped:")
s=rep(s,"elif count<=5 and stopped:","elif count<=3 and stopped:")
s=rep(s,"                count=sum(1 for _ in self.folder.glob('media-*.mkv'))","                files=list(self.folder.glob('media-*.mkv'));count=len(files)\n                try:disk=sum(f.stat().st_size for f in files)+sum(f.stat().st_size for f in self.folder.glob('frames-*.bin'))\n                except FileNotFoundError:continue\n                if disk>512*1024*1024:\n                    self.error='Temporary media exceeded 512 MiB safety budget';self.download.kill();return")
# Never claim 0.5 FPS after an entirely failed first frame; log the exact
# committed counts and keep the native color encoding byte-identical.
s=s.replace('V6.2 Adaptive HD:','V6.3 Adaptive HD:')
compile(s,str(p),'exec');p.write_text(s)
p=root/'app.py';s=p.read_text()
s=rep(s,"VERSION='6.2'","VERSION='6.3'")
s=rep(s,'YouTube V6.2 Terminal Cinema','YouTube V6.3 Terminal Cinema')
s=s.replace('Terminal Cinema 6.0.2 | Local diagnostics','Terminal Cinema 6.3 | Local diagnostics')
compile(s,str(p),'exec');p.write_text(s)
p=root/'verify_v6.py';s=p.read_text().replace('6.2','6.3').replace('benchmark-hd-v59.json','benchmark-hd-v63.json')
compile(s,str(p),'exec');p.write_text(s)
print('V6.3 reliability patch applied; old calibration preserved.')
