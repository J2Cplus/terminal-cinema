#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
cat > "$stage/prerender.c" <<'C'
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
static unsigned char *pixels;
static uint32_t *now,*prev;
static char *full,*delta;
static unsigned char *compressed;
static int w,h,x0,y0,step;
static uint32_t rgb(const unsigned char *p){
 unsigned a[3];for(int i=0;i<3;i++){a[i]=((p[i]+step/2)/step)*step;if(a[i]>255)a[i]=255;}
 return a[0]<<16|a[1]<<8|a[2];
}
static size_t render(char *out,int all){
 char *s=out;uint32_t fg=0xffffffff,bg=0xffffffff;
 for(int y=0;y<h;y+=2){int cursor=-1;
  for(int x=0;x<w;x++){int i=y*w+x,j=i+w;uint32_t u=now[i],l=now[j];
   if(!all&&u==prev[i]&&l==prev[j])continue;
   if(cursor!=x)s+=sprintf(s,"\033[%d;%dH",y0+y/2,x0+x);
   if(u==l){if(bg!=u){s+=sprintf(s,"\033[48;2;%u;%u;%um",u>>16,(u>>8)&255,u&255);bg=u;}*s++=' ';}
   else {int flip=(fg==l)+(bg==u)>(fg==u)+(bg==l);uint32_t a=flip?l:u,b=flip?u:l;
    if(a!=fg&&b!=bg){s+=sprintf(s,"\033[38;2;%u;%u;%u;48;2;%u;%u;%um",a>>16,(a>>8)&255,a&255,b>>16,(b>>8)&255,b&255);fg=a;bg=b;}
    else if(a!=fg){s+=sprintf(s,"\033[38;2;%u;%u;%um",a>>16,(a>>8)&255,a&255);fg=a;}
    else if(b!=bg){s+=sprintf(s,"\033[48;2;%u;%u;%um",b>>16,(b>>8)&255,b&255);bg=b;}
    memcpy(s,flip?"\342\226\204":"\342\226\200",3);s+=3;}
   cursor=x+1;
  }
 }
 if(s!=out){memcpy(s,"\033[0m",4);s+=4;}return s-out;
}
static int record(FILE *f,char *p,size_t n,size_t cap){
 uLongf len=cap;if(compress2(compressed,&len,(unsigned char*)p,n,1)!=Z_OK)return 0;
 uint32_t k=(uint32_t)len;unsigned char hdr[]={k&255,(k>>8)&255,(k>>16)&255,k>>24};
 return fwrite(hdr,1,4,f)==4&&fwrite(compressed,1,len,f)==len;
}
int main(int argc,char **argv){
 if(argc!=7)return 2;
 w=atoi(argv[1]);h=atoi(argv[2]);x0=atoi(argv[3]);y0=atoi(argv[4]);step=atoi(argv[5]);
 if(w<2||w>512||h<2||h>512||h%2||step<1||step>64||x0<1||y0<1)return 2;
 size_t n=(size_t)w*h,cap=n*48+4096,zcap=compressBound(cap);
 pixels=malloc(n*3);now=malloc(n*4);prev=calloc(n,4);full=malloc(cap);delta=malloc(cap);compressed=malloc(zcap);
 FILE *f=fopen(argv[6],"wb");if(!f||!pixels||!now||!prev||!full||!delta||!compressed)return 2;
 int frames=0;size_t got;
 while((got=fread(pixels,1,n*3,stdin))==n*3){
  for(size_t i=0;i<n;i++)now[i]=rgb(pixels+3*i);
  size_t a=render(full,1),b=render(delta,frames==0);
  if(!record(f,full,a,zcap)||!record(f,delta,b,zcap))return 3;
  memcpy(prev,now,n*4);frames++;
 }
 int bad=ferror(stdin)||got!=0||fclose(f)!=0||!frames;
 free(pixels);free(now);free(prev);free(full);free(delta);free(compressed);return bad?3:0;
}
C
cat > "$stage/prerender_v56.py" <<'PY'
import json,math,os,queue,select,shutil,signal,socket,struct,subprocess,tempfile,threading,time,zlib
from pathlib import Path
SEG=6
START=15
MAX_READY=3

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
            for _ in range(2):
                data=f.read(4)
                if len(data)!=4:raise ValueError('Broken cache header')
                n=struct.unpack('<I',data)[0]
                if n<1 or f.tell()+n>end:raise ValueError('Broken cache frame')
                pair.append((f.tell(),n));f.seek(n,1)
            idx.append(pair)
    if not idx:raise ValueError('No frames prepared')
    return idx

