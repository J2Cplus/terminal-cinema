"""Recovery and cleanup follow-up to the V6.3 reliability candidate."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/'prerender_v59.py';s=p.read_text()
def rep(a,b):
    global s
    if s.count(a)!=1:raise ValueError('Unexpected renderer source: '+a[:120])
    s=s.replace(a,b,1)

# Only retry transfer-like failures; disk and encoder errors need actionable
# messages instead of another download. Never retry after playback has begun.
rep('def first_picture(fd,display,clear_first):',r'''def startup_action(error,done,started,has_remote,retried):
    if not done or not error or started:return 'continue'
    msg=str(error).lower()
    transfer=any(x in msg for x in ('transfer','network','connection','timed out','timeout','http','premature','end of file'))
    resource=any(x in msg for x in ('storage','disk','space','cache','encoder','terminal','resolution'))
    return 'retry' if has_remote and not retried and transfer and not resource else 'fail'

def first_picture(fd,display,clear_first):''')
# Handle failure before playback even if several local frames are ready.
# A retry obtains fresh media metadata and URLs instead of immediately
# downloading the entire video. Existing downloaded media is discarded
# only after its producer has stopped.
start=s.index('                                if not pending:\n                                    if pipe.error:')
end=s.index('                                if fd is None:',start)
old=s[start:end]
assert 'full_buffer_download' in old and 'pipe.close()' in old
s=s[:start]+r'''                                action=startup_action(pipe.error,pipe.done.is_set(),started,info is not None,retried)
                                if action=='retry':
                                    retried=True;pipe.close();pending.clear()
                                    for pat in ('media-*.mkv','frames-*.bin'):
                                        for f in folder.glob(pat):f.unlink(missing_ok=True)
                                    info=g['buffered_metadata'](url,folder,time.monotonic(),ad,source)
                                    height=int(info['height']);expected=float(info['duration'])
                                    inputs,maps,_,_=g['remote_inputs'](info,0)
                                    pipe=Pipeline(folder,encoder,inputs,maps,cols,rows,fps,height,step,expected)
                                    pipe.start();continue
                                if action=='fail':raise ValueError(pipe.error)
                                if not pending:
                                    if pipe.error:raise ValueError(pipe.error)
                                    break
'''+s[end:]
# A downloader with a stopped process group must be resumed before it is killed.
# Otherwise the close path can wait on a stopped child until its timeout.
rep("self.error='Low storage: preparation stopped';self.download.kill();return",
    "self.error='Low storage: preparation stopped';os.killpg(self.download.pid,signal.SIGKILL);return")
rep("self.error='Temporary media exceeded 512 MiB safety budget';self.download.kill();return",
    "self.error='Temporary media exceeded 512 MiB safety budget';os.killpg(self.download.pid,signal.SIGKILL);return")
# If synchronized mode was detected but a frame failed, attempt the reset on
# exit regardless of the now-disabled per-frame flag.
rep("try:draw(fd,b'\\x18\\x1b[0m'+(SYNC_END if getattr(pipe,'sync',False) else b'')+b'\\x1b[2J\\x1b[H\\x1b[?25h]')",
    "try:draw(fd,b'\\x18\\x1b[0m'+(SYNC_END if getattr(pipe,'sync_capable',False) else b'')+b'\\x1b[2J\\x1b[H\\x1b[?25h]')")
s=s.replace('V6.3 Adaptive HD:','V6.3.1 Adaptive HD:')
compile(s,str(p),'exec');p.write_text(s)
p=root/'app.py';s=p.read_text().replace("VERSION='6.3'","VERSION='6.3.1'").replace('YouTube V6.3 Terminal Cinema','YouTube V6.3.1 Terminal Cinema').replace('Terminal Cinema 6.3 | Local diagnostics','Terminal Cinema 6.3.1 | Local diagnostics')
compile(s,str(p),'exec');p.write_text(s)
p=root/'verify_v6.py';s=p.read_text().replace('6.3','6.3.1')
compile(s,str(p),'exec');p.write_text(s)
print('V6.3.1 startup recovery and terminal cleanup patch applied.')
