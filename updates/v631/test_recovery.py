"""Exercise the production run() startup-recovery path with deterministic queues."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import nullcontext
import os,queue,sys,tempfile,threading

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import prerender_v59 as r

assert r.startup_action('Incomplete media transfer',True,False,True,False)=='retry'
assert r.startup_action('Network timeout',True,False,True,True)=='fail'
assert r.startup_action('Insufficient frame-cache storage',True,False,True,False)=='fail'
assert r.startup_action('Incomplete media transfer',True,True,True,False)=='continue'
assert r.startup_action('Network timeout',False,False,True,False)=='continue'
assert r.startup_action('Network timeout',True,False,False,False)=='fail'

def scenario(errors,expected_calls,expected_play,expected_rc):
    with tempfile.TemporaryDirectory() as tmp:
        app=Path(tmp);(app/'prerender-v57').touch()
        calls=[];played=[];pipes=[];messages=[]
        class Pipeline:
            def __init__(self,folder,*args):
                self.folder=folder;self.ready=queue.Queue();self.done=threading.Event()
                self.observations=[];self.error=errors[len(pipes)];self.closed=False;self.i=len(pipes)
                pipes.append(self)
            def start(self):
                media=self.folder/f'media-{self.i:06d}.mkv';cache=self.folder/f'frames-{self.i:06d}.bin'
                media.touch();cache.touch()
                # A partial startup segment is present even on transfer failure.
                self.ready.put(dict(duration=6,media=media,cache=cache,audio=False,w=100,h=56))
                self.done.set()
            def close(self):self.closed=True
        def metadata(*args):
            calls.append('metadata');return dict(height=1080,duration=6,title='test')
        def play(g,pipe,item,*args):played.append(pipe.i);return 0
        def safe_open(path,*args,**kwargs):
            if str(path)=='/dev/tty':return original_open(os.devnull,os.O_RDWR)
            return original_open(path,*args,**kwargs)
        g=dict(APP=app,BUFFER_LOG=app/'buffer.log',new_ad_session=lambda:None,
               buffered_metadata=metadata,clean=str,remote_inputs=lambda *a:(['-i','fake'],['-map','0:v:0'],None,None),
               preferred_columns=lambda *a:144,zoom=lambda *a:nullcontext(),size=lambda:(144,50),
               raw_ui=lambda:nullcontext(),event_key=lambda *_:None,prep_screen=lambda *a:None,
               BufferCancelled=type('BufferCancelled',(Exception,),{}),clear=lambda:None,clip=lambda s,n:s[:n])
        original_open=os.open
        with patch.object(r,'Pipeline',Pipeline),patch.object(r,'playback',play),patch.object(r,'detect_sync',return_value=False),patch.object(r,'draw',return_value=True),patch.object(r.os,'open',side_effect=safe_open),patch('builtins.input',return_value=''),patch('builtins.print',side_effect=lambda *a,**k:messages.append(' '.join(map(str,a)))):
            rc=r.run(g,'https://example.invalid/video','balanced',False,False,None,True)
        assert rc==expected_rc,(rc,messages)
        assert len(calls)==expected_calls,calls
        assert played==expected_play,played
        assert all(p.closed for p in pipes)
        if expected_rc==2:assert any('failed' in m.lower() for m in messages),messages
        print('STARTUP_RECOVERY',dict(errors=errors,metadata_calls=len(calls),played_attempts=played,return_code=rc,all_closed=True))

scenario(['Incomplete media transfer',None],2,[1],0)
scenario(['Incomplete media transfer','Network timeout'],2,[],2)
scenario(['Insufficient frame-cache storage'],1,[],2)
scenario([None],1,[0],0)
print('V6.3.1 production startup recovery tests passed.')
