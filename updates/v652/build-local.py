from pathlib import Path
import tarfile,base64,hashlib,gzip
root=Path(__file__).resolve().parent
src=root/'src';dist=root/'dist';dist.mkdir(exist_ok=True)
files=('app.py','update.py','prerender_v59.py','encoder.c','buffer-input.conf','verify_v6.py','activate.py')
archive=dist/'terminal-cinema-v6.5.2-source.tar.gz'
with archive.open('wb') as raw,gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=0) as gz,tarfile.open(fileobj=gz,mode='w',format=tarfile.USTAR_FORMAT) as t:
 for name in files:
  info=t.gettarinfo(str(src/name),arcname=name);info.uid=info.gid=0;info.uname=info.gname='';info.mtime=0;info.mode=0o644
  with (src/name).open('rb') as f:t.addfile(info,f)
sha=hashlib.sha256(archive.read_bytes()).hexdigest()
old=(root.parent/'v65/evidence/release/preview-v64/youtube-update.sh').read_text().split('\n__TERMINAL_CINEMA_PAYLOAD__\n')[0]
header=old[:old.index('backup="$APP/pre-v64-')].replace('Version 6.4 Prerelease Test','Version 6.5.2 Arcade Prerelease').replace('Standalone Version 6.4 validation','Standalone Version 6.5.2 validation')
header=header.replace('awk \'found {print} /^__TERMINAL_CINEMA_PAYLOAD__$/{found=1}\' "$0" | base64 -d | tar -xz -C "$stage"',f'''awk 'found {{print}} /^__TERMINAL_CINEMA_PAYLOAD__$/{{found=1}}' "$0" | base64 -d > "$stage/payload.tar.gz"
printf '%s  %s\\n' '{sha}' "$stage/payload.tar.gz" | sha256sum -c -''')
# Check arguments before any extraction; use only distribution packages for optional font tools.
lines=header.splitlines(keepends=True)
a=next(i for i,l in enumerate(lines) if l.startswith('stage='));b=next(i for i,l in enumerate(lines) if l.startswith('verify=no'));c=next(i for i,l in enumerate(lines[b:],b) if l.strip()=='fi')+1
header=''.join(lines[:a]+lines[b:c]+lines[a:b]+lines[c:])
header=header.replace('python -m pip install fonttools || true','pkg install -y python-fonttools || true')
needle='python -m py_compile "$stage/app.py" "$stage/update.py" "$stage/prerender_v59.py"'
header=header.replace(needle,'''python - "$stage" <<'EXTRACT'
import sys,tarfile
from pathlib import Path
p=Path(sys.argv[1]); names=set(('app.py','update.py','prerender_v59.py','encoder.c','buffer-input.conf','verify_v6.py','activate.py'))
with tarfile.open(p/'payload.tar.gz','r:gz') as t:
    members=t.getmembers()
    assert len(members)==len(names) and {m.name for m in members}==names,'Unexpected payload inventory'
    for m in members:
        if not m.isfile() or not 0<m.size<=2*1024*1024:raise ValueError('Unsafe installer member')
        with (p/m.name).open('xb') as f:f.write(t.extractfile(m).read())
EXTRACT
'''+needle+' "$stage/activate.py"')
header+='''python "$stage/activate.py" "$stage" "$APP" "$PREFIX"
echo 'Version 6.5.2 installed.'
echo 'Run YouTube to launch and recalibrate. Use YouTube --rollback to select the previous installation.'
exit 0
__TERMINAL_CINEMA_PAYLOAD__
'''
# Embed the exact signed APK in the standalone installer. Validate it
# before either verification or installation; do not fetch remote code here.
apk=dist/'cinema-arcade-preview.apk'
apk_data=apk.read_bytes()
assert 0<len(apk_data)<=20*1024*1024
apk_sha=hashlib.sha256(apk_data).hexdigest()
apk_block="base64 -d > \"$stage/arcade-preview.apk\" <<'ARCADE_APK'\n"+base64.encodebytes(apk_data).decode()+"ARCADE_APK\n"+f"printf '%s  %s\\n' '{apk_sha}' \"$stage/arcade-preview.apk\" | sha256sum -c -\n"
header=header.replace('compiler=$(command -v clang || command -v cc)',apk_block+'compiler=$(command -v clang || command -v cc)')
install_block=f'''apk_tmp=$(mktemp "$APP/.arcade-apk.XXXXXX")
cp "$stage/arcade-preview.apk" "$apk_tmp"
chmod 600 "$apk_tmp"
mv -f "$apk_tmp" "$APP/arcade-preview.apk"
printf '%s\\n' '{apk_sha}' > "$APP/arcade-preview.sha256"
echo 'Cinema Arcade companion saved. Android installation requires approval.'
if [[ -t 0 ]]; then
    read -r -p 'Open Android APK installer now? [y/N] ' answer || answer=n
    if [[ "$answer" == y || "$answer" == Y ]]; then
        if ! termux-open --view --content-type application/vnd.android.package-archive "$APP/arcade-preview.apk"; then
            echo 'Could not open package installer. Try YouTube --install-arcade.'
        fi
    fi
fi
'''
header=header.replace("echo 'Version 6.5.2 installed.'",install_block+"echo 'Version 6.5.2 installed.'")
installer=dist/'youtube-update.sh';installer.write_text(header+base64.encodebytes(archive.read_bytes()).decode());installer.chmod(0o755)
print(sha,archive.stat().st_size,installer.stat().st_size)
