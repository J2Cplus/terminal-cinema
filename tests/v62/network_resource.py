"""Offline HTTP transport, startup buffer, resource and low-storage experiments."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
import json,os,queue,re,shutil,socket,subprocess,sys,tempfile,threading,time
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root))
import prerender_v59 as r
report={}
def log(key,value):
    report[key]=value;print(key,json.dumps(value,sort_keys=True),flush=True)

def rss_kib(pid):
    try:
        s=Path(f'/proc/{pid}/status').read_text()
        m=re.search(r'^VmRSS:\s+(\d+)',s,re.M)
        return int(m.group(1)) if m else 0
    except (OSError,ValueError):return 0

class MediaServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,source,limit,stall=False,cut=False):
        super().__init__(('127.0.0.1',0),Handler)
        self.source=source;self.length=source.stat().st_size
        self.limit=limit;self.stall=stall;self.cut=cut
        self.bytes=0;self.requests=0;self.stalls=0;self.disconnects=0;self.lock=threading.Lock()

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*a):pass
    def do_HEAD(self):self.serve(False)
    def do_GET(self):self.serve(True)
    def serve(self,body):
        s=self.server
        if self.path!='/sample.mp4':self.send_error(404);return
        start,end=0,s.length-1
        raw=self.headers.get('Range')
        if raw:
            m=re.fullmatch(r'bytes=(\d+)-(\d*)',raw)
            if not m:self.send_error(416);return
            start=int(m.group(1));end=min(end,int(m.group(2))) if m.group(2) else end
            if start>end:self.send_error(416);return
        self.send_response(206 if raw else 200)
        self.send_header('Content-Type','video/mp4')
        self.send_header('Accept-Ranges','bytes')
        if raw:self.send_header('Content-Range',f'bytes {start}-{end}/{s.length}')
        self.send_header('Content-Length',str(end-start+1));self.end_headers()
        if not body:return
        with s.lock:s.requests+=1
        try:
            with s.source.open('rb') as f:
                f.seek(start);pos=start;started=time.monotonic()
                while pos<=end:
                    if s.cut and pos>=s.length*.4:
                        with s.lock:s.disconnects+=1
                        self.close_connection=True
                        try:self.connection.shutdown(socket.SHUT_RDWR)
                        except OSError:pass
                        return
                    if s.stall and pos>s.length*.18:
                        with s.lock:
                            pause=s.stalls==0
                            if pause:s.stalls+=1
                        if pause:time.sleep(.8);started+=.8
                    n=min(65536,end-pos+1)
                    if s.cut:n=min(n,max(1,int(s.length*.4)-pos))
                    chunk=f.read(n)
                    if not chunk:return
                    self.wfile.write(chunk);pos+=len(chunk)
                    with s.lock:s.bytes+=len(chunk)
                    if s.limit:
                        wait=started+(pos-start)/s.limit-time.monotonic()
                        if wait>0:time.sleep(wait)
        except (BrokenPipeError,ConnectionResetError,TimeoutError,OSError):pass

def run_pipeline(d,name,inputs,expect_full=True):
    folder=d/name;folder.mkdir()
    p=r.Pipeline(folder,root/'prerender-v57',inputs,['-map','0:v:0','-map','0:a:0'],192,60,24,1080,4)
    first=None;startup=None;duration=0.;segments=0;frames=0;peak_rss=0;peak_by_role={};peak_disk=0;peak_queue=0;peak_media=0
    stop=threading.Event()
    def monitor():
        nonlocal peak_rss,peak_disk,peak_queue,peak_media
        while not stop.is_set():
            with p.lock:children=list(p.children)
            total=0
            for child in children:
                rss=rss_kib(child.pid);total+=rss
                role=Path(child.args[0]).name
                if role=='ffmpeg':role='ffmpeg_decode' if '-vf' in child.args else 'ffmpeg_transfer'
                peak_by_role[role]=max(peak_by_role.get(role,0),rss)
            peak_rss=max(peak_rss,total)
            try:peak_disk=max(peak_disk,sum(f.stat().st_size for f in folder.iterdir() if f.is_file()))
            except FileNotFoundError:pass
            peak_queue=max(peak_queue,p.ready.qsize())
            peak_media=max(peak_media,len(list(folder.glob('media-*.mkv'))))
            stop.wait(.025)
    start=time.monotonic();p.start();t=threading.Thread(target=monitor,daemon=True);t.start()
    timed_out=False
    try:
        while not p.done.is_set() or not p.ready.empty():
            if time.monotonic()-start>65:timed_out=True;break
            try:item=p.ready.get(timeout=.15)
            except queue.Empty:continue
            if first is None:first=time.monotonic()-start
            segments+=1;duration+=item['duration'];frames+=len(item['index'])
            if startup is None and (duration>=r.START or segments>=3):startup=time.monotonic()-start
            assert item['height']==1080 and item['audio']
            item['cache'].unlink();item['media'].unlink()
        elapsed=time.monotonic()-start;err=p.error
    finally:
        stop.set();t.join(1);p.close()
    assert all(c.poll() is not None for c in p.children)
    assert not p.worker.is_alive() and not p.monitor.is_alive()
    if expect_full:assert not timed_out and not err and duration>=29 and segments>=5,(name,err,duration)
    return dict(first_ready_s=round(first,3) if first else None,startup_target_ready_s=round(startup,3) if startup else None,
                media_s=round(duration,3),segments=segments,frames=frames,wall_s=round(elapsed,3),error=err,timed_out=timed_out,
                peak_simultaneous_child_rss_mib=round(peak_rss/1024,2),peak_child_rss_by_role_mib={k:round(v/1024,2) for k,v in peak_by_role.items()},
                peak_temporary_disk_mib=round(peak_disk/1048576,2),peak_queue=peak_queue,peak_media_files=peak_media,
                live_children_after_close=0)

with tempfile.TemporaryDirectory() as tmp:
    d=Path(tmp);src=d/'network.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=24:duration=30','-f','lavfi','-i','sine=frequency=440:duration=30','-threads','2','-c:v','libx264','-preset','ultrafast','-b:v','3M','-maxrate','4M','-bufsize','4M','-g','48','-c:a','aac','-movflags','+faststart','-shortest',str(src)],check=True,timeout=120)
    log('fixture',dict(duration_s=30,source_mib=round(src.stat().st_size/1048576,2)))
    for name,rate,stall,cut in [('http_fast',5000000,False,False),('http_slow',750000,False,False),('http_stall',1500000,True,False),('http_disconnect',1500000,False,True)]:
        server=MediaServer(src,rate,stall,cut);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            url=f'http://127.0.0.1:{server.server_port}/sample.mp4'
            result=run_pipeline(d,name,['-rw_timeout','3000000','-i',url],not cut)
            result.update(transport_limit_MB_s=rate/1e6,http_bytes=server.bytes,requests=server.requests,induced_stalls=server.stalls,disconnects=server.disconnects)
            if cut:result['silent_incomplete_transfer']=bool(result['media_s']<29 and not result['error'] and not result['timed_out'])
            log(name,result)
        finally:server.shutdown();server.server_close();thread.join(1)
    # Mock only free disk space, not the producer or encoder: verify the existing
    # safety threshold stops native work and all registered children.
    real_usage=shutil.disk_usage
    def low_space(path):
        a=real_usage(path)
        return SimpleNamespace(total=a.total,used=a.used,free=64*1048576)
    with patch.object(r.shutil,'disk_usage',low_space):
        result=run_pipeline(d,'low_storage',['-i',str(src)],False)
    assert result['error'] and ('storage' in result['error'].lower() or 'space' in result['error'].lower()),result
    log('low_storage',result)
Path(sys.argv[2]).write_text(json.dumps(report,indent=2))
print('NETWORK AND RESOURCE EXPERIMENTS COMPLETE',flush=True)
