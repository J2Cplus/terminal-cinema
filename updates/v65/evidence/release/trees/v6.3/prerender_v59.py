import json,math,os,queue,re,select,shutil,signal,socket,struct,subprocess,tempfile,threading,time,zlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
SEG=6
START=15
MAX_READY=3

def benchmark_profile(app):
    try:
        d=json.loads((app/'benchmark-hd-v63.json').read_text())
        if d['schema']!=2 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()
        for k in ('w','h','writes','prep_fps','load'):
            if not isinstance(d[k],(int,float)) or not math.isfinite(d[k]) or d[k]<0:raise ValueError()
        if not isinstance(d['stable'],bool):raise ValueError()
        return d
    except (OSError,ValueError,TypeError,KeyError,OverflowError):return None

def profile_columns(app):
    d=benchmark_profile(app)
    cap=int(d['columns']) if d else 144
    try:return max(min(80,cap),min(cap,int(json.loads((app/'adaptive-hd-v63.json').read_text())['columns'])))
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
    return max(results,key=lambda r:(min(r['writes'],r['fps']),-r['load'],-r['w']*r['h']))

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
            if time.monotonic()>due+1/fps:continue
            j=min(len(idx)-1,int(i*30/fps));slot=select_record(idx,j,last,ok)
            off,n=idx[j][slot];f.seek(off);data=zlib.decompress(f.read(n))
            if not slot:data=b'\x18\x1b[0m'+data
            ts=time.monotonic();ok=draw(fd,data,max(.002,due+1/fps-ts));busy+=time.monotonic()-ts
            written+=int(ok);last=j
    remaining=start+total/fps-time.monotonic()
    if remaining>0:time.sleep(remaining)
    elapsed=max(total/fps,time.monotonic()-start)
    return written/elapsed,min(1.,busy/elapsed),written/total

def motion_benchmark(encoder,folder,w,h,x,y):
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
            for goal in (80,112,144,192,240,288,320):
                g['preferred_columns']=lambda q,l=False,goal=goal:goal
                with g['zoom'](not no_zoom,'balanced',False):
                    cols,rows=g['size']()
                    if (cols,rows) in seen:continue
                    seen.add((cols,rows))
                    g['clear']();print(f'Calibrating {cols} x {rows} characters · candidate {goal} columns',flush=True)
                    path,idx,w,h,prep=prepare_benchmark_frames(source,encoder,folder,cols,rows)
                    _,_,x,y=geometry(cols,rows,16/9)
                    high,hidx,hprep=motion_benchmark(encoder,folder,w,h,x,y);prep=min(prep,hprep)
                    fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)
                    try:
                        with g['raw_ui']():
                            for fps in (30,24,20,15,12):
                                if prep<fps*.90 and fps!=12:continue
                                measured=calibration_trial(g,fd,(path,idx),(high,hidx),fps,prep)
                                stable=measured['stable']
                                # Persist the requested zoom target, together with the
                                # actual sampled viewport and measured throughput.
                                results.append(dict(columns=goal,fps=fps,w=w,h=h,prep_fps=prep,actual_columns=cols,actual_rows=rows,**measured))
                                if stable:break
                    finally:
                        try:draw(fd,b'\x18\x1b[0m\x1b[2J\x1b[H\x1b[?25h',.25)
                        finally:os.close(fd)
                    path.unlink(missing_ok=True);high.unlink(missing_ok=True)
                    # If zoom is unavailable, all further goals would be identical.
                    if no_zoom:break
            chosen=choose_candidate(results)
            # If no trial met the headroom threshold, avoid advertising 30 FPS.
            if not chosen['stable']:
                possible=[r for r in results if r['fps']<=24 and r['writes']>=r['fps']*.75]
                if possible:chosen=choose_candidate(possible)
                else:
                    chosen=choose_candidate([r for r in results if r['fps']==12] or results)
            chosen=dict(chosen,schema=2,source='1080',trials=results,calibrated_at=int(time.time()))
            path=app/'benchmark-hd-v63.json';tmpfile=path.with_suffix('.tmp')
            tmpfile.write_text(json.dumps(chosen,indent=2));tmpfile.replace(path)
            (app/'adaptive-hd-v63.json').unlink(missing_ok=True)
    finally:
        g['preferred_columns']=old;g['clear']()
    print(benchmark_status(app),flush=True)
    time.sleep(1.1)

