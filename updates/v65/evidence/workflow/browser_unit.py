"""Isolated browser boundary checks with ordinary fixture data."""
from concurrent.futures import Future
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root))
import app


def check(name, expected, actual, matches):
    row=dict(test=name, expected=expected, actual=actual, status='pass' if matches else 'fail')
    print(json.dumps(row, ensure_ascii=False),flush=True)


class NotReady:
    def submit(self, fn, *args):
        return Future()


with tempfile.TemporaryDirectory(prefix='tc-browser-unit-') as d:
    folder=Path(d)
    args=SimpleNamespace(no_zoom=True,fallback=False)
    watch_url='https://www.youtube.com/watch?v=ABCDEFGHIJK'
    short_url='https://youtu.be/ABCDEFGHIJK'
    with patch.object(app,'STATE',folder/'library.json'), redirect_stdout(io.StringIO()) as capture:
        b=app.Browser(args)
        with patch.object(app,'cinema_play') as playback:
            b.search(watch_url)
            b.search(short_url)
        direct_count=playback.call_count
        history=b.state['history'][:]
        movie=folder/'clip.mp4'
        movie.touch()
        cwd=os.getcwd()
        try:
            os.chdir(folder)
            with patch.object(app,'cinema_play') as playback:
                b.search('clip.mp4')
                bare_call_count=playback.call_count
                bare_query=b.query
                b.search('./clip.mp4')
                explicit_call_count=playback.call_count
                long_search='explicit search terms '*20
                b.search(long_search)
                long_search_query=b.query
        finally:
            os.chdir(cwd)
        b.close()
        b=app.Browser(args)
        b2=app.Browser(args)
        b.state['favorites']=[{'url':watch_url}]
        b.persist()
        b2.state['searches']=['new independent search']
        b2.persist()
        actual_state=app.read_state()
        b.close();b2.close()
    check('direct YouTube watch and share URL routing','two calls to playback',direct_count,direct_count==2)
    check('duplicate direct YouTube URL history','same video stored once for two legitimate URL forms',history,len(history)==1)
    check('bare relative local filename','existing local clip opens without an explicit path prefix',dict(bare_call_count=bare_call_count,bare_query=bare_query,dot_slash_call_count=explicit_call_count),bare_call_count==1)
    check('long search remains a search','input over typical filename-length limits still reaches query backend',long_search_query==('ytsearch60:'+long_search.strip()),long_search_query==('ytsearch60:'+long_search.strip()))
    partial=SimpleNamespace(returncode=1,stdout='{"entries":[null]}',stderr='Fixture service offline')
    with patch.object(app.subprocess,'run',return_value=partial):
        try:
            result=app.extract('ytsearch60:fixture',1,2)
        except RuntimeError as e:
            result=str(e)
    check('yt-dlp returns nonzero with partial playlist JSON','error surfaces instead of appearing as a successful empty result',result,result=='Fixture service offline')
    check('two concurrent browser state snapshots', 'favorite and search both survive independent saves',actual_state, bool(actual_state.get('favorites')) and actual_state.get('searches')==['new independent search'])
    b=app.Browser(args)
    with patch.object(b,'thumb_pool',NotReady()):
        for i in range(90):
            b.thumbs([{'id':f'V{i:010}'}],74,12)
    check('thumbnail backpressure','active plus queued requests stay at or below expressed invalidation threshold 36',len(b.images),len(b.images)<=36)
    for _ in range(100):
        b.go('Favorites')
    check('repeated shortcut to same section','stack remains near constant for repeated same-section action',len(b.stack),len(b.stack)<=1)
    with patch.object(app,'STATE',folder/'missing'/'library.json'),patch.object(b,'render'),patch.object(b,'thumbs',return_value=[None]),patch.object(b,'source',return_value=([{'url':watch_url}],False,False,None)),patch.object(app,'raw_ui',return_value=redirect_stdout(io.StringIO())),patch.object(app,'event_key',side_effect=['s',KeyboardInterrupt]):
        try:
            b.run()
        except KeyboardInterrupt:
            pass
    check('favorite persistence error feedback','shows save failure instead of success on an unwritable destination',b.notice,b.notice=='Could not save local library.')
    b.close()
    image=folder/'fixture.jpg'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=96x54:rate=1:duration=1','-frames:v','1','-threads','1',str(image)],check=True)
    with patch.object(app,'thumbnail_blob',return_value=image.read_bytes()):
        art=app.thumbnail('offline thumbnail',44,12)
    actual=dict(rows=len(art), first_row_marks=art[0].count('▀'), first_row_has_rgb='\x1b[38;2;' in art[0])
    check('production thumbnail encoding','12 rows by 44 true-color half blocks',actual,actual==dict(rows=12,first_row_marks=44,first_row_has_rgb=True))
    b=app.Browser(args)
    with patch.object(app,'size',return_value=(20,5)),patch.object(app,'raw_ui',return_value=redirect_stdout(io.StringIO())),patch.object(app,'event_key',return_value='q'),redirect_stdout(io.StringIO()) as cap:
        b.preview({'id':'ABCDEFGHIJK'})
    shows_loading='Loading' in cap.getvalue()
    check('thumbnail in terminal smaller than minimum','no loading status when dimensions cannot render',dict(dimensions=app.preview_dimensions(20,5),shows_loading=shows_loading),not shows_loading)
    b.close()
    check('channel canonicalization','channel handle and playlist-like media URL normalize consistently',dict(handle=app.channel_url('@fixture'),url=app.channel_url('https://www.youtube.com/@fixture/featured')),app.channel_url('@fixture')==app.channel_url('https://www.youtube.com/@fixture/featured'))
    bad=subprocess.run([sys.executable,str(root/'app.py'),'--not-a-real-flag'],capture_output=True,text=True)
    check('invalid CLI option','returns 2 and displays usage',dict(exit_code=bad.returncode,shows_usage='usage:' in bad.stderr),bad.returncode==2 and 'usage:' in bad.stderr)
