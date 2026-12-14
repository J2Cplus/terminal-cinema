#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
if grep -qF "YouTube V5.4.1 Terminal Cinema" "$APP/app.py"; then echo "V5.4.1 already installed."; exit 0; fi
if ! grep -qF "YouTube V5.4 Terminal Cinema" "$APP/app.py"; then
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
    for name in ('maxresdefault.jpg','sddefault.jpg','hqdefault.jpg','mqdefault.jpg'):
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
print('V5.4 thumbnail upgrade installed.')
PY
fi
python - "$APP" <<'PY'
from pathlib import Path
import sys, re, shutil, tempfile, os
app=Path(sys.argv[1]); p=app/'app.py'; s=p.read_text()
if 'YouTube V5.4 Terminal Cinema' not in s:raise SystemExit('V5.4 thumbnail upgrade required.')
def change(a,b):
    global s
    if s.count(a)!=1:raise SystemExit('Unexpected source: '+a[:80])
    s=s.replace(a,b,1)
# Add HQ fallback even when the earlier V5.4 release was already installed.
s=s.replace("('maxresdefault.jpg','sddefault.jpg','mqdefault.jpg')","('maxresdefault.jpg','sddefault.jpg','hqdefault.jpg','mqdefault.jpg')")
# Segment playback supports a fast start without transcoding, including the same midpoint ad.
change('def play(url,quality,force_fallback=False,source="auto",locked=False,buffered=False):', 'def play(url,quality,force_fallback=False,source="auto",locked=False,buffered=False,segment=None):')
change('    cols,rows=size();cap={\'fast\':256', '''    fmt=source_format(source) if segment is None else segment[2]
    begin,end=(0,None) if segment is None else segment[:2]
    cols,rows=size();cap={'fast':256''')
a=s.index('    native=APP/');b=s.index('\n',a)
s=s[:b]+'''\n    if segment is not None or (source=='1080' and (APP/'renderer-v54').is_file()):native=APP/'renderer-v54'\n'''+s[b:]
change('str(cap),source_format(source),str(int(locked))],heartbeat)', 'str(cap),fmt,str(int(locked))]+([str(begin),str(end)] if segment is not None else []),heartbeat)')
change("and not (buffered and rc==2):", "and not ((buffered or segment is not None) and rc==2):")
change("'--ytdl-format='+source_format(source)", "'--ytdl-format='+fmt")
change("    if resume>0:cmd.insert(1,f'--start={max(0,resume-1):.3f}')", '''    if segment is not None:
        cmd[1:1]=['--cache-pause-initial=no','--cache-pause-wait=2',f'--end={end:.6f}']
    if resume>0 or begin>0:cmd.insert(1,f'--start={max(begin,resume-1):.6f}')''')
# V5.2 compatibility playback also gets the V5.3 startup improvements.
if "if source=='1080' and not buffered:" not in s:
    change('    if segment is not None:\n        cmd[1:1]', "    if source=='1080' and not buffered and segment is None:cmd[1:1]=['--cache-pause-initial=no','--cache-pause-wait=2']\n    if segment is not None:\n        cmd[1:1]")
change("        if buffered:raise ValueError(f'Local playback failed ({rc}); see {LOG}')", "        if buffered or segment is not None:raise ValueError(f'Playback failed ({rc}); see {LOG}')")
change("    if buffered:cmd.insert(1,'--input-conf='+str(APP/'buffer-input.conf'))", "    if buffered or segment is not None:cmd.insert(1,'--input-conf='+str(APP/'buffer-input.conf'))")
change('def cinema_play(url,quality,force_fallback,locked,ad,no_zoom):', 'def cinema_play(url,quality,force_fallback,locked,ad,no_zoom,full_buffer=False):')
a=s.index('            first=prepare_half(');b=s.index('\n    except (BufferCancelled,KeyboardInterrupt):return',a)
s=s[:a]+'''            def segment_play(part,lo,hi,phase,deadline=None):
                if full_buffer:
                    try:local=prepare_half(url,info,folder,part,lo,hi,phase,ad,deadline)
                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError):
                        if info['local']:raise
                        with BUFFER_LOG.open('a') as log:log.write('Section preparation failed; using ordinary streamed playback.\\n')
                        local=None
                    if local is not None:
                        wait_ad(phase,deadline,'Second half ready')
                        try:
                            with zoom(not no_zoom,quality,locked):return play(str(local),quality,force_fallback,'auto',locked,buffered=True)
                        finally:local.unlink(missing_ok=True)
                wait_ad(phase,deadline,'Ready to stream · no conversion needed')
                with zoom(not no_zoom,quality,locked):
                    return play(url,quality,force_fallback,'auto',locked,segment=(lo,hi,info.get('format_id') or CINEMA_FMT))
            def wait_ad(phase,deadline,stage):
                if deadline is None:return
                with raw_ui():
                    while time.monotonic()<deadline:
                        prep_screen(title,stage,phase,folder,ad,deadline)
                        if event_key(min(1,max(0,deadline-time.monotonic()))) in ('q','esc'):raise BufferCancelled()
            if segment_play(1,0,mid,start)!=0:return
            start=time.monotonic();deadline=start+60
            if full_buffer and not info['local']:
                info=cinema_info(url,folder,start,ad,deadline,format_id=info['format_id'])
            segment_play(2,mid,length,start,deadline)'''+s[b:]
