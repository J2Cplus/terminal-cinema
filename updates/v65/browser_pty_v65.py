"""Integrate the production browser/main with a PTY, offline search fixture, and FFmpeg."""
import errno
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time

root = Path(sys.argv[1]).resolve()
output = Path(sys.argv[2]).resolve()
output.mkdir(parents=True, exist_ok=True)
report = []

fixture_text = '''import json, os, sys, time
q = sys.argv[-1]
if q.endswith('delayed'):
    time.sleep(1.5)
if q.endswith('empty'):
    print(json.dumps({'entries': []})); sys.exit(0)
if q.endswith('failure'):
    print('Fixture service offline', file=sys.stderr); sys.exit(1)
a = int(sys.argv[sys.argv.index('--playlist-start')+1])
b = int(sys.argv[sys.argv.index('--playlist-end')+1])
print(json.dumps({'entries': [dict(id='fixture-'+str(i), webpage_url='https://www.youtube.com/watch?v='+f'V{i:010}', title=f'Fixture clip {i:02d}', duration=42, channel='Fixture Channel', uploader_id='@fixture') for i in range(a, min(b, 4)+1)]}))
'''


def record(name, expected, actual, matched):
    report.append(dict(test=name, expected=expected, actual=actual, status='pass' if matched else 'fail'))
    print(json.dumps(report[-1], ensure_ascii=False), flush=True)