def next_columns(cols,observations):
    if not observations:return cols
    if observations[-1][0]<10 or observations[-1][1]>.94:return max(80,int(cols*.72))
    if len(observations)<2:return cols
    recent=observations[-6:]
    if sum(fps<19 or busy>.82 for fps,busy in recent)*2>=len(recent):
        return max(80,int(cols*.88))
    if all(fps>=22 and busy<.53 for fps,busy in recent):
        return min(320,cols+16)
    return cols

def runtime_level(level,observations):
    recent=observations[-3:]
    fps,busy=recent[-1]
    if fps<12 or busy>.92:return min(4,level+2)
    if fps<19 or busy>.82:return min(4,level+1)
    if len(recent)>=3 and all(f>=22 and b<.52 for f,b in recent):return max(0,level-1)
    return level

def next_level(level,fps,busy):
    if fps<18 or busy>.85:return min(3,level+1)
    if fps>=22 and busy<.55:return max(0,level-1)
    return level

def save_profile(app,cols,observations):
    path=app/'adaptive-hd-v63.json'
    d=benchmark_profile(app);cap=int(d['columns']) if d else 144
    target=min(cap,next_columns(cols,observations))
    try:
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps({'columns':target,'last_observations':observations[-6:]}))
        tmp.replace(path)
    except OSError:pass

