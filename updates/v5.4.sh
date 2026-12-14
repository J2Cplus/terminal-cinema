#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
python - "$APP" <<'PY'
from pathlib import Path
import sys, re, shutil, tempfile, os
app=Path(sys.argv[1]); p=app/'app.py'; s=p.read_text()
if 'YouTube V5.4 Terminal Cinema' in s: print('V5.4 already installed.');sys.exit(0)
if not re.search(r'YouTube V5\.[23] Terminal Cinema',s):raise SystemExit('V5.2 or V5.3 required.')
def change(a,b):
    global s
    if s.count(a)!=1:raise SystemExit('Unexpected source: '+a[:80])
    s=s.replace(a,b,1)
a=s.index('@functools.lru_cache(maxsize=96)\ndef thumbnail');b=s.index('\ndef preferred_columns',a)
s=s[:a]+'''@functools.lru_cache(maxsize=24)
def thumbnail_blob(url):
    if not url:return None
    for name in ('maxresdefault.jpg','sddefault.jpg','mqdefault.jpg'):
        candidate=url.rsplit('/',1)[0]+'/'+name
        try:
            with urlopen(Request(candidate,headers={'User-Agent':'TerminalCinema/5.4'}),timeout=4) as response:
                blob=response.read(3_000_001)
            if 0<len(blob)<=3_000_000:return blob
        except OSError:continue
    return None

@functools.lru_cache(maxsize=48)
def thumbnail(url,w,h):
    if not url or not (1<=w<=320 and 1<=h<=100):return None
    blob=thumbnail_blob(url)
    if not blob:return None
    try:
        vf=f'format=rgb24,scale={w}:{h*2}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h*2}:(ow-iw)/2:(oh-ih)/2:black,setsar=1'
        p=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-threads','1','-filter_threads','1','-i','pipe:0','-vf',vf,'-frames:v','1','-threads','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],input=blob,capture_output=True,timeout=10)
        if p.returncode or len(p.stdout)!=w*h*2*3:return None
        out=[]
        for y in range(h):
            line=[];fg=bg=None
            for x in range(w):
                a=(2*y*w+x)*3;b=a+w*3;u=tuple(p.stdout[a:a+3]);l=tuple(p.stdout[b:b+3])
                if u!=fg:line.append('\\033[38;2;%d;%d;%dm'%u);fg=u
                if l!=bg:line.append('\\033[48;2;%d;%d;%dm'%l);bg=l
                line.append('▀')
            out.append(''.join(line)+RESET)
        return out
    except (OSError,subprocess.SubprocessError):return None
''' + s[b:]
a=s.index('def grid_layout(');b=s.index('\nclass Browser:',a)
s=s[:a]+'''def grid_layout(cols,rows):
    side=23 if cols>=150 else 0
    left=side+3 if side else 3;available=max(1,cols-left-2)
    columns=3 if available>=300 else 2 if available>=138 else 1
    cw=max(1,(available-2*(columns-1))//columns)
    top=7;space=max(0,rows-4-top+1)
    groups=1;block=space
    tw=max(1,min(cw-4,320));th=max(0,min(100,tw*9//32,block-5))
    if th<3:
        th=0;groups=max(1,min(6,space//4));block=max(1,space//groups);columns=1;cw=available;tw=0
    else:tw=min(tw,max(1,th*32//9))
    return left,columns,cw,top,groups,block,tw,th


def preview_dimensions(cols,rows):
    w=max(0,min(320,cols-4));h=max(0,min(100,rows-6,w*9//32))
    return min(w,h*32//9),h
''' + s[b:]
change('self.pool=ThreadPoolExecutor(max_workers=5);','self.pool=ThreadPoolExecutor(max_workers=2);self.thumb_pool=ThreadPoolExecutor(max_workers=3);')
change('self.pool.submit(thumbnail,*k)','self.thumb_pool.submit(thumbnail,*k)')
change('if len(self.images)>96:', 'if len(self.images)>36:')
change('    def render(self,entries,loading,more,error,thumbs,g):','''    def preview(self,e):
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
                    screen=Screen(c,r);screen.put(1,3,'THUMBNAIL / FULL DETAIL',ACCENT+BOLD)
                    screen.put(2,3,e.get('title') or 'Untitled',INK+BOLD)
                    if art:screen.art(3+max(0,(r-6-h)//2),max(1,(c-w)//2+1),art,w)
                    else:screen.put(4,3,'Preview unavailable' if ready else 'Loading high-resolution thumbnail…',MUTED)
                    screen.put(r-2,3,f'{w} × {h*2} color samples   ·   Full RGB   ·   Q / T / Esc Back',MUTED)
                    screen.draw();drawn=signature
                with raw_ui():k=event_key(.2)
                if k in ('q','esc','t','\\r','\\n'):
                    if future is not None:future.cancel()
                    break
        self.last_signature=None
    def render(self,entries,loading,more,error,thumbs,g):''')
change('elif k==\'s\':\n                        e=entries[self.selected]',"elif k=='t':self.preview(entries[self.selected])\n                    elif k=='s':\n                        e=entries[self.selected]")
change('Enter Play   S Save   C Channel   / Search   Q Back','Enter Play   T Full thumbnail   S Save   C Channel   / Search   Q Back')
change('    def close(self):self.pool.shutdown(wait=False,cancel_futures=True)','    def close(self):\n        self.pool.shutdown(wait=False,cancel_futures=True);self.thumb_pool.shutdown(wait=False,cancel_futures=True)')
s=re.sub(r"VERSION='[^']+'", "VERSION='5.4'",s,count=1)
s=re.sub(r'YouTube V5\.[23] Terminal Cinema','YouTube V5.4 Terminal Cinema',s,count=1)
compile(s,str(p),'exec');backup=app/'app.py.pre-v54'
if not backup.exists():shutil.copy2(p,backup)
fd,tmp=tempfile.mkstemp(dir=app,prefix='.v54-')
try:
    with os.fdopen(fd,'w') as f:f.write(s)
    os.replace(tmp,p)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('V5.4 installed. High-resolution thumbnails, larger cards and T fullscreen preview. Playback settings unchanged.')
PY
