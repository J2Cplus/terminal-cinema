"""Pixel-exact comparison against the original V6.0.2 encoder."""
from pathlib import Path
import os,random,re,statistics,struct,subprocess,sys,tempfile,time,zlib

old,new=map(Path,sys.argv[1:3])
sys.path.insert(0,str(new.parent))
import prerender_v59 as render
from unittest.mock import patch

def frames(path,slots):
    out=[]
    with path.open('rb') as f:
        while (header:=f.read(4)):
            row=[]
            for i in range(slots):
                if i:header=f.read(4)
                assert len(header)==4
                n=struct.unpack('<I',header)[0]
                row.append(zlib.decompress(f.read(n)) if n else None)
            out.append(row)
    return out

def apply(screen,data,w,h):
    """Independent interpreter of emitted ANSI cursor and color commands."""
    cells=list(screen)
    x=y=0;fg=bg=None
    seq=re.compile(r'\x1b\[([0-9;]*)([HCm])')
    s=data.decode('utf-8');i=0
    while i<len(s):
        if s[i]=='\x1b':
            m=seq.match(s,i);assert m,repr(s[i:i+30])
            nums=[int(v) for v in m[1].split(';') if v]
            op=m[2]
            if op=='H':y,x=nums[0]-2,nums[1]-2
            elif op=='C':x+=nums[0] if nums else 1
            elif op=='m':
                if nums==[0]:fg=bg=None
                else:
                    while nums:
                        assert len(nums)>=5 and nums[1]==2
                        if nums[0]==38:fg=tuple(nums[2:5])
                        elif nums[0]==48:bg=tuple(nums[2:5])
                        else:raise AssertionError(nums)
                        nums=nums[5:]
            i=m.end();continue
        char=s[i];assert 0<=x<w and 0<=y<h//2
        assert char in ' ▀▄'
        a,b=(bg,bg) if char==' ' else (fg,bg) if char=='▀' else (bg,fg)
        assert a is not None and b is not None
        cells[2*y*w+x]=a;cells[(2*y+1)*w+x]=b
        x+=1;i+=1
    return cells

def expected(raw,step):
    return [tuple(min(255,((v+step//2)//step)*step) for v in raw[i:i+3]) for i in range(0,len(raw),3)]

def encode(binary,path,raw,w,h,step):
    start=time.monotonic()
    subprocess.run([str(binary),str(w),str(h),'2','2',str(step),str(path)],input=b''.join(raw),check=True,timeout=45)
    return time.monotonic()-start

rng=random.Random(6023);w,h=144,80;step=4
raw=[]
# Moving edges, static backgrounds, sparse gaps, scene cuts, and noisy motion.
for i in range(48):
    pix=bytearray()
    for y in range(h):
        for x in range(w):
            if i in range(30,36):rgb=(rng.randrange(256),rng.randrange(256),rng.randrange(256))
            elif (x-i*3)%w<18 and 12<=y<60:rgb=(241,37,105)
            elif x%11==i%11 and y%5==0:rgb=(32,220,167)
            else:rgb=((x//12)*19%256,(y//8)*23%256,50)
            pix.extend(rgb)
    raw.append(bytes(pix))
with tempfile.TemporaryDirectory() as d:
    d=Path(d);a=d/'old.bin';b=d/'new.bin'
    old_times=[];new_times=[]
    for _ in range(3):
        old_times.append(encode(old,a,raw,w,h,step))
        new_times.append(encode(new,b,raw,w,h,step))
    before,after=frames(a,2),frames(b,3)
    assert len(before)==len(after)==len(raw)
    reference=[expected(f,step) for f in raw]
    blank=[None]*(w*h)
    for i,(o,n) in enumerate(zip(before,after)):
        assert apply(blank,o[0],w,h)==reference[i]
        assert apply(blank,n[0],w,h)==reference[i]
        assert apply(reference[i-1] if i else blank,n[1],w,h)==reference[i]
        if n[2] is not None:
            assert i>=2
            assert apply(reference[i-2],n[2],w,h)==reference[i]
        assert len(n[0])<=len(o[0]) and len(n[1])<=len(o[1])
    idx=render.index_frames(b)
    assert render.select_record(idx,3,2,True)==1
    assert render.select_record(idx,3,1,True)==2
    assert render.select_record(idx,3,1,False)==0
    assert render.select_record(idx,3,0,True)==0
    assert render.select_record(idx,31,29,True)==0
    # A simulated 15-FPS consumer of a 30-FPS stream skips alternate frames.
    old_bytes=sum(len(before[i][0]) for i in range(0,len(raw),2))
    new_bytes=sum(len(after[i][2] if i>=2 and after[i][2] is not None else after[i][0]) for i in range(0,len(raw),2))
    assert new_bytes<old_bytes*.90,(old_bytes,new_bytes)
    ratio=statistics.median(new_times)/max(.0001,statistics.median(old_times))
    # Preparation overhead is checked on identical input, not promised for ARM.
    assert ratio<1.65,ratio
    print(f'Pixel-exact full/delta/bridge verification: {len(raw)} frames; skip-one stream {old_bytes:,} -> {new_bytes:,} bytes ({100*(1-new_bytes/old_bytes):.1f}% fewer); encoder runtime ratio {ratio:.2f}x.')

assert render.sync_reply(b'\x1b[?2026;2$y')
assert render.sync_reply(b'\x1b[?2026;1$y')
for val in (0,3,4):assert not render.sync_reply(f'\x1b[?2026;{val}$y'.encode())
assert not render.sync_reply(b'')
events=[]
with patch.object(render,'draw',side_effect=lambda fd,data,*a:events.append(data) or True):
    assert render.present_frame(1,b'pixels',True)==(True,True)
    assert events==[render.SYNC_BEGIN+b'pixels'+render.SYNC_END]
events=[]
with patch.object(render,'draw',side_effect=lambda fd,data,*a:events.append(data) or True):
    assert render.present_frame(1,b'pixels',False)==(True,False)
    assert events==[b'pixels']
with patch.object(render,'draw',side_effect=[False,True]) as writer:
    assert render.present_frame(1,b'pixels',True)==(False,False)
    assert writer.call_args_list[-1].args[1].endswith(render.SYNC_END)
with patch.dict(os.environ,{'TERMINAL_CINEMA_SYNC':'off'}),patch.object(render,'draw') as writer:
    assert not render.detect_sync(1)
    writer.assert_not_called()
print('Synchronized-output capability, compatibility and incomplete-frame recovery tests passed.')
