#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
python - "$APP" <<'PATCH'
from pathlib import Path
import os,sys,re,shutil,tempfile
app=Path(sys.argv[1]);p=app/'app.py';s=p.read_text()
if 'YouTube V5.8 Terminal Cinema' in s:
    print('V5.8 already installed.');sys.exit(0)
if not re.search(r'YouTube V5\.7(?:\.1)? Terminal Cinema',s):
    raise SystemExit('Install V5.7 or V5.7.1 first.')
r=app/'prerender_v57.py'
if not (app/'prerender-v57').is_file():raise SystemExit('Existing V5.7 encoder missing.')
t=r.read_text()
def change(a,b):
    global t
    if t.count(a)!=1:raise ValueError('Unexpected renderer source: '+a[:100])
    t=t.replace(a,b,1)

change('from pathlib import Path\n','from pathlib import Path\nfrom concurrent.futures import ThreadPoolExecutor\n')
# Give each local audio process its own IPC socket, so the paused next one
# never removes the current player's socket.
change("self.path=pipe.folder/'a.sock';self.path.unlink(missing_ok=True)","self.path=pipe.folder/('a'+media.stem[-6:]+'.sock');self.path.unlink(missing_ok=True)")

change('def playback(g,pipe,item,fd,settings,stats):',r'''def first_picture(fd,display,clear_first):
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

def playback(g,pipe,item,fd,settings,stats,clear_first=True,preloaded=None,warm_next=None):''')
change("if item['audio']:a=Audio(pipe,item['media'],*settings)","if item['audio']:a=ready_audio(pipe,item['media'],settings,preloaded)")
change(r"draw(fd,b'\x18\x1b[0m\x1b[2J');ok=display(0,False);last=0","ok=first_picture(fd,display,clear_first);last=0")
change("            if a:a.send('set_property','pause',False)\n            while True:", "            if a:a.send('set_property','pause',False)\n            warm_at=0.\n            while True:\n                if warm_next is not None and time.monotonic()>=warm_at:\n                    warm_next();warm_at=time.monotonic()+.4")
change("pending=[];settings=[100,False];started=False;retried=False",r'''pending=[];settings=[100,False];started=False;retried=False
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
                                warm=(nxt['media'],audio_pool.submit(Audio,pipe,nxt['media'],*tuple(settings)))''')
# Do not overwrite a playing/held frame with the ad UI for short queue gaps.
change("tick=-1;wait=time.monotonic()","tick=-1;wait=time.monotonic();shown_wait=False")
change("                                    if int(now)!=tick:","                                    if int(now)!=tick and (not started or now-wait>=2):")
change("g['prep_screen'](title,(f'Pre-rendered {sec:.1f}s / {START}s'+eta) if not started else 'Preparing next local segment',wait,folder,ad);tick=int(now)","g['prep_screen'](title,(f'Pre-rendered {sec:.1f}s / {START}s'+eta) if not started else 'Preparing next local segment',wait,folder,ad);tick=int(now);shown_wait=True")
change("item=pending.pop(0);started=True;rc=playback(g,pipe,item,fd,settings,stats)",r'''item=pending.pop(0)
                                geom=(item['w'],item['h'])
                                clear_first=not started or shown_wait or previous_geometry!=geom
                                previous_geometry=geom
                                preloaded=None
                                if warm is not None:
                                    if warm[0]!=item['media']:raise ValueError('Unexpected audio preload order')
                                    preloaded=warm[1];warm=None
                                started=True
                                rc=playback(g,pipe,item,fd,settings,stats,clear_first,preloaded,warm_next)''')
# Avoid queueing an additional item on top of the look-ahead already captured.
change("                                try:pending.append(pipe.ready.get_nowait())\n                                except queue.Empty:pass\n                        return 0","                                if not pending:\n                                    try:pending.append(pipe.ready.get_nowait())\n                                    except queue.Empty:pass\n                        return 0")
# The producer, downloader and audio processes are all registered with Pipeline.
# Stop them before waiting for any outstanding preloader during cancellation.
change("                        pipe.close()\n                        try:shutil.copyfile(folder/'pipeline.log',log)",r'''                        try:
                            pipe.close()
                        finally:
                            if 'audio_pool' in locals():
                                audio_pool.shutdown(wait=True,cancel_futures=True)
                                if warm is not None and not warm[1].cancelled():
                                    try:warm[1].result().close()
                                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):pass
                        try:shutil.copyfile(folder/'pipeline.log',log)''')
t=re.sub(r"V5\.7(?:\.1)? Adaptive HD:", "V5.8 Adaptive HD:",t,count=1)
# Exercise the actual first-picture function, not a duplicate of the logic.
change("def selftest(encoder):\n    global SEG",r'''def handoff_test():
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

def selftest(encoder):
    global SEG
    handoff_test()''')
s=s.replace('import prerender_v57','import prerender_v58').replace('prerender_v57.','prerender_v58.')
if 'prerender_v58.run(globals()' not in s:raise ValueError('Existing prerender entry point missing')
s=re.sub(r'YouTube V5\.7(?:\.1)? Terminal Cinema','YouTube V5.8 Terminal Cinema',s,count=1)
s=re.sub(r"VERSION='5\.7(?:\.1)?'","VERSION='5.8'",s,count=1)
compile(s,str(p),'exec');compile(t,'prerender_v58.py','exec')
# Run the lightweight handoff tests before touching the installed app.
scope={'__name__':'prerender_v58_install_test'}
exec(compile(t,'prerender_v58.py','exec'),scope);scope['handoff_test']()
backup=app/'app.py.pre-v58'
if not backup.exists():shutil.copy2(p,backup)
def atomic(path,data):
    fd,tmp=tempfile.mkstemp(dir=app,prefix='.v58-')
    try:
        with os.fdopen(fd,'w') as f:f.write(data)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
atomic(app/'prerender_v58.py',t)
atomic(p,s)
print('V5.8 installed. No screen clear between ordinary segments, audio look-ahead, and short-gap frame hold. Existing encoder and adaptive HD settings retained.')
PATCH