def probe(path):
    d=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],timeout=20))
    v=next(x for x in d['streams'] if x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic'))
    dur=float(d['format']['duration']);origin=float(d['format'].get('start_time') or 0)
    offset=max(0,float(v.get('start_time') or origin)-origin)
    if not math.isfinite(dur) or dur<=0:raise ValueError('Invalid segment duration')
    try:
        a,b=map(float,v.get('display_aspect_ratio','').split(':'));aspect=a/b
    except (ValueError,ZeroDivisionError):aspect=int(v['width'])/int(v['height'])
    return dur,int(v['height']),any(x.get('codec_type')=='audio' for x in d['streams']),offset,aspect

def geometry(cols,rows,aspect):
    if cols<20 or rows<8:raise ValueError('Terminal too small')
    aspect=max(.2,min(5,aspect));w=min(cols-2,512);h=min((rows-2)*2,512)
    if w/h>aspect:w=max(2,int(h*aspect))
    else:h=max(2,int(w/aspect)//2*2)
    return w,h,(cols-w)//2+1,(rows-h//2)//2+1

def index_frames(path):
    idx=[];end=path.stat().st_size
    with path.open('rb') as f:
        while f.tell()<end:
            pair=[]
            for slot in range(3):
                data=f.read(4)
                if len(data)!=4:raise ValueError('Broken cache header')
                n=struct.unpack('<I',data)[0]
                if slot==2 and n==0:pair.append((0,0));continue
                if n<1 or f.tell()+n>end:raise ValueError('Broken cache frame')
                pair.append((f.tell(),n));f.seek(n,1)
            idx.append(pair)
    if not idx:raise ValueError('No frames prepared')
    return idx

class Pipeline:
    def __init__(self,folder,encoder,inputs,maps,cols,rows,fps,height,step,expected_duration=None):
        self.folder=folder;self.encoder=encoder;self.inputs=inputs;self.maps=maps
        self.cols=cols;self.rows=rows;self.fps=fps;self.height=height;self.step=step;self.level=1;self.observations=[]
        self.ready=queue.Queue(MAX_READY);self.stop=threading.Event();self.done=threading.Event()
        self.error=None;self.children=set();self.lock=threading.Lock();self.log=(folder/'pipeline.log').open('wb');self.seconds=0;self.expected_duration=expected_duration
    def tune(self,rate,busy):
        self.observations.append((rate*24/self.fps,busy))
        self.level=runtime_level(self.level,self.observations)
    def spawn(self,args,**kw):
        with self.lock:
            if self.stop.is_set():raise InterruptedError()
            kw.setdefault('stdin',subprocess.DEVNULL)
            p=subprocess.Popen(args,stderr=self.log,start_new_session=True,**kw);self.children.add(p);return p
    def forget(self,p):
        with self.lock:self.children.discard(p)
    def start(self):
        self.download=self.spawn(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-y',*self.inputs,*self.maps,'-c','copy','-f','segment','-segment_time',str(SEG),'-reset_timestamps','1','-segment_format','matroska',str(self.folder/'media-%06d.mkv')],stdout=subprocess.DEVNULL)
        self.monitor=threading.Thread(target=self.throttle,daemon=True);self.monitor.start()
        self.worker=threading.Thread(target=self.produce,daemon=True);self.worker.start()
    def throttle(self):
        stopped=False
        while not self.stop.wait(.025):
            if self.download.poll() is not None:return
            try:
                if shutil.disk_usage(self.folder).free<192*1024*1024:
                    self.error='Low storage: preparation stopped';self.download.kill();return
                files=list(self.folder.glob('media-*.mkv'));count=len(files)
                try:disk=sum(f.stat().st_size for f in files)+sum(f.stat().st_size for f in self.folder.glob('frames-*.bin'))
                except FileNotFoundError:continue
                if disk>512*1024*1024:
                    self.error='Temporary media exceeded 512 MiB safety budget';self.download.kill();return
                if count>=6 and not stopped:os.killpg(self.download.pid,signal.SIGSTOP);stopped=True
                elif count<=3 and stopped:os.killpg(self.download.pid,signal.SIGCONT);stopped=False
            except OSError:return
    def produce(self):
        try:
            i=0
            while not self.stop.is_set():
                m=self.folder/f'media-{i:06d}.mkv';n=self.folder/f'media-{i+1:06d}.mkv';rc=self.download.poll()
                if rc is None and not n.exists():self.stop.wait(.12);continue
                if rc not in (None,0) and not n.exists():raise ValueError('Media transfer failed')
                if not m.exists():
                    if rc is None:self.stop.wait(.12);continue
                    break
                item=self.prepare(m,i)
                while not self.stop.is_set():
                    try:self.ready.put(item,timeout=.2);break
                    except queue.Full:pass
                if self.stop.is_set():break
                self.seconds+=item['duration'];i+=1
            if not self.stop.is_set() and self.expected_duration is not None and self.seconds<self.expected_duration-max(.75,min(2.,self.expected_duration*.01)):
                self.error=f'Incomplete media transfer: {self.seconds:.1f}s of {self.expected_duration:.1f}s prepared. Reopen to retry.'
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,StopIteration) as e:
            if not self.stop.is_set():self.error=self.error or str(e)
        finally:self.done.set()
    def prepare(self,media,i):
        duration,height,audio,offset,aspect=probe(media)
        if self.height is not None and height!=self.height:raise ValueError('HD source changed')
        w,h,x,y=geometry(self.cols,self.rows,aspect)
        path=self.folder/f'frames-{i:06d}.bin'
        level=self.level;step=(2,4,6,8,8)[level]
        # Preserve the physical viewport. Only the emergency tier sacrifices spatial samples.
        sample=(1.,1.,1.,.72,.50)[level]
        sw=max(2,int(w*sample));sh=max(2,int(h*sample)//2*2)
        vf=f'fps={self.fps},scale={sw}:{sh}:flags=lanczos+accurate_rnd'
        if (sw,sh)!=(w,h):vf+=f',scale={w}:{h}:flags=neighbor'
        vf+=',setsar=1'
        p=self.spawn(['ffmpeg','-nostdin','-v','error','-threads','2','-i',str(media),'-map','0:v:0','-an','-sn','-dn','-filter_threads','2','-vf',vf,'-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdout=subprocess.PIPE)
        q=None
        try:
            q=self.spawn([str(self.encoder),str(w),str(h),str(x),str(y),str(step),str(path)],stdin=p.stdout,stdout=subprocess.DEVNULL);p.stdout.close()
            while q.poll() is None:
                if self.stop.wait(.15):raise InterruptedError()
                if shutil.disk_usage(self.folder).free<192*1024*1024:raise ValueError('Insufficient frame-cache storage')
            if q.returncode or p.wait(timeout=15):raise ValueError('Frame encoding failed')
            idx=index_frames(path)
        finally:
            for c in (p,q):
                if c is not None:
                    if c.poll() is None:c.kill();c.wait()
                    self.forget(c)
        return dict(media=media,cache=path,index=idx,duration=duration,height=height,audio=audio,offset=offset,w=w,h=h,sw=sw,sh=sh,step=step)
    def close(self):
        self.stop.set()
        with self.lock:children=list(self.children)
        for p in children:
            if p.poll() is None:
                try:os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGTERM)
                except ProcessLookupError:pass
        for p in children:
            try:p.wait(timeout=2)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        for name in ('worker','monitor'):
            t=getattr(self,name,None)
            if t:t.join(timeout=25)
        self.log.close()

def draw(fd,data,timeout=.35):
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
    return True

class Audio:
    def __init__(self,pipe,media,volume,muted):
        self.pipe=pipe;self.sock=None;self.proc=None;self.pos=None;self.buf=b''
        self.path=pipe.folder/('a'+media.stem[-6:]+'.sock');self.path.unlink(missing_ok=True)
        self.proc=pipe.spawn(['mpv','--no-config','--vid=no','--ao=opensles','--no-terminal','--input-terminal=no','--pause=yes',f'--volume={volume}',f'--mute={"yes" if muted else "no"}',f'--input-ipc-server={self.path}','--',str(media)],stdout=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                if self.proc.poll() is not None:raise ValueError('Audio could not open')
                s=socket.socket(socket.AF_UNIX);s.settimeout(.25)
                try:s.connect(str(self.path));self.sock=s;break
                except OSError:s.close();time.sleep(.05)
            if self.sock is None:raise ValueError('Audio IPC unavailable')
            self.send('observe_property',1,'time-pos')
        except BaseException:self.close();raise
    def send(self,*args):
        self.sock.sendall((json.dumps({'command':list(args)})+'\n').encode())
    def poll(self):
        while select.select([self.sock],[],[],0)[0]:
            data=self.sock.recv(65536)
            if not data:break
            self.buf+=data
            while b'\n' in self.buf:
                line,self.buf=self.buf.split(b'\n',1)
                try:
                    o=json.loads(line)
                    if o.get('event')=='property-change' and o.get('name')=='time-pos' and isinstance(o.get('data'),(int,float)):self.pos=float(o['data'])
                except (ValueError,TypeError):pass
        return self.pos
    def close(self):
        if self.sock:self.sock.close()
        if self.proc:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:self.proc.wait(timeout=2)
                except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()
            self.pipe.forget(self.proc)
        self.path.unlink(missing_ok=True)

SYNC_BEGIN=b'\x1b[?2026h'
SYNC_END=b'\x1b[?2026l'
SYNC_QUERY=b'\x1b[?2026$p'
def sync_reply(data):
    return re.search(rb'\x1b\[\?2026;[12]\$y',data) is not None

def detect_sync(fd):
    # Older or incompatible Termux builds get the original unsynchronized
    # renderer. Never assume TERM=xterm-256color implies feature support.
    if os.environ.get('TERMINAL_CINEMA_SYNC','auto').lower() in ('off','0','false'):
        return False
    if not draw(fd,SYNC_QUERY,.15):return False
    deadline=time.monotonic()+.25;data=b''
    while time.monotonic()<deadline and len(data)<1024:
        try:
            if not select.select([fd],[],[],max(0,deadline-time.monotonic()))[0]:break
            part=os.read(fd,256)
        except BlockingIOError:continue
        if not part:break
        data+=part
        if sync_reply(data):return True
        if re.search(rb'\x1b\[\?2026;[034]\$y',data):break
        if data in (b'q',b'Q',b'\x03'):raise KeyboardInterrupt()
    return False

def select_record(frames,i,last,valid):
    if valid:
        if i==last+1:return 1
        if i==last+2 and frames[i][2][1]>0:return 2
    return 0

def present_frame(fd,data,sync):
    # Keep the tested V6.0 write budget. An interrupted frame must never be
    # followed by a delta that assumes its pixels were committed.
    if not data:return True,sync
    if not sync:return draw(fd,data,1.25),False
    ok=False
    try:
        ok=draw(fd,SYNC_BEGIN+data+SYNC_END,1.25)
    finally:
        if not ok:
            # CAN exits a truncated escape; end the batch even on failure.
            draw(fd,b'\x18\x1b[0m'+SYNC_END)
    return ok,ok

def first_picture(fd,display,clear_first):
    # A full frame uses absolute cursor positions. It needs no screen erase
    # when replacing the previous segment at the same viewport geometry.
    if clear_first:draw(fd,b'\x18\x1b[0m\x1b[2J')
    return display(0,False)

def ready_audio(pipe,media,settings,preloaded=None):
    if preloaded is not None:
        a=None
        try:
            a=preloaded.result()
            if a.proc.poll() is not None:raise ValueError('Preloaded audio exited')
            a.send('set_property','volume',settings[0])
            a.send('set_property','mute',settings[1])
            return a
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
            if a is not None:a.close()
    return Audio(pipe,media,*settings)

def playback(g,pipe,item,fd,settings,stats,clear_first=True,preloaded=None,warm_next=None):
    a=None;frames=item['index'];fps=pipe.fps;counts=[0,0,0];failed=0;bytes_written=0;consecutive=0;first_ok=False
    start=time.monotonic();wall_start=None;pause_start=None;pause_total=0.;completed=False;paused=False;last=-1;ok=False;written=attempted=0;busy=0.;lastpos=-1.;advance=start;observed=start
    try:
        if item['audio']:a=ready_audio(pipe,item['media'],settings,preloaded)
        with item['cache'].open('rb') as f:
            counts=[0,0,0];failed=0;bytes_written=0
            def display(i,slot):
                nonlocal failed,bytes_written,consecutive
                off,n=frames[i][int(slot)];f.seek(off)
                prefix=b'' if slot else b'\x18\x1b[0m'+(SYNC_END if getattr(pipe,'sync_capable',False) and not getattr(pipe,'sync',False) else b'')
                data=prefix+zlib.decompress(f.read(n))
                good,pipe.sync=present_frame(fd,data,getattr(pipe,'sync',False))
                if good:counts[int(slot)]+=1;bytes_written+=len(data);consecutive=0
                else:failed+=1;consecutive+=1
                return good
            ok=first_picture(fd,display,clear_first);first_ok=ok;last=0
            start=time.monotonic();wall_start=start;advance=observed=start
            if a:a.send('set_property','pause',False)
            warm_at=0.
            while True:
                if warm_next is not None and time.monotonic()>=warm_at:
                    warm_next();warm_at=time.monotonic()+.4
                k=g['event_key'](0)
                if k in ('q','esc'):return 3
                if g['size']()!=(pipe.cols,pipe.rows):raise ValueError('Terminal resized; reopen video')
                if k==' ':
                    paused=not paused
                    if paused:pause_start=time.monotonic()
                    elif pause_start is not None:pause_total+=time.monotonic()-pause_start;pause_start=None
                    if a:a.send('set_property','pause',paused)
                    elif paused:pause_at=time.monotonic()
                    else:start+=time.monotonic()-pause_at
                if k=='m':
                    settings[1]=not settings[1]
                    if a:a.send('set_property','mute',settings[1])
                if k in ('9','0'):
                    settings[0]=max(0,min(100,settings[0]+(5 if k=='0' else -5)))
                    if a:a.send('set_property','volume',settings[0])
                now=time.monotonic()
                if a:
                    rc=a.proc.poll()
                    if rc is not None:
                        if rc:raise ValueError('Audio playback failed')
                        break
                    pos=a.poll()
                    if pos is None:pos=0.
                    if pos!=lastpos:lastpos=pos;advance=observed=now
                    if paused:advance=observed=now
                    elif now-advance>12:raise ValueError('Audio clock stalled')
                    # Interpolate briefly between mpv property notifications.
                    if not paused and lastpos>=0:pos+=min(.10,max(0,now-observed))
                else:
                    pos=(pause_at if paused else now)-start
                    if pos>=item['duration']:break
                i=max(0,min(len(frames)-1,int((pos-item['offset'])*fps)))
                if i!=last and not paused:
                    attempted+=1;t=time.monotonic();ok=display(i,select_record(frames,i,last,ok))
                    if ok:written+=1
                    busy+=time.monotonic()-t;last=i
                    if consecutive>=3:
                        if hasattr(pipe,'tune'):pipe.tune(0.,1.)
                        raise ValueError('Terminal cannot finish frames. Adaptive HD will lower its next-session target; reopen video.')
                time.sleep(.006)
        completed=True
        return 0
    finally:
        end=time.monotonic()
        if a:a.close()
        elapsed=max(.01,end-(wall_start or start)-pause_total-(end-pause_start if pause_start is not None else 0))
        rate=min(fps,(written+int(first_ok))/elapsed);load=min(1.,busy/elapsed)
        if completed and elapsed>=2 and len(frames)>=fps*2:pipe.tune(rate,load)
        with stats.open('a') as f:f.write(f"source={item['height']}p | cached={len(frames)} | viewport={item['w']}x{item['h']} | samples={item['sw']}x{item['sh']} | rgb-step={item['step']} | target={fps} | offered={attempted/elapsed:.1f} | written={rate:.1f} | writer={load*100:.0f}% | full={counts[0]} | delta={counts[1]} | bridge={counts[2]} | incomplete={failed} | bytes={bytes_written}\n")

def run(g,url,quality,force_fallback,locked,ad,no_zoom,full_buffer=True,source='1800'):
    quality,source,locked='balanced','1080',False
    app=g['APP'];stats=app/'playback.log.stats';log=g['BUFFER_LOG'];ad=g['new_ad_session']()
    encoder=app/'prerender-v57'
    if not encoder.is_file():raise ValueError('Native pre-render encoder missing; reinstall update.')
    stats.write_text('V6.3 Adaptive HD: completed terminal writes, not physical screen refresh\n')
    try:
        with tempfile.TemporaryDirectory(prefix='roll-',dir=app) as tmp:
            folder=Path(tmp);phase=time.monotonic();info=None
            if Path(url).is_file():
                local=Path(url).resolve();title=local.name;inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?'];height=None;expected=probe(local)[0]
            else:
                info=g['buffered_metadata'](url,folder,phase,ad,source);title=g['clean'](info.get('title') or 'Video');height=int(info['height']);expected=float(info['duration'])
                try:inputs,maps,_,_=g['remote_inputs'](info,0)
                except ValueError:
                    local=g['full_buffer_download'](url,info,folder,phase,ad)
                    inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?']
            # Single adaptive HD profile; font density learns between sessions.
            old_pref=g['preferred_columns'];goal=profile_columns(app)
            g['preferred_columns']=lambda q,l=False:goal
            try:
                with g['zoom'](not no_zoom,quality,locked):
                    cols,rows=g['size']();fps=profile_fps(app);step=4
                    pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step,expected);pipe.start();fd=None
                    try:
                        pending=[];settings=[100,False];started=False;retried=False
                        warm=None;previous_geometry=None
                        audio_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='next-audio')
                        def warm_next():
                            nonlocal warm
                            if warm is not None:return
                            if not pending:
                                try:pending.append(pipe.ready.get_nowait())
                                except queue.Empty:return
                            nxt=pending[0]
                            if nxt['audio']:
                                warm=(nxt['media'],audio_pool.submit(Audio,pipe,nxt['media'],*tuple(settings)))
                        with g['raw_ui']():
                            while True:
                                tick=-1;wait=time.monotonic();shown_wait=False
                                while not pending or (not started and sum(x['duration'] for x in pending)<START and len(pending)<3):
                                    try:pending.append(pipe.ready.get(timeout=.1))
                                    except queue.Empty:pass
                                    if pipe.done.is_set() and pipe.ready.empty():break
                                    if g['event_key'](0) in ('q','esc'):return 130
                                    now=time.monotonic()
                                    if int(now)!=tick and (not started or now-wait>=2):
                                        sec=sum(x['duration'] for x in pending)
                                        eta='';elapsed=now-wait
                                        if not started and sec>0 and elapsed>1:eta=f' | ETA ~{max(0,START-sec)*elapsed/sec:.0f}s'
                                        g['prep_screen'](title,(f'Pre-rendered {sec:.1f}s / {START}s'+eta) if not started else 'Preparing next local segment',wait,folder,ad);tick=int(now);shown_wait=True
                                if not pending:
                                    if pipe.error:
                                        if not started and info and not retried:
                                            retried=True;pipe.close()
                                            for pat in ('media-*.mkv','frames-*.bin'):
                                                for f in folder.glob(pat):f.unlink(missing_ok=True)
                                            local=g['full_buffer_download'](url,info,folder,time.monotonic(),ad)
                                            pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step,expected);pipe.start();continue
                                        raise ValueError(pipe.error)
                                    break
                                if fd is None:
                                    fd=os.open('/dev/tty',os.O_RDWR|os.O_NONBLOCK)
                                    pipe.sync=detect_sync(fd);pipe.sync_capable=pipe.sync
                                    with stats.open('a') as out:out.write('Presentation: '+('synchronized' if pipe.sync else 'compatibility')+'\n')
                                item=pending.pop(0)
                                geom=(item['w'],item['h'])
                                clear_first=not started or shown_wait or previous_geometry!=geom
                                previous_geometry=geom
                                preloaded=None
                                if warm is not None:
                                    if warm[0]!=item['media']:raise ValueError('Unexpected audio preload order')
                                    preloaded=warm[1];warm=None
                                started=True
                                rc=playback(g,pipe,item,fd,settings,stats,clear_first,preloaded,warm_next)
                                item['cache'].unlink(missing_ok=True);item['media'].unlink(missing_ok=True)
                                if rc:return rc
                                if not pending:
                                    try:pending.append(pipe.ready.get_nowait())
                                    except queue.Empty:pass
                        return 0
                    finally:
                        if fd is not None:
                            try:draw(fd,b'\x18\x1b[0m'+(SYNC_END if getattr(pipe,'sync',False) else b'')+b'\x1b[2J\x1b[H\x1b[?25h]')
                            finally:os.close(fd)
                        try:
                            pipe.close()
                        finally:
                            if 'audio_pool' in locals():
                                audio_pool.shutdown(wait=True,cancel_futures=True)
                                if warm is not None and not warm[1].cancelled():
                                    try:warm[1].result().close()
                                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
                        try:shutil.copyfile(folder/'pipeline.log',log)
                        except OSError:pass
                        if not no_zoom and .8*goal<=cols<=1.2*goal:save_profile(app,goal,pipe.observations)
            finally:g['preferred_columns']=old_pref
    except (g['BufferCancelled'],KeyboardInterrupt):return 130
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,StopIteration) as e:
        g['clear']();print('Pre-render playback failed: '+g['clip'](str(e),140));print('Local log: '+str(log));input('Enter to return…');return 2

def handoff_test():
    from concurrent.futures import Future
    global draw,Audio
    original_draw,original_audio=draw,Audio
    events=[]
    class FakeAudio:
        def __init__(self,*args):
            self.proc=self
            self.closed=False
        def poll(self):return None
        def send(self,*args):events.append(args)
        def close(self):self.closed=True
    try:
        draw=lambda fd,data:events.append(data) or True
        show=lambda i,delta:events.append((i,delta)) or True
        assert first_picture(1,show,True)
        assert events==[b'\x18\x1b[0m\x1b[2J',(0,False)]
        events.clear()
        for _ in range(5):assert first_picture(1,show,False)
        assert events==[(0,False)]*5
        events.clear()
        Audio=FakeAudio
        f=Future();a=FakeAudio();f.set_result(a)
        assert ready_audio(None,None,[73,True],f) is a
        assert events==[('set_property','volume',73),('set_property','mute',True)]
        f=Future();f.set_exception(ValueError('test preload failure'))
        assert isinstance(ready_audio(None,None,[73,True],f),FakeAudio)
    finally:
        draw,Audio=original_draw,original_audio
    print('Segment handoff: no intervening screen clears; audio reuse and fallback passed.')

def calibration_test():
    def r(w,f,stable=True):
        return dict(columns=w,w=w,h=w//2,fps=f,writes=f,prep_fps=50,load=.4,stable=stable)
    assert choose_candidate([r(144,30),r(240,24),r(320,20)])['w']==240
    assert choose_candidate([r(144,20),r(240,15)])['fps']==20
    assert choose_candidate([r(240,24,False),r(144,24)])['w']==144
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp);assert profile_columns(p)==144 and profile_fps(p)==24
        d=dict(r(240,30),schema=2)
        (p/'benchmark-hd-v63.json').write_text(json.dumps(d))
        assert profile_fps(p)==30 and profile_columns(p)==240
        save_profile(p,240,[(10,.95),(10,.95)])
        assert profile_columns(p)<240
        save_profile(p,240,[(24,.2),(24,.2)])
        assert profile_columns(p)==240
    print('Calibration selection, persistence, adaptive cap and safe defaults passed.')

def selftest(encoder):
    global SEG
    handoff_test();calibration_test()
    SEG=1
    assert next_columns(192,[(24,.35),(24,.40)])==208
    assert next_columns(192,[(11,.9),(12,.8)])<192
    assert next_columns(192,[(24,.7),(24,.7)])==192
    assert next_level(1,24,.3)==0 and next_level(1,12,.9)==2
    assert next_level(3,10,.99)==3
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);src=d/'test.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=24:duration=4','-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-preset','ultrafast','-g','24','-c:a','aac','-shortest',str(src)],check=True)
        sample,idx,w,h,rate=prepare_benchmark_frames(src,encoder,d,144,50)
        assert len(idx)>=90 and w>0 and h>0 and rate>0
        sample.unlink()
        p=Pipeline(d,encoder,['-i',str(src)],['-map','0:v:0','-map','0:a:0'],192,60,24,1080,4)
        p.start();count=0
        try:
            while not p.done.is_set() or not p.ready.empty():
                try:item=p.ready.get(timeout=.2)
                except queue.Empty:continue
                assert item['height']==1080 and item['audio'] and len(item['index'])>=20
                with item['cache'].open('rb') as f:
                    for pair in item['index']:
                        for off,n in pair:
                            if n:f.seek(off);zlib.decompress(f.read(n))
                item['media'].unlink();item['cache'].unlink();count+=1
            assert not p.error,p.error
            assert count>=3,count
        finally:p.close()
    print('1080p rolling frame-cache and adaptive controller tests passed.')
if __name__=='__main__':
    import sys
    selftest(Path(sys.argv[1]))