class App:
    def __init__(self, env, log, *args):
        self.log = log
        self.data = bytearray()
        self.cursor = 0
        self.status = None
        self.pid, self.fd = pty.fork()
        if not self.pid:
            fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack('HHHH', 20, 180, 0, 0))
            cmd = [sys.executable]
            if 'COVERAGE_FILE' in env:
                cmd += ['-m', 'coverage', 'run', '--parallel-mode', '--branch', '--include', str(root/'*')]
            cmd += [str(root/'app.py'), '--no-zoom', *args]
            os.execve(sys.executable, cmd, env)
        os.set_blocking(self.fd, False)

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if not select.select([self.fd], [], [], max(0, end-time.monotonic()))[0]:
                return
            try:
                blob = os.read(self.fd, 65536)
            except OSError as e:
                if e.errno == errno.EIO:
                    return
                raise
            self.data.extend(blob)

    def wait(self, text, timeout=6):
        deadline = time.monotonic()+timeout
        b = text.encode()
        while time.monotonic() < deadline:
            pos = self.data.find(b, self.cursor)
            if pos >= 0:
                self.cursor = pos+len(b)
                return True
            self.pump(.04)
        return False

    def send(self, value):
        time.sleep(.06)
        os.write(self.fd, value)

    def resize(self, rows, cols):
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))

    def wait_exit(self, timeout=7):
        deadline = time.monotonic()+timeout
        while self.status is None and time.monotonic() < deadline:
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(status)
                break
            self.pump(.04)
            time.sleep(.01)
        return self.status

    def close(self):
        if self.status is None:
            try:
                os.killpg(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            _, status = os.waitpid(self.pid, 0)
            self.status = os.waitstatus_to_exitcode(status)
        self.pump(.03)
        os.close(self.fd)
        self.log.write_bytes(self.data)


with tempfile.TemporaryDirectory(prefix='tc-browser-') as d:
    home = Path(d)
    appdata = home/'.local/share/youtube-v4'
    appdata.mkdir(parents=True)
    (appdata/'prerender-v57').symlink_to(root/'prerender-v57')
    (home/'yt_dlp.py').write_text(fixture_text)
    env = {**os.environ, 'HOME':str(home), 'PYTHONPATH':str(home), 'TERM':'xterm-256color', 'NO_COLOR':'1'}
    src = home/'silent clip.mp4'
    malformed = home/'malformed clip.mp4'
    malformed.write_text('This fixture is plain text, not video.\n')
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=320x180:rate=24:duration=2.2','-an','-c:v','libx264','-threads','2','-preset','ultrafast',str(src)],check=True)
    app = App(env, output/'first-launch.tty')
    try:
        started = time.monotonic()
        boot = app.wait('Your terminal cinema', 40)
        profile_file = appdata/'benchmark-hd-v65.json'
        profile = json.loads(profile_file.read_text()) if profile_file.exists() else {}
        record('fresh launch calibration', 'real offline benchmark then Home, profile written', dict(home=boot, elapsed_s=round(time.monotonic()-started,3), profile=profile), bool(boot and profile))
        app.send(b'?')
        help_ready = app.wait('KEYBOARD GUIDE')
        stale_help = app.wait('original Version 6.0 renderer', .5)
        record('keyboard help', 'shows guide and current renderer version', dict(opened=help_ready, advertises_original_v60=stale_help), help_ready and not stale_help)
        app.send(b'\n')
        app.wait('Your terminal cinema')
        app.send(b'/')
        assert app.wait('Search > ')
        app.send(b'fixture\n')
        result = app.wait('Fixture clip 01')
        record('search from typed query', 'shows the first result from offline yt-dlp response', result, result)
        app.send(b'\x1b[6~')
        page2 = app.wait('PAGE 02') and app.wait('Fixture clip 03')
        record('Page Down fetches the next page', 'PAGE 02 and Fixture clip 03 at 180 × 20 (two grid columns)', page2, page2)
        app.resize(20,330)
        changed = app.wait('Selected: Fixture clip 04', 2)
        kept = not changed and app.wait('Selected: Fixture clip 03', 2)
        record('resize preserves selected result on later page', 'Fixture clip 03 stays selected after two columns become three',dict(old_selection_kept=kept,selected_clip_04=changed),kept)
        app.resize(20,180)
        assert app.wait('Selected: Fixture clip 03')
        app.send(b's')
        saved = app.wait('Saved to favorites.')
        app.send(b'f')
        found_fav = app.wait('Fixture clip 03')
        record('toggle and browse favorites', 'result saved, then appears in Favorites', [saved,found_fav], saved and found_fav)
        app.send(b'q')
        app.wait('Fixture clip 03')
        app.send(b'\x1b[5~')
        prev = app.wait('PAGE 01') and app.wait('Fixture clip 01')
        record('Page Up returns to previous page', 'PAGE 01 and Fixture clip 01', prev, prev)
        app.send(b'c')
        channel = app.wait('Fixture Channel') and app.wait('Fixture clip 01')
        record('browse selected channel', 'channel label and fixture channel results', channel, channel)
        app.send(b'q')
        app.wait('Fixture clip 01')
        app.send(b'q')
        app.wait('Your terminal cinema')
        app.send(b'o')
        settings = app.wait('One automatic profile')
        app.send(b'd')
        diag = app.wait('No native statistics yet.')
        record('settings and diagnostics', 'automatic profile and no stats before local playback', [settings,diag], settings and diag)
        app.send(b'\n')
        app.wait('One automatic profile')
        app.send(b'q')
        app.wait('Your terminal cinema')
        app.resize(12, 30)
        resized = app.wait('Enlarge terminal.')
        app.resize(20,180)
        reverted = app.wait('Your terminal cinema')
        record('resize below minimum and restore', 'compact warning then Home redraw', [resized,reverted], resized and reverted)
        app.send(b'/')
        assert app.wait('Search > ')
        app.send(str(src).encode()+b'\n')
        entered = app.wait('NOW PLAYING')
        real_frame = app.wait('▀', 8)
        app.send(b'q')
        returned = app.wait('Your terminal cinema', 8)
        stats = (appdata/'playback.log.stats').read_text()
        (output/'local-playback.log').write_text(stats)
        record('local silent file and Quit during playback', 'normal UI launches encode/draw path; Quit returns to browser; rolling folder removed', dict(now_playing=entered, frame=real_frame, home=returned, stats=stats, rolling=[p.name for p in appdata.glob('roll-*')]), entered and real_frame and returned and 'written=' in stats and not list(appdata.glob('roll-*')))
        app.send(b'/')
        assert app.wait('Search > ')
        app.send(str(malformed).encode()+b'\n')
        failure = app.wait('Pre-render playback failed:')
        app.send(b'\n')
        recover = app.wait('Your terminal cinema')
        record('malformed local media', 'clear failure message then return to Home', [failure,recover], failure and recover)
        app.send(b'q')
        rc = app.wait_exit()
        record('browser exit', 'status 0', rc, rc==0)
    finally:
        app.close()
    app = App(env, output/'repeated-launch.tty')
    try:
        boot = app.wait('Your terminal cinema')
        avoided = b'ONE-TIME DEVICE CALIBRATION' not in app.data
        app.send(b'f')
        saved = app.wait('Fixture clip 03')
        record('repeated launch with saved calibration and favorites', 'Home opens without recalibration; favorite retained', [boot, avoided, saved], boot and avoided and saved)
        app.send(b'/')
        assert app.wait('Search > ')
        app.send(b'failure\n')
        err = app.wait('Fixture service offline')
        app.send(b'r')
        retry = app.wait('Refreshing results') and app.wait('Fixture service offline')
        record('failed search and keyboard retry', 'error shown and R retries', [err,retry], err and retry)
        app.send(b'q')
        app.wait('Fixture clip 03')
        app.send(b'/')
        assert app.wait('Search > ')
        app.send(b':clear-history\n')
        assert app.wait('Clear watch and search history?')
        app.send(b'y\n')
        clear_history = app.wait('History cleared. Favorites retained.')
        library = json.loads((appdata/'library.json').read_text())
        record('confirmed history clear', 'watch/search history empty and favorite retained', dict(notice=clear_history, library=library), clear_history and library['searches']==library['history']==[] and len(library['favorites'])==1)
        app.send(b'q')
        app.wait('Your terminal cinema')
        app.send(b'q')
        app.wait_exit()
    finally:
        app.close()
    before = (appdata/'benchmark-hd-v65.json').stat().st_mtime_ns
    app = App(env, output/'forced-recalibration.tty', '--benchmark')
    try:
        banner = app.wait('ONE-TIME DEVICE CALIBRATION', 6)
        complete = app.wait('Calibration:', 40)
        rc = app.wait_exit()
        after = (appdata/'benchmark-hd-v65.json').stat().st_mtime_ns
        record('explicit recalibration with previously saved profile', 'actually runs and updates the profile, then exits', dict(banner=banner,complete=complete,changed_file=after>before,exit_code=rc),banner and complete and after>before and rc==0)
    finally:
        app.close()
    diag=subprocess.run([sys.executable,str(root/'app.py'),'--doctor'],capture_output=True,text=True,env=env)
    (output/'doctor.log').write_text(diag.stdout+diag.stderr)
    record('noninteractive doctor', 'dependency/calibration diagnostics, status 0', dict(exit_code=diag.returncode,encoder='Native encoder: available' in diag.stdout,profile='Calibration:' in diag.stdout),diag.returncode==0 and 'Native encoder: available' in diag.stdout and 'Calibration:' in diag.stdout)
    state_copy = json.loads((appdata/'library.json').read_text())
    (output/'saved-library.json').write_text(json.dumps(state_copy, indent=2))
    app = App(env, output/'delayed-search-exit.tty', 'delayed')
    try:
        assert app.wait('Fetching results')
        app.send(b'q')
        assert app.wait('Your terminal cinema')
        start=time.monotonic()
        app.send(b'q')
        rc = app.wait_exit()
        elapsed=time.monotonic()-start
        record('exit with active search', 'prompt exit within 0.5 s', dict(status=rc, elapsed_s=round(elapsed,3), fixture_worker_delay_s=1.5), rc==0 and elapsed<.5)
    finally:
        app.close()
(output/'browser-pty.json').write_text(json.dumps(report, indent=2))
