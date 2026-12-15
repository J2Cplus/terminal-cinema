"""Exercise the production rolling run() recovery state machine with real HTTP and native preparation.
Playback itself is a recording sink here: real audio/display are separate gates.
"""
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import contextlib,http.server,threading,socket,time,os,sys,tempfile,re,json
root=Path(__file__).resolve().parent;sys.path[:0]=[str(root/'src'),str(root/'evidence/pipeline')]
import prerender_v59 as r
from pipeline_audit import sample,serve
with tempfile.TemporaryDirectory() as td:
 d=Path(td);source=sample(d,'remote.mp4',18,24,'libx264',48);app=d/'app';app.mkdir();cutoff=int(source.stat().st_size*.45);release=threading.Event()
 class CutHandler(http.server.BaseHTTPRequestHandler):
  protocol_version='HTTP/1.1'
  def log_message(self,*a):pass
  def do_GET(self):
   m=re.fullmatch(r'bytes=(\d+)-(\d*)',self.headers.get('Range',''));start=int(m[1]) if m else 0;end=min(int(m[2]),source.stat().st_size-1) if m and m[2] else source.stat().st_size-1
   self.send_response(206 if m else 200);self.send_header('Content-Type','video/mp4');self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes')
   if m:self.send_header('Content-Range',f'bytes {start}-{end}/{source.stat().st_size}')
   self.end_headers()
   with source.open('rb') as f:
    f.seek(start);remaining=max(0,min(cutoff,end+1)-start)
    while remaining:
     block=f.read(min(65536,remaining))
     try:self.wfile.write(block)
     except OSError:return
     remaining-=len(block)
   if end>=cutoff:
    release.wait(8);self.close_connection=True
    with contextlib.suppress(OSError):self.connection.shutdown(socket.SHUT_RDWR)
 srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),CutHandler);srv.daemon_threads=True;thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
 seen=[];refresh=[];opened=os.open;original_playback=r.playback
 def metadata(*args):
  refresh.append(time.monotonic());return dict(id='fixture',format_id='same',height=360,duration=18.,title='fixture')
 def watch(g,pipe,item,*args):
  seen.append(r.ResumeLedger.identity(item));assert seen[-1][0]
  if len(seen)==1:
   release.set();deadline=time.monotonic()+8
   while not pipe.error and not pipe.done.is_set() and time.monotonic()<deadline:time.sleep(.01)
   assert pipe.error,pipe.error
  return 0
 class Cancel(Exception):pass
 try:
  with serve(source,'healthy') as healthy:
   def inputs(info,start):
    port=srv.server_port if len(refresh)==1 else healthy.server_port
    return ['-rw_timeout','10000000','-i',f'http://127.0.0.1:{port}/fixture.mp4'],['-map','0:v:0','-map','0:a:0?'],None,None
   g=dict(APP=app,CODE_ROOT=root/'src',BUFFER_LOG=app/'buffer.log',new_ad_session=lambda:None,buffered_metadata=metadata,remote_inputs=inputs,full_buffer_download=lambda *a:(_ for _ in ()).throw(AssertionError('unexpected full download')),clean=str,preferred_columns=lambda *a:112,zoom=lambda *a:contextlib.nullcontext(),size=lambda:(112,40),raw_ui=contextlib.nullcontext,event_key=lambda _:None,prep_screen=lambda *a:None,clear=lambda:None,clip=lambda text,n:text[:n],BufferCancelled=Cancel)
   def open_tty(path,flags,*args,**kw):return opened(os.devnull,os.O_WRONLY) if path=='/dev/tty' else opened(path,flags,*args,**kw)
   with patch.object(r,'START',5),patch.object(r,'playback',side_effect=watch),patch.object(r,'detect_sync',return_value=False),patch.object(r.os,'open',side_effect=open_tty),patch('builtins.input',return_value=''):
    rc=r.run(g,'https://example.test/fixture','balanced',False,False,None,True)
   stats=(app/'playback.log.stats').read_text()
   assert rc==0 and len(refresh)==2 and len(seen)==3 and len(set(seen))==3 and 'consumed prefix verified' in stats,(rc,len(refresh),len(seen),stats)
   print('PASS production retry state machine: real HTTP cut, exact prefix replay verification, three distinct segments, one refresh, no replay of already played segment')
 finally:release.set();srv.shutdown();srv.server_close();thread.join(2)
