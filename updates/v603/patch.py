"""V6.0.3 presentation changes, built from the V6.0.2 recovery source."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def replace(s,a,b):
    if s.count(a)!=1:raise ValueError('Unexpected source: '+a[:100])
    return s.replace(a,b,1)
p=root/'encoder.c';c=p.read_text()
c=replace(c,'static uint32_t *now,*prev;','static uint32_t *now,*prev,*prev2;')
c=replace(c,'static size_t render(char *out,int all){','static size_t render(char *out,const uint32_t *ref){')
c=replace(c,'if(!all&&u==prev[i]&&l==prev[j])continue;','if(ref&&u==ref[i]&&l==ref[j])continue;')
c=replace(c,'if(cursor!=x)s+=sprintf(s,"\\033[%d;%dH",y0+y/2,x0+x);',r'''if(cursor!=x){
    if(cursor>=0&&x>cursor&&x-cursor<100){
     if(x-cursor==1){memcpy(s,"\033[C",3);s+=3;}
     else s+=sprintf(s,"\033[%dC",x-cursor);
    }else s+=sprintf(s,"\033[%d;%dH",y0+y/2,x0+x);
   }''')
c=replace(c,'prev=calloc(n,4);full=malloc(cap);','prev=calloc(n,4);prev2=malloc(n*4);full=malloc(cap);')
c=replace(c,'!now||!prev||!full','!now||!prev||!prev2||!full')
c=replace(c,'''  for(size_t i=0;i<n;i++)now[i]=rgb(pixels+3*i);
  size_t a=render(full,1),b=render(delta,frames==0);
  if(!record(f,full,a,zcap)||!record(f,b>a?full:delta,b>a?a:b,zcap))return 3;
  memcpy(prev,now,n*4);frames++;''',r'''  size_t changed=0;
  for(size_t i=0;i<n;i++){
   now[i]=rgb(pixels+3*i);
   if(frames>=2&&now[i]!=prev2[i])changed++;
  }
  size_t a=render(full,NULL),b=render(delta,frames?prev:NULL);
  if(!record(f,full,a,zcap)||!record(f,b>a?full:delta,b>a?a:b,zcap))return 3;
  /* Optional two-step delta: skip one frame without repainting the viewport.
     High-motion frames get an absent-record marker, not a third full image. */
  size_t bridge=a;
  if(frames>=2&&changed*5<n*3)bridge=render(delta,prev2);
  if(bridge<a){
   if(!record(f,delta,bridge,zcap))return 3;
  }else{
   static const unsigned char absent[4]={0,0,0,0};
   if(fwrite(absent,1,4,f)!=4)return 3;
  }
  uint32_t *tmp=prev2;prev2=prev;prev=now;now=tmp;frames++;''')
c=replace(c,'free(prev);free(full);','free(prev);free(prev2);free(full);')
p.write_text(c)

p=root/'prerender_v59.py';s=p.read_text()
s=replace(s,'import json,math,os,queue,select,shutil,signal,socket,struct,subprocess,tempfile,threading,time,zlib','import json,math,os,queue,re,select,shutil,signal,socket,struct,subprocess,tempfile,threading,time,zlib')
s=replace(s,'            for _ in range(2):\n                data=f.read(4)','            for slot in range(3):\n                data=f.read(4)')
s=replace(s,"                if n<1 or f.tell()+n>end:raise ValueError('Broken cache frame')","                if slot==2 and n==0:pair.append((0,0));continue\n                if n<1 or f.tell()+n>end:raise ValueError('Broken cache frame')")
s=replace(s,'def first_picture(fd,display,clear_first):',r'''SYNC_BEGIN=b'\x1b[?2026h'
SYNC_END=b'\x1b[?2026l'
SYNC_QUERY=b'\x1b[?2026$p'
def sync_reply(data):
    return re.search(rb'\x1b\[\?2026;[12]\$y',data) is not None

def detect_sync(fd):
    # Older or incompatible Termux builds get the original unsynchronized
    # renderer. Never assume TERM=xterm-256color implies feature support.
    if os.environ.get('TERMINAL_CINEMA_SYNC','auto').lower() in ('off','0','false'):
        return False
    if not draw(fd,SYNC_QUERY,.15):return False
    deadline=time.monotonic()+.25;data=b''
    while time.monotonic()<deadline and len(data)<1024:
        try:
            if not select.select([fd],[],[],max(0,deadline-time.monotonic()))[0]:break
            part=os.read(fd,256)
        except BlockingIOError:continue
        if not part:break
        data+=part
        if sync_reply(data):return True
        if re.search(rb'\x1b\[\?2026;[034]\$y',data):break
        if data in (b'q',b'Q',b'\x03'):raise KeyboardInterrupt()
    return False

def select_record(frames,i,last,valid):
    if valid:
        if i==last+1:return 1
        if i==last+2 and frames[i][2][1]>0:return 2
    return 0

def present_frame(fd,data,sync):
    # Keep the tested V6.0 write budget. An interrupted frame must never be
    # followed by a delta that assumes its pixels were committed.
    if not data:return True,sync
    if not sync:return draw(fd,data),False
    ok=False
    try:
        ok=draw(fd,SYNC_BEGIN+data+SYNC_END)
    finally:
        if not ok:
            # CAN exits a truncated escape; end the batch even on failure.
            draw(fd,b'\x18\x1b[0m'+SYNC_END)
    return ok,ok

def first_picture(fd,display,clear_first):''')
s=replace(s,"            def display(i,delta):\n                off,n=frames[i][int(delta)];f.seek(off)\n                # CAN cancels an incomplete escape sequence after a timed-out write.\n                prefix=b'' if delta else b'\\x18\\x1b[0m'\n                return draw(fd,prefix+zlib.decompress(f.read(n)))",r'''            counts=[0,0,0];failed=0;bytes_written=0
            def display(i,slot):
                nonlocal failed,bytes_written
                off,n=frames[i][int(slot)];f.seek(off)
                prefix=b'' if slot else b'\x18\x1b[0m'+(SYNC_END if getattr(pipe,'sync_capable',False) and not getattr(pipe,'sync',False) else b'')
                data=prefix+zlib.decompress(f.read(n))
                good,pipe.sync=present_frame(fd,data,getattr(pipe,'sync',False))
                if good:counts[int(slot)]+=1;bytes_written+=len(data)
                else:failed+=1
                return good''')
s=replace(s,'ok=display(i,ok and i==last+1)','ok=display(i,select_record(frames,i,last,ok))')
# The finally block can run before a cache file was opened.
s=replace(s,'    a=None;frames=item[\'index\'];fps=pipe.fps','    a=None;frames=item[\'index\'];fps=pipe.fps;counts=[0,0,0];failed=0;bytes_written=0')
s=replace(s,'| writer={load*100:.0f}%\\n")','| writer={load*100:.0f}% | full={counts[0]} | delta={counts[1]} | bridge={counts[2]} | incomplete={failed} | bytes={bytes_written}\\n")')
s=replace(s,"if fd is None:fd=os.open('/dev/tty',os.O_WRONLY|os.O_NONBLOCK)",'''if fd is None:
                                    fd=os.open('/dev/tty',os.O_RDWR|os.O_NONBLOCK)
                                    pipe.sync=detect_sync(fd);pipe.sync_capable=pipe.sync
                                    with stats.open('a') as out:out.write('Presentation: '+('synchronized' if pipe.sync else 'compatibility')+'\\n')''')
s=replace(s,"try:draw(fd,b'\\x18\\x1b[0m\\x1b[2J\\x1b[H\\x1b[?25h]')","try:draw(fd,b'\\x18\\x1b[0m'+(SYNC_END if getattr(pipe,'sync',False) else b'')+b'\\x1b[2J\\x1b[H\\x1b[?25h]')")
s=s.replace('V5.9 Adaptive HD:','V6.0.3 Adaptive HD:')
s=replace(s,"                        for off,n in pair:f.seek(off);zlib.decompress(f.read(n))","                        for off,n in pair:\n                            if n:f.seek(off);zlib.decompress(f.read(n))")
compile(s,str(p),'exec');p.write_text(s)
p=root/'app.py';s=p.read_text()
s=replace(s,"VERSION='6.0.2'","VERSION='6.0.3'")
s=replace(s,'YouTube V6.0.2 Terminal Cinema','YouTube V6.0.3 Terminal Cinema')
s=replace(s,';args=p.parse_args()',";p.add_argument('--visual-test',action='store_true',help='Play an offline motion and color test');args=p.parse_args()")
s=replace(s,'    if args.benchmark:return\n    b=Browser(args)',r'''    if args.benchmark:return
    if args.visual_test:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='visual-test-',dir=APP) as folder:
            clipfile=Path(folder)/'motion.mp4'
            print('Preparing offline 1080p motion test…',flush=True)
            try:
                subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=1920x1080:rate=30:duration=18','-f','lavfi','-i','sine=frequency=440:duration=18','-af','volume=0.04','-threads','2','-c:v','libx264','-preset','ultrafast','-g','60','-c:a','aac','-shortest',str(clipfile)],check=True,timeout=90)
                return prerender_v59.run(globals(),str(clipfile),'balanced',False,False,None,args.no_zoom)
            except (OSError,subprocess.SubprocessError) as e:
                print('Offline visual test could not be prepared:',e);return
    b=Browser(args)''')
compile(s,str(p),'exec');p.write_text(s)
print('V6.0.3 presentation and offline visual test patch applied.')
