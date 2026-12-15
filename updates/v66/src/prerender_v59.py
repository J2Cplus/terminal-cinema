import json,math,os,queue,re,select,shutil,signal,socket,struct,subprocess,tempfile,threading,time,zlib,fcntl,termios,statistics
from collections import deque
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
SEG=6
START=15
MAX_READY=3
TEMP_LIMIT=512*1024*1024
FREE_FLOOR=192*1024*1024
RESUME_LIMIT=30.0

def folder_usage(folder):
    total=0
    for path in folder.iterdir():
        try:
            if path.is_file():total+=path.stat().st_size
        except FileNotFoundError:pass
    return total

class ResumeLedger:
    """Conservative one-retry recovery: verify exact consumed packet streams.

    The refreshed stream is prepared from the start, never seeked approximately.
    Already played segments are discarded only after identity is proven. The
    retry cost is bounded to a short prefix; changed encodings are rejected.
    """
    def __init__(self):self.entries=[];self.seconds=0.;self.valid=True;self.cursor=0
    @staticmethod
    def identity(item):
        return (item.get('stream_signature'),round(item['duration'],3),round(item['offset'],3),len(item['index']))
    def record(self,item):
        if not self.valid:return
        self.seconds+=item['duration'];signature=self.identity(item)
        if self.seconds>RESUME_LIMIT or not signature[0]:self.valid=False;self.entries.clear();return
        self.entries.append(signature)
    def begin(self):
        if not self.valid or not self.entries:raise ValueError('Playback prefix cannot be safely verified; reopen video')
        self.cursor=0
    def pending(self):return self.cursor<len(self.entries)
    def verify(self,item):
        if not self.pending() or self.identity(item)!=self.entries[self.cursor]:raise ValueError('Refreshed stream differs from played prefix; reopen video')
        self.cursor+=1


def atomic_json(path,data):
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name+'-')
    try:
        with os.fdopen(fd,'w') as f:json.dump(data,f);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def benchmark_profile(app):
    try:
        d=json.loads((app/'benchmark-hd-v65.json').read_text())
        if d['schema']!=2 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()
        for k in ('w','h','writes','prep_fps','load'):
            if not isinstance(d[k],(int,float)) or not math.isfinite(d[k]) or d[k]<0:raise ValueError()
        if not isinstance(d['stable'],bool):raise ValueError()
        return d
    except (OSError,ValueError,TypeError,KeyError,OverflowError):return None

def profile_columns(app):
    d=benchmark_profile(app)
    base=int(d['columns']) if d else 144
    try:return max(min(80,base),min(320,int(json.loads((app/'adaptive-hd-v65.json').read_text())['columns'])))
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        return base

def profile_fps(app):
    d=benchmark_profile(app)
    return int(d['fps']) if d else 24