change("        if args.cinema:self.source_quality='1800'", "        self.full_buffer=self.state.get('cinema_full_buffer',False) is True\n        if args.cinema:self.source_quality='1800'")
change('locked_detail=self.locked)', 'locked_detail=self.locked,cinema_full_buffer=self.full_buffer)')
change('cinema_play(u,self.quality,self.args.fallback,self.locked,None,self.args.no_zoom)', 'cinema_play(u,self.quality,self.args.fallback,self.locked,None,self.args.no_zoom,self.full_buffer)')
change("                s.put(11,left,'A  Preview 20 fictional ads',INK)","                s.put(11,left,'B  Cinema: '+('Full buffer' if self.full_buffer else 'Turbo stream')+'   A Ads',INK)")
change("            s.put(18,left,'D  View last playback diagnostics',MUTED)","            s.put(18,left,'B  Cinema: '+('Full half buffer' if self.full_buffer else 'Turbo stream')+'   D Diagnostics',MUTED)")
change("                elif k=='a':self.edit_ad()", "                elif k=='a':self.edit_ad()\n                elif k=='b':self.full_buffer=not self.full_buffer;self.save_quality();self.notice='Cinema: '+('Full half buffer' if self.full_buffer else 'Turbo stream')")
s=s.replace('Ultra Cinema (up to 1800p, buffered)','Ultra Cinema (HD, Turbo / Buffered)')
# Fix the preview key literals inside the generated source (the outer patch uses triple quotes).

s=re.sub(r"VERSION='[^']+'", "VERSION='5.4.1'",s,count=1)
s=re.sub(r'YouTube V5\.4 Terminal Cinema','YouTube V5.4.1 Terminal Cinema',s,count=1)
compile(s,str(p),'exec');backup=app/'app.py.pre-v541'
if not backup.exists():shutil.copy2(p,backup)
fd,tmp=tempfile.mkstemp(dir=app,prefix='.v54-')
try:
    with os.fdopen(fd,'w') as f:f.write(s)
    os.replace(tmp,p)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('V5.4.1 app installed. Turbo Cinema, full-buffer toggle, high-resolution thumbnails and fullscreen preview.')
PY

# Native segmented playback; regular playback still uses the previous native renderer.
if [[ -f "$APP/renderer-v53.c" ]]; then SRC="$APP/renderer-v53.c"; else SRC="$APP/renderer-v52.c"; fi
if [[ -f "$SRC" ]] && command -v clang >/dev/null && command -v pkg-config >/dev/null && pkg-config --exists mpv; then
    python - "$SRC" "$APP/renderer-v54.c" <<'PY2'
from pathlib import Path
import sys
p,q=map(Path,sys.argv[1:]);s=p.read_text();needle=' if(mpv_initialize(m)<0)'
assert s.count(needle)==1
s=s.replace(needle,' if(argc>7){option(m,"start",argv[6]);option(m,"end",argv[7]);option(m,"cache-pause-initial","no");option(m,"cache-pause-wait","2");}else if(argc>4&&strstr(argv[4],"[height=1080]")){option(m,"cache-pause-initial","no");option(m,"cache-pause-wait","2");}\n'+needle)
q.write_text(s)
PY2
    if clang -std=c11 -O3 -pthread -DENCODER_TEST "$APP/renderer-v54.c" -o "$APP/.v54-encoder-test" && "$APP/.v54-encoder-test" && clang -std=c11 -O3 -pthread "$APP/renderer-v54.c" $(pkg-config --cflags --libs mpv) -o "$APP/.renderer-v54.new"; then
        chmod 700 "$APP/.renderer-v54.new"; mv "$APP/.renderer-v54.new" "$APP/renderer-v54"
        echo 'Native Turbo Cinema: yes'
    else
        echo 'Native Turbo Cinema: no; using mpv compatibility mode for segmented playback.'
    fi
    rm -f "$APP/.v54-encoder-test" "$APP/.renderer-v54.new"
else
    echo 'Native Turbo Cinema: no; using mpv compatibility mode for segmented playback.'
fi
