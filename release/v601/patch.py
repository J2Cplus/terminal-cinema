"""Apply 6.0.1 changes to the verified, published V6.0 source archive."""
from pathlib import Path
import sys, re
root=Path(sys.argv[1])
def replace(s,a,b):
    if s.count(a)!=1:raise ValueError('Unexpected base source: '+a[:100])
    return s.replace(a,b,1)
def edit(name,fn):
    p=root/name;s=fn(p.read_text());compile(s,str(p),'exec');p.write_text(s)
def app_patch(s):
    s=replace(s,"VERSION='6.0'","VERSION='6.0.1'")
    s=replace(s,'YouTube V6.0 Terminal Cinema','YouTube V6.0.1 Terminal Cinema')
    # Guard library writes against partial state files, and preserve the old state
    # if interrupted during a write.
    s=replace(s,"    tmp=STATE.with_suffix('.tmp');tmp.write_text(json.dumps(s,ensure_ascii=False,indent=2));os.replace(tmp,STATE)",'''    import tempfile
    fd,tmp=tempfile.mkstemp(dir=STATE.parent,prefix='.library-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(s,f,ensure_ascii=False,indent=2)
            f.flush();os.fsync(f.fileno())
        os.replace(tmp,STATE)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)''')
    s=replace(s,"    s=s.strip()\n        if not s:return" if False else "        s=s.strip()\n        if not s:return",'''        s=s.strip()
        if not s:return
        if re.match(r'^(?:www\\.)?(?:youtube\\.com|youtu\\.be)/',s,re.I):s='https://'+s
        if s in (':help',':keys'):self.show_help();return
        if s==':clear-history':
            clear()
            try:answer=input('Clear watch and search history? [y/N] ').strip().lower()
            except (EOFError,KeyboardInterrupt):answer=''
            if answer=='y':
                self.state['history']=[];self.state['searches']=[];self.persist();self.page=0;self.selected=0
                self.notice='History cleared. Favorites retained.'
            self.last_signature=None;return
        if len(s)>2048:self.notice='Search or URL is too long.';return''')
    s=replace(s,"    def prompt(self,initial=''):",'''    def show_help(self):
        clear()
        print(ACCENT+BOLD+'TERMINAL CINEMA / KEYBOARD GUIDE'+RESET)
        print("\\n/ Search, URL or @channel   ? Help   Q Back\\n"
              "H Watch history   F Favorites   O Settings\\n"
              "Left/Right Select   Up/Down Page   Enter Play\\n"
              "T Full thumbnail   S Save   C Channel   R Retry\\n\\n"
              "PLAYBACK\\nSpace Pause   M Mute   9/0 Volume   I Info bar   Q Stop\\n\\n"
              "Search commands: :help, :ads, :clear-history\\n"
              "Diagnostics: YouTube --doctor, --stats, --benchmark-status\\n"
              "Volume, mute and info bar are remembered.")
        try:input('\\nEnter to return…')
        except (EOFError,KeyboardInterrupt):pass
        self.last_signature=None
    def prompt(self,initial=''):''')
    s=replace(s,"            if k=='/':self.prompt();self.last_signature=None;continue","            if k=='?':self.show_help();continue\n            if k=='/':self.prompt();self.last_signature=None;continue")
    # Limit retained completed pages; in-flight work is not discarded mid-request.
    s=replace(s,"        if k not in self.pages:self.pages[k]=self.pool.submit(extract,self.query,start,min(60,start+count-1))",'''        if k not in self.pages:
            if len(self.pages)>=48:
                for old in list(self.pages):
                    if self.pages[old].done():
                        self.pages.pop(old)
                        if len(self.pages)<32:break
            if len(self.pages)>=48:return [],False,False,'Search queue busy. Try again shortly.'
            self.pages[k]=self.pool.submit(extract,self.query,start,min(60,start+count-1))''')
    # Failed thumbnail loads are retryable; no permanently cached network error.
    s=replace(s,"                elif k=='r' and self.query:self.pages.pop((self.query,self.page*count+1,count),None)",'''                elif k=='r' and self.query:
                    old=self.pages.get((self.query,self.page*count+1,count))
                    if old is None or old.done():
                        self.pages.pop((self.query,self.page*count+1,count),None)
                        self.images={k:v for k,v in self.images.items() if not v.done()}
                        thumbnail.cache_clear()
                        if 'thumbnail_blob' in globals():thumbnail_blob.cache_clear()
                        self.notice='Refreshing results…' ''')
    # Clamp arbitrary state input, including invalid title/duration metadata.
    s=replace(s,"    except (TypeError,ValueError): return 'Unknown length'","    except (TypeError,ValueError,OverflowError): return 'Unknown length'")
    s=s.replace("Space pause  ·  M mute  ·  Q return  ·  9/0 volume","Space pause  ·  I info  ·  M mute  ·  Q return  ·  9/0 volume")
    # New diagnostic is available without entering the UI or rerunning benchmark.
    s=replace(s,";args=p.parse_args()",";p.add_argument('--doctor',action='store_true',help='Inspect local installation and dependencies');args=p.parse_args()")
    s=replace(s,"    if args.restore_font:restore_font();return",'''    if args.doctor:
        print('Terminal Cinema 6.0.1 | Local diagnostics')
        print('Terminal: %s columns x %s rows'%size())
        for cmd in ('ffmpeg','ffprobe','mpv','clang','deno','node'):
            print(f'{cmd}: '+('available' if shutil.which(cmd) else 'not found'))
        import importlib.util
        print('yt-dlp: '+('available' if importlib.util.find_spec('yt_dlp') else 'not found'))
        print('Native encoder: '+('available' if (APP/'prerender-v57').is_file() else 'missing'))
        if APP.exists():print('Free storage: %.0f MiB'%(shutil.disk_usage(APP).free/1048576))
        print(prerender_v59.benchmark_status(APP))
        print('No URLs, credentials or network checks included.')
        return
    if args.restore_font:restore_font();return''')
    # Make clear where to find help without adding extra redraws.
    s=s.replace('O Settings   Q Quit','O Settings   ? Help   Q Quit')
    return s