class Pipeline:
    def __init__(self,folder,encoder,inputs,maps,cols,rows,fps,height,step):
        self.folder=folder;self.encoder=encoder;self.inputs=inputs;self.maps=maps
        self.cols=cols;self.rows=rows;self.fps=fps;self.height=height;self.step=step
        self.ready=queue.Queue(MAX_READY);self.stop=threading.Event();self.done=threading.Event()
        self.error=None;self.children=set();self.lock=threading.Lock();self.log=(folder/'pipeline.log').open('wb');self.seconds=0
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
        while not self.stop.wait(.25):
            if self.download.poll() is not None:return
            try:
                if shutil.disk_usage(self.folder).free<192*1024*1024:
                    self.error='Low storage: preparation stopped';self.download.kill();return
                count=sum(1 for _ in self.folder.glob('media-*.mkv'))
                if count>=8 and not stopped:os.killpg(self.download.pid,signal.SIGSTOP);stopped=True
                elif count<=5 and stopped:os.killpg(self.download.pid,signal.SIGCONT);stopped=False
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
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,StopIteration) as e:
            if not self.stop.is_set():self.error=self.error or str(e)
        finally:self.done.set()
    def prepare(self,media,i):
        duration,height,audio,offset,aspect=probe(media)
        if self.height is not None and height!=self.height:raise ValueError('HD source changed')
        w,h,x,y=geometry(self.cols,self.rows,aspect)
        path=self.folder/f'frames-{i:06d}.bin'
        p=self.spawn(['ffmpeg','-nostdin','-v','error','-threads','2','-i',str(media),'-map','0:v:0','-an','-sn','-dn','-filter_threads','2','-vf',f'fps={self.fps},scale={w}:{h}:flags=area,setsar=1','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],stdout=subprocess.PIPE)
        q=None
        try:
            q=self.spawn([str(self.encoder),str(w),str(h),str(x),str(y),str(self.step),str(path)],stdin=p.stdout,stdout=subprocess.DEVNULL);p.stdout.close()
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
        return dict(media=media,cache=path,index=idx,duration=duration,height=height,audio=audio,offset=offset,w=w,h=h)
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
    deadline=time.monotonic()+timeout;v=memoryview(data)
    while v:
        left=deadline-time.monotonic()
        if left<=0 or not select.select([], [fd], [], left)[1]:return False
        try:n=os.write(fd,v[:32768])
        except BlockingIOError:continue
        if n<=0:return False
        v=v[n:]
    return True

class Audio:
    def __init__(self,pipe,media,volume,muted):
        self.pipe=pipe;self.sock=None;self.proc=None;self.pos=None;self.buf=b''
        self.path=pipe.folder/'a.sock';self.path.unlink(missing_ok=True)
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

def playback(g,pipe,item,fd,settings,stats):
    a=None;frames=item['index'];fps=pipe.fps
    start=time.monotonic();paused=False;last=-1;ok=False;written=attempted=0;busy=0.;lastpos=-1.;advance=start;observed=start
    try:
        if item['audio']:a=Audio(pipe,item['media'],*settings)
        with item['cache'].open('rb') as f:
            def display(i,delta):
                off,n=frames[i][int(delta)];f.seek(off)
                # CAN cancels an incomplete escape sequence after a timed-out write.
                prefix=b'' if delta else b'\x18\x1b[0m'
                return draw(fd,prefix+zlib.decompress(f.read(n)))
            draw(fd,b'\x18\x1b[0m\x1b[2J');ok=display(0,False);last=0
            start=time.monotonic();advance=observed=start
            if a:a.send('set_property','pause',False)
            while True:
                k=g['event_key'](0)
                if k in ('q','esc'):return 3
                if g['size']()!=(pipe.cols,pipe.rows):raise ValueError('Terminal resized; reopen video')
                if k==' ':
                    paused=not paused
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
                    attempted+=1;t=time.monotonic();ok=display(i,ok and i==last+1)
                    if ok:written+=1
                    busy+=time.monotonic()-t;last=i
                time.sleep(.006)
        return 0
    finally:
        if a:a.close()
        elapsed=max(.01,time.monotonic()-start)
        with stats.open('a') as f:f.write(f"source={item['height']}p | cached={len(frames)} | viewport={item['w']}x{item['h']} | target={fps} | offered={attempted/elapsed:.1f} | written={written/elapsed:.1f} | writer={min(100,busy/elapsed*100):.0f}%\n")

def run(g,url,quality,force_fallback,locked,ad,no_zoom,full_buffer=True,source='1800'):
    app=g['APP'];stats=app/'playback.log.stats';log=g['BUFFER_LOG'];ad=g['new_ad_session']()
    encoder=app/'prerender-v56'
    if not encoder.is_file():raise ValueError('Native pre-render encoder missing; reinstall update.')
    stats.write_text('V5.6: completed terminal writes, not physical screen refresh\n')
    try:
        with tempfile.TemporaryDirectory(prefix='roll-',dir=app) as tmp:
            folder=Path(tmp);phase=time.monotonic();info=None
            if Path(url).is_file():
                local=Path(url).resolve();title=local.name;inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?'];height=None
            else:
                info=g['buffered_metadata'](url,folder,phase,ad,source);title=g['clean'](info.get('title') or 'Video');height=int(info['height'])
                try:inputs,maps,_,_=g['remote_inputs'](info,0)
                except ValueError:
                    local=g['full_buffer_download'](url,info,folder,phase,ad)
                    inputs=['-i',str(local)];maps=['-map','0:v:0','-map','0:a:0?']
            # Use the existing learned font profile, but start conservatively on slower devices.
            old_pref=g['preferred_columns'];caps={'fast':112,'balanced':144,'detail':176}
            g['preferred_columns']=lambda q,l=False:old_pref(q,l) if l else min(caps[q],old_pref(q,l))
            try:
                with g['zoom'](not no_zoom,quality,locked):
                    cols,rows=g['size']();fps={'fast':20,'balanced':24,'detail':30}[quality];step={'fast':12,'balanced':8,'detail':4}[quality]
                    pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step);pipe.start();fd=None
                    try:
                        pending=[];settings=[100,False];started=False;retried=False
                        with g['raw_ui']():
                            while True:
                                tick=-1;wait=time.monotonic()
                                while not pending or (not started and sum(x['duration'] for x in pending)<START and len(pending)<3):
                                    try:pending.append(pipe.ready.get(timeout=.1))
                                    except queue.Empty:pass
                                    if pipe.done.is_set() and pipe.ready.empty():break
                                    if g['event_key'](0) in ('q','esc'):return 130
                                    now=time.monotonic()
                                    if int(now)!=tick:
                                        sec=sum(x['duration'] for x in pending)
                                        eta='';elapsed=now-wait
                                        if not started and sec>0 and elapsed>1:eta=f' | ETA ~{max(0,START-sec)*elapsed/sec:.0f}s'
                                        g['prep_screen'](title,(f'Pre-rendered {sec:.1f}s / {START}s'+eta) if not started else 'Preparing next local segment',wait,folder,ad);tick=int(now)
                                if not pending:
                                    if pipe.error:
                                        if not started and info and not retried:
                                            retried=True;pipe.close()
                                            for pat in ('media-*.mkv','frames-*.bin'):
                                                for f in folder.glob(pat):f.unlink(missing_ok=True)
                                            local=g['full_buffer_download'](url,info,folder,time.monotonic(),ad)
                                            pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step);pipe.start();continue
                                        raise ValueError(pipe.error)
                                    break
                                if fd is None:fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)
                                item=pending.pop(0);started=True;rc=playback(g,pipe,item,fd,settings,stats)
                                item['cache'].unlink(missing_ok=True);item['media'].unlink(missing_ok=True)
                                if rc:return rc
                                try:pending.append(pipe.ready.get_nowait())
                                except queue.Empty:pass
                        return 0
                    finally:
                        if fd is not None:
                            try:draw(fd,b'\x18\x1b[0m\x1b[2J\x1b[H\x1b[?25h]')
                            finally:os.close(fd)
                        pipe.close()
                        try:shutil.copyfile(folder/'pipeline.log',log)
                        except OSError:pass
                        try:g['learn_columns'](quality,cols,stats.read_text(),locked)
                        except (OSError,ValueError):pass
            finally:g['preferred_columns']=old_pref
    except (g['BufferCancelled'],KeyboardInterrupt):return 130
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,StopIteration) as e:
        g['clear']();print('Pre-render playback failed: '+g['clip'](str(e),140));print('Local log: '+str(log));input('Enter to return…');return 2

