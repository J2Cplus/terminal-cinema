"""V6.4 development: prevent clock-related frame drops from eroding image quality."""
from pathlib import Path
import sys
root=Path(sys.argv[1]);p=root/'prerender_v59.py';s=p.read_text()
def rep(a,b):
    global s
    if s.count(a)!=1:raise ValueError('Unexpected source: '+a[:110])
    s=s.replace(a,b,1)

# Request clock samples independently of potentially coalesced property events.
rep("self.pipe=pipe;self.sock=None;self.proc=None;self.pos=None;self.buf=b''",
    "self.pipe=pipe;self.sock=None;self.proc=None;self.pos=None;self.buf=b'';self.next_clock_query=0.")
rep("    def poll(self):\n        while select.select([self.sock],[],[],0)[0]:",
    r'''    def poll(self):
        now=time.monotonic()
        if now>=self.next_clock_query:
            self.next_clock_query=now+.10
            try:self.sock.sendall(b'{"command":["get_property","time-pos"],"request_id":6304}\n')
            except (BrokenPipeError,ConnectionResetError):
                # mpv closes its IPC socket slightly before process exit.
                try:self.proc.wait(timeout=.25)
                except subprocess.TimeoutExpired:raise ValueError('Audio IPC closed while mpv was running')
                return self.pos
        while select.select([self.sock],[],[],0)[0]:''')
rep("            data=self.sock.recv(65536)\n            if not data:break",r'''            try:data=self.sock.recv(65536)
            except ConnectionResetError:data=b''
            if not data:
                try:self.proc.wait(timeout=.25)
                except subprocess.TimeoutExpired:raise ValueError('Audio IPC ended before mpv exited')
                break''')
rep("                    if o.get('event')=='property-change' and o.get('name')=='time-pos' and isinstance(o.get('data'),(int,float)):self.pos=float(o['data'])",
    """                    clock_event=o.get('event')=='property-change' and o.get('name')=='time-pos'
                    clock_reply=o.get('request_id')==6304 and o.get('error')=='success'
                    value=o.get('data')
                    if (clock_event or clock_reply) and isinstance(value,(int,float)) and math.isfinite(value):self.pos=float(value)""")
rep("            self.buf+=data\n            while b'\\n' in self.buf:", "            self.buf+=data\n            if len(self.buf)>1048576:raise ValueError('Audio IPC response exceeded limit')\n            while b'\\n' in self.buf:")

# Maintain an advancing clock between sparse samples without extrapolating
# indefinitely if the underlying audio device really stalls.
rep("def first_picture(fd,display,clear_first):",'''def audio_estimate(pos,observed,now,paused):
    if paused:return pos
    return pos+min(.35,max(0.,now-observed))

def first_picture(fd,display,clear_first):''')
rep("                    if not paused and lastpos>=0:pos+=min(.10,max(0,now-observed))",
    "                    if lastpos>=0:pos=audio_estimate(pos,observed,now,paused)")
# Never render a previous frame merely because a clock sample rounded down:
# deltas reference forward frames and a jittery sample must not cause a rewind.
rep("                if i!=last and not paused:", "                if i>last and not paused:")
# Use actual write pressure, rather than low offered FPS in isolation.
# Original benchmark still supplies the measured cap.
rep("    if fps<12 or busy>.92:return min(4,level+2)\n    if fps<19 or busy>.82:return min(4,level+1)\n    if len(recent)>=3 and all(f>=22 and b<.52 for f,b in recent):return max(0,level-1)",
    """    if busy>.92:return min(4,level+2)
    if busy>.82 or (fps<19 and busy>.65):return min(4,level+1)
    if len(recent)>=3 and all(b<.25 for f,b in recent):return max(0,level-1)""")
rep("    if observations[-1][0]<10 or observations[-1][1]>.94:return max(80,int(cols*.72))",
    "    if observations[-1][1]>.94:return max(80,int(cols*.72))")
rep("    if sum(fps<19 or busy>.82 for fps,busy in recent)*2>=len(recent):",
    "    if sum(busy>.82 or (fps<19 and busy>.65) for fps,busy in recent)*2>=len(recent):")
rep("    if all(fps>=22 and busy<.53 for fps,busy in recent):",
    "    if all(busy<.25 for fps,busy in recent):")
s=s.replace('V6.3 Adaptive HD:','V6.4 Adaptive HD:');compile(s,str(p),'exec');p.write_text(s)
print('Clock and quality-adaptation development patch applied.')
