#!/usr/bin/env bash
set -euo pipefail
APP="$HOME/.local/share/youtube-v4"
: "${PREFIX:?Run inside Termux}"
[[ -f "$APP/app.py" && -f "$APP/renderer-v52.c" ]] || { echo 'V5.2 is required first.' >&2; exit 1; }
stage=$(mktemp -d "$APP/.v53.XXXXXX")
trap 'rm -rf "$stage"' EXIT
python - "$APP" "$stage" <<'PY'
from pathlib import Path
import sys
app,stage=map(Path,sys.argv[1:]); s=(app/'app.py').read_text(); c=(app/'renderer-v52.c').read_text()
def change(text,old,new):
    if text.count(old)!=1: raise SystemExit('Unexpected V5.2 source: '+old[:85])
    return text.replace(old,new,1)
s=change(s,'YouTube V5.2 Terminal Cinema','YouTube V5.3 Terminal Cinema')
s=change(s,"native=APP/'renderer-v52'; heartbeat=", "native=APP/'renderer-v53'; heartbeat=")
s=change(s,"    if resume>0:cmd.insert(1,", "    if source=='1080' and not buffered:\n        cmd[1:1]=['--cache-pause-initial=no','--cache-pause-wait=2']\n    if resume>0:cmd.insert(1,")
s=change(s,"'1080p only'", "'1080p only · fast start'")
s=change(s,"    threads=str(max(1,min(4,(os.cpu_count() or 2)//2)))", "    # VP9/Opus can be remuxed losslessly into Matroska, avoiding a full 1080p encode.\n    vp9_copy=start==0 and codec.startswith(('vp9','vp09')) and 0<fps<=30.1 and int(info.get('height') or 0)<=1080 and pix in (None,'yuv420p') and info.get('dynamic_range') in (None,'SDR')\n    if vp9_copy:target=target.with_suffix('.mkv');copy_video=True\n    threads=str(max(1,min(4,(os.cpu_count() or 2)//2)))")
s=change(s,"audio=['-c:a','copy'] if start==0 and str(acodec).startswith(('aac','mp4a')) else", "audio=['-c:a','copy'] if start==0 and (str(acodec).startswith(('aac','mp4a')) or (vp9_copy and str(acodec).startswith(('opus','vorbis')))) else")
c=change(c,'option(m,"cache-pause-initial",argv[1][0]==\'/\'?"no":"yes");option(m,"cache-pause-wait","5");', 'int fast_start=argc>4&&strstr(argv[4],"[height=1080]")!=NULL;option(m,"cache-pause-initial",(argv[1][0]==\'/\'||fast_start)?"no":"yes");option(m,"cache-pause-wait",fast_start?"2":"5");')
c=change(c,'V5.2 cinema viewport','V5.3 cinema viewport')
compile(s,'app.py','exec'); (stage/'app.py').write_text(s); (stage/'renderer-v53.c').write_text(c)
PY
native=no
if command -v clang >/dev/null && command -v pkg-config >/dev/null && pkg-config --exists mpv; then
    if clang -std=c11 -O3 -pthread -DENCODER_TEST "$stage/renderer-v53.c" -o "$stage/encoder-test" && "$stage/encoder-test" && clang -std=c11 -O3 -pthread "$stage/renderer-v53.c" $(pkg-config --cflags --libs mpv) -o "$stage/renderer-v53"; then native=yes; fi
fi
backup="$APP/pre-v53-$(date +%Y%m%d-%H%M%S)-$$"; mkdir "$backup"; cp -p "$APP/app.py" "$backup/"
# Keep the V5.2 renderer intact for rollback. If the new compile fails, use it in other modes, and use fast-start compatibility playback for 1080p.
if [[ "$native" != yes ]]; then
    python - "$stage/app.py" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text();s=s.replace("native=APP/'renderer-v53';", "native=APP/('renderer-v53' if source=='1080' and not buffered else 'renderer-v52');",1);compile(s,'app.py','exec');p.write_text(s)
PY
    echo 'Native build unavailable: 1080p uses fast-start compatibility playback; other modes retain V5.2.'
fi
mv "$stage/renderer-v53.c" "$APP/renderer-v53.c"
if [[ "$native" == yes ]]; then chmod 700 "$stage/renderer-v53"; mv "$stage/renderer-v53" "$APP/renderer-v53"; fi
mv "$stage/app.py" "$APP/app.py"
echo "YouTube V5.3 installed. Native fast-start renderer: $native"
echo "Backup: $backup. All library, quality, ads and updater settings retained."
