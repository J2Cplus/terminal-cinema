#!/usr/bin/env python3
"""YouTube V4: terminal browser and native player launcher."""
import argparse, contextlib, functools, json, os, re, select, shutil, subprocess, sys, termios, textwrap, time, tty, unicodedata, threading, signal, queue
from concurrent.futures import ThreadPoolExecutor, Future
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler

HOME=Path.home(); PREFIX=Path(os.environ.get('PREFIX',sys.prefix)); APP=HOME/'.local/share/youtube-v4'; LOG=APP/'playback.log'
CODE_ROOT=Path(__file__).resolve().parent
RESET='\033[0m'; RED='\033[38;2;255;88;92m'; DIM='\033[38;2;145;151;161m'; BOLD='\033[1m'
FMT='bv*[height>=720][height<=1080][fps<=30][vcodec^=avc1]+ba/b[height>=720][height<=1080][fps<=30][vcodec^=avc1]/bv*[height>=720][height<=1080][fps<=30]+ba/b[height>=720][height<=1080][fps<=30]/bv*[height>=720][height<=1080]+ba/b[height>=720][height<=1080]'

def source_format(source):
    if source == 'auto': return FMT
    h = int(source)
    return FMT.replace('[height>=720][height<=1080]', f'[height={h}]')

def clean(s):
    return ''.join(c if unicodedata.category(c)[0]!='C' else ' ' for c in str(s or ''))
def width(s):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)
def clip(s,n):
    s=clean(s); out=''; used=0
    for c in s:
        w=width(c)
        if used+w>n: break
        out+=c; used+=w
    return out

def wrap(s,n,count=2):
    words=clean(s).split(); lines=[]; line=''
    for word in words:
        candidate=(line+' '+word).strip()
        if width(candidate)<=n: line=candidate
        else:
            if line: lines.append(line)
            line=clip(word,n)
        if len(lines)>=count: break
    if len(lines)<count and line: lines.append(line)
    return lines[:count]

def clear(): print('\033[0m\033[2J\033[H',end='',flush=True)
def at(y,x,s): return f'\033[{y};{x}H{s}{RESET}'
def size():
    t=shutil.get_terminal_size((100,30)); return t.columns,t.lines

def key():
    fd=sys.stdin.fileno(); old=termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd); c=os.read(fd,1)
        if c==b'\x1b':
            seq=c
            while select.select([fd],[],[],0.08)[0] and len(seq)<8:
                seq+=os.read(fd,1)
                if seq[-1:] in (b'A',b'B',b'C',b'D',b'~'): break
            return {b'\x1b[A':'up',b'\x1b[B':'down',b'\x1b[C':'right',b'\x1b[D':'left',b'\x1bOA':'up',b'\x1bOB':'down',b'\x1bOC':'right',b'\x1bOD':'left'}.get(seq,'esc')
        return c.decode(errors='ignore').lower()
    finally: termios.tcsetattr(fd,termios.TCSADRAIN,old)

def ytdlp(): return [sys.executable,'-m','yt_dlp']
def cancellable_run(args,cancel=None,timeout=65,input=None,text=True):
    if cancel is None:
        kw={'capture_output':True,'text':text,'timeout':timeout}
        if input is not None:kw['input']=input
        return subprocess.run(args,**kw)
    if cancel.is_set():raise RuntimeError('Request cancelled')
    with subprocess.Popen(args,stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=text,start_new_session=True) as proc:
        deadline=time.monotonic()+timeout
        try:
            data=input
            while not cancel.is_set():
                remaining=deadline-time.monotonic()
                if remaining<=0:raise subprocess.TimeoutExpired(args,timeout)
                try:
                    out,err=proc.communicate(input=data,timeout=min(.1,remaining))
                    return subprocess.CompletedProcess(args,proc.returncode,out,err)
                except subprocess.TimeoutExpired:data=None
            raise RuntimeError('Request cancelled')
        finally:
            if proc.poll() is None:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                proc.communicate()

def extract(query,start,end,cancel=None):
    args=ytdlp()+['--ignore-config','--flat-playlist','--skip-download','--no-warnings','--dump-single-json','--playlist-start',str(start),'--playlist-end',str(end),'--',query]
    try:
        p=cancellable_run(args,cancel,timeout=65)
        if not p.stdout.strip(): raise RuntimeError(clip(p.stderr.splitlines()[-1] if p.stderr else 'No results returned.',180))
        data=json.loads(p.stdout)
        entries=[e for e in data.get('entries',[]) if isinstance(e,dict)]
        if p.returncode and not entries:
            raise RuntimeError(clip(p.stderr.splitlines()[-1] if p.stderr else 'Search failed. Try again.',180))
        return entries
    except subprocess.TimeoutExpired: raise RuntimeError('Search timed out. Try again.') from None

def duration(s):
    try: s=int(s); return f'{s//3600}:{s//60%60:02}:{s%60:02}' if s>=3600 else f'{s//60}:{s%60:02}'
    except (TypeError,ValueError,OverflowError): return 'Unknown length'

def entry_url(e):
    i=e.get('id',''); u=e.get('webpage_url') or e.get('url') or ''
    if re.fullmatch(r'[A-Za-z0-9_-]{11}',str(i)): return 'https://www.youtube.com/watch?v='+i
    return u if is_youtube(u) else ''

def is_youtube(u):
    try: p=urlparse(u); return p.scheme=='https' and p.hostname in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com','youtu.be') and p.username is None and p.password is None
    except ValueError: return False

def channel_url(s):
    s=s.strip()
    if s.startswith('@'): return 'https://www.youtube.com/'+s+'/videos'
    if re.fullmatch(r'UC[A-Za-z0-9_-]{22}',s): return 'https://www.youtube.com/channel/'+s+'/videos'
    if is_youtube(s):
        p=urlparse(s); path=p.path.rstrip('/')
        if re.match(r'^/(?:@[^/]+|channel/[^/]+|c/[^/]+|user/[^/]+)(?:/.*)?$',path):
            parts=path.split('/'); root='/'.join(parts[:2] if path.startswith('/@') else parts[:3]); return 'https://www.youtube.com'+root+'/videos'
    raise ValueError('Enter an @handle, channel ID, or YouTube channel URL.')

def thumb_url(e):
    i=str(e.get('id',''))
    if not i:
        from urllib.parse import parse_qs
        u=urlparse(e.get('url') or e.get('webpage_url') or '')
        i=(parse_qs(u.query).get('v',[''])[0] if u.hostname!='youtu.be' else u.path.strip('/').split('/')[0])
    if re.fullmatch(r'[A-Za-z0-9_-]{11}',i): return 'https://i.ytimg.com/vi/'+i+'/mqdefault.jpg'
    return ''
def safe_thumbnail_url(url):
    u=urlparse(url)
    if u.scheme!='https' or u.hostname!='i.ytimg.com' or u.username or u.password or u.port not in (None,443):raise ValueError('Unexpected thumbnail host')
    return url

class ThumbnailRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        safe_thumbnail_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

@functools.lru_cache(maxsize=24)
def thumbnail_blob(url):
    try:safe_thumbnail_url(url)
    except (TypeError,ValueError):return None
    for name in ('maxresdefault.jpg','sddefault.jpg','mqdefault.jpg'):
        candidate=url.rsplit('/',1)[0]+'/'+name
        try:
            with build_opener(ThumbnailRedirect()).open(Request(candidate,headers={'User-Agent':'TerminalCinema/6.5.2'}),timeout=4) as response:
                safe_thumbnail_url(response.geturl())
                blob=response.read(3_000_001)
            if 0<len(blob)<=3_000_000:return blob
        except (OSError,ValueError):continue
    return None

