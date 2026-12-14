#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
python - "$APP" <<'PY'
from pathlib import Path
import sys,re,shutil,tempfile,os
app=Path(sys.argv[1]); p=app/'app.py'; s=p.read_text()
if 'YouTube V5.5 Terminal Cinema' in s: print('V5.5 already installed');sys.exit(0)
if not re.search(r'YouTube V5\.(?:2|3|4(?:\.1)?) Terminal Cinema',s):raise SystemExit('V5.2–5.4.1 required')
start=s.index('def play(');end=s.index('\ndef failure(',start); player=s[start:end]
if 'segment=None' not in player:
    player=player.replace('buffered=False):','buffered=False,segment=None):',1)
    player=player.replace('    cols,rows=size();cap=', '    begin,end=(0,None) if segment is None else segment[:2]\n    cols,rows=size();cap=',1)
    player=player.replace('    if not force_fallback and native.is_file()',"    if segment is not None:native=APP/'renderer-v54'\n    if not force_fallback and native.is_file()",1)
    player=player.replace('str(int(locked))],heartbeat)', 'str(int(locked))]+([str(begin),str(end)] if segment is not None else []),heartbeat)',1)
    player=re.sub(r'    if resume>0:cmd.insert\(1,.*\n',"    if segment is not None:cmd.insert(1,f'--end={end:.6f}')\n    if resume>0 or begin>0:cmd.insert(1,f'--start={max(begin,resume-1):.6f}')\n",player,count=1)