def selftest(encoder):
    global SEG
    SEG=1
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);src=d/'test.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=1280x720:rate=24:duration=4','-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-preset','ultrafast','-g','24','-c:a','aac','-shortest',str(src)],check=True)
        p=Pipeline(d,encoder,['-i',str(src)],['-map','0:v:0','-map','0:a:0'],42,20,24,720,8)
        p.start();count=0
        try:
            while not p.done.is_set() or not p.ready.empty():
                try:item=p.ready.get(timeout=.2)
                except queue.Empty:continue
                assert item['height']==720 and item['audio'] and len(item['index'])>=20
                with item['cache'].open('rb') as f:
                    for pair in item['index']:
                        for off,n in pair:f.seek(off);zlib.decompress(f.read(n))
                item['media'].unlink();item['cache'].unlink();count+=1
            assert not p.error,p.error
            assert count>=3,count
        finally:p.close()
    print('Rolling HD video, audio, complete and delta frame-cache tests passed.')
if __name__=='__main__':
    import sys
    selftest(Path(sys.argv[1]))
PY
cc=$(command -v clang || command -v cc)
"$cc" -O3 -std=c11 "$stage/prerender.c" -lz -o "$stage/prerender-v56"
python -m py_compile "$stage/prerender_v56.py"
if [[ ${1:-} == --self-test ]]; then python "$stage/prerender_v56.py" "$stage/prerender-v56"; exit; fi
python - "$APP" "$stage" <<'PATCH'
from pathlib import Path
import os,sys,re,shutil
app,stage=map(Path,sys.argv[1:]);p=app/'app.py';s=p.read_text()
if 'YouTube V5.6 Terminal Cinema' in s:print('V5.6 already installed');sys.exit(0)
if 'YouTube V5.5 Terminal Cinema' not in s:raise SystemExit('Install V5.5 first.')
marker=re.search(r"(?m)^if __name__\s*==\s*['\"]__main__['\"]:",s)
if not marker:raise SystemExit('Unexpected app entry point')
s=s[:marker.start()]+'''# V5.6 rolling prerender entry point
import prerender_v56
def cinema_play(*args,**kwargs):
    return prerender_v56.run(globals(),*args,**kwargs)

'''+s[marker.start():]
s=s.replace('YouTube V5.5 Terminal Cinema','YouTube V5.6 Terminal Cinema').replace("VERSION='5.5'","VERSION='5.6'")
compile(s,str(p),'exec')
backup=app/'app.py.pre-v56'
if not backup.exists():shutil.copy2(p,backup)
for name in ('prerender-v56','prerender_v56.py'):
    t=app/(name+'.new');shutil.copy2(stage/name,t);os.replace(t,app/name)
t=app/'app.py.new';t.write_text(s);os.replace(t,p)
print('V5.6 installed: rolling local pre-rendered frames; 15-second initial target; all modes buffered.')
PATCH
