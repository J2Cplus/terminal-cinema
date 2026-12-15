#!/usr/bin/env python3
"""Local integration fixtures for the release-generated prerender pipeline."""
import argparse
import contextlib
import csv
import functools
import http.server
import json
import os
from pathlib import Path
import queue
import re
import resource
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch


def ffmpeg(output, *args):
    subprocess.run(
        ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
         '-filter_threads', '2', *args, str(output)],
        check=True, timeout=180,
    )
    return output


def sample(root, name, length, rate, codec, gop, audio=None, vfr=False, width=640, height=360):
    args = ['-f', 'lavfi', '-i', f'testsrc2=size={width}x{height}:rate={rate}:duration={length}']
    if audio:
        args += ['-f', 'lavfi', '-i', f'sine=frequency=440:duration={audio}']
    if vfr:
        args += ['-vf', "select=not(mod(n\\,3))+lt(mod(n\\,30)\\,4)", '-fps_mode', 'vfr']
    args += ['-threads', '2', '-c:v', codec, '-g', str(gop)]
    if codec == 'libx264':
        args += ['-preset', 'ultrafast', '-keyint_min', str(gop), '-sc_threshold', '0']
    if codec == 'libvpx-vp9':
        args += ['-deadline', 'realtime', '-cpu-used', '8']
    if audio and name.endswith('.mp4'):
        args += ['-c:a', 'aac']
    elif audio:
        args += ['-c:a', 'libopus']
    if name.endswith('.mp4'):
        args += ['-movflags', '+faststart']
    return ffmpeg(root / name, *args)


def rss_kib(pid):
    try:
        status = Path(f'/proc/{pid}/status').read_text()
        return int(re.search(r'^VmRSS:\s+(\d+)', status, re.M).group(1))
    except (OSError, AttributeError):
        return 0


