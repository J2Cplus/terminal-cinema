"""Native hard per-file cap and exact-prefix bounded transport recovery."""
import sys,os,random,subprocess,tempfile,time,queue,json
from pathlib import Path
root=Path(__file__).resolve().parent;sys.path[:0]=[str(root/'src'),str(root/'evidence/pipeline')]
import prerender_v59 as r
from pipeline_audit import sample,serve
encoder=root/'src/prerender-v57'
with tempfile.TemporaryDirectory() as tmp:
 d=Path(tmp);cache=d/'limited.bin';raw=random.Random(77).randbytes(112*62*3*24)
 proc=subprocess.run([str(encoder),'112','62','1','1','4',str(cache)],input=raw,env=dict(os.environ,TERMINAL_CINEMA_CACHE_LIMIT='262144'))
 assert proc.returncode==4 and 0<cache.stat().st_size<=262144,(proc.returncode,cache.stat().st_size)
 print('PASS native exact cache-file byte ceiling',cache.stat().st_size,flush=True)
 source=sample(d,'source.mp4',18,24,'libx264',48,audio=18)
 def collect(name,src,expected=18,transcode=False):
  folder=d/name;folder.mkdir();p=r.Pipeline(folder,encoder,['-i',str(src)],['-map','0:v:0','-map','0:a:0?'],112,40,24,None,4,expected);p.resume_verify=True;p.transcode_segments=transcode
  t0=time.monotonic();p.start();out=[];first=None
  try:
   while not p.done.is_set() or not p.ready.empty():
    assert time.monotonic()-t0<45
    try:item=p.ready.get(timeout=.1)
    except queue.Empty:continue
    if first is None:first=time.monotonic()-t0
    out.append(item);item['cache'].unlink();item['media'].unlink()
   return out,p.error,first,time.monotonic()-t0,p.peak_temp_bytes
  finally:p.close()
 first,err,*_=collect('first',source);assert not err and len(first)>=3 and all(x['stream_signature'] for x in first),err
 with serve(source,'healthy') as srv:
  fresh,err,*_=collect('fresh',f'http://127.0.0.1:{srv.server_port}/fixture.mp4')
 assert not err and len(fresh)==len(first),err
 ledger=r.ResumeLedger();ledger.record(first[0]);ledger.record(first[1]);ledger.begin()
 for item in fresh[:2]:ledger.verify(item)
 assert not ledger.pending() and r.ResumeLedger.identity(fresh[2])==r.ResumeLedger.identity(first[2])
 ledger.begin()
 try:ledger.verify(dict(fresh[0],stream_signature='modified'))
 except ValueError:pass
 else:raise AssertionError('Changed media accepted')
 with serve(source,'cut') as srv:
  partial,err,*_=collect('cut',f'http://127.0.0.1:{srv.server_port}/fixture.mp4')
 assert err,err
 if partial:
  short=r.ResumeLedger();short.record(partial[0]);short.begin();short.verify(fresh[0]);assert not short.pending()
 print('PASS independently remuxed HTTP prefix matches local original; changed prefix refused; interrupted transfer detected',json.dumps(dict(healthy_segments=len(fresh),interrupted_segments=len(partial),error=err)),flush=True)
 long=sample(d,'long.mp4',18,24,'libx264',999)
 comparisons=[]
 for transcode in (False,True):
  items,err,ready,wall,peak=collect('long-'+str(transcode),long,transcode=transcode)
  assert not err and sum(len(x['index']) for x in items)>=430,(err,len(items))
  comparisons.append(dict(transcode=transcode,segments=len(items),frames=sum(len(x['index']) for x in items),first_ready=ready,wall=wall,peak_bytes=peak))
 print('LONG_GOP_EXPERIMENT',json.dumps(comparisons),flush=True)
print('PASS bounded prefix recovery and long-GOP comparison',flush=True)