def benchmark_status(app):
    d=benchmark_profile(app)
    if not d:return 'Not calibrated. Launch YouTube in Termux to begin.'
    return (f"Adaptive HD | source 1080p | target {d['fps']} FPS\n"
            f"Calibrated baseline: {d['columns']} columns | adaptive detail target: {profile_columns(app)}\n"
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
    encoder=Path(g.get('CODE_ROOT',app))/'prerender-v57';results=[];seen=set()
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
            if len(seen)==1:
                # Requested zoom goals carry no information when the viewport did not change.
                chosen=dict(chosen,columns=max(40,min(320,chosen['actual_columns'])))
            chosen=dict(chosen,schema=2,source='1080',trials=results,calibrated_at=int(time.time()))
            atomic_json(app/'benchmark-hd-v65.json',chosen)
            (app/'adaptive-hd-v65.json').unlink(missing_ok=True)
    finally:
        g['preferred_columns']=old;g['clear']()
    print(benchmark_status(app),flush=True)
    time.sleep(1.1)

def next_columns(cols,observations):
    if not observations:return cols
    if observations[-1][1]>.94:return max(80,int(cols*.72))
    if len(observations)<2:return cols
    recent=observations[-6:]
    if sum(busy>.82 or (fps<19 and busy>.65) for fps,busy in recent)*2>=len(recent):
        return max(80,int(cols*.88))
    if all(fps>=22 and busy<.53 for fps,busy in recent):
        return min(320,cols+16)
    return cols

def runtime_level(level,observations):
    recent=observations[-3:]
    fps,busy=recent[-1]
    if busy>.92:return min(4,level+2)
    if busy>.82 or (fps<19 and busy>.65):return min(4,level+1)
    if len(recent)>=3 and all(f>=22 and b<.25 for f,b in recent):return max(0,level-1)
    return level

def next_level(level,fps,busy):
    if fps<18 or busy>.85:return min(3,level+1)
    if fps>=22 and busy<.55:return max(0,level-1)
    return level

def save_profile(app,cols,observations,demand=()):
    path=app/'adaptive-hd-v65.json'
    d=benchmark_profile(app);base=int(d['columns']) if d else 144
    target=next_columns(cols,observations)
    # Never extend the probe without three healthy segments and a real
    # completed-frame rate near target. Back off immediately under pressure.
    if target>cols and (len(observations)<3 or not all(f>=22 and b<.25 for f,b in observations[-3:]) or len(demand)<3 or not all(demand[-3:])):
        target=cols
    if target<cols and cols>base:target=min(base,target)
    target=min(320,target)
    try:
        atomic_json(path,{'columns':target,'last_observations':observations[-6:]})
    except OSError:pass

def probe(path, validate_audio_packets=False, video_duration_only=False):
    count_packets = ['-count_packets'] if validate_audio_packets else []
    d=json.loads(subprocess.check_output(['ffprobe','-v','error',*count_packets,'-show_streams','-show_format','-of','json',str(path)],timeout=20))
    v=next(x for x in d['streams'] if x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic'))
    dur=float(d['format']['duration']);origin=float(d['format'].get('start_time') or 0)
    if video_duration_only:
        try:
            vd=float(v.get('duration'))
            if math.isfinite(vd) and vd>0:dur=vd
        except (ValueError,TypeError):pass
    offset=max(0,float(v.get('start_time') or origin)-origin)
    if not math.isfinite(dur) or dur<=0:raise ValueError('Invalid segment duration')
    try:
        a,b=map(float,v.get('display_aspect_ratio','').split(':'));aspect=a/b
    except (ValueError,ZeroDivisionError):aspect=int(v['width'])/int(v['height'])
    audio = next((x for x in d['streams'] if x.get('codec_type') == 'audio'), None)
    has_audio = audio is not None and (
        not validate_audio_packets or int(audio.get('nb_read_packets') or 0) > 0
    )
    return dur,int(v['height']),has_audio,offset,aspect

def cell_ratio(cols,rows):
    try:
        r,c,px,py=struct.unpack('HHHH',fcntl.ioctl(1,termios.TIOCGWINSZ,b'\0'*8))
        if (c,r)==(cols,rows) and px>0 and py>0:
            ratio=(px/c)/(py/r)
            if .25<=ratio<=1.:return ratio
    except (OSError,ValueError,struct.error):pass
    return .5

def geometry(cols,rows,aspect,ratio=None):
    if cols<20 or rows<8:raise ValueError('Terminal too small')
    aspect=max(.2,min(5,aspect))/(2*(ratio if ratio is not None else cell_ratio(cols,rows)));w=min(cols-2,512);h=min((rows-2)*2,512)
    if w/h>aspect:w=max(2,int(h*aspect))
    else:h=max(2,int(w/aspect)//2*2)
    return w,h,(cols-w)//2+1,(rows-h//2)//2+1

def decode_record(compressed,w,h):
    limit=w*h*48+4096
    if len(compressed)>limit+limit//100+128:raise ValueError('Frame cache record exceeds compressed size limit')
    d=zlib.decompressobj()
    try:data=d.decompress(compressed,limit+1)
    except zlib.error as e:raise ValueError('Invalid compressed frame cache') from e
    if len(data)>limit or d.unconsumed_tail or d.unused_data or not d.eof:
        raise ValueError('Frame cache record exceeds limit or is incomplete')
    return data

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
        self.cols=cols;self.rows=rows;self.cell_ratio=cell_ratio(cols,rows);self.fps=fps;self.height=height;self.step=step;self.level=1;self.observations=[]
        self.ready=queue.Queue(MAX_READY);self.stop=threading.Event();self.done=threading.Event()
        self.error=None;self.children=set();self.lock=threading.Lock();self.log=(folder/'pipeline.log').open('wb');self.seconds=0;self.video_seconds=0.;self.expected_duration=expected_duration;self.demand=[];self.peak_temp_bytes=0;self.resume_verify=False;self.transcode_segments=False
    def tune(self,rate,busy,demand=False):
        self.observations.append((rate*24/self.fps,busy));self.demand.append(bool(demand))
        self.level=runtime_level(self.level,self.observations)
    def spawn(self,args,**kw):
        with self.lock:
            if self.stop.is_set():raise InterruptedError()
            kw.setdefault('stdin',subprocess.DEVNULL)
            p=subprocess.Popen(args,stderr=self.log,start_new_session=True,**kw);self.children.add(p);return p
    def forget(self,p):
        with self.lock:self.children.discard(p)
    def start(self):
        # Optional isolated long-GOP experiment. Production retains lossless copy.
        codec=['-c','copy'] if not self.transcode_segments else ['-c:v','libx264','-preset','ultrafast','-crf','16','-threads','2','-force_key_frames',f'expr:gte(t,n_forced*{SEG})','-c:a','copy']
        self.download=self.spawn(['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-xerror','-y',*self.inputs,*self.maps,*codec,'-f','segment','-segment_time',str(SEG),'-reset_timestamps','1','-segment_format','matroska',str(self.folder/'media-%06d.mkv')],stdout=subprocess.DEVNULL)
        self.monitor=threading.Thread(target=self.throttle,daemon=True);self.monitor.start()
        self.worker=threading.Thread(target=self.produce,daemon=True);self.worker.start()
    def throttle(self):
        stopped=False
        while not self.stop.wait(.025):
            if self.done.is_set():return
            try:
                if shutil.disk_usage(self.folder).free<FREE_FLOOR:
                    self.fail_budget('Low storage: preparation stopped');return
                files=list(self.folder.glob('media-*.mkv'));count=len(files)
                disk=folder_usage(self.folder);self.peak_temp_bytes=max(self.peak_temp_bytes,disk)
                if disk>TEMP_LIMIT:
                    self.fail_budget('Temporary media exceeded 512 MiB safety budget');return
                if self.download.poll() is not None:continue
                # Use count hysteresis only; disk pressure stops the session
                # instead of deadlocking a downloader before its next keyframe.
                if count>=6 and not stopped:os.killpg(self.download.pid,signal.SIGSTOP);stopped=True
                elif count<=3 and stopped:os.killpg(self.download.pid,signal.SIGCONT);stopped=False
            except OSError:return
    def fail_budget(self,message):
        self.error=message;self.stop.set()
        with self.lock:children=list(self.children)
        for child in children:
            if child.poll() is None:
                try:os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError:pass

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
                self.seconds+=item['duration'];self.video_seconds+=len(item['index'])/self.fps;i+=1
            if not self.stop.is_set() and self.expected_duration is not None:
                tolerance=max(.75,min(2.,self.expected_duration*.01))
                if min(self.seconds,self.video_seconds)<self.expected_duration-tolerance:
                    self.error=f'Incomplete video transfer: {self.video_seconds:.1f}s video of {self.expected_duration:.1f}s expected. Reopen to retry.'
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,StopIteration) as e:
            if not self.stop.is_set():self.error=self.error or str(e)
        finally:self.done.set()
    def stream_signature(self,media):
        cmd=['ffmpeg','-nostdin','-v','error','-xerror','-protocol_whitelist','file,pipe','-i',str(media),'-map','0:v:0','-map','0:a:0?','-c','copy','-f','streamhash','-hash','sha256','pipe:1']
        child=self.spawn(cmd,stdout=subprocess.PIPE)
        try:
            data,_=child.communicate(timeout=15)
            if child.returncode or len(data)>1024 or not re.search(rb'(?m)^0,v,SHA256=[a-f0-9]{64}$',data):return None
            return data.decode('ascii').strip()
        except (OSError,ValueError,subprocess.SubprocessError):return None
        finally:
            if child.poll() is None:child.kill();child.wait()
            self.forget(child)

    def prepare(self,media,i):
        duration,height,audio,offset,aspect=probe(media, validate_audio_packets=True)
        signature=self.stream_signature(media) if self.resume_verify and self.video_seconds<RESUME_LIMIT else None
        if self.height is not None and height!=self.height:raise ValueError('HD source changed')
        w,h,x,y=geometry(self.cols,self.rows,aspect,self.cell_ratio)
        path=self.folder/f'frames-{i:06d}.bin'
        level=self.level;step=(2,4,6,8,8)[level]
        # Preserve the physical viewport. Only the emergency tier sacrifices spatial samples.
        sample=(1.,1.,1.,.72,.50)[level]
        sw=max(2,int(w*sample));sh=max(2,int(h*sample)//2*2)
        vf=f'fps={self.fps},scale={sw}:{sh}:flags=lanczos+accurate_rnd'
        if (sw,sh)!=(w,h):vf+=f',scale={w}:{h}:flags=neighbor'
        vf+=',setsar=1'
        # Exact native file cap plus continuous aggregate monitor. The reserved
        # margin reduces overshoot by concurrent media writers; aggregate quota
        # remains a monitored soft bound rather than an OS filesystem quota.
        cap=min(TEMP_LIMIT-folder_usage(self.folder)-16*1024*1024,shutil.disk_usage(self.folder).free-FREE_FLOOR)
        if cap<4096:raise ValueError('Insufficient frame-cache storage budget')
        p=self.spawn(['ffmpeg','-nostdin','-v','error','-xerror','-threads','2','-i',str(media),'-map','0:v:0','-an','-sn','-dn','-filter_threads','2','-vf',vf,'-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdout=subprocess.PIPE)
        q=None
        try:
            q=self.spawn([str(self.encoder),str(w),str(h),str(x),str(y),str(step),str(path)],stdin=p.stdout,stdout=subprocess.DEVNULL,env=dict(os.environ,TERMINAL_CINEMA_CACHE_LIMIT=str(cap)));p.stdout.close()
            while q.poll() is None:
                if self.stop.wait(.15):raise InterruptedError()
                if shutil.disk_usage(self.folder).free<FREE_FLOOR:raise ValueError('Insufficient frame-cache storage')
            if q.returncode==4:raise ValueError('Frame cache reached reserved storage limit')
            if q.returncode or p.wait(timeout=15):raise ValueError('Frame encoding failed')
            idx=index_frames(path)
            if len(idx)/self.fps < duration-offset-max(.75,2/self.fps):raise ValueError('Incomplete video coverage in prepared segment')
        finally:
            for c in (p,q):
                if c is not None:
                    if c.poll() is None:c.kill();c.wait()
                    self.forget(c)
        return dict(media=media,cache=path,index=idx,duration=duration,height=height,audio=audio,offset=offset,w=w,h=h,sw=sw,sh=sh,step=step,level=level,ready_at=time.monotonic(),stream_signature=signature)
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

_write_metrics=threading.local()

def draw(fd,data,timeout=.35):
    start=time.monotonic();deadline=start+timeout;v=memoryview(data)
    progressive=timeout==1.25
    idle=start+.35 if progressive else deadline
    cancel=getattr(_write_metrics,'cancel',None)
    while v:
        if cancel is not None and cancel.is_set():return False
        left=min(deadline,idle)-time.monotonic()
        if left<=0:return False
        if not select.select([], [fd], [], min(left,.025) if cancel is not None else left)[1]:
            if cancel is not None:continue
            return False
        try:n=os.write(fd,v[:32768])
        except (BlockingIOError,InterruptedError):continue
        if n<=0:return False
        _write_metrics.accepted=getattr(_write_metrics,'accepted',0)+n
        v=v[n:]
        if progressive:idle=time.monotonic()+.35
    return True

class Audio:
    def __init__(self,pipe,media,volume,muted):
        self.pipe=pipe;self.sock=None;self.proc=None;self.pos=None;self.buf=b'';self.next_clock_query=0.
        self.eof_at=None;self.ipc_ended=False;self.request_id=6304;self.request_pending=None;self.clock_rtt_ms=0.;self.cache_paused=False;self.backward_replies=0;self.last_sample_at=None;self.max_clock_rtt_ms=0.;self.spawn_at=time.monotonic();self.connected_at=None
        self.path=pipe.folder/('a'+media.stem[-6:]+'.sock');self.path.unlink(missing_ok=True)
        self.proc=pipe.spawn(['mpv','--no-config','--vid=no','--ao=opensles','--no-terminal','--input-terminal=no','--pause=yes',f'--volume={volume}',f'--mute={"yes" if muted else "no"}',f'--input-ipc-server={self.path}','--',str(media)],stdout=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                if getattr(self.pipe,'stop',None) is not None and self.pipe.stop.is_set():raise InterruptedError('Audio startup cancelled')
                if self.proc.poll() is not None:raise ValueError('Audio could not open')
                s=socket.socket(socket.AF_UNIX);s.settimeout(.25)
                try:s.connect(str(self.path));self.sock=s;break
                except OSError:s.close();time.sleep(.05)
            if self.sock is None:raise ValueError('Audio IPC unavailable')
            self.connected_at=time.monotonic();self.sock.settimeout(.035)
            self.send('observe_property',1,'time-pos');self.send('observe_property',2,'paused-for-cache')
        except BaseException:self.close();raise
    def send(self,*args):
        if self.ipc_ended or self.eof_at is not None:return
        self.sock.sendall((json.dumps({'command':list(args)})+'\n').encode())
    def finish_ipc(self):
        # mpv announces natural EOF before closing clients and draining audio.
        # Keep the playback loop running until the process has actually exited.
        if self.eof_at is None:
            try:self.proc.wait(timeout=.25)
            except subprocess.TimeoutExpired:
                raise ValueError('Audio IPC ended while mpv was running')
        self.ipc_ended=True
        return self.pos

    def poll(self):
        now=time.monotonic()
        if self.eof_at is not None and now-self.eof_at>3.:
            raise ValueError('Audio did not exit after end of file')
        if self.ipc_ended:return self.pos

        query_failed=False
        pending=getattr(self,'request_pending',None)
        if self.eof_at is None and now>=self.next_clock_query and (pending is None or now-pending[1]>.35):
            self.next_clock_query=now+.10
            self.request_id=getattr(self,'request_id',6304)+1
            self.request_pending=(self.request_id,now)
            try:self.sock.sendall((json.dumps({'command':['get_property','time-pos'],'request_id':self.request_id})+'\n').encode())
            except (BrokenPipeError,ConnectionResetError):
                # Read any buffered end-file event before classifying closure.
                query_failed=True
        for _ in range(8):
            if not select.select([self.sock],[],[],0)[0]:break
            try:data=self.sock.recv(65536)
            except ConnectionResetError:data=b''
            if not data:return self.finish_ipc()
            self.buf+=data
            if len(self.buf)>1048576:raise ValueError('Audio IPC response exceeded limit')
            while b'\n' in self.buf:
                line,self.buf=self.buf.split(b'\n',1)
                try:
                    o=json.loads(line)
                    if not isinstance(o,dict):continue
                    if o.get('event')=='end-file' and o.get('reason')=='eof':
                        if self.eof_at is None:self.eof_at=now
                    clock_event=o.get('event')=='property-change' and o.get('name')=='time-pos'
                    pending=getattr(self,'request_pending',None)
                    clock_reply=bool(pending and o.get('request_id')==pending[0] and o.get('error')=='success')
                    if clock_reply:
                        self.clock_rtt_ms=(time.monotonic()-pending[1])*1000;self.request_pending=None
                        self.max_clock_rtt_ms=max(getattr(self,'max_clock_rtt_ms',0.),self.clock_rtt_ms)
                    value=o.get('data')
                    if o.get('event')=='property-change' and o.get('name')=='paused-for-cache':self.cache_paused=value is True
                    if (clock_event or clock_reply) and type(value) in (int,float) and 0<=value<=1000000 and math.isfinite(value):
                        if self.pos is None or value>=self.pos:
                            self.pos=float(value);self.last_sample_at=time.monotonic();self.backward_replies=0
                        elif clock_reply and self.pos-value>.5:
                            # Only independent current query replies qualify, not
                            # delayed property events. There is no seek UI here.
                            self.backward_replies=getattr(self,'backward_replies',0)+1
                            if self.backward_replies>=3:raise RuntimeError('Audio clock discontinuity; reopen video')
                except (ValueError,TypeError,OverflowError):pass
        if query_failed:return self.finish_ipc()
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

def detect_sync(fd,unrelated=None):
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
        reply=re.search(rb'\x1b\[\?2026;[0-4]\$y',data)
        if reply:
            other=data[:reply.start()]+data[reply.end():]
            if b'q' in other.lower() or b'\x03' in other:raise KeyboardInterrupt()
            if unrelated is not None:unrelated(other)
            return sync_reply(reply.group())
        if data in (b'q',b'Q',b'\x03'):raise KeyboardInterrupt()
    if data:
        if b'q' in data.lower() or b'\x03' in data:raise KeyboardInterrupt()
        if unrelated is not None:unrelated(data)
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
            cancel=getattr(_write_metrics,'cancel',None);_write_metrics.cancel=None
            try:draw(fd,b'\x18\x1b[0m'+SYNC_END,.10)
            finally:_write_metrics.cancel=cancel
    return ok,ok

class FrameOutput:
    """One in-flight frame plus a single replaceable pending frame.

    Only this worker touches frame records and terminal output during playback.
    The caller joins it before closing the cache, drawing UI or changing FDs.
    """
    def __init__(self,frames,display):
        self.frames=frames;self.display=display;self.cv=threading.Condition()
        self.cancel=threading.Event();self.pending=None;self.active=False;self.closed=False
        self.error=None;self.last=-1;self.valid=False;self.coalesced=0;self.max_pending=0
        self.busy=0.;self.success=0;self.first_ok=False;self.attempts=0;self.last_completed=-1
        self.thread=threading.Thread(target=self.loop,name='terminal-output');self.thread.start()
    def submit(self,i):
        with self.cv:
            if self.error:raise self.error
            if self.closed:raise RuntimeError('Terminal writer stopped')
            if self.pending is not None:self.coalesced+=1
            self.pending=i;self.max_pending=1;self.cv.notify_all()
    def check(self):
        with self.cv:
            if self.error:raise self.error
    def idle(self):
        with self.cv:return self.pending is None and not self.active
    def discard(self):
        with self.cv:
            if self.pending is not None:self.pending=None;self.coalesced+=1
    def loop(self):
        _write_metrics.cancel=self.cancel
        try:
            while True:
                with self.cv:
                    self.cv.wait_for(lambda:self.closed or self.pending is not None)
                    if self.closed and self.pending is None:return
                    i=self.pending;self.pending=None;self.active=True
                try:
                    t=time.monotonic();slot=select_record(self.frames,i,self.last,self.valid)
                    self.valid=self.display(i,slot);self.last=i;self.attempts+=1
                    if self.valid:self.last_completed=i
                    if i==0:self.first_ok=self.valid
                    else:
                        self.busy+=time.monotonic()-t;self.success+=int(self.valid)
                finally:
                    with self.cv:self.active=False;self.cv.notify_all()
        except BaseException as exc:
            with self.cv:self.error=exc;self.pending=None;self.closed=True;self.cv.notify_all()
        finally:_write_metrics.cancel=None
    def close(self,drain=False):
        with self.cv:
            self.closed=True
            if not drain:
                self.cancel.set();self.pending=None
            self.cv.notify_all()
        # draw() and decode_record() are bounded; do not close their FD/cache
        # while in use. Normal shutdown drains only the newest pending frame.
        self.thread.join(3.0)
        if self.thread.is_alive():
            self.cancel.set();self.thread.join()
        self.check()


def audio_estimate(pos,observed,now,paused,limit=.35):
    if paused:return pos
    return pos+min(limit,max(0.,now-observed))

class ClockCadence:
    def __init__(self):self.gaps=deque(maxlen=6)
    def observe(self,seconds):
        if 0<seconds<=.35:self.gaps.append(seconds)
    def reset(self):self.gaps.clear()
    @property
    def limit(self):
        if len(self.gaps)<3:return .35
        return min(.35,max(.10,max(self.gaps)+.025))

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
    a=None;output=None;frames=item['index'];fps=pipe.fps;counts=[0,0,0];failed=0;bytes_written=0;consecutive=0;first_ok=False
    start=time.monotonic();wall_start=None;pause_start=None;pause_total=0.;completed=False;paused=False;last=-1;ok=False;written=attempted=0;busy=0.;lastpos=None;advance=start;observed=start;clock_updates=0;max_clock_gap=0.;unchanged=payload_writes=accepted=skipped=0;intervals=deque(maxlen=4096);cache_ms=writer_ms=0.;last_write=None;cadence=ClockCadence();peak_clock_rtt=0.;last_completed=-1;audio_ready_ms=0.;audio_first_sample_ms=None;audio_socket_ms=None
    try:
        if item['audio']:
            if getattr(pipe,'async_output',False):
                # Starting/preloading mpv must not prevent Q from being read.
                with ThreadPoolExecutor(max_workers=1,thread_name_prefix='audio-ready') as pool:
                    future=pool.submit(ready_audio,pipe,item['media'],settings,preloaded)
                    while not future.done():
                        if g['event_key'](0) in ('q','esc'):
                            pipe.stop.set()
                            try:future.result().close()
                            except (OSError,ValueError,InterruptedError,RuntimeError,subprocess.SubprocessError):pass
                            return 3
                        time.sleep(.015)
                    a=future.result()
            else:a=ready_audio(pipe,item['media'],settings,preloaded)
        if a:
            audio_ready_ms=(time.monotonic()-start)*1000
            if getattr(a,'connected_at',None) is not None:audio_socket_ms=(a.connected_at-a.spawn_at)*1000
        with item['cache'].open('rb') as f:
            counts=[0,0,0];failed=0;bytes_written=0
            def display(i,slot):
                nonlocal failed,bytes_written,consecutive,unchanged,payload_writes,accepted,cache_ms,writer_ms,last_write,last_completed
                decode_at=time.monotonic()
                off,n=frames[i][int(slot)];f.seek(off)
                cap=item['w']*item['h']*48+4096
                if not 0<n<=cap+cap//100+128:raise ValueError(f'Invalid cache size at frame {i}')
                prefix=b'' if slot else b'\x18\x1b[0m'+(SYNC_END if getattr(pipe,'sync_capable',False) and not getattr(pipe,'sync',False) else b'')
                try:
                    data=prefix+decode_record(f.read(n),item['w'],item['h'])
                except (zlib.error,ValueError) as exc:
                    raise ValueError(f'Frame cache is corrupt at frame {i}, record {int(slot)}') from exc
                cache_ms+=(time.monotonic()-decode_at)*1000
                _write_metrics.accepted=0;t0=time.monotonic()
                good,pipe.sync=present_frame(fd,data,getattr(pipe,'sync',False))
                t1=time.monotonic();writer_ms+=(t1-t0)*1000;accepted+=_write_metrics.accepted
                if good:
                    counts[int(slot)]+=1;bytes_written+=len(data);consecutive=0;last_completed=i
                    if data:
                        payload_writes+=1
                        if last_write is not None:intervals.append((t1-last_write)*1000)
                        last_write=t1
                    else:unchanged+=1
                else:failed+=1;consecutive+=1
                if consecutive>=3:raise ValueError('Terminal cannot finish frames. Reopen video after lowering terminal load.')
                return good
            try:
                if getattr(pipe,'async_output',False):
                    if clear_first:draw(fd,b'\x18\x1b[0m\x1b[2J')
                    output=FrameOutput(frames,display);output.submit(0)
                    while not output.idle():
                        output.check()
                        if g['event_key'](0) in ('q','esc'):return 3
                        time.sleep(.006)
                    output.check();first_ok=output.first_ok;ok=first_ok;last=0
                else:ok=first_picture(fd,display,clear_first);first_ok=ok;last=0
                start=time.monotonic();wall_start=start;advance=observed=start
                if a:a.send('set_property','pause',False)
                warm_at=0.
                while True:
                    if output is not None:output.check()
                    if warm_next is not None and time.monotonic()>=warm_at:
                        warm_next();warm_at=time.monotonic()+.4
                    k=g['event_key'](0)
                    if k in ('q','esc'):return 3
                    if g['size']()!=(pipe.cols,pipe.rows):raise ValueError('Terminal resized; reopen video')
                    if k==' ':
                        paused=not paused;cadence.reset()
                        if paused:
                            pause_start=time.monotonic()
                            if output is not None:output.discard()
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
                            if lastpos is None:raise ValueError('Audio ended before a valid playback clock was received')
                            a.close()
                            a = None
                            # The picture may extend past the last audio packet.
                            # Resume from at least the last scheduled frame.
                            position = max(0.0, lastpos or 0., last / fps + item['offset'])
                            start = now - position
                            if paused:pause_at = now
                            continue
                        pos=a.poll();now=time.monotonic();peak_clock_rtt=max(peak_clock_rtt,getattr(a,'max_clock_rtt_ms',0.))
                        if pos is not None and (lastpos is None or pos>lastpos):
                            if lastpos is not None and not paused:
                                max_clock_gap=max(max_clock_gap,now-observed);cadence.observe(now-observed)
                            if lastpos is None:audio_first_sample_ms=(now-start)*1000
                            clock_updates+=1;lastpos=pos;advance=observed=now
                        if paused:advance=observed=now
                        elif lastpos is None and now-advance>5:raise ValueError('Audio startup clock unavailable')
                        elif now-advance>12:raise ValueError('Audio clock stalled')
                        # Interpolate briefly between mpv property notifications.
                        pos=0. if lastpos is None else audio_estimate(lastpos,observed,now,paused or getattr(a,'cache_paused',False),cadence.limit)
                    else:
                        pos=(pause_at if paused else now)-start
                        if pos>=item['duration']:
                            if output is not None and last<len(frames)-1:
                                i=len(frames)-1;skipped+=max(0,i-last-1);attempted+=1;output.submit(i);last=i
                            break
                    i=max(0,min(len(frames)-1,int((pos-item['offset'])*fps)))
                    if i>last and not paused:
                        skipped+=max(0,i-last-1);attempted+=1
                        if output is not None:output.submit(i)
                        else:
                            t=time.monotonic();ok=display(i,select_record(frames,i,last,ok))
                            if ok:written+=1
                            busy+=time.monotonic()-t
                        last=i
                    time.sleep(.006)
                if output is not None:
                    drain_deadline=time.monotonic()+2.7
                    while not output.idle():
                        output.check()
                        if g['event_key'](0) in ('q','esc'):return 3
                        if time.monotonic()>drain_deadline:raise ValueError('Terminal did not finish final frame')
                        time.sleep(.006)
                    output.check()
                    if output.last_completed!=len(frames)-1:raise ValueError('Terminal did not complete final frame')
                completed=True
            finally:
                if output is not None:
                    try:output.close(drain=completed)
                    except BaseException:completed=False;raise
                    finally:
                        written=output.success;first_ok=output.first_ok;busy=output.busy;skipped+=output.coalesced
                        if consecutive>=3 and hasattr(pipe,'tune'):pipe.tune(0.,1.)
                elif consecutive>=3 and hasattr(pipe,'tune'):pipe.tune(0.,1.)
        completed=True
        return 0
    finally:
        end=time.monotonic()
        if a:a.close()
        elapsed=max(.01,end-(wall_start or start)-pause_total-(end-pause_start if pause_start is not None else 0))
        rate=min(fps,(written+int(first_ok))/elapsed);load=min(1.,busy/elapsed)
        max_clock_gap=max(max_clock_gap,end-observed) if item['audio'] and not paused else max_clock_gap
        max_gap=max(intervals,default=0.)
        p95=sorted(intervals)[int((len(intervals)-1)*.95)] if intervals else 0.
        p99=sorted(intervals)[int((len(intervals)-1)*.99)] if intervals else 0.
        writer_load=min(1.,writer_ms/1000/elapsed)
        demand=payload_writes>=fps*elapsed*.80 and bytes_written/elapsed>=100000 and p95<=2000/fps and skipped<=fps*elapsed*.05
        if completed and elapsed>=2 and len(frames)>=fps*2:
            if isinstance(pipe,Pipeline):pipe.tune(rate,writer_load,demand)
            else:pipe.tune(rate,writer_load)
        with stats.open('a') as f:f.write(f"source={item['height']}p | cached={len(frames)} | viewport={item['w']}x{item['h']} | samples={item['sw']}x{item['sh']} | rgb-step={item['step']} | target={fps} | offered={attempted/elapsed:.1f} | written={rate:.1f} | writer={load*100:.0f}% | full={counts[0]} | delta={counts[1]} | bridge={counts[2]} | incomplete={failed} | bytes={bytes_written} | clock_updates={clock_updates} | clock_gap_ms={max_clock_gap*1000:.0f} | updates={payload_writes} | unchanged={unchanged} | skipped={skipped} | accepted_bytes={accepted} | cache_ms={cache_ms:.1f} | write_ms={writer_ms:.1f} | write_load={writer_load*100:.1f}% | p95_gap_ms={p95:.1f} | p99_gap_ms={p99:.1f} | max_gap_ms={max_gap:.1f} | demand={int(demand)} | prepared_level={item.get('level',-1)} | requested_level={getattr(pipe,'level',-1)} | queue_lead_ms={max(0.,(wall_start or start)-item.get('ready_at',wall_start or start))*1000:.0f} | coalesced={output.coalesced if output is not None else 0} | output_worker={int(output is not None)} | last_completed={last_completed} | clock_rtt_ms={peak_clock_rtt:.1f} | clock_cap_ms={cadence.limit*1000:.0f} | audio_ready_ms={audio_ready_ms:.1f} | audio_socket_ms={audio_socket_ms if audio_socket_ms is not None else -1} | audio_first_sample_ms={audio_first_sample_ms if audio_first_sample_ms is not None else -1}\n")

def run(g,url,quality,force_fallback,locked,ad,no_zoom,full_buffer=True,source='1800'):
    quality,source,locked='balanced','1080',False
    app=g['APP'];stats=app/'playback.log.stats';log=g['BUFFER_LOG'];ad=g['new_ad_session']()
    encoder=Path(g.get('CODE_ROOT',app))/'prerender-v57'
    if not encoder.is_file():raise ValueError('Native pre-render encoder missing; reinstall update.')
    stats.write_text('V6.6 Adaptive HD: timeline states and nonempty kernel writes; not physical screen refresh\n')
    try:
        with tempfile.TemporaryDirectory(prefix='roll-',dir=app) as tmp:
            folder=Path(tmp);phase=time.monotonic();info=None
            if Path(url).is_file():
                local=Path(url).resolve();title=local.name;inputs=['-protocol_whitelist','file,pipe','-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?'];height=None;expected=probe(local,video_duration_only=True)[0]
            else:
                info=g['buffered_metadata'](url,folder,phase,ad,source);title=g['clean'](info.get('title') or 'Video');height=int(info['height']);expected=float(info['duration'])
                try:inputs,maps,_,_=g['remote_inputs'](info,0)
                except ValueError:
                    local=g['full_buffer_download'](url,info,folder,phase,ad)
                    inputs=['-protocol_whitelist','file,pipe','-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?']
            # Single adaptive HD profile; font density learns between sessions.
            old_pref=g['preferred_columns'];goal=profile_columns(app)
            g['preferred_columns']=lambda q,l=False:goal
            try:
                with g['zoom'](not no_zoom,quality,locked):
                    cols,rows=g['size']();fps=profile_fps(app);step=4
                    with stats.open('a') as f:f.write(f'Font target={goal} | terminal={cols}x{rows} | cell_ratio={cell_ratio(cols,rows):.3f}\n')
                    pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step,expected);pipe.async_output=True;pipe.resume_verify=bool(info);pipe.start();fd=None
                    try:
                        pending=[];settings=[100,False];started=False;retried=False;ledger=ResumeLedger();resuming=False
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
                                if pipe.error:pending.clear()
                                if not pending:
                                    if pipe.error:
                                        retryable=any(word in pipe.error.lower() for word in ('transfer','incomplete video','http','network'))
                                        if info and not retried and retryable and (not started or (ledger.valid and ledger.entries)):
                                            retried=True;sync=getattr(pipe,'sync',False);sync_capable=getattr(pipe,'sync_capable',False)
                                            pipe.close()
                                            if warm is not None:
                                                try:warm[1].result().close()
                                                except (OSError,ValueError,InterruptedError,RuntimeError,subprocess.SubprocessError):pass
                                                warm=None
                                            for pat in ('media-*.mkv','frames-*.bin'):
                                                for f in folder.glob(pat):f.unlink(missing_ok=True)
                                            fresh=g['buffered_metadata'](url,folder,time.monotonic(),ad,source)
                                            if fresh.get('id')!=info.get('id') or int(fresh['height'])!=height or abs(float(fresh['duration'])-expected)>1:raise ValueError('Refreshed media identity differs from original')
                                            if started:
                                                ledger.begin();resuming=True
                                                if fresh.get('format_id')!=info.get('format_id'):raise ValueError('Refreshed video format changed; reopen video')
                                                inputs,maps,_,_=g['remote_inputs'](fresh,0)
                                            else:
                                                local=g['full_buffer_download'](url,fresh,folder,time.monotonic(),ad)
                                                inputs=['-protocol_whitelist','file,pipe','-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?']
                                            info=fresh;previous_geometry=None
                                            pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step,expected)
                                            pipe.async_output=True;pipe.resume_verify=True;pipe.sync=sync;pipe.sync_capable=sync_capable;pipe.start()
                                            with stats.open('a') as out:out.write('Transport recovery: refreshing media and validating consumed prefix\n')
                                            continue
                                        raise ValueError(pipe.error)
                                    if resuming and ledger.pending():raise ValueError('Refreshed stream ended before the played prefix was verified')
                                    break
                                if fd is None:
                                    fd=os.open('/dev/tty',os.O_RDWR|os.O_NONBLOCK)
                                    pipe.sync=detect_sync(fd,g.get('preserve_input'));pipe.sync_capable=pipe.sync
                                    with stats.open('a') as out:out.write('Presentation: '+('synchronized' if pipe.sync else 'compatibility')+'\n')
                                item=pending.pop(0)
                                if resuming and ledger.pending():
                                    ledger.verify(item);item['cache'].unlink(missing_ok=True);item['media'].unlink(missing_ok=True)
                                    if not ledger.pending():
                                        resuming=False
                                        with stats.open('a') as out:out.write('Transport recovery: consumed prefix verified; resuming at segment boundary\n')
                                    continue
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
                                if info and not retried:ledger.record(item)
                                if not pending:
                                    try:pending.append(pipe.ready.get_nowait())
                                    except queue.Empty:pass
                        return 0
                    finally:
                        if fd is not None:
                            try:draw(fd,b'\x18\x1b[0m'+(SYNC_END if getattr(pipe,'sync_capable',False) else b'')+b'\x1b[2J\x1b[H\x1b[?25h]')
                            finally:os.close(fd)
                        try:
                            pipe.close()
                        finally:
                            if 'audio_pool' in locals():
                                audio_pool.shutdown(wait=True,cancel_futures=True)
                                if warm is not None and not warm[1].cancelled():
                                    try:warm[1].result().close()
                                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
                        try:
                            with (folder/'pipeline.log').open('rb') as raw:
                                raw.seek(max(0,raw.seek(0,2)-262144));content=raw.read().decode(errors='replace')
                            log.write_text(re.sub(r'(?im)^(.*(?:authorization|cookie|proxy-authorization)\s*:\s*).*$','[redacted credential header]',re.sub(r'https?://[^\s\"\']+','[redacted media URL]',content)))
                        except OSError:pass
                        if not no_zoom and .8*goal<=cols<=1.2*goal:save_profile(app,goal,pipe.observations,pipe.demand)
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
        (p/'benchmark-hd-v65.json').write_text(json.dumps(d))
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