def packet_span(source, stream):
    p = subprocess.run(
        ['ffprobe', '-v', 'error', '-select_streams', stream, '-show_packets',
         '-show_entries', 'packet=pts_time,duration_time', '-of', 'json', str(source)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    packets = json.loads(p.stdout)['packets']
    end = max((float(x['pts_time']) + float(x.get('duration_time', 0))
               for x in packets if 'pts_time' in x), default=None)
    return end


class MediaServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, source, fault):
        super().__init__(('127.0.0.1', 0), RangeHandler)
        self.source = source
        self.length = source.stat().st_size
        self.fault = fault
        self.http_bytes = 0
        self.requests = 0


class RangeHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_args):
        pass

    def do_GET(self):
        s = self.server
        s.requests += 1
        if self.path != '/fixture.mp4':
            self.send_error(404)
            return
        if s.fault == 'expired':
            self.send_error(410)
            return
        m = re.fullmatch(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
        start = int(m[1]) if m else 0
        end = min(int(m[2]), s.length - 1) if m and m[2] else s.length - 1
        if start > end:
            self.send_error(416)
            return
        self.send_response(206 if m else 200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        if m:
            self.send_header('Content-Range', f'bytes {start}-{end}/{s.length}')
        self.end_headers()
        position = start
        with s.source.open('rb') as source:
            source.seek(start)
            while position <= end:
                limit = int(s.length * .45) if s.fault == 'cut' else end + 1
                if position >= limit:
                    self.close_connection = True
                    with contextlib.suppress(OSError):
                        self.connection.shutdown(socket.SHUT_RDWR)
                    break
                if s.fault == 'variable':
                    time.sleep(.08 if (position // 65536) % 8 < 3 else .005)
                block = source.read(min(65536, end - position + 1, limit - position))
                try:
                    self.wfile.write(block)
                except OSError:
                    break
                position += len(block)
                s.http_bytes += len(block)


@contextlib.contextmanager
def serve(source, fault):
    server = MediaServer(source, fault)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def audit(r, encoder, folder, name, source, *, expected, fps=24, cols=144, rows=53,
          coarse_consumer=False, cancel_after=None, inspect_packets=False, confine_disk=False,
          separate_audio=None):
    folder = folder / name
    folder.mkdir()
    inputs = ['-i', str(source)]
    if str(source).startswith('http:'):
        inputs = ['-rw_timeout', '2000000', *inputs]
    maps = ['-map', '0:v:0', '-map', '0:a:0?']
    if separate_audio is not None:
        inputs += ['-i', str(separate_audio)]
        maps[-1] = '1:a:0'
    pipe = r.Pipeline(folder, encoder, inputs, maps, cols, rows, fps, None, 4, expected)
    first_frame_file = desktop_first = startup = None
    sampled = dict(child_rss_kib=0, peak_queue=0, peak_temp_bytes=0, peak_media_files=0)
    samples = []
    end_sample = threading.Event()

    def monitor():
        nonlocal first_frame_file
        while not end_sample.is_set():
            now = time.monotonic()
            with pipe.lock:
                children = list(pipe.children)
            sampled['child_rss_kib'] = max(
                sampled['child_rss_kib'], sum(rss_kib(child.pid) for child in children)
            )
            files = list(folder.iterdir())
            temp = 0
            for path in files:
                with contextlib.suppress(FileNotFoundError):
                    temp += path.stat().st_size
            sampled['peak_temp_bytes'] = max(sampled['peak_temp_bytes'], temp)
            sampled['peak_media_files'] = max(
                sampled['peak_media_files'], sum(x.name.startswith('media-') for x in files)
            )
            sampled['peak_queue'] = max(sampled['peak_queue'], pipe.ready.qsize())
            if first_frame_file is None and any(x.name.startswith('frames-') for x in files):
                first_frame_file = now - t0
            end_sample.wait(.020)

    cpu_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu_self = time.process_time()
    t0 = time.monotonic()
    if confine_disk:
        real_usage = shutil.disk_usage

        def limited(path):
            usage = real_usage(path)
            return usage._replace(free=64 * 1024 * 1024)
        fault = patch.object(r.shutil, 'disk_usage', limited)
    else:
        fault = contextlib.nullcontext()
    with fault:
        pipe.start()
        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        timed_out = False
        try:
            if cancel_after is not None:
                time.sleep(cancel_after)
            if coarse_consumer:
                time.sleep(5)
            while cancel_after is None and (not pipe.done.is_set() or not pipe.ready.empty()):
                if time.monotonic() - t0 > 80:
                    timed_out = True
                    break
                try:
                    item = pipe.ready.get(timeout=.10)
                except queue.Empty:
                    continue
                when = time.monotonic() - t0
                if desktop_first is None:
                    desktop_first = when
                sample = {key: item[key] for key in ('duration', 'height', 'audio', 'offset', 'w', 'h', 'sw', 'sh', 'step')}
                sample.update(
                    frame_count=len(item['index']), cache_bytes=item['cache'].stat().st_size,
                    media_bytes=item['media'].stat().st_size, ready_s=when,
                )
                if inspect_packets:
                    sample['last_video_timestamp_s'] = packet_span(item['media'], 'v:0')
                    sample['last_audio_timestamp_s'] = packet_span(item['media'], 'a:0')
                samples.append(sample)
                if startup is None and (sum(x['duration'] for x in samples) >= r.START or len(samples) >= 3):
                    startup = when
                item['media'].unlink()
                item['cache'].unlink()
            if startup is None and samples and pipe.done.is_set():
                startup = time.monotonic() - t0
            err = pipe.error
            wall = time.monotonic() - t0
        finally:
            close_start = time.monotonic()
            pipe.close()
            close_seconds = time.monotonic() - close_start
            end_sample.set()
            watcher.join(3)
    cpu_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    (folder.parent.parent / f'{name}.ffmpeg.log').write_bytes((folder / 'pipeline.log').read_bytes())
    return dict(
        name=name, input=str(source).replace(str(folder.parent.parent), '<run>'), expected_duration_s=expected,
        measured_duration_s=sum(x['duration'] for x in samples), fps=fps, columns=cols,
        rows=rows, cancellation_seconds=cancel_after, first_cache_file_s=first_frame_file,
        first_indexed_segment_s=desktop_first, startup_ready_s=startup,
        wall_s=wall, close_s=close_seconds, python_cpu_s=time.process_time()-cpu_self,
        child_cpu_s=cpu_after.ru_utime-cpu_before.ru_utime+cpu_after.ru_stime-cpu_before.ru_stime,
        segments=len(samples), frames=sum(x['frame_count'] for x in samples),
        cache_bytes=sum(x['cache_bytes'] for x in samples), error=err, downloader_exit=pipe.download.returncode,
        timed_out=timed_out, live_registered_children=sum(c.poll() is None for c in pipe.children),
        live_worker_threads=sum(x.is_alive() for x in (pipe.worker,pipe.monitor)),
        **sampled, segment_results=samples,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('payload', type=Path)
    ap.add_argument('evidence', type=Path)
    ap.add_argument('--profile-only', action='store_true')
    ap.add_argument('--separate-only', action='store_true')
    args = ap.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.payload.resolve()))
    import prerender_v59 as r

    results = []
    with tempfile.TemporaryDirectory(dir=args.evidence) as tmp:
        root = Path(tmp)
        fixture = root / 'fixtures'
        fixture.mkdir()
        jobs = root / 'jobs'
        jobs.mkdir()
        run = functools.partial(audit, r, args.payload.resolve() / 'prerender-v57', jobs)

        def record(result, expected_behavior, judge):
            result['expected_behavior'] = expected_behavior
            result['status'] = 'PASS' if judge(result) else 'FAIL'
            results.append(result)
            print(json.dumps({k: v for k, v in result.items() if k != 'segment_results'}), flush=True)
            (args.evidence / 'pipeline.json').write_text(json.dumps(results, indent=2) + '\n')

        if not args.profile_only:
            video = sample(fixture, 'video.mp4', 24, 24, 'libx264', 48)
            audio = ffmpeg(fixture / 'audio.m4a', '-f', 'lavfi', '-i',
                           'sine=frequency=440:duration=24', '-c:a', 'aac')
            for name, fault in [('separate_audio_video_healthy', 'healthy'),
                                ('separate_audio_video_cut', 'cut')]:
                with serve(video, fault) as srv:
                    result = run(name, f'http://127.0.0.1:{srv.server_port}/fixture.mp4',
                                 expected=24, separate_audio=audio, inspect_packets=True)
                    result.update(http_bytes=srv.http_bytes, http_requests=srv.requests)
                video_time = sum(x['last_video_timestamp_s'] or 0 for x in result['segment_results'])
                result['total_video_packet_end_s'] = video_time
                if fault == 'cut':
                    record(result, 'Transfer fails when video truncates while audio completes', lambda x: bool(x['error']))
                else:
                    record(result, 'Audio and video streams complete', lambda x: not x['error'] and video_time >= 23.8)

        if not args.separate_only:
            run_standard(r, args, root, fixture, run, record)
        for log in root.glob('*.ffmpeg.log'):
            shutil.copyfile(log, args.evidence / log.name)
    columns = sorted({key for row in results for key in row if key != 'segment_results'})
    with (args.evidence / 'pipeline.csv').open('w', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(results)
    return 0


def run_standard(r, args, root, fixture, run, record):
    h264 = sample(fixture, 'h264.mp4', 24, 30, 'libx264', 60, audio=24, width=1280, height=720)
    basic_pass = lambda x: not x['error'] and not x['timed_out'] and x['segments'] > 0 and x['measured_duration_s'] >= x['expected_duration_s'] - .2
    record(run('h264_aac_30_to_24', h264, expected=24, inspect_packets=not args.profile_only),
           '24 seconds prepared as at least four segments at 24 FPS', basic_pass)
    if not args.profile_only:
        gop = sample(fixture, 'long-gop.mp4', 18, 24, 'libx264', 999)
        vfr = sample(fixture, 'vfr.mp4', 13, 30, 'libx264', 51, vfr=True)
        vp9 = sample(fixture, 'vp9.webm', 13, 24, 'libvpx-vp9', 48, audio=13)
        short_audio = sample(fixture, 'short-audio.mp4', 13, 24, 'libx264', 48, audio=2)
        short = sample(fixture, 'short.mp4', 1.5, 15, 'libx264', 30)
        malformed = fixture / 'malformed.mp4'
        malformed.write_bytes(b'ordinary non-video text\n')
        for name, path, duration, rate in [
            ('very_short_no_audio_15_to_24', short, 1.5, 24),
            ('vfr_no_audio_to_20', vfr, 13, 20),
            ('vp9_opus_24_to_30', vp9, 13, 30),
            ('short_audio_with_full_video', short_audio, 13, 24),
            ('long_gop_no_audio', gop, 18, 24),
        ]:
            record(run(name, path, expected=duration, fps=rate, inspect_packets=True),
                   'All video time is preserved and representable in prepared segments', basic_pass)
        for name, fault, url_path, should_finish in [
            ('http_variable', 'variable', '/fixture.mp4', True),
            ('http_disconnect_expected_duration', 'cut', '/fixture.mp4', False),
            ('http_disconnect_without_duration', 'cut', '/fixture.mp4', False),
            ('http_expired_410', 'expired', '/fixture.mp4', False),
            ('http_invalid_404', 'healthy', '/bad.mp4', False),
        ]:
            with serve(h264, fault) as srv:
                result = run(name, f'http://127.0.0.1:{srv.server_port}{url_path}',
                             expected=None if name.endswith('without_duration') else 24)
                result.update(http_bytes=srv.http_bytes, http_requests=srv.requests)
            record(result, 'Complete duration' if should_finish else 'Failure is surfaced after incomplete transfer',
                   basic_pass if should_finish else lambda x: bool(x['error']))
        record(run('not_media', malformed, expected=1), 'Non-media input rejected',
               lambda x: bool(x['error']) and x['segments'] == 0)
        record(run('low_storage', h264, expected=24, confine_disk=True),
               'Low space is surfaced and preparation stops', lambda x: bool(x['error']) and x['segments'] == 0)
        record(run('slow_consumer', h264, expected=24, coarse_consumer=True, cols=240, rows=72),
               'Ready queue stays bounded at three entries and preparation completes',
               lambda x: basic_pass(x) and 0 < x['peak_queue'] <= 3)
        for i, delay in enumerate((.02, .22, .60, 1.15)):
            record(run(f'cancel_{i}', h264, expected=24, cancel_after=delay),
                   'All registered children and worker threads stop',
                   lambda x: not x['live_registered_children'] and not x['live_worker_threads'])



if __name__ == '__main__':
    raise SystemExit(main())