player=player.replace('    if not (is_youtube(url)',"    if buffered and not Path(url).is_file():raise ValueError('Local buffer missing; streaming disabled.')\n    if not (is_youtube(url)",1)
player=player.replace("'--ytdl=yes'","'--ytdl='+('no' if buffered else 'yes')")
s=s[:start]+player+s[end:]
a=s.index('def cinema_play(');b=s.index('\n\nclass Screen:',a)
new=r'''def buffered_probe(path):
    p=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,timeout=30,check=True)
    d=json.loads(p.stdout);v=next(x for x in d['streams'] if x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic'))
    return float(d['format'].get('start_time') or 0),float(d['format']['duration']),int(v['height']),any(x.get('codec_type')=='audio' for x in d['streams']),float(v.get('start_time') or 0)

def buffered_format(source):
    return CINEMA_FMT if source=='1800' else source_format(source)

def buffered_metadata(url,folder,phase,ad,source):
    path=folder/'metadata.json'
    with path.open('wb') as out:
        run_prep_job(ytdlp()+['--ignore-config','--no-playlist','--skip-download','--dump-single-json','-f',buffered_format(source),'--',url],'Selected video','Selecting HD video and audio',folder,phase,ad,stdout_file=out,timeout=90)
    info=json.loads(path.read_text());path.unlink(missing_ok=True)
    if info.get('is_live') or info.get('live_status') in ('is_live','is_upcoming'):raise ValueError('Buffered playback requires a finished video.')
    height=int(info.get('height') or 0);duration=float(info.get('duration') or 0)
    if not 0<duration<86400 or not 720<=height<=(1800 if source=='1800' else 1080):raise ValueError('No suitable HD source or finite duration.')
    if source in ('720','1080') and height!=int(source):raise ValueError('Selected source resolution is unavailable.')
    if not info.get('format_id'):raise ValueError('Missing source format.')
    return info

def copy_buffer(info,folder,part,lo,hi,phase,ad,deadline=None):
    target=folder/f'part-{part}.mkv';progress=folder/f'progress-{part}.txt'
    inputs,maps,v,a=remote_inputs(info,lo)
    cmd=['ffmpeg','-nostdin','-hide_banner','-loglevel','error','-nostats','-stats_period','0.5','-progress',str(progress),'-y',*(['-copyts','-start_at_zero'] if lo else []),*inputs,'-to',f'{hi:.6f}',*maps,'-c','copy',str(target)]
    run_prep_job(cmd,info.get('title') or 'Video',f'Half {part}/2 · lossless HD copy',folder,phase,ad,deadline,progress_file=progress if lo==0 else None,media_length=hi-lo)
    origin,last,height,has_audio,video_start=buffered_probe(target)
    if height!=int(info['height']) or (a is not None and not has_audio) or video_start>lo+.5 or origin>lo+.5 or last<hi-max(.5,min(2,(hi-lo)*.01)) or last>hi+2:raise ValueError('Section timestamps or HD/audio validation failed.')
    return target,max(0,lo-origin),max(0,hi-origin)

def full_buffer_download(url,info,folder,phase,ad,deadline=None):
    cmd=ytdlp()+['--ignore-config','--no-playlist','-f',str(info['format_id']),'--concurrent-fragments','4','--retries','3','--fragment-retries','3','--merge-output-format','mkv','--remux-video','mkv','-o',str(folder/'complete.%(ext)s'),'--',url]
    run_prep_job(cmd,info.get('title') or 'Video','Direct download fallback · lossless HD',folder,phase,ad,deadline)
    target=folder/'complete.mkv'
    origin,duration,height,audio,video_start=buffered_probe(target)
    expected_audio=any(x.get('acodec') not in (None,'none') for x in (info.get('requested_formats') or [info]))
    if height!=int(info['height']) or (expected_audio and not audio) or duration<float(info['duration'])-max(.5,min(2,float(info['duration'])*.01)):raise ValueError('Downloaded file failed HD/audio/duration validation.')
    return target

def cinema_play(url,quality,force_fallback,locked,ad,no_zoom,full_buffer=True,source='1800'):
    import tempfile
    ad=new_ad_session()
    try:
        if not shutil.which('ffprobe'):raise ValueError('Install ffmpeg first.')
        BUFFER_LOG.write_text('V5.5 mandatory local buffer log\n')
        with tempfile.TemporaryDirectory(prefix='cinema-',dir=APP) as temp:
            folder=Path(temp);phase=time.monotonic();complete=None
            if Path(url).is_file():
                complete=Path(url).resolve();origin,length,_,_,_=buffered_probe(complete);title=complete.name;info=None
            else:
                info=buffered_metadata(url,folder,phase,ad,source);length=float(info['duration']);title=clean(info.get('title') or 'Video')
            mid=length/2
            for part,lo,hi in ((1,0,mid),(2,mid,length)):
                phase=time.monotonic();deadline=phase+60 if part==2 and source=='1800' else None
                if complete is None:
                    try:target,begin,end=copy_buffer(info,folder,part,lo,hi,phase,ad,deadline)
                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,StopIteration):
                        (folder/f'part-{part}.mkv').unlink(missing_ok=True)
                        with BUFFER_LOG.open('a') as log:log.write('Lossless section unavailable; trying ordinary full download.\n')
                        complete=full_buffer_download(url,info,folder,phase,ad,deadline)
                if complete is not None:target,begin,end=complete,lo,hi
                if deadline is not None:
                    with raw_ui():
                        while time.monotonic()<deadline:
                            prep_screen(title,'Local buffer ready',phase,folder,ad,deadline)
                            if event_key(min(1,max(0,deadline-time.monotonic()))) in ('q','esc'):raise BufferCancelled()
                with zoom(not no_zoom,quality,locked):
                    rc=play(str(target),quality,force_fallback,'auto',locked,buffered=True,segment=(begin,end,FMT))
                if target!=complete:target.unlink(missing_ok=True)
                if rc!=0:return rc
    except (BufferCancelled,KeyboardInterrupt):return 130
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,StopIteration) as e:
        clear();print('Buffered playback: '+clip(str(e),180)+'\nNo streaming fallback. Temporary files removed.');input('Enter to return…');return 2
'''
s=s[:a]+new+s[b:]
a=s.index("            if self.source_quality=='1800':cinema_play("); b=s.index('\n        except (OSError,ValueError)',a)
s=s[:a]+"            cinema_play(u,self.quality,self.args.fallback,self.locked,None,self.args.no_zoom,True,self.source_quality)"+s[b:]
s=s.replace("self.full_buffer=self.state.get('cinema_full_buffer',False) is True","self.full_buffer=True")
s=re.sub(r"                elif k=='b':self.full_buffer=.*\n", "                elif k=='b':self.notice='Buffering is always enabled.'\n",s)
s=s.replace("'B  Cinema: '+('Full buffer' if self.full_buffer else 'Turbo stream')+'   A Ads'","'All modes buffered · A Ads'").replace("'B  Cinema: '+('Full half buffer' if self.full_buffer else 'Turbo stream')+'   D Diagnostics'","'All modes buffered · D Diagnostics'")
s=s.replace('1080p only · fast start','1080p · buffered').replace('Ultra Cinema (HD, Turbo / Buffered)','Ultra Cinema · buffered / 60s intermission')
s=re.sub(r'YouTube V5\.(?:2|3|4(?:\.1)?) Terminal Cinema','YouTube V5.5 Terminal Cinema',s,count=1)
s=re.sub(r"VERSION='[^']+'","VERSION='5.5'",s,count=1)
compile(s,str(p),'exec');backup=app/'app.py.pre-v55'
if not backup.exists():shutil.copy2(p,backup)
fd,tmp=tempfile.mkstemp(dir=app,prefix='.v55-')
try:
    with os.fdopen(fd,'w') as f:f.write(s)
    os.replace(tmp,p)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('V5.5 installed. All quality modes use local HD buffering; no conversion or streaming fallback.')
PY
