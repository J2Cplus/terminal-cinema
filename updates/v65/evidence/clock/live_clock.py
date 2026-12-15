"""Record live mpv IPC, clock and playback diagnostics with null audio output."""
import argparse
from concurrent.futures import Future
import json
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time

from clock_matrix import fixture, load, csv_write


class Recorder:
    def __init__(self, socket, audit, proc, log, start):
        self.socket = socket
        self.audit = audit
        self.proc = proc
        self.log = log
        self.start = start
        self.buf = b""

    def record(self, direction, data):
        entry = dict(t_s=time.monotonic()-self.start, direction=direction, data=data,
                     status=self.proc.poll())
        self.audit.write(json.dumps(entry)+"\n")
        self.audit.flush()

    def sendall(self, data):
        self.record("send", data.decode())
        return self.socket.sendall(data)

    def recv(self, size):
        data = self.socket.recv(size)
        if not data:
            self.record("eof", "")
            return data
        self.buf += data
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.record("recv", line.decode())
        return data

    def __getattr__(self, key):
        return getattr(self.socket, key)


class Pipe:
    fps = 24
    cols = 94
    rows = 28
    sync = False

    def __init__(self, folder, logfile):
        self.folder = folder
        self.logfile = logfile

    def tune(self, fps, load):
        pass

    def spawn(self, args, **kwargs):
        args = ['--ao=null' if x=='--ao=opensles' else x for x in args]
        args[1:1] = ['--log-file='+str(self.logfile), '--msg-level=ipc=trace,ao=debug,cplayer=v']
        return subprocess.Popen(args, stderr=subprocess.DEVNULL, **kwargs)

    def forget(self, child):
        pass


def run(case, module, fixture_path, out):
    source = fixture_path/'short.mkv'
    if not source.exists():
        subprocess.run([
            'ffmpeg','-y','-nostdin','-v','error','-f','lavfi','-i',
            'testsrc2=size=160x90:rate=24:duration=4',
            '-f','lavfi','-i','sine=frequency=440:duration=4','-threads','2',
            '-c:v','libx264','-preset','ultrafast','-c:a','aac',str(source),
        ], check=True)
    cache = fixture_path/'frames.bin'
    if not cache.exists():
        fixture(cache, 96)
    item = dict(index=module.index_frames(cache), cache=cache, duration=4.025, height=90,
                audio=True, offset=0.023, w=92, h=52, sw=92, sh=52, step=4, media=source)
    with (out/f"{case}-ipc.jsonl").open("w") as ipc:
        pipe = Pipe(fixture_path,out/f"{case}-mpv.log")
        start = time.monotonic()
        a = module.Audio(pipe,source,70,False)
        a.sock = Recorder(a.sock, ipc, a.proc, pipe.logfile, start)
        init_s = time.monotonic()-start
        af = Future()
        af.set_result(a)
        stats = out/f"{case}-stats.txt"
        stats.unlink(missing_ok=True)
        keys = [(0.4,' '), (0.8,' '), (1.0,'m'), (1.2,'9')] if case == 'controls' else []
        settings = [70, False]
        frames = []
        sent_signal = False
        resumed = False
        begin = time.monotonic()

        def event_key(_):
            nonlocal sent_signal, resumed
            elapsed = time.monotonic() - begin
            if keys and elapsed >= keys[0][0]:
                return keys.pop(0)[1]
            if elapsed >= 1 and not sent_signal:
                if case == "crash":
                    a.proc.send_signal(signal.SIGKILL)
                if case == "disconnect":
                    a.sock.shutdown(socket.SHUT_RDWR)
                if case == "stop_resume":
                    a.proc.send_signal(signal.SIGSTOP)
                sent_signal = True
            if case == "stop_resume" and elapsed >= 2.2 and not resumed:
                a.proc.send_signal(signal.SIGCONT)
                resumed = True
            return None

        def draw(_, data, timeout=.35):
            match = re.search(rb"frame=(\d+);", data)
            if match:
                frames.append(dict(frame=int(match[1]), t_s=time.monotonic()-begin,
                                   previous_ipc_position=a.pos))
            return True

        module.draw = draw
        try:
            rc = module.playback({"size": lambda: (94,28), "event_key": event_key},
                                 pipe,item,0,settings,stats,True,af)
            err = None
        except (OSError,ValueError) as exc:
            rc,err = None,str(exc)
        finally:
            prior_status = a.proc.poll()
            a.close()
        intervals = [(b['t_s']-a['t_s'])*1000 for a,b in zip(frames,frames[1:])]
        status = dict(case=case, rc=rc, error=err, init_s=init_s, elapsed_s=time.monotonic()-begin,
                      max_inter_frame_ms=max(intervals,default=0),
                      process_status_after_playback=prior_status, process_status_after_close=a.proc.poll(),
                      play_state=settings, frames=len(frames), last_frame=frames[-1]['frame'],
                      production_stats=stats.read_text().strip())
        print(json.dumps(status),flush=True)
        csv_write(out/f"{case}-frame-trace.csv", frames)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("cases",nargs="+")
    args = parser.parse_args()
    module = load(args.source/'prerender_v59.py')
    args.out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='tc-clock-') as folder:
        for case in args.cases:
            run(case,module,Path(folder),args.out)

if __name__ == "__main__":
    main()
