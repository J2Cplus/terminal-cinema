"""Extended queue saturation, storage, real mpv IPC and playback controls."""
from pathlib import Path
import concurrent.futures, json, os, pty, queue, re, resource, select, shutil, subprocess, sys, tempfile, threading, time, tty

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import prerender_v59 as r
results={}
def report(key,value):
    results[key]=value;print(key,json.dumps(value,sort_keys=True),flush=True)

def sample(folder,p):
    files=[x for x in folder.iterdir() if x.is_file()]
    return dict(ready=p.ready.qsize(),media=len(list(folder.glob('media-*.mkv'))),
                caches=len(list(folder.glob('frames-*.bin'))),disk=sum(x.stat().st_size for x in files if x.exists()))

with tempfile.TemporaryDirectory() as temp:
    d=Path(temp);src=d/'long.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=24:duration=66','-f','lavfi','-i','sine=frequency=440:duration=66','-threads','2','-c:v','libx264','-preset','ultrafast','-g','48','-c:a','aac','-shortest',str(src)],check=True,timeout=180)
    folder=d/'queue';folder.mkdir()
    p=r.Pipeline(folder,root/'prerender-v57',['-i',str(src)],['-map','0:v:0','-map','0:a:0'],192,60,24,1080,4)
    start=time.monotonic();peak=dict(ready=0,media=0,caches=0,disk=0);held=[];segments=0;duration=0.;prepared_frames=0
    def observe():
        try:
            for k,v in sample(folder,p).items():peak[k]=max(peak[k],v)
        except FileNotFoundError:pass
    p.start()
    try:
        while p.ready.qsize()<r.MAX_READY and not p.done.is_set():
            assert time.monotonic()-start<60
            observe();time.sleep(.025)
        assert p.ready.qsize()==r.MAX_READY
        filled=time.monotonic()-start
        # Keep the producer blocked for a measured interval.
        until=time.monotonic()+1.25
        while time.monotonic()<until:
            assert p.ready.qsize()<=r.MAX_READY
            observe();time.sleep(.05)
        assert not p.done.is_set(),'producer unexpectedly completed despite backpressure'
        while not p.done.is_set() or not p.ready.empty():
            assert time.monotonic()-start<180
            observe()
            try:item=p.ready.get(timeout=.15)
            except queue.Empty:continue
            segments+=1;duration+=item['duration'];prepared_frames+=len(item['index'])
            if len(held)<2:held.append(item)
            else:item['cache'].unlink();item['media'].unlink()
            time.sleep(.12)
        assert not p.error,p.error
        assert segments>=10 and duration>=65 and peak['ready']==r.MAX_READY
        report('queue_saturation',dict(time_to_full_s=round(filled,3),segments=segments,media_s=round(duration,2),frames=prepared_frames,
                    queue_limit=r.MAX_READY,peak_queue=peak['ready'],peak_media_files=peak['media'],peak_cache_files=peak['caches'],peak_disk_mib=round(peak['disk']/1048576,2),
                    elapsed_s=round(time.monotonic()-start,2),child_peak_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss))
        # Exercise real mpv IPC in Linux. Only the audio output driver is changed:
        # opensles is Android-specific; null is a timed software output.
        original=p.spawn
        def linux_spawn(args,**kwargs):
            args=['--ao=null' if x=='--ao=opensles' else x for x in args]
            return original(args,**kwargs)
        p.spawn=linux_spawn
        first,second=held
        master,slave=pty.openpty();tty.setraw(slave);os.set_blocking(master,False);os.set_blocking(slave,False)
        stop=threading.Event();byte_count=[0]
        def drain():
            while not stop.is_set():
                if not select.select([master],[],[],.02)[0]:continue
                try:byte_count[0]+=len(os.read(master,32768))
                except (BlockingIOError,OSError):pass
        worker=threading.Thread(target=drain,daemon=True);worker.start()
        p.sync=False;stats=d/'audio.log';settings=[70,False]
        # Ensure two real audio processes and their distinct sockets can coexist.
        launch=time.monotonic();a=r.Audio(p,first['media'],*settings);a_start=time.monotonic()-launch
        try:
            assert a.proc.poll() is None
            a.poll()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(r.Audio,p,second['media'],*settings)
                b=future.result(timeout=10)
                try:
                    assert a.path!=b.path and a.path.exists() and b.path.exists()
                    assert a.proc.poll() is None and b.proc.poll() is None
                    # Real IPC property commands, with request IDs and replies.
                    def get_property(audio,name):
                        req=761
                        audio.sock.sendall((json.dumps({'command':['get_property',name],'request_id':req})+'\n').encode())
                        end=time.monotonic()+2;buf=b''
                        while time.monotonic()<end:
                            if not select.select([audio.sock],[],[],.1)[0]:continue
                            chunk=audio.sock.recv(65536)
                            if not chunk:break
                            buf+=chunk
                            while b'\n' in buf:
                                line,buf=buf.split(b'\n',1)
                                obj=json.loads(line)
                                if obj.get('request_id')==req:
                                    assert obj.get('error')=='success',obj
                                    return obj.get('data')
                        raise AssertionError('mpv IPC property response missing')
                    assert get_property(a,'pause') is True
                    assert get_property(b,'pause') is True
                    a.send('set_property','mute',True);assert get_property(a,'mute') is True
                    a.send('set_property','volume',55);assert abs(get_property(a,'volume')-55)<.01
                    # Reuse actual paused audio process through production handoff.
                    af=concurrent.futures.Future();af.set_result(a)
                    begin=time.monotonic();keys=set()
                    def events(_):
                        t=time.monotonic()-begin
                        for deadline,label,key in ((.4,'pause',' '),(.8,'resume',' '),(1.,'mute','m'),(1.2,'volume','9')):
                            if t>=deadline and label not in keys:keys.add(label);return key
                        return None
                    rc=r.playback({'size':lambda:(p.cols,p.rows),'event_key':events},p,first,slave,settings,stats,True,af)
                    elapsed=time.monotonic()-begin
                    assert rc==0 and keys=={'pause','resume','mute','volume'}
                    assert settings==[65,True] and a.proc.poll() is not None
                    assert first['duration']-.4<=elapsed<=first['duration']+3,(elapsed,first['duration'])
                    bf=concurrent.futures.Future();bf.set_result(b)
                    begin=time.monotonic()
                    rc=r.playback({'size':lambda:(p.cols,p.rows),'event_key':lambda _: 'q' if time.monotonic()-begin>.6 else None},p,second,slave,settings,stats,False,bf)
                    assert rc==3 and b.proc.poll() is not None
                    report('real_mpv_ipc',dict(driver='null (Linux software output, not Android OpenSL ES)',first_audio_start_s=round(a_start,3),distinct_sockets=True,
                              pause_resume=True,volume_mute=True,preloaded_handoff=True,quit_cleanup=True,first_play_wall_s=round(elapsed,3),media_s=round(first['duration'],3),
                              terminal_bytes=byte_count[0],stats=stats.read_text().splitlines()))
                finally:b.close()
        finally:
            a.close();stop.set();worker.join(1);os.close(master);os.close(slave)
    finally:p.close()
    assert all(c.poll() is not None for c in p.children)
    assert not p.worker.is_alive() and not p.monitor.is_alive()
    report('cleanup',dict(live_children=0,live_worker_threads=0))
Path(sys.argv[2]).write_text(json.dumps(results,indent=2))
print('AUDIO AND SATURATION TESTS PASSED',flush=True)