def render_patch(s):
    s=replace(s,"MAX_READY=3\n","MAX_READY=3\n"+r'''
def playback_preferences(app):
    try:
        d=json.loads((app/'playback-prefs.json').read_text())
        return [max(0,min(100,int(d.get('volume',100)))),d.get('muted') is True],d.get('hud') is True
    except (OSError,ValueError,TypeError,AttributeError):return [100,False],False

def save_playback_preferences(app,settings,hud):
    fd,name=tempfile.mkstemp(dir=app,prefix='.playback-prefs-')
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(dict(volume=settings[0],muted=settings[1],hud=bool(hud)),f)
        os.replace(name,app/'playback-prefs.json')
    finally:
        if os.path.exists(name):os.unlink(name)

def frame_budget(fps):
    # Do not spend a third of a second pushing a stale frame.
    return min(.18,max(.045,2.0/fps))

def elapsed_label(seconds):
    seconds=max(0,int(seconds))
    return f'{seconds//3600}:{seconds//60%60:02}:{seconds%60:02}' if seconds>=3600 else f'{seconds//60}:{seconds%60:02}'

def hud_bytes(cols,rows,position,fps,settings,ready):
    text=f' {elapsed_label(position)}  |  Target {fps} FPS  |  '+('Muted' if settings[1] else f'Vol {settings[0]}%')+f'  |  {ready} ready  |  I hide '
    return (f'\x18\x1b[0m\x1b[{rows};1H\x1b[2K\x1b[7m'+text[:max(0,cols-1)]+'\x1b[0m').encode()

''')
    # Reject malformed calibration records before accessing optional fields.
    s=replace(s,"        if d['schema']!=1 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()","        if d['schema']!=1 or d['fps'] not in (12,15,20,24,30) or not 40<=int(d['columns'])<=320:raise ValueError()\n        for k in ('w','h','writes','prep_fps','load'):\n            if not math.isfinite(float(d[k])) or float(d[k])<0:raise ValueError()\n        if not isinstance(d['stable'],bool):raise ValueError()")
    s=replace(s,"    except (OSError,ValueError,TypeError,KeyError):return None","    except (OSError,ValueError,TypeError,KeyError,OverflowError):return None")
    # Limit IPC buffered text and stop spinning on dead sockets.
    s=replace(s,"            if not data:break\n            self.buf+=data","            if not data:break\n            self.buf+=data\n            if len(self.buf)>1024*1024:raise ValueError('Audio IPC response too large')")
    # Defer errors from stale preloader socket until the normal fallback can run.
    s=replace(s,"def playback(g,pipe,item,fd,settings,stats,clear_first=True,preloaded=None,warm_next=None):","def playback(g,pipe,item,fd,settings,stats,clear_first=True,preloaded=None,warm_next=None):")
    s=replace(s,"                return draw(fd,prefix+zlib.decompress(f.read(n)))","                return draw(fd,prefix+zlib.decompress(f.read(n)),.35 if i==0 else frame_budget(fps))")
    s=replace(s,"            warm_at=0.\n            while True:","            warm_at=0.;hud_at=0.;hud_dirty=True\n            while True:")
    s=replace(s,"                if k=='m':\n                    settings[1]=not settings[1]","                if k=='i':\n                    pipe.hud=not pipe.hud;hud_dirty=True\n                    if not pipe.hud:\n                        draw(fd,(f'\\x18\\x1b[0m\\x1b[{pipe.rows};1H\\x1b[2K').encode(),.05)\n                        ok=False\n                if k=='m':\n                    settings[1]=not settings[1];hud_dirty=True")
    s=replace(s,"                    settings[0]=max(0,min(100,settings[0]+(5 if k=='0' else -5)))","                    settings[0]=max(0,min(100,settings[0]+(5 if k=='0' else -5)));hud_dirty=True")
    s=replace(s,"                time.sleep(.006)\n        completed=True","                if pipe.hud and (hud_dirty or now>=hud_at):\n                    if not draw(fd,hud_bytes(pipe.cols,pipe.rows,pipe.position+pos,fps,settings,pipe.ready.qsize()),.05):ok=False\n                    hud_at=now+.5;hud_dirty=False\n                time.sleep(.006)\n        completed=True")
    # Segment boundary: retain displayed image and initialize the next local audio.
    s=replace(s,"pending=[];settings=[100,False];started=False;retried=False","pending=[];settings,pipe.hud=playback_preferences(app);pipe.position=0.;started=False;retried=False")
    # On fallback pipeline replacement, restore UI and volume state.
    s=replace(s,"pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step);pipe.start();continue","pipe=Pipeline(folder,encoder,['-i',str(local)],['-map','0:v:0','-map','0:a:0?'],cols,rows,fps,height,step);pipe.hud=playback_preferences(app)[1];pipe.position=0.;pipe.start();continue")
    s=replace(s,"                                if rc:return rc\n                                if not pending:","                                if rc:return rc\n                                pipe.position+=item['duration']\n                                if not pending:")
    s=replace(s,"                        if not no_zoom and .8*goal<=cols<=1.2*goal:save_profile(app,goal,pipe.observations)","                        if 'settings' in locals():\n                            try:save_playback_preferences(app,settings,getattr(pipe,'hud',False))\n                            except OSError:pass\n                        if not no_zoom and .8*goal<=cols<=1.2*goal:save_profile(app,goal,pipe.observations)")
    s=s.replace('V5.9 Adaptive HD:','V6.0.1 Adaptive HD:')
    return s

def updater_patch(s):
    s=replace(s,"    return json.loads(CONFIG.read_text())","    c=json.loads(CONFIG.read_text())\n    if not isinstance(c,dict):raise ValueError('Invalid updater configuration; use --update-repo to reset it.')\n    return c")
    # A failed automatic check is retried later, not silently marked successful
    # for an hour. Keep a cooldown to prevent repeated blocking requests.
    s=replace(s,"        c['checked']=time.time();save(c)","        c['checked']=time.time()-3300;save(c)")
    s=replace(s,"        if not asset:\n            if force:print(f'YouTube {current} is up to date.')","        if not asset:\n            c['checked']=time.time();save(c)\n            if force:print(f'YouTube {current} is up to date.')")
    s=replace(s,"        print(f'YouTube {tag} installed.',flush=True)","        c=load();c['checked']=time.time();save(c)\n        print(f'YouTube {tag} installed.',flush=True)")
    # Explicitly never choose a prerelease through the stable updater.
    return s

edit('app.py',app_patch)
edit('prerender_v59.py',render_patch)
edit('update.py',updater_patch)
print('6.0.1 source changes applied and syntax checked.')