_preview_context=threading.local()
@functools.lru_cache(maxsize=48)
def thumbnail(url,w,h):
    if not url or not (1<=w<=320 and 1<=h<=100):return None
    blob=thumbnail_blob(url)
    if not blob:return None
    try:
        vf=f'format=rgb24,scale={w}:{h*2}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h*2}:(ow-iw)/2:(oh-ih)/2:black,setsar=1'
        p=cancellable_run(['ffmpeg','-hide_banner','-loglevel','error','-threads','1','-filter_threads','1','-protocol_whitelist','pipe','-i','pipe:0','-vf',vf,'-frames:v','1','-threads','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],getattr(_preview_context,'cancel',None),input=blob,text=False,timeout=10)
        if p.returncode or len(p.stdout)!=w*h*2*3:return None
        out=[]
        for y in range(h):
            line=[];fg=bg=None
            for x in range(w):
                a=(2*y*w+x)*3;b=a+w*3;u=tuple(p.stdout[a:a+3]);l=tuple(p.stdout[b:b+3])
                if u!=fg:line.append('\033[38;2;%d;%d;%dm'%u);fg=u
                if l!=bg:line.append('\033[48;2;%d;%d;%dm'%l);bg=l
                line.append('▀')
            out.append(''.join(line)+RESET)
        return out
    except (OSError,RuntimeError,subprocess.SubprocessError):return None

def preferred_columns(quality,locked=False):
    base={'fast':128,'balanced':176,'detail':224}[quality]
    if locked:return {'fast':160,'balanced':224,'detail':320}[quality]
    try:
        d=json.loads((APP/'device-profile.json').read_text());v=int(d.get(quality,base))
        return max(96,min(320,v))
    except (OSError,ValueError,TypeError):return base

def learn_columns(quality,cols,stats,locked=False,stalled=False):
    if locked or cols<40:return
    # Learn between sessions from completed writes, not the screen's refresh rate.
    records=[]
    for line in stats.splitlines():
        m=re.search(r'offered=([\d.]+) \| written=([\d.]+) \| writer=([\d.]+)%',line)
        if m:records.append(tuple(map(float,m.groups())))
    if len(records)<2 and not stalled:return
    recent=records[-5:];active=[r for r in recent if r[0]>=15]
    if len(active)<2 and not stalled:return
    overloaded=stalled or sum(b<a*.80 or c>88 for a,b,c in active)>=len(active)/2
    healthy=bool(active) and all(b>=a*.95 and c<60 for a,b,c in active)
    if not (overloaded or healthy):return
    target=preferred_columns(quality);next_=max(96,int(cols*.82)) if overloaded else min(320,cols+12)
    if abs(next_-target)<5:return
    path=APP/'device-profile.json'
    try:
        try:d=json.loads(path.read_text())
        except (OSError,ValueError):d={}
        if not isinstance(d,dict):d={}
        d[quality]=next_;tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(d));tmp.replace(path)
    except OSError:pass

@contextlib.contextmanager
def zoom(enabled,quality='balanced',locked=False):
    d=HOME/'.termux';mini=d/'youtube-mini.ttf';font=d/'font.ttf';backup=d/'youtube-v4-font-backup';armed=False
    try:
        goal=preferred_columns(quality,locked);current=size()[0]
        if enabled and mini.is_file() and shutil.which('termux-reload-settings') and not (d/'youtube-zoom-backup').exists() and not .90*goal<=current<=1.10*goal:
            try:backup.mkdir();armed=True
            except FileExistsError:print('Old font backup exists; run YouTube --restore-font. Using current font.')
            if armed:
                if font.exists() or font.is_symlink():font.rename(backup/'font.ttf')
                else:(backup/'no-original').touch()
                # Calibrate a temporary font rather than always doubling the cell count.
                try:
                    from fontTools.ttLib import TTFont
                    source=mini
                    ft=TTFont(source);em=ft['head'].unitsPerEm
                    factor=goal/max(1,current*1.6)
                    for _ in range(2):
                        new=max(16,min(16384,round(em*max(.35,min(2.5,factor)))));ft['head'].unitsPerEm=new
                        ft.save(font);subprocess.run(['termux-reload-settings'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);time.sleep(.7)
                        measured=size()[0]
                        if abs(measured-goal)<=goal*.10 or measured<=0:break
                        factor*=goal/measured
                except Exception:
                    # Do not enable extreme zoom if calibration is unavailable.
                    restore_font();armed=False
        yield
    finally:
        if armed:restore_font()

def restore_font():
    d=HOME/'.termux'; backup=d/'youtube-v4-font-backup';font=d/'font.ttf'; original=backup/'font.ttf'
    if not backup.is_dir():return
    if original.exists() or original.is_symlink():
        font.unlink(missing_ok=True);original.rename(font)
    elif (backup/'no-original').exists():font.unlink(missing_ok=True);(backup/'no-original').unlink()
    backup.rmdir()
    if shutil.which('termux-reload-settings'):subprocess.run(['termux-reload-settings'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def heartbeat_read(path):
    try:
        stamp=path.stat().st_mtime_ns
        pos,loaded,paused,buffering,offered,written,status=path.read_text().split()
        return stamp,float(pos),bool(int(loaded)),bool(int(paused)),bool(int(buffering)),int(offered),int(written),int(status)
    except (OSError,ValueError):return None

class PlaybackWatchdog:
    def __init__(self,start):self.start=start;self.lastbeat=start;self.last_motion=start;self.last_write=start;self.previous=None;self.position=0;self.loaded=False;self.finished=-1;self.last_offer_pos=0
    def check(self,now,h):
        if h and (self.previous is None or h[0]!=self.previous[0]):
            old=self.previous;self.previous=h;self.lastbeat=now
            _,pos,loaded,paused,buffering,offered,written,status=h
            self.position=max(0,pos);self.loaded=loaded;self.finished=status
            if old is None or not loaded or paused or buffering or offered!=old[5] or abs(pos-old[1])>5:self.last_offer_pos=pos
            if status>=0:return None
            if old is None or not loaded or paused or buffering or abs(pos-old[1])>.05:self.last_motion=now
            if old is None or not loaded or paused or buffering or written!=old[6] or offered==old[5]:self.last_write=now
            # Lack of updates while the audio/media clock advances is also a stall.
            if loaded and not paused and not buffering:
                if now-self.last_write>8:return 'terminal writer stalled'
                if now-self.last_motion>15:return 'media clock stalled'
                if offered>0 and pos-self.last_offer_pos>10:return 'video frame callbacks stalled'
        if now-self.lastbeat>(12 if self.previous else 100):return 'renderer heartbeat stopped'
        return None

def stop_child(proc):
    if proc.poll() is not None:return
    proc.terminate()
    try:proc.wait(timeout=2)
    except subprocess.TimeoutExpired:proc.kill();proc.wait()

def supervised_native(command,heartbeat):
    heartbeat.unlink(missing_ok=True)
    saved=termios.tcgetattr(0) if os.isatty(0) else None
    watch=PlaybackWatchdog(time.monotonic());reason=None
    proc=subprocess.Popen(command)
    try:
        while proc.poll() is None:
            reason=watch.check(time.monotonic(),heartbeat_read(heartbeat))
            if reason:
                stop_child(proc)
                if watch.finished>=0:return watch.finished,watch.position,None
                return 75,watch.position,reason
            time.sleep(.25)
        watch.check(time.monotonic(),heartbeat_read(heartbeat))
        return proc.returncode,watch.position,None
    except KeyboardInterrupt:
        stop_child(proc);return 130,watch.position,None
    finally:
        if proc.poll() is None:stop_child(proc)
        if saved is not None:termios.tcsetattr(0,termios.TCSANOW,saved)
        # A forced kill may leave the alternate buffer or cursor state active.
        if reason or proc.returncode not in (0,3):print(RESET+'\033[?25h\033[?1049l',end='',flush=True)

def play(url,quality,force_fallback=False,source="auto",locked=False,buffered=False,segment=None):
    if buffered and not Path(url).is_file():raise ValueError('Local buffer missing; streaming disabled.')
    if not (is_youtube(url) or Path(url).is_file()):print('Invalid YouTube URL or local file.');input('Enter to return...');return
    begin,end=(0,None) if segment is None else segment[:2]
    cols,rows=size();cap={'fast':256,'balanced':512,'detail':768}[quality];resume=0
    os.environ['COLORTERM']='truecolor';LOG.unlink(missing_ok=True)
    stats=APP/'playback.log.stats';stats.unlink(missing_ok=True)
    native=APP/'renderer-v52'; heartbeat=Path(str(LOG)+'.heartbeat')
    if segment is not None:native=APP/'renderer-v54'
    if not force_fallback and native.is_file() and os.access(native,os.X_OK):
        print(f'Adaptive native renderer · source {source} · {quality} · '+('fixed detail' if locked else 'adaptive detail'),flush=True)
        try:rc,resume,reason=supervised_native([str(native),url,str(LOG),str(cap),source_format(source),str(int(locked))]+([str(begin),str(end)] if segment is not None else []),heartbeat)
        except OSError:rc,resume,reason=70,0,'native launch failed'
        try:
            report=stats.read_text() if stats.exists() else ''
            learn_columns(quality,cols,report,locked,stalled=bool(reason))
        except OSError:pass
        if rc in (0,3,130,-2):return rc
        if rc not in (70,75,126,127) and rc>=0 and not (buffered and rc==2):
            failure(rc);return rc
        with stats.open('a') as f:f.write(f'Fallback: {reason or "native playback error"}; resume={resume:.2f}s\n')
        print(f'Recovering with compatibility renderer near {resume:.1f}s…',flush=True)
    # Use the tested mpv renderer if native is unavailable or a stall is detected.
    # Limit actual drawing cells in fallback; keep original HD source.
    cols,rows=size();cap=min(cols-2,preferred_columns(quality,locked))
    with stats.open('a') as f:f.write(f'Backend: mpv compatibility | terminal {cols}x{rows} | cap {cap} columns | resume {resume:.2f}s\n')
    cmd=['mpv','--no-config','--profile=sw-fast','--vid=auto','--vo=tct','--vo-tct-algo=half-blocks','--vo-tct-256=no','--vo-tct-buffering=frame',f'--vo-tct-width={max(8,cap)}',f'--vo-tct-height={max(3,min(rows-2,max(10,cap*9//32)))}','--ao=opensles','--framedrop=vo','--video-sync=audio','--vd-lavc-threads=4','--ytdl='+('no' if buffered else 'yes'),'--ytdl-format='+source_format(source),'--ytdl-raw-options=no-playlist=','--cache='+('no' if buffered else 'yes'),'--cache-secs=30','--demuxer-max-bytes=128MiB','--demuxer-max-back-bytes=8MiB','--really-quiet','--log-file='+str(LOG),'--',url]
    if segment is not None:cmd.insert(1,f'--end={end:.6f}')
    if resume>0 or begin>0:cmd.insert(1,f'--start={max(begin,resume-1):.6f}')
    if buffered:cmd.insert(1,'--input-conf='+str(CODE_ROOT/'buffer-input.conf'))
    rc=subprocess.run(cmd).returncode;print(RESET+'\033[?25h',end='',flush=True)
    if rc not in (0,3,130,-2):
        if buffered:raise ValueError(f'Local playback failed ({rc}); see {LOG}')
        failure(rc)
    return rc

def failure(rc):
    print(f'\nPlayback failed ({rc}).')
    print('The selected HD source format must be available. Try Auto in Settings if a fixed resolution is unavailable.')
    try:
        lines=LOG.read_text(errors='replace').splitlines(); errors=[]
        for line in lines:
            if len(line)>800:continue
            if re.search(r'\[(?:e|f|w)\]|HTTP error|ERROR:',line,re.I):errors.append(re.sub(r'https?://\S+','[URL REDACTED]',line))
        print('\n'.join(errors[-8:]))
    except OSError:pass
    print(f'Full log: {LOG}');input('Enter to return...')

# V5.1 interface; appended to the retained V4.6 backend.

VERSION='6.5.2'
STATE=APP/'library.json'
INK='\033[38;2;239;241;244m'; MUTED='\033[38;2;162;171;183m'; ACCENT='\033[38;2;255;113;118m'
PANEL='\033[48;2;25;28;34m'; SELECT='\033[48;2;77;35;44m'; WHITE='\033[38;2;255;255;255m'
RULE='\033[38;2;70;77;91m'

def pad(s,n):
    s=clip(s,max(0,n));return s+' '*max(0,n-width(s))
def fmt_views(v):
    try:
        v=int(v)
        return (f'{v/1e9:.1f}B' if v>=1e9 else f'{v/1e6:.1f}M' if v>=1e6 else f'{v/1e3:.1f}K' if v>=1000 else str(v))+' views'
    except (TypeError,ValueError):return ''
def read_state():
    try:
        s=json.loads(STATE.read_text())
        if not isinstance(s,dict):return {}
        return s
    except (OSError,ValueError):return {}
def save_state(s,baseline=None):
    import tempfile,fcntl
    with (STATE.parent/'library.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if baseline is not None:
            latest=read_state()
            for name in ('history','favorites','searches'):
                before=baseline.get(name,[]);after=s.get(name,[])
                if before==after:s[name]=latest.get(name,after);continue
                key=(lambda x:x) if name=='searches' else entry_key
                removed={key(x) for x in before}-{key(x) for x in after}
                old_keys=[key(x) for x in before];new_keys=[key(x) for x in after]
                # Reordering most recent history/search entries is a real change too.
                added=[x for i,x in enumerate(after) if key(x) not in old_keys or (i==0 and new_keys!=old_keys)]
                current=latest.get(name,[])
                if not isinstance(current,list):current=[]
                current=[x for x in current if isinstance(x,str if name=='searches' else dict)]
                merged=added+[x for x in current if key(x) not in removed and key(x) not in {key(y) for y in added}]
                s[name]=merged[:(20 if name=='searches' else 100)]
        _write_state(s)

def _write_state(s):
    import tempfile
    fd,tmp=tempfile.mkstemp(dir=STATE.parent,prefix='.library-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(s,f,ensure_ascii=False,indent=2)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,STATE)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def saved_entry(e):
    return {k:e[k] for k in ('id','title','duration','channel','uploader','channel_id','uploader_id','channel_url','view_count','url','webpage_url') if k in e}
def entry_key(entry):
    from urllib.parse import parse_qs
    url=entry_url(entry)
    if is_youtube(url):
        parts=urlparse(url)
        path=parts.path.strip('/').split('/')
        if parts.hostname=='youtu.be':
            video_id=path[0]
        elif parts.path=='/watch':
            video_id=parse_qs(parts.query).get('v',[''])[0]
        elif len(path)==2 and path[0] in ('shorts','live','embed'):
            video_id=path[1]
        else:
            video_id=''
        if re.fullmatch(r'[A-Za-z0-9_-]{11}',video_id):return video_id
    return url

def dedup_add(items,e):
    key=entry_key(e)
    return [saved_entry(e)]+[item for item in items if entry_key(item)!=key][:99]
_pending_input=bytearray()
def preserve_input(data):
    _pending_input.extend(data[:1024-len(_pending_input)])
def event_key(timeout=.2):
    fd=sys.stdin.fileno()
    if not _pending_input and not select.select([fd],[],[],timeout)[0]:return None
    c=bytes([_pending_input.pop(0)]) if _pending_input else os.read(fd,1)
    if c==b'\x1b':
        seq=c
        while len(seq)<12 and (_pending_input or select.select([fd],[],[],.035)[0]):
            seq+=bytes([_pending_input.pop(0)]) if _pending_input else os.read(fd,1)
            if seq[-1:] in b'ABCDHF~':break
        return {b'\x1b[A':'up',b'\x1b[B':'down',b'\x1b[C':'right',b'\x1b[D':'left',b'\x1b[5~':'pgup',b'\x1b[6~':'pgdn',b'\x1bOA':'up',b'\x1bOB':'down',b'\x1bOC':'right',b'\x1bOD':'left'}.get(seq,'esc')
    return c.decode(errors='ignore').lower()

@contextlib.contextmanager
def raw_ui():
    fd=sys.stdin.fileno();old=termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd);sys.stdout.write('\033[?25l');sys.stdout.flush();yield
    finally:
        termios.tcsetattr(fd,termios.TCSADRAIN,old);sys.stdout.write(RESET+'\033[?25h');sys.stdout.flush()

# Ultra Cinema: prepare local, compressed frames one half at a time.
# This does not claim to precompute terminal escape sequences or bypass access controls.
class BufferCancelled(Exception): pass

CINEMA_FMT=('bv*[height>=720][height<=1800][fps<=30]+ba/'
            'b[height>=720][height<=1800][fps<=30]/'
            'bv*[height>=720][height<=1800]+ba/b[height>=720][height<=1800]')
BUFFER_LOG=APP/'buffered.log'
AD_DEFAULT={'name':'Terminal Cinema','message':'Discover free software and useful public resources.','contact':'Unpaid community promotion.'}

def ad_values(state):
    obj=state.get('cinema_ad',{})
    if not isinstance(obj,dict):obj={}
    return {k:clean(obj.get(k) or v)[:240] for k,v in AD_DEFAULT.items()}

def inspect_local(path):
    p=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,timeout=30,check=True)
    d=json.loads(p.stdout); v=next((x for x in d.get('streams',[]) if x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic')),None)
    if not v:raise ValueError('No video stream found.')
    from fractions import Fraction
    try: fps=float(Fraction(v.get('avg_frame_rate','0/1')))
    except (ValueError,ZeroDivisionError):fps=0
    return {'duration':float(d['format']['duration']),'height':int(v['height']),'fps':fps,'codec':v.get('codec_name'),'pix_fmt':v.get('pix_fmt'),'audio':any(x.get('codec_type')=='audio' for x in d.get('streams',[])),'audio_codec':next((x.get('codec_name') for x in d.get('streams',[]) if x.get('codec_type')=='audio'),None)}

def cinema_info(url,folder=None,phase_start=None,ad=None,deadline=None,format_id=None):
    if not is_youtube(url):
        d=inspect_local(url);d.update(local=True,title=Path(url).name)
    else:
        cmd=ytdlp()+['--ignore-config','--no-playlist','--skip-download','--no-warnings','--dump-single-json','-f',format_id or CINEMA_FMT,'-S','res,fps:30,vcodec:h264','--',url]
        if folder is not None:
            metadata=folder/'metadata.json'
            with metadata.open('wb') as output:
                run_prep_job(cmd,'Selected video','Checking source resolution and duration…',folder,phase_start,ad,deadline,stdout_file=output,timeout=90)
            d=json.loads(metadata.read_text());metadata.unlink(missing_ok=True)
        else:
            p=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
            if p.returncode:raise ValueError('Could not select an authorized 720–1800p stream. Check the URL or use standard HD.')
            d=json.loads(p.stdout)
        d.update(local=False)
        if d.get('is_live') or d.get('live_status') in ('is_live','is_upcoming'):raise ValueError('Buffered mode requires a finished video, not a livestream.')
        if not d.get('format_id'):raise ValueError('No usable video format found.')
    if not 720<=int(d.get('height') or 0)<=1800:raise ValueError('Buffered mode requires an available 720–1800p source (no upscaling).')
    if not 0<float(d.get('duration') or 0)<86400:raise ValueError('A finite video shorter than 24 hours is required.')
    return d

def cache_size(folder):
    total=0
    for p in folder.glob('*'):
        try:
            if p.is_file():total+=p.stat().st_size
        except FileNotFoundError:pass  # downloader can rename a partial file concurrently
    return total

# Twenty unpaid, informational community promotions. No sponsor affiliation is implied.
SPONSOR_SCENES = (
    ("TERMINAL CINEMA","YOUR LIBRARY. YOUR TERMINAL.","Find videos, save favorites and revisit your watch history in one keyboard-driven interface.","Press / to search  |  F for favorites","screen","red"),
    ("FFMPEG","MEDIA TOOLS THAT WORK ANYWHERE","Convert, inspect and process audio and video from the command line.","Learn more at ffmpeg.org","terminal","green"),
    ("VLC MEDIA PLAYER","PLAY YOUR MEDIA","A free, open-source multimedia player for a wide variety of formats.","Explore videolan.org","play","amber"),
    ("BLENDER","CREATE WITHOUT LIMITS","Model, animate and render 3D projects with open-source creative tools.","Start at blender.org","cube","amber"),
    ("GIMP","MAKE EVERY PIXEL COUNT","Edit images, create compositions and work with layers using free software.","Explore gimp.org","image","green"),
    ("LIBREOFFICE","YOUR WORK. YOUR DOCUMENTS.","Write documents, build spreadsheets and prepare presentations.","Learn more at libreoffice.org","document","green"),
    ("KRITA","A CANVAS FOR EVERY IDEA","Sketch, paint and illustrate with a digital art application.","Visit krita.org","brush","violet"),
    ("AUDACITY","MAKE SOUND YOUR OWN","Record and edit audio, arrange tracks and export your work.","Explore audacityteam.org","wave","blue"),
    ("OBS STUDIO","SHARE WHAT YOU CREATE","Record your screen and produce live video with open-source software.","Visit obsproject.com","camera","violet"),
    ("WIKIPEDIA","CURIOSITY STARTS HERE","Explore a free encyclopedia built by volunteer contributors.","Discover wikipedia.org","book","blue"),
    ("INTERNET ARCHIVE","EXPLORE THE DIGITAL PAST","Browse archived websites and collections of publicly accessible media.","Visit archive.org","archive","amber"),
    ("OPENSTREETMAP","MAP YOUR WORLD","Discover a collaborative map created by contributors around the world.","Explore openstreetmap.org","map","green"),
    ("PROJECT GUTENBERG","A LIBRARY WITHOUT WALLS","Discover a collection of free ebooks, including public-domain classics.","Read at gutenberg.org","book","amber"),
    ("KDE CONNECT","KEEP YOUR DEVICES CONNECTED","Connect supported devices to share files and use helpful cross-device features.","Explore kdeconnect.kde.org","devices","blue"),
    ("TERMUX","A TERMINAL IN YOUR POCKET","Use a Linux-style command-line environment on supported Android devices.","Learn more at termux.dev","terminal","green"),
    ("PYTHON","BUILD YOUR NEXT IDEA","Learn programming, automate everyday tasks and explore open-source libraries.","Start at python.org","code","blue"),
    ("GIT","KEEP TRACK OF YOUR WORK","Record changes, manage branches and collaborate on software projects.","Learn at git-scm.com","branch","red"),
    ("INKSCAPE","DESIGN AT ANY SCALE","Create vector illustrations, icons and graphics with open-source software.","Explore inkscape.org","brush","violet"),
    ("KDENLIVE","TELL YOUR STORY","Cut clips, arrange timelines and edit videos with an open-source editor.","Visit kdenlive.org","film","blue"),
    ("HANDBRAKE","VIDEO CONVERSION MADE SIMPLE","Convert supported video files for different playback needs.","Learn more at handbrake.fr","film","amber"),
)
AD_ART={
    "screen":(" +----------------+ "," |                | "," |      > PLAY    | "," |                | "," +----------------+ ","       |____|       "),
    "terminal":(" +----------------+ "," | >_             | "," | $ help         | "," |                | "," +----------------+ "),
    "play":("    .--------.    ","   /          \\   ","  |     |>     |  ","   \\          /   ","    '--------'    "),
    "cube":("       +----+     ","      /    /|     ","     +----+ |     ","     |    | +     ","     |    |/      ","     +----+       "),
    "image":(" +----------------+ "," |     o          | "," |    /\\    /\\    | "," |___/  \\__/  \\___| "," +----------------+ "),
    "document":("    +--------+    ","    | ====   |    ","    | ------ |    ","    | ------ |    ","    | ------ |    ","    +--------+    "),
    "brush":("           /|     ","          / /     ","         / /      ","        / /       ","       /_/        ","     .-###-.      ","     '-----'      "),
    "wave":("                  ","   |      |       ","   |  |   | |     "," --|--|---|-|---- ","   |  |   | |     ","      |     |     "),
    "camera":("   +----------+   ","   |  ( O )   |\\  ","   |          | > ","   +----------+/  "),
    "book":(" +------+ +------+ "," | ---- | | ---- | "," | ---- | | ---- | "," | ---- | | ---- | "," +------+_+------+ "),
    "archive":("   +-----------+   ","   | ARCHIVE   |   ","   +-----------+   ","   |  [____]   |   ","   +-----------+   "),
    "map":(" +----------------+ "," | .----.  /     | "," | |    '--'     | "," | +----.  (x)   | "," |      '------. | "," +----------------+ "),
    "devices":(" +----------+       "," |          |  +--+ "," |   >_     |  |  | "," +----------+  +--+ ","    |____|          "),
    "code":(" +----------------+ "," |    <  /  >     | "," |                | "," |   print(...)   | "," +----------------+ "),
    "branch":("   o-------o       ","    \\              ","     o-----o---o   ","            \\      ","             o     "),
    "film":(" +----------------+ "," | o o o o o o o  | "," |    |  >  |     | "," | o o o o o o o  | "," +----------------+ "),
}
AD_COLORS={'red':(255,103,105),'amber':(249,199,115),'green':(116,222,177),'blue':(120,186,255),'violet':(195,166,255)}

def new_ad_session():
    import random
    order=list(range(len(SPONSOR_SCENES)));random.SystemRandom().shuffle(order)
    return {'order':order,'phase':None,'offset':0,'last':-1}

def scene_index(session,part,elapsed):
    if session is None:return (elapsed//5+(10 if part==2 else 0))%len(SPONSOR_SCENES)
    if session['phase']!=part:
        session['phase']=part;session['offset']=session['last']+1
    n=session['offset']+elapsed//5;session['last']=n
    return session['order'][n%len(SPONSOR_SCENES)]

def ad_lines(index,cols,rows,title,stage,elapsed,part,remaining,cache,preview=False,progress=None):
    # Responsive layout shared by live preparation and offline gallery.
    w=max(1,min(cols-2,112));limit=max(0,rows-1)
    if not limit:return []
    dept,headline,body,punch,graphic,palette=SPONSOR_SCENES[index]
    accent='\033[38;2;%d;%d;%dm'%AD_COLORS[palette];green='\033[38;2;116;222;177m'
    heading=[
        ('TERMINAL CINEMA   /   COMMUNITY SHOWCASE',WHITE+BOLD),
        (f'UNPAID PROMOTION  ·  SPOT {index+1:02d} / {len(SPONSOR_SCENES)}',accent),
        ('━'*w,RULE),
    ]
    copy=[(dept,MUTED)]
    copy.extend((t,WHITE+BOLD) for t in wrap(headline,w,2))
    copy.extend((t,INK) for t in wrap(body,w,4))
    copy.extend((t,accent) for t in wrap(punch,w,3))
    if preview:
        footer=[(f'AD GALLERY  /  {index+1:02d} OF {len(SPONSOR_SCENES)}',accent+BOLD),('Q Back   ← / → Browse',WHITE)]
    else:
        footer=[('PRE-ROLL  /  PART ONE' if part==1 else 'INTERMISSION  /  PART TWO',accent+BOLD),(title,WHITE),(stage,INK)]
        if progress is not None:
            pct,eta,speed,rate=progress
            filled=max(0,min(w,int(w*pct/100)))
            detail=f'{pct:5.1f}% prepared  ·  ETA {eta_label(eta)}'
            if speed>0:detail+=f'  ·  {speed:.2f}x real time'
            if rate>0:detail+=f'  ·  {rate/1048576:.2f} MiB/s output'
            footer.extend([(detail,green),('━'*filled+'─'*(w-filled),green)])
            if remaining is not None:footer.append((f'Ad break: {remaining}s minimum remaining',MUTED))
        elif remaining is None:
            span=min(7,w);n=(elapsed*3)%max(1,w-span+1)
            footer.extend([('Estimating preparation time…',green),('─'*n+'━'*span+'─'*(w-n-span),green)])
        else:
            filled=max(0,min(w,int(w*(60-remaining)/60)))
            footer.extend([(f'Intermission · {remaining:02d}s remaining' if remaining else 'Ad complete · finishing preparation…',green),('━'*filled+'─'*(w-filled),green)])
        footer.extend([(f'{elapsed}s elapsed  ·  {cache/1048576:.1f} MiB temporary media',MUTED),('Q cancel   ·   Playback preparation',WHITE)])
    # Always reserve space for controls and preparation status.
    # On compact terminals, reduce copy instead of overlapping the footer.
    if len(footer)>=limit:
        if preview:footer=footer[-limit:]
        else:
            status=footer[2:3]+footer[3:5]
            footer=([footer[0]]+status[:max(0,limit-2)]+[footer[-1]]) if limit>1 else [footer[-1]]
            footer=footer[:limit]
        return [(clip(t,w),style) for t,style in footer]
    room=limit-len(footer)
    if room>=2:
        room-=1;separator=[('━'*w,RULE)]
    else:separator=[]
    # Artwork is never resampled or partially cropped; preserve its input rows
    # as a single rectangular block if sufficient space exists.
    art=AD_ART[graphic]
    aw=max((width(t) for t in art),default=0)
    full=heading+copy
    if art and aw<=w and len(full)+len(art)+1<=room:
        artwork=[(t+' '*max(0,aw-width(t)),accent+BOLD) for t in art]
        content=heading+artwork+[('',INK)]+copy
    elif len(full)<=room:
        content=full
    else:
        essential=[(f'COMMUNITY SPOT {index+1:02d}',accent+BOLD),(headline,WHITE+BOLD)]
        content=(essential+[(t,INK) for t in wrap(body,w,4)]+[(punch,accent)])[:room]
    return [(clip(t,w),style) for t,style in content+separator+footer]

def draw_ad(lines,cols,rows):
    # Single batched update, centered vertically with no line wrap.
    out=['\033[0m\033[H'];top=max(0,(rows-len(lines))//2)
    for y in range(1,rows+1):
        out.append(f'\033[{y};1H\033[2K')
        if top<y<=top+len(lines):
            text,style=lines[y-top-1]
            text=clip(text,max(0,cols-1))
            out.append(' '*max(0,(cols-width(text))//2)+style+text+RESET)
    sys.stdout.write(''.join(out));sys.stdout.flush()

def prep_screen(title,stage,start,folder,ad=None,deadline=None,progress=None):
    import math
    cols,rows=size();elapsed=max(0,int(time.monotonic()-start));part=1 if deadline is None else 2
    remaining=None if deadline is None else max(0,math.ceil(deadline-time.monotonic()))
    index=scene_index(ad,part,elapsed)
    draw_ad(ad_lines(index,cols,rows,title,stage,elapsed,part,remaining,cache_size(folder),progress=progress),cols,rows)

def ad_gallery(initial=0):
    i=initial%len(SPONSOR_SCENES)
    with raw_ui():
        previous=None
        while True:
            c,r=size();signature=(i,c,r)
            if signature!=previous:
                draw_ad(ad_lines(i,c,r,'','',0,1,None,0,True),c,r);previous=signature
            k=event_key(.2)
            if k in ('q','esc','\r','\n'):return
            if k in ('left','up'):i=(i-1)%len(SPONSOR_SCENES)
            if k in ('right','down',' '):i=(i+1)%len(SPONSOR_SCENES)

def temp_usage(folder):
    total=0
    for f in folder.iterdir():
        try:
            if f.is_file():total+=f.stat().st_size
        except FileNotFoundError:pass
    return total

def run_prep_job(cmd,title,stage,folder,phase_start,ad=None,deadline=None,stdout_file=None,timeout=3600,progress_file=None,media_length=None):
    joblog=folder/'prep-job.log'
    with joblog.open('wb') as log:
        log.write(('\n--- '+stage+' ---\n').encode());log.flush()
        proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=stdout_file if stdout_file is not None else log,stderr=log,start_new_session=True)
        try:
            last=-1;job_start=time.monotonic()
            with raw_ui():
                while proc.poll() is None:
                    tick=int(time.monotonic())
                    if tick!=last:
                        progress=read_progress(progress_file,media_length,time.monotonic()-job_start) if progress_file else None
                        prep_screen(title,stage,phase_start,folder,ad,deadline,progress);last=tick
                    if shutil.disk_usage(folder).free<192*1024*1024:raise ValueError('Less than 192 MiB free. Cancelled to protect device storage.')
                    if temp_usage(folder)>512*1024*1024:raise ValueError('Preparation exceeded 512 MiB temporary storage budget.')
                    if time.monotonic()-job_start>timeout:raise ValueError('Preparation timed out.')
                    if event_key(.2) in ('q','esc'):raise BufferCancelled()
            if proc.returncode:raise ValueError(stage+' failed. See '+str(BUFFER_LOG))
        finally:
            if proc.poll() is None:
                import signal
                try:os.killpg(proc.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:os.killpg(proc.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    proc.wait()
            try:
                with joblog.open('rb') as raw:
                    raw.seek(max(0,raw.seek(0,2)-262144));lines=raw.read().decode(errors='replace')
                with BUFFER_LOG.open('a') as safe:safe.write(re.sub(r'https?://[^\s\"\']+','[redacted media URL]',lines))
            except OSError:pass

def eta_label(seconds):
    if seconds is None:return 'calculating…'
    sec=max(0,int(seconds+.5));h,rem=divmod(sec,3600);m,sec=divmod(rem,60)
    return f'{h}h {m:02d}m' if h else f'{m}m {sec:02d}s'

def read_progress(path,length,elapsed):
    if not length or length<=0:return None
    try:
        # ffmpeg emits a sequence of key=value blocks. Read only the tail.
        with open(path,'rb') as f:
            f.seek(max(0,f.seek(0,2)-16384));data=f.read().decode(errors='replace')
        fields={};last={}
        for line in data.splitlines():
            k,sep,v=line.partition('=')
            if sep:fields[k]=v
            if k=='progress':last=fields;fields={}
        if not last:return None
        pos=max(0,min(length,float(last['out_time_us'])/1e6))
        speed=pos/max(elapsed,.001)
        eta=(length-pos)/speed if pos>=.5 and elapsed>=2 and speed>0 else None
        try:rate=max(0,float(last.get('total_size',0)))/max(elapsed,.001)
        except ValueError:rate=0
        return (100*pos/length,eta,speed,rate)
    except (OSError,ValueError,KeyError):return None

def remote_inputs(info,start):
    formats=info.get('requested_formats') or [info]
    if not isinstance(formats,list) or not 1<=len(formats)<=2:raise ValueError('Unsupported stream layout for fast preparation.')
    args=[];video=None;audio=None;vindex=None;aindex=None
    for i,fmt in enumerate(formats):
        u=fmt.get('url','');proto=fmt.get('protocol','')
        if urlparse(u).scheme not in ('http','https') or not urlparse(u).hostname or urlparse(u).username or urlparse(u).password or proto not in ('http','https',''):
            raise ValueError('This stream is not a direct HTTP media file.')
        headers=dict(info.get('http_headers') or {});headers.update(fmt.get('http_headers') or {})
        safe=''.join(f'{k}: {v}\r\n' for k,v in headers.items() if str(k).lower() in ('user-agent','accept','accept-language','origin','referer') and not any(c in str(v) for c in '\r\n') and len(str(v))<=4096)
        if safe:args+=['-headers',safe]
        args+=['-protocol_whitelist','http,https,tcp,tls,crypto','-rw_timeout','30000000']
        if start>0:args+=['-ss',f'{start:.6f}']
        args+=['-i',u]
        if fmt.get('vcodec') not in (None,'none') and video is None:video=fmt;vindex=i
        if fmt.get('acodec') not in (None,'none') and audio is None:audio=fmt;aindex=i
    if video is None:raise ValueError('Video stream missing.')
    maps=['-map',f'{vindex}:v:0']
    if audio is not None:maps+=['-map',f'{aindex}:a:0']
    return args,maps,video,audio

def prepare_half(url,info,folder,part,start,end,phase_start,ad=None,deadline=None,runner=run_prep_job):
    title=clean(info.get('title') or 'Video');target=folder/f'part-{part}.mp4';length=end-start
    progress=folder/f'progress-{part}.txt';progress.unlink(missing_ok=True)
    if shutil.disk_usage(folder).free<256*1024*1024:raise ValueError('Buffered playback needs at least 256 MiB of free temporary storage.')
    if info['local']:
        d=inspect_local(url);inputs=(['-ss',f'{start:.6f}'] if start else [])+['-i',str(url)]
        maps=['-map','0:v:0','-map','0:a:0?'];codec=d['codec'];fps=d['fps'];has_audio=d['audio'];acodec=d['audio_codec'];pix=d['pix_fmt']
    else:
        inputs,maps,v,a=remote_inputs(info,start);codec=str(v.get('vcodec',''));fps=float(v.get('fps') or info.get('fps') or 0);has_audio=a is not None;acodec=str((a or {}).get('acodec',''));pix=None
    # Stream-copy only the initial half, where no accurate input seek is required.
    copy_video=start==0 and codec.startswith(('h264','avc1')) and 0<fps<=30.1 and pix in (None,'yuv420p')
    threads=str(max(1,min(4,(os.cpu_count() or 2)//2)))
    video=['-c:v','copy'] if copy_video else [*(['-vf','fps=30'] if fps>30.1 else []),'-c:v','libx264','-preset','ultrafast','-tune','fastdecode','-crf','19','-pix_fmt','yuv420p','-threads',threads]
    audio=['-c:a','copy'] if start==0 and str(acodec).startswith(('aac','mp4a')) else ['-c:a','aac','-b:a','160k']
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-nostats','-stats_period','0.5','-progress',str(progress),'-y',*inputs,'-t',f'{length:.6f}',*maps,*video,*audio,str(target)]
    stage=f'Preparing half {part} of 2 · '+('fast stream copy' if copy_video else 'single-pass HD conversion')
    runner(cmd,title,stage,folder,phase_start,ad,deadline,progress_file=progress,media_length=length)
    result=inspect_local(target)
    if abs(result['duration']-length)>max(.4,min(2,length*.02)):raise ValueError('Incomplete or oversized section; playback cancelled to avoid skipping video.')
    if has_audio and not result['audio']:raise ValueError('Audio is missing from the prepared clip.')
    if not 720<=result['height']<=1800:raise ValueError('Prepared video did not retain HD resolution.')
    progress.unlink(missing_ok=True)
    return target

def buffered_probe(path):
    p=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,timeout=30,check=True)
    d=json.loads(p.stdout);v=next(x for x in d['streams'] if x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic'))
    return float(d['format'].get('start_time') or 0),float(d['format']['duration']),int(v['height']),any(x.get('codec_type')=='audio' for x in d['streams']),float(v.get('start_time') or 0)

def buffered_format(source):
    return CINEMA_FMT if source=='1800' else source_format(source)

def buffered_metadata(url,folder,phase,ad,source):
    path=folder/'metadata.json'
    with path.open('wb') as out:
        run_prep_job(ytdlp()+['--ignore-config','--no-playlist','--skip-download','--dump-single-json','-f',buffered_format(source),'--',url],'Selected video','Selecting HD video and audio',folder,phase,ad,stdout_file=out,timeout=90)
    info=json.loads(path.read_text());path.unlink(missing_ok=True)
    if info.get('is_live') or info.get('live_status') in ('is_live','is_upcoming'):raise ValueError('Buffered playback requires a finished video.')
    height=int(info.get('height') or 0);duration=float(info.get('duration') or 0)
    if not 0<duration<86400 or not 720<=height<=(1800 if source=='1800' else 1080):raise ValueError('No suitable HD source or finite duration.')
    if source in ('720','1080') and height!=int(source):raise ValueError('Selected source resolution is unavailable.')
    if not info.get('format_id'):raise ValueError('Missing source format.')
    return info

def copy_buffer(info,folder,part,lo,hi,phase,ad,deadline=None):
    target=folder/f'part-{part}.mkv';progress=folder/f'progress-{part}.txt'
    inputs,maps,v,a=remote_inputs(info,lo)
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-nostats','-stats_period','0.5','-progress',str(progress),'-y',*(['-copyts','-start_at_zero'] if lo else []),*inputs,'-to',f'{hi:.6f}',*maps,'-c','copy',str(target)]
    run_prep_job(cmd,info.get('title') or 'Video',f'Half {part}/2 · lossless HD copy',folder,phase,ad,deadline,progress_file=progress if lo==0 else None,media_length=hi-lo)
    origin,last,height,has_audio,video_start=buffered_probe(target)
    if height!=int(info['height']) or (a is not None and not has_audio) or video_start>lo+.5 or origin>lo+.5 or last<hi-max(.5,min(2,(hi-lo)*.01)) or last>hi+2:raise ValueError('Section timestamps or HD/audio validation failed.')
    return target,max(0,lo-origin),max(0,hi-origin)

def full_buffer_download(url,info,folder,phase,ad,deadline=None):
    cmd=ytdlp()+['--ignore-config','--no-playlist','-f',str(info['format_id']),'--concurrent-fragments','4','--retries','3','--fragment-retries','3','--merge-output-format','mkv','--remux-video','mkv','-o',str(folder/'complete.%(ext)s'),'--',url]
    run_prep_job(cmd,info.get('title') or 'Video','Direct download fallback · lossless HD',folder,phase,ad,deadline)
    target=folder/'complete.mkv'
    origin,duration,height,audio,video_start=buffered_probe(target)
    expected_audio=any(x.get('acodec') not in (None,'none') for x in (info.get('requested_formats') or [info]))
    if height!=int(info['height']) or (expected_audio and not audio) or duration<float(info['duration'])-max(.5,min(2,float(info['duration'])*.01)):raise ValueError('Downloaded file failed HD/audio/duration validation.')
    return target

def cinema_play(url,quality,force_fallback,locked,ad,no_zoom,full_buffer=True,source='1800'):
    import tempfile
    ad=new_ad_session()
    try:
        if not shutil.which('ffprobe'):raise ValueError('Install ffmpeg first.')
        BUFFER_LOG.write_text('V5.5 mandatory local buffer log\n')
        with tempfile.TemporaryDirectory(prefix='cinema-',dir=APP) as temp:
            folder=Path(temp);phase=time.monotonic();complete=None
            if Path(url).is_file():
                complete=Path(url).resolve();origin,length,_,_,_=buffered_probe(complete);title=complete.name;info=None
            else:
                info=buffered_metadata(url,folder,phase,ad,source);length=float(info['duration']);title=clean(info.get('title') or 'Video')
            mid=length/2
            for part,lo,hi in ((1,0,mid),(2,mid,length)):
                phase=time.monotonic();deadline=phase+60 if part==2 and source=='1800' else None
                if complete is None:
                    try:target,begin,end=copy_buffer(info,folder,part,lo,hi,phase,ad,deadline)
                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,StopIteration):
                        (folder/f'part-{part}.mkv').unlink(missing_ok=True)
                        with BUFFER_LOG.open('a') as log:log.write('Lossless section unavailable; trying ordinary full download.\n')
                        complete=full_buffer_download(url,info,folder,phase,ad,deadline)
                if complete is not None:target,begin,end=complete,lo,hi
                if deadline is not None:
                    with raw_ui():
                        while time.monotonic()<deadline:
                            prep_screen(title,'Local buffer ready',phase,folder,ad,deadline)
                            if event_key(min(1,max(0,deadline-time.monotonic()))) in ('q','esc'):raise BufferCancelled()
                with zoom(not no_zoom,quality,locked):
                    rc=play(str(target),quality,force_fallback,'auto',locked,buffered=True,segment=(begin,end,FMT))
                if target!=complete:target.unlink(missing_ok=True)
                if rc!=0:return rc
    except (BufferCancelled,KeyboardInterrupt):return 130
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,StopIteration) as e:
        clear();print('Buffered playback: '+clip(str(e),180)+'\nNo streaming fallback. Temporary files removed.');input('Enter to return…');return 2


class Screen:
    def __init__(self,c=None,r=None):
        self.c,self.r=(c,r) if c is not None else size();self.parts={}
    def put(self,y,x,text,style='',n=None,fill=False):
        if not (1<=y<=self.r and 1<=x<self.c):return
        n=min(self.c-x,max(0,n if n is not None else self.c-x));s=pad(text,n) if fill else clip(text,n)
        self.parts.setdefault(y,[]).append(at(y,x,style+s))
    def art(self,y,x,lines,w):
        if x>=1 and x+w<=self.c:
            for j,line in enumerate(lines):
                if 1<=y+j<self.r:self.parts.setdefault(y+j,[]).append(at(y+j,x,line))
    def rule(self,y,x=2,n=None):self.put(y,x,'─'*(max(0,self.c-3) if n is None else max(0,n)),RULE)
    def draw(self):
        # Replace each row in place in a single buffered write. Avoid clearing
        # the entire display before redrawing, and erase stale longer labels.
        out=[RESET]
        for y in range(1,self.r+1):
            out.extend((f'\033[{y};1H\033[2K',''.join(self.parts.get(y,()))))
        out.append(RESET+'\033[H')
        sys.stdout.write(''.join(out));sys.stdout.flush()

def grid_layout(cols,rows):
    side=23 if cols>=150 else 0
    left=side+3 if side else 3;available=max(1,cols-left-2)
    columns=3 if available>=300 else 2 if available>=96 else 1
    top=7;space=max(0,rows-3-top)
    groups=min(3,max(1,space//18))
    cw=max(1,(available-2*(columns-1))//columns)
    block=max(1,space//groups)
    tw=max(1,min(cw-4,320));th=max(0,min(100,tw*9//32,block-4))
    if th<3:
        th=0;groups=max(1,min(9,space//4));block=max(1,space//groups);columns=1;cw=available;tw=0
    else:tw=min(tw,max(1,th*32//9))
    return left,columns,cw,top,groups,block,tw,th

def home_grid(cols,rows,left):
    return rows>=23 and cols-left-2>=68

def preview_dimensions(cols,rows):
    w=max(0,min(320,cols-4));h=max(0,min(100,rows-6,w*9//32))
    return min(w,h*32//9),h

# Offline arcade engines. No extra packages or network requests.
GAME_DIRECTIONS=('left','right','up','down')
def merge_tiles(values):
    remaining=[n for n in values if n];result=[];score=0
    while remaining:
        n=remaining.pop(0)
        if remaining and remaining[0]==n:
            remaining.pop(0);n*=2;score+=n
        result.append(n)
    return result+[0]*(4-len(result)),score

def move_tiles(board,key):
    result=[list(row) for row in board];score=0
    for i in range(4):
        coords=[(i,j) for j in range(4)] if key in ('left','right') else [(j,i) for j in range(4)]
        if key in ('right','down'):coords.reverse()
        merged,points=merge_tiles([board[y][x] for y,x in coords]);score+=points
        for (y,x),value in zip(coords,merged):result[y][x]=value
    return result,score

def spawn_tile(board,rng):
    empty=[(y,x) for y in range(4) for x in range(4) if not board[y][x]]
    if empty:
        y,x=rng.choice(empty);board[y][x]=2 if rng.random()<.9 else 4

def tiles_stuck(board):
    return all(move_tiles(board,key)[0]==board for key in GAME_DIRECTIONS)

GAME_WINS=((0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6))
def game_winner(board):
    for a,b,c in GAME_WINS:
        if board[a] and board[a]==board[b]==board[c]:return board[a]
    return 'draw' if all(board) else None

def game_cpu(board):
    # Pick a winning square, block a loss, then prefer center and corners.
    empty=[i for i in (4,0,2,6,8,1,3,5,7) if not board[i]]
    for mark in ('O','X'):
        for i in empty:
            trial=board[:];trial[i]=mark
            if game_winner(trial)==mark:return i
    return empty[0] if empty else None

def install_arcade_apk():
    import hashlib
    apk=APP/'arcade-preview.apk'
    expected=(APP/'arcade-preview.sha256').read_text().strip()
    if not re.fullmatch(r'[a-f0-9]{64}',expected) or apk.stat().st_size>20*1024*1024 or hashlib.sha256(apk.read_bytes()).hexdigest()!=expected:
        raise ValueError('Companion APK integrity check failed. Reinstall the preview.')
    opener=shutil.which('termux-open')
    if not opener:raise ValueError('Android package installer requires Termux.')
    subprocess.run([opener,'--view','--content-type','application/vnd.android.package-archive',str(apk)],check=True,timeout=10)

def arcade_header(screen,title,detail):
    screen.put(1,3,'TERMINAL CINEMA  /  ARCADE',ACCENT+BOLD)
    screen.put(3,3,title,WHITE+BOLD)
    screen.put(4,3,detail,MUTED)
    screen.rule(5)

def play_tiles():
    import random
    rng=random.Random()
    def reset():
        board=[[0]*4 for _ in range(4)]
        spawn_tile(board,rng);spawn_tile(board,rng)
        return board,0
    board,score=reset();best=0;last=None
    palette={0:('\033[48;2;25;28;34m',MUTED),2:('\033[48;2;42;52;65m',WHITE),4:('\033[48;2;54;68;85m',WHITE),8:('\033[48;2;77;35;44m',WHITE),16:('\033[48;2;125;45;56m',WHITE),32:('\033[48;2;155;58;60m',WHITE),64:('\033[48;2;185;73;63m',WHITE)}
    while True:
        c,r=size();signature=(c,r,tuple(tuple(row) for row in board),score,best)
        if signature!=last:
            screen=Screen(c,r);arcade_header(screen,'2048','Merge matching numbers to reach 2048.')
            if c>=34 and r>=15:
                x=max(3,(c-27)//2);top=max(7,(r-8)//2)
                for y,row in enumerate(board):
                    for j,n in enumerate(row):
                        bg,fg=palette.get(n,('\033[48;2;155;108;38m',WHITE))
                        screen.put(top+y,x+j*7,str(n or '·').center(6),bg+fg+BOLD,6,True)
                state='No moves left' if tiles_stuck(board) else '2048 reached!' if any(n>=2048 for row in board for n in row) else 'Arrow keys to merge'
                screen.put(top+5,x,state,ACCENT if tiles_stuck(board) else MUTED)
                screen.put(6,3,f'SCORE {score}  /  BEST {best}',WHITE+BOLD)
            else:screen.put(7,3,'Enlarge terminal to play.',MUTED)
            screen.put(r-1,3,'R Restart  ·  Q Back',WHITE);screen.draw();last=signature
        with raw_ui():key=event_key(.2)
        if key in ('q','esc'):return
        if key=='r':board,score=reset()
        elif key in GAME_DIRECTIONS and c>=34 and r>=15:
            new,points=move_tiles(board,key)
            if new!=board:
                board=new;score+=points;best=max(score,best);spawn_tile(board,rng)

def play_grid():
    board=['']*9;last=None
    while True:
        c,r=size();winner=game_winner(board);signature=(c,r,tuple(board))
        if signature!=last:
            screen=Screen(c,r);arcade_header(screen,'TIC-TAC-TOE','You are X. Computer is O.')
            if c>=30 and r>=14:
                x=max(3,(c-17)//2);top=max(7,(r-6)//2)
                for i,n in enumerate(board):
                    style=ACCENT+BOLD if n=='X' else WHITE+BOLD if n=='O' else MUTED
                    screen.put(top+i//3,x+(i%3)*6,(n or str(i+1)).center(5),PANEL+style,5,True)
                status='You win!' if winner=='X' else 'Computer wins' if winner=='O' else 'Draw' if winner=='draw' else 'Choose a numbered square'
                screen.put(top+4,x,status,ACCENT+BOLD if winner else INK)
            else:screen.put(7,3,'Enlarge terminal to play.',MUTED)
            screen.put(r-1,3,'1-9 Move  ·  R Restart  ·  Q Back',WHITE);screen.draw();last=signature
        with raw_ui():key=event_key(.2)
        if key in ('q','esc'):return
        if key=='r':board=['']*9
        elif key and key in '123456789' and not winner and c>=30 and r>=14:
            i=int(key)-1
            if not board[i]:
                board[i]='X'
                if not game_winner(board):
                    j=game_cpu(board)
                    if j is not None:board[j]='O'

class PreviewPool:
    def __init__(self,cancel,workers=3):
        self.cancel=cancel;self.tasks=queue.Queue(36);self.threads=[]
        for _ in range(workers):
            t=threading.Thread(target=self._worker,daemon=True,name='preview-worker');t.start();self.threads.append(t)
    def _worker(self):
        _preview_context.cancel=self.cancel
        while not self.cancel.is_set():
            try:future,fn,args=self.tasks.get(timeout=.1)
            except queue.Empty:continue
            if not future.set_running_or_notify_cancel():continue
            try:future.set_result(fn(*args))
            except BaseException as exc:future.set_exception(exc)
    def submit(self,fn,*args):
        f=Future()
        if self.cancel.is_set():f.cancel();return f
        try:self.tasks.put_nowait((f,fn,args))
        except queue.Full:f.set_result(None)
        return f
    def shutdown(self,wait=False,cancel_futures=True):
        self.cancel.set()
        while True:
            try:f,_,_=self.tasks.get_nowait();f.cancel()
            except queue.Empty:break
        if wait:
            deadline=time.monotonic()+.15
            for t in self.threads:t.join(max(0,deadline-time.monotonic()))

class Browser:
    def __init__(self,args):
        self.args=args;self.state=read_state();
        for name in ('history','favorites','searches'):
            if not isinstance(self.state.get(name),list):self.state[name]=[]
        for name in ('history','favorites'):
            self.state[name]=[e for e in self.state[name] if isinstance(e,dict)]
        self.state['searches']=[x for x in self.state['searches'] if isinstance(x,str)]
        self.baseline=json.loads(json.dumps(self.state))
        self.quality='balanced';self.source_quality='1080';self.locked=False;self.full_buffer=True
        self.cancel_requests=threading.Event();self.pool=ThreadPoolExecutor(max_workers=2);self.thumb_pool=PreviewPool(self.cancel_requests);self.pages={};self.images={};self.notice='';self.section='Home';self.query=None;self.label='';self.page=0;self.selected=0;self.stack=[];self.home_selected=0;self.quit=False;self.last_signature=None
    def persist(self):
        self.quality='balanced';self.source_quality='1080';self.locked=False
        self.state.update(quality='balanced',source_quality='1080',locked_detail=False,cinema_full_buffer=True)
        try:save_state(self.state,self.baseline);self.baseline=json.loads(json.dumps(self.state));return True
        except OSError:self.notice='Could not save local library.';return False
    def save_quality(self):
        if self.persist():self.notice='Saved: '+self.quality.title()+' / '+self.source_quality.upper()+' / '+('Fixed' if self.locked else 'Adaptive')
    def edit_ad(self):
        ad_gallery();self.last_signature=None
    def go(self,section,query=None,label='',push=True):
        if push and query is None and (section,query,label)==(self.section,self.query,self.label):return
        if push:
            self.stack.append((self.section,self.query,self.label,self.page,self.selected))
            self.stack=self.stack[-64:]
        self.section,self.query,self.label=section,query,label;self.page=self.selected=0;self.notice='';self.last_signature=None
    def back(self):
        if self.stack:self.section,self.query,self.label,self.page,self.selected=self.stack.pop()
        elif self.section!='Home':self.go('Home',push=False)
        else:self.quit=True
        self.notice='';self.last_signature=None
    def search(self,s):
        s=s.strip()
        if not s:return
        if re.match(r'^(?:www\.)?(?:youtube\.com|youtu\.be)/',s,re.I):s='https://'+s
        if s in (':help',':keys'):self.show_help();return
        if s in (':spark',':date'):
            self.notice='Unknown command. Use :help for available commands.';self.last_signature=None;return
        if s==':clear-history':
            clear()
            try:answer=input('Clear watch and search history? [y/N] ').strip().lower()
            except (EOFError,KeyboardInterrupt):answer=''
            if answer=='y':
                history,searches=self.state['history'],self.state['searches']
                self.state['history']=[];self.state['searches']=[]
                if self.persist():
                    self.page=0;self.selected=0
                    self.notice='History cleared. Favorites retained.'
                else:
                    self.state['history'],self.state['searches']=history,searches
            self.last_signature=None;return
        if len(s)>2048:self.notice='Search or URL is too long.';return
        try:
            if s.startswith(':quality ') or s==':cinema':self.notice='Adaptive HD is always enabled.'
            elif s in (':ad',':ads'):self.edit_ad()
            elif s in (':quit',':q'):self.quit=True
            elif s.startswith('@') or s.startswith('channel:') or (is_youtube(s) and re.match(r'^/(?:@|channel/|c/|user/)',urlparse(s).path)):
                c=s.removeprefix('channel:').strip();self.go('Channel',channel_url(c),c)
            elif is_youtube(s) or os.path.isfile(os.path.expanduser(s)):self.watch({'url':os.path.expanduser(s),'title':s},direct=True)
            else:
                self.state['searches']=[s]+[v for v in self.state['searches'] if v!=s][:19];self.persist();self.go('Search','ytsearch60:'+s,s)
        except (ValueError,OSError) as e:self.notice=clip(str(e),150)
    def arcade(self):
        games=(('2048','Merge tiles and chase your high score','OFFLINE'),('Tic-tac-toe','Play against the computer','OFFLINE'),('Web games','Play online in Cinema Arcade','WEBVIEW'),('Install companion','Open Android package installer','SETUP'))
        selected=0;last=None
        while True:
            c,r=size();signature=(c,r,selected,self.notice)
            if signature!=last:
                screen=Screen(c,r);arcade_header(screen,'GAMES ARCADE','Choose a game or launch the Android companion.')
                for i,(name,desc,label) in enumerate(games):
                    y=7+i*(2 if r>=18 else 1);style=SELECT+WHITE+BOLD if i==selected else PANEL+INK+BOLD
                    screen.put(y,3,('▸ ' if i==selected else '  ')+name,style,c-6,True)
                    if c>=46:screen.put(y,c-width(label)-4,label,style)
                    if r>=18:screen.put(y+1,3,'  '+desc,MUTED)
                if self.notice:screen.put(r-3,3,self.notice,ACCENT,c-6)
                screen.rule(r-2);screen.put(r-1,3,'↑↓ Choose  ·  Enter Play  ·  Q Back',WHITE);screen.draw();last=signature
            with raw_ui():key=event_key(.2)
            if key in ('q','esc'):break
            if key in ('up','left'):selected=(selected-1)%len(games);self.notice=''
            elif key in ('down','right'):selected=(selected+1)%len(games);self.notice=''
            elif key in ('\r','\n'):
                self.notice=''
                if selected==0:play_tiles()
                elif selected==1:play_grid()
                elif selected==2:self.open_website()
                else:
                    try:install_arcade_apk();self.notice='Approve installation in Android.'
                    except (OSError,ValueError,subprocess.SubprocessError) as e:self.notice=clip(str(e),150)
                last=None
        self.notice='';self.last_signature=None
    def open_website(self):
        # Local, user-configured link. Never fetch, interpret, or execute SVG
        # or HTML in the player, and never open it without a keypress.
        try:
            with (APP/'web-shortcut.txt').open(encoding='utf-8') as f:
                url=f.read(2049).strip()
            if not url or len(url)>2048 or any(ch.isspace() or ord(ch)<32 or ord(ch)==127 for ch in url):
                raise ValueError('Invalid website shortcut.')
            parsed=urlparse(url)
            if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError('Website shortcut must be an HTTPS URL without credentials.')
            opener=shutil.which('am')
            if not opener:raise ValueError('Cinema Arcade requires Android.')
            result=subprocess.run([opener,'start','-W','-n','org.terminalcinema.arcade.preview/.MainActivity','--es','url',url],capture_output=True,text=True,timeout=12)
            if result.returncode or 'Error:' in result.stdout+result.stderr or 'Exception' in result.stdout+result.stderr:
                raise ValueError('Companion unavailable. Choose Install companion in Games.')
            self.notice='Cinema Arcade opened.'
        except FileNotFoundError:
            self.notice='Configure your link in web-shortcut.txt first.'
        except (ValueError,OSError,subprocess.SubprocessError) as e:
            self.notice=clip(str(e),150)
        self.last_signature=None
    def show_help(self):
        clear()
        print(ACCENT+BOLD+'TERMINAL CINEMA / KEYBOARD GUIDE'+RESET)
        print("\n/ Search, URL or @channel   ? Help   Q Back\n"
              "H Watch history   F Favorites   O Settings   G Games\n"
              "Left/Right Select   Up/Down Page   Enter Play\n"
              "T Full thumbnail   S Save   C Channel   R Retry\n\n"
              "PLAYBACK\nSpace Pause   M Mute   9/0 Volume   Q Stop\n\n"
              "Search commands: :help, :ads, :clear-history\n"
              "Diagnostics: YouTube --doctor, --stats, --benchmark-status\n"
              f"Terminal Cinema V{VERSION} · Adaptive HD playback.")
        try:input('\nEnter to return…')
        except (EOFError,KeyboardInterrupt):pass
        self.last_signature=None
    def prompt(self,initial=''):
        clear();print(ACCENT+BOLD+'TERMINAL CINEMA'+RESET+'  /  SEARCH\n');print(WHITE+'Find something to watch'+RESET);print(MUTED+'Video title  ·  @channel  ·  YouTube URL  ·  Local file'+RESET);print(MUTED+'Enter an empty line to return.'+RESET+'\n')
        try:s=input('Search > ').strip()
        except (EOFError,KeyboardInterrupt):return
        self.search(s or initial)
    def watch(self,e,direct=False):
        u=e.get('url') if direct else entry_url(e)
        if not u:return
        if is_youtube(u):self.state['history']=dedup_add(self.state['history'],e);self.persist()
        sys.stdout.write(RESET+'\033[?1049l');sys.stdout.flush()
        clear();print(ACCENT+BOLD+'TERMINAL CINEMA  /  NOW PLAYING'+RESET+'\n');print(WHITE+BOLD+clip(e.get('title') or u,max(1,size()[0]-2))+RESET);print(MUTED+'Adaptive HD  ·  Preparing playback'+RESET);print(MUTED+'Space pause  ·  M mute  ·  Q return  ·  9/0 volume'+RESET,flush=True)
        try:
            cinema_play(u,self.quality,self.args.fallback,self.locked,None,self.args.no_zoom,True,self.source_quality)
        except (OSError,ValueError) as exc:self.notice=clip(str(exc),150)
        finally:sys.stdout.write('\033[?1049h');sys.stdout.flush()
        self.last_signature=None
    def source(self,count):
        if self.section in ('History','Favorites'):
            items=self.state['history' if self.section=='History' else 'favorites'];return items[self.page*count:(self.page+1)*count],False,self.page*count+count<len(items),None
        if self.section not in ('Search','Channel'):return [],False,False,None
        start=self.page*count+1;k=(self.query,start,count)
        if start>60:return [],False,False,None
        if k not in self.pages:
            if len(self.pages)>=48:
                for old in list(self.pages):
                    if self.pages[old].done():
                        self.pages.pop(old)
                        if len(self.pages)<32:break
            if len(self.pages)>=48:return [],False,False,'Search queue busy. Try again shortly.'
            self.pages[k]=self.pool.submit(extract,self.query,start,min(60,start+count-1),self.cancel_requests)
        future=self.pages[k]
        if not future.done():return [],True,False,None
        try:entries=future.result()
        except Exception as e:return [],False,False,clip(str(e),180)
        more=len(entries)==count and start+count<=60
        return entries,False,more,None
    def thumbs(self,entries,tw,th):
        if not th:return [None]*len(entries)
        result=[]
        for e in entries:
            k=(thumb_url(e),tw,th)
            if k not in self.images:
                if len(self.images)>=36:
                    self.images={key:future for key,future in self.images.items() if not future.done()}
                if len(self.images)>=36:
                    result.append(None)
                    continue
                self.images[k]=self.thumb_pool.submit(thumbnail,*k)
            f=self.images[k]
            if f.done():
                try:result.append(f.result() or False)
                except Exception:result.append(False)
            else:result.append(None)
        return result
    def preview(self,e):
        url=thumb_url(e)
        if not url:self.notice='Thumbnail unavailable.';return
        with zoom(not self.args.no_zoom,'detail',True):
            future=None;last=None;drawn=None
            while True:
                c,r=size();w,h=preview_dimensions(c,r)
                if (w,h)!=last:
                    if future is not None:future.cancel()
                    future=self.thumb_pool.submit(thumbnail,url,w,h) if w and h else None
                    last=(w,h);drawn=None
                ready=future is not None and future.done()
                if ready:
                    try:art=future.result()
                    except Exception:art=None
                else:art=None
                signature=(c,r,ready)
                if signature!=drawn:
                    screen=Screen(c,r);screen.put(1,3,'TERMINAL CINEMA  /  PREVIEW',ACCENT+BOLD)
                    screen.put(2,3,e.get('title') or 'Untitled',INK+BOLD)
                    if art:screen.art(3+max(0,(r-6-h)//2),max(1,(c-w)//2+1),art,w)
                    elif future is None:screen.put(4,3,'Enlarge the terminal to view the thumbnail.',MUTED)
                    else:screen.put(4,3,'Preview unavailable' if ready else 'Loading high-resolution thumbnail…',MUTED)
                    screen.put(r-2,3,f'{w} × {h*2} color samples   ·   Full RGB',MUTED);screen.put(r-1,3,'Q / T / Esc Back',WHITE)
                    screen.draw();drawn=signature
                with raw_ui():k=event_key(.2)
                if k in ('q','esc','t','\r','\n'):
                    if future is not None:future.cancel()
                    break
        self.last_signature=None
    def render(self,entries,loading,more,error,thumbs,g):
        s=Screen();c,r=s.c,s.r;left,columns,cw,top,groups,block,tw,th=g
        if c<34 or r<14:s.put(1,1,'Enlarge terminal. / search · Q exit');s.draw();return
        s.put(1,3,'▶ TERMINAL CINEMA',ACCENT+BOLD,18)
        version=f'V{VERSION}  ·  ADAPTIVE HD' if c>=54 else f'V{VERSION}'
        s.put(1,c-width(version)-1,version,MUTED)
        query=' /  Search videos, channels or URLs'
        if self.section in ('Search','Channel') and self.label:query=' /  '+self.label
        s.put(3,3,query,INK+PANEL,c-6,True);s.rule(4)
        if left>3:
            s.put(5,3,'LIBRARY',MUTED+BOLD,18)
            for i,(name,shortcut) in enumerate((('Home',''),('Search','/'),('History','H'),('Favorites','F'),('Settings','O'))):
                active=name==self.section or name=='Search' and self.section=='Channel'
                s.put(7+i,3,('▸ ' if active else '  ')+name,WHITE+BOLD+SELECT if active else INK+PANEL,18,True)
                if shortcut:s.put(7+i,19,shortcut,WHITE+SELECT if active else MUTED+PANEL,1)
            for y in range(5,r-3):s.put(y,left-2,'│',RULE)
            if r>=21:
                s.put(r-7,3,'ON THIS DEVICE',MUTED,18)
                s.put(r-6,3,f'{len(self.state["favorites"])} saved',INK,18)
                s.put(r-5,3,f'{len(self.state["history"])} watched',INK,18)
        if self.section=='Home':
            s.put(5,left,'Your terminal cinema',WHITE+BOLD)
            actions=[('Search','Find videos and channels','/'),('History','Continue watching','H'),('Favorites','Open your saved videos','F'),('Settings','Playback and diagnostics','O'),('Games','Play offline or open web games','G')]
            available=c-left-2
            two=home_grid(c,r,left);compact=not two and r<29
            tile=(available-2)//2 if two else available
            y=8 if not compact else 6
            for i,(name,desc,shortcut) in enumerate(actions):
                x=left+(i%2)*(tile+2) if two else left
                yy=y+(i//2)*4 if two else y+i*(1 if compact else 3)
                active=i==self.home_selected
                style=SELECT+WHITE+BOLD if active else PANEL+INK+BOLD
                count=f'  {len(self.state["history"])}' if name=='History' else f'  {len(self.state["favorites"])}' if name=='Favorites' else ''
                s.put(yy,x,('▸ ' if active else '  ')+name+count,style,tile,True)
                s.put(yy,x+tile-3,shortcut,style,1)
                if not compact:s.put(yy+1,x,'  '+desc,PANEL+MUTED,tile,True)
            y+=12 if two else len(actions)*(1 if compact else 3)
            if y+1<r-4 and self.state['searches']:
                s.put(y,left,'RECENT SEARCHES',ACCENT+BOLD)
                for i,q in enumerate(self.state['searches'][:min(5,max(0,r-y-5))]):s.put(y+1+i,left,f'{i+1}  {q}',INK)
            elif y+2<r-4:
                s.put(y,left,'READY TO WATCH',MUTED+BOLD)
                s.put(y+1,left,'Search, watch and save videos in one place.',MUTED)
        elif self.section=='Settings':
            s.put(5,left,'ADAPTIVE HD',ACCENT+BOLD)
            s.put(6,left,'One automatic profile · always enabled',WHITE+BOLD)
            profile=prerender_v59.benchmark_profile(APP)
            metrics=[
                ('SOURCE','1080p input'),
                ('TARGET',f'{prerender_v59.profile_fps(APP)} FPS'),
                ('DETAIL',f'{prerender_v59.profile_columns(APP)} columns'),
                ('BUFFER',f'{prerender_v59.START}s startup target'),
                ('CALIBRATION',('Stable candidate' if profile['stable'] else 'Conservative') if profile else 'Not calibrated'),
            ]
            available=c-left-2
            # On short screens show a single compact line rather than overlap.
            if r<19:
                for y,(label,value) in enumerate(metrics[:max(0,r-11)],8):
                    s.put(y,left,f' {label:<12} {value}',PANEL+INK,available,True)
            else:
                two=available>=64;tile=(available-2)//2 if two else available
                for i,(label,value) in enumerate(metrics):
                    x=left+(i%2)*(tile+2) if two else left
                    y=8+i//2*2 if two else 8+i
                    s.put(y,x,f' {label:<12} {value}',PANEL+INK,tile,True)
                y=15
                if profile and y<r-4:
                    s.put(y,left,f'Completed writes: {profile["writes"]:.1f} FPS · Pre-render: {profile["prep_fps"]:.1f} FPS',INK)
                    y+=1
                    if y<r-3:s.put(y,left,'Terminal writes are not physical screen refresh.',MUTED)
                    y+=1
                if y<r-3:s.put(y,left,'YouTube --benchmark   Recalibrate',MUTED)
            s.rule(r-2);s.put(r-1,3,'A Ad gallery   D Diagnostics   Q Back',WHITE,c-5);s.draw();return
        else:
            title=self.label or self.section
            page=f'PAGE {self.page+1:02}'+(' +' if more else '')
            s.put(5,left,title,WHITE+BOLD,max(1,c-left-width(page)-4))
            s.put(5,c-width(page)-1,page,MUTED)
            if loading:
                s.put(8,left,'Fetching results…',ACCENT+BOLD);s.put(10,left,'Q  Return to previous screen',MUTED)
            elif error:
                s.put(8,left,'Could not load results',ACCENT+BOLD)
                for i,line in enumerate(wrap(error,c-left-2,max(1,min(3,r-12)))):s.put(9+i,left,line,MUTED)
                s.put(min(r-4,12),left,'R retry · Q back',INK)
            elif not entries:
                s.put(8,left,'No videos here yet.',WHITE+BOLD);s.put(10,left,'Search with / or go back with Q.',MUTED)
            saved_keys={entry_key(a) for a in self.state['favorites']}
            for i,e in enumerate(entries[:columns*groups]):
                x=left+(i%columns)*(cw+2);y=top+(i//columns)*block;active=i==self.selected
                st=SELECT+WHITE if active else PANEL+INK
                saved=entry_key(e) in saved_keys
                tag=f'{"▶" if active else " "} {i+1}'+('  SAVED' if saved else '')
                s.put(y,x,tag,st+BOLD,cw,True)
                dur=duration(e.get('duration'))
                if width(dur)+width(tag)+3<cw:s.put(y,x+cw-width(dur)-1,dur,st,width(dur))
                if th:
                    art=thumbs[i] if i<len(thumbs) else None
                    for j in range(th):s.put(y+1+j,x,'',PANEL,cw,True)
                    if art:s.art(y+1,x+(cw-tw)//2,art,tw)
                    else:s.put(y+1+th//2,x+1,'Loading preview…' if art is None else 'Preview unavailable',PANEL+MUTED,cw-2)
                title_lines=wrap(e.get('title') or 'Untitled',max(1,cw-2),2)
                for j in range(2):s.put(y+th+1+j,x,' '+(title_lines[j] if j<len(title_lines) else ''),st+BOLD,cw,True)
                meta=e.get('channel') or e.get('uploader') or 'YouTube';views=fmt_views(e.get('view_count'))
                s.put(y+th+3,x,' '+meta+(' · '+views if views else ''),PANEL+MUTED,cw,True)
            if entries:
                e=entries[min(max(0,self.selected),len(entries)-1)]
                s.put(r-3,left,'Selected: '+str(e.get('title') or 'Untitled'),SELECT+WHITE+BOLD,c-left-2,True)
        s.rule(r-2)
        if self.notice:s.put(r-3,left,self.notice,ACCENT,c-left-2,True)
        if self.section=='Home':
            footer='↑↓←→ Choose   Enter Open   / Search   H History   F Favorites   O Settings   W Website   ? Help   Q Quit'
            compact_footer='↑↓ Choose  Enter  /  ?  Q'
        else:
            footer='←→ Select   ↑↓ Pages   Enter Play   T Preview   S Save   C Channel   / Search   ? Help   Q Back'
            compact_footer='←→ Select  Enter  /  ?  Q'
        s.put(r-1,3,footer if width(footer)<=c-5 else compact_footer,WHITE,c-5);s.draw()
    def run(self,initial=''):
        if initial:self.search(initial)
        prior_count=None
        while not self.quit:
            g=grid_layout(*size());count=g[1]*g[4]
            if prior_count and count!=prior_count:
                anchor=self.page*prior_count+self.selected;self.page,self.selected=divmod(anchor,count)
            prior_count=count
            entries,loading,more,error=self.source(count)
            if not loading and not error:self.selected=min(self.selected,max(0,len(entries)-1))
            thumbs=self.thumbs(entries,g[-2],g[-1])
            sig=(size(),self.section,self.page,self.selected,self.home_selected,self.quality,self.source_quality,self.locked,self.notice,loading,error,tuple(id(x) for x in thumbs),tuple(entry_url(x) for x in entries))
            if sig!=self.last_signature:self.render(entries,loading,more,error,thumbs,g);self.last_signature=sig
            with raw_ui():k=event_key(.18)
            if k is None:continue
            if k in ('q','esc'):self.back();continue
            if k=='?':self.show_help();continue
            if k=='/':self.prompt();self.last_signature=None;continue
            if k=='h':self.go('History');continue
            if k=='f':self.go('Favorites');continue
            if k=='o':self.go('Settings');continue
            if self.section=='Home':
                if k=='g':self.arcade()
                elif k in ('left','right','up','down'):
                    stride=2 if k in ('up','down') and home_grid(*size(),g[0]) else 1
                    self.home_selected=(self.home_selected+(-stride if k in ('left','up') else stride))%5
                elif k in ('\n','\r'):
                    if self.home_selected==0:self.prompt()
                    elif self.home_selected==4:self.arcade()
                    else:self.go(('Home','History','Favorites','Settings')[self.home_selected])
                elif k.isdigit() and 1<=int(k)<=min(5,len(self.state['searches'])):self.search(self.state['searches'][int(k)-1])
            elif self.section=='Settings':
                if k=='a':self.edit_ad()
                elif k=='d':
                    clear();p=APP/'playback.log.stats';print(p.read_text()[-5000:] if p.exists() else 'No native statistics yet.');input('\nEnter to return...');self.last_signature=None
            else:
                if k in ('down','pgdn') and more:self.page+=1;self.selected=0
                elif k in ('up','pgup') and self.page:self.page-=1;self.selected=0
                elif k=='r' and self.query:
                    old=self.pages.get((self.query,self.page*count+1,count))
                    if old is None or old.done():
                        self.pages.pop((self.query,self.page*count+1,count),None)
                        self.images={k:v for k,v in self.images.items() if not v.done()}
                        thumbnail.cache_clear()
                        if 'thumbnail_blob' in globals():thumbnail_blob.cache_clear()
                        self.notice='Refreshing results…' 
                elif entries:
                    if k=='left':self.selected=(self.selected-1)%len(entries)
                    elif k=='right':self.selected=(self.selected+1)%len(entries)
                    elif k=='t':self.preview(entries[self.selected])
                    elif k=='s':
                        e=entries[self.selected];key=entry_key(e);fav=self.state['favorites']
                        exists=any(entry_key(item)==key for item in fav)
                        self.state['favorites']=[item for item in fav if entry_key(item)!=key] if exists else dedup_add(fav,e)
                        if self.persist():self.notice='Removed from favorites.' if exists else 'Saved to favorites.'
                        else:self.state['favorites']=fav
                    elif k=='c':
                        e=entries[self.selected];cid=e.get('channel_id') or e.get('uploader_id') or e.get('channel_url')
                        try:self.go('Channel',channel_url(cid or ''),e.get('channel') or e.get('uploader') or str(cid))
                        except ValueError:self.notice='Channel link unavailable for this result.'
                    elif k in ('\r','\n') or (k.isdigit() and 1<=int(k)<=len(entries)):
                        if k.isdigit():self.selected=int(k)-1
                        self.watch(entries[self.selected])
            self.last_signature=None
    def close(self):
        self.cancel_requests.set();self.pool.shutdown(wait=True,cancel_futures=True);self.thumb_pool.shutdown(wait=True,cancel_futures=True)

def main():
    p=argparse.ArgumentParser(description='YouTube V6.5.2 Terminal Cinema');p.add_argument('query',nargs='*');p.add_argument('--no-zoom',action='store_true');p.add_argument('--restore-font',action='store_true');p.add_argument('--fallback',action='store_true',help=argparse.SUPPRESS);p.add_argument('--stats',action='store_true');p.add_argument('--quality',choices=['fast','balanced','detail'],help=argparse.SUPPRESS);p.add_argument('--cinema',action='store_true',help=argparse.SUPPRESS);p.add_argument('--ad-preview',type=int,choices=range(1,21),metavar='1–20');p.add_argument('--benchmark',action='store_true',help='Recalibrate this device');p.add_argument('--benchmark-status',action='store_true',help='Show saved calibration');p.add_argument('--doctor',action='store_true',help='Inspect local installation and dependencies');p.add_argument('--visual-test',action='store_true',help='Play an offline motion and color test');p.add_argument('--install-arcade',action='store_true',help='Open Android installation approval');p.add_argument('--arcade-url',metavar='HTTPS_URL',help='Set local web game URL');args=p.parse_args()
    if args.install_arcade:
        try:install_arcade_apk();print('Approve the APK installation in Android.');return 0
        except (OSError,ValueError,subprocess.SubprocessError) as e:print('Arcade:',e);return 1
    if args.arcade_url is not None:
        u=args.arcade_url
        try:
            parsed=urlparse(u)
            if len(u)>2048 or any(ch.isspace() or ord(ch)<32 or ord(ch)==127 for ch in u) or parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password:raise ValueError('Use a valid HTTPS URL without credentials.')
            APP.mkdir(parents=True,exist_ok=True);(APP/'web-shortcut.txt').write_text(u+'\n');print('Arcade URL saved locally.');return 0
        except (OSError,ValueError) as e:print('Arcade:',e);return 1
    if args.doctor:
        print('Terminal Cinema 6.5.2 | Local diagnostics')
        print('Terminal: %s columns x %s rows'%size())
        for cmd in ('ffmpeg','ffprobe','mpv','clang','deno','node'):
            print(f'{cmd}: '+('available' if shutil.which(cmd) else 'not found'))
        import importlib.util
        print('yt-dlp: '+('available' if importlib.util.find_spec('yt_dlp') else 'not found'))
        print('Native encoder: '+('available' if (CODE_ROOT/'prerender-v57').is_file() else 'missing'))
        if APP.exists():print('Free storage: %.0f MiB'%(shutil.disk_usage(APP).free/1048576))
        print(prerender_v59.benchmark_status(APP))
        print('No URLs, credentials or network checks included.')
        return
    if args.restore_font:
        import fcntl
        APP.mkdir(parents=True,exist_ok=True)
        with (APP/'session.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:print('Close the other Terminal Cinema session before restoring the font.');return 1
            restore_font()
        return
    if args.ad_preview is not None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            sys.stdout.write('\033[?1049h');sys.stdout.flush()
            try:ad_gallery(args.ad_preview-1)
            finally:sys.stdout.write(RESET+'\033[?25h\033[?1049l');sys.stdout.flush()
        else:print('\n'.join(t for t,_ in ad_lines(args.ad_preview-1,80,30,'','',0,1,None,0,True)))
        return
    if args.stats:
        f=APP/'playback.log.stats';print(f.read_text()[-8000:] if f.exists() else 'No native playback statistics yet.');return
    if args.benchmark_status:print(prerender_v59.benchmark_status(APP));return
    if not sys.stdin.isatty() or not sys.stdout.isatty():p.error('An interactive terminal is required.')
    APP.mkdir(parents=True,exist_ok=True)
    import fcntl
    session_lock=(APP/'session.lock').open('a')
    try:fcntl.flock(session_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:print('Another Terminal Cinema session is active. Close it before starting playback.');session_lock.close();return 1
    restore_font()
    try:prerender_v59.ensure_benchmark(globals(),getattr(args,'no_zoom',False),args.benchmark)
    except KeyboardInterrupt:
        print('Calibration cancelled. Launch again to retry.');return 130
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        print('Calibration could not finish:',str(e)[:180],'\nUsing safe Adaptive HD defaults; next launch will retry.')
        if args.benchmark:return 2
    if args.benchmark:return
    if args.visual_test:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='visual-test-',dir=APP) as folder:
            clipfile=Path(folder)/'motion.mp4'
            print('Preparing offline 1080p motion test…',flush=True)
            try:
                subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=18','-f','lavfi','-i','sine=frequency=440:duration=18','-af','volume=0.04','-threads','2','-c:v','libx264','-preset','ultrafast','-g','60','-c:a','aac','-shortest',str(clipfile)],check=True,timeout=90)
                return prerender_v59.run(globals(),str(clipfile),'balanced',False,False,None,args.no_zoom)
            except (OSError,subprocess.SubprocessError) as e:
                print('Offline visual test could not be prepared:',e);return 2
    b=Browser(args)
    try:
        sys.stdout.write('\033[?1049h');sys.stdout.flush();b.run(' '.join(args.query))
    finally:
        b.close();sys.stdout.write(RESET+'\033[?25h\033[?1049l');sys.stdout.flush()

# V5.6 rolling prerender entry point
import prerender_v59
def cinema_play(*args,**kwargs):
    return prerender_v59.run(globals(),*args,**kwargs)

def cli():
    try:return main()
    except KeyboardInterrupt:return 130
    except EOFError:return 1

if __name__=='__main__':sys.exit(cli())
