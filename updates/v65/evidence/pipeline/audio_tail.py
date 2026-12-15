#!/usr/bin/env python3
"""Play benign mixed-duration audio/video fixtures through real mpv and the release scheduler."""
import argparse
from pathlib import Path
import functools
import json
import os
import queue
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from pipeline_audit import sample


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument('payload', type=Path)
    arg.add_argument('log', type=Path)
    arg.add_argument('--mpv', default='mpv')
    arg.add_argument('--audio-seconds', type=float, default=2)
    args = arg.parse_args()
    payload = args.payload.resolve()
    sys.path.insert(0, str(payload))
    import prerender_v59 as r

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = sample(folder, 'av.mp4', 13, 24, 'libx264', 48, audio=args.audio_seconds)
        pipe = r.Pipeline(folder, payload / 'prerender-v57', ['-i', str(source)],
                          ['-map', '0:v:0', '-map', '0:a:0?'], 96, 36, 24, None, 4, 13)
        real_spawn = pipe.spawn

        def adapted_spawn(argv, **kwargs):
            if argv[0] == 'mpv':
                argv = [args.mpv, *('--ao=null' if a == '--ao=opensles' else a for a in argv[1:])]
            return real_spawn(argv, **kwargs)

        pipe.spawn = adapted_spawn
        output = os.open(os.devnull, os.O_WRONLY)
        records = []
        pipe.start()
        try:
            while not pipe.done.is_set() or not pipe.ready.empty():
                try:
                    item = pipe.ready.get(timeout=.1)
                except queue.Empty:
                    continue
                frames = []
                select = r.select_record

                @functools.wraps(select)
                def log_offer(index, i, last, valid):
                    frames.append(i)
                    return select(index, i, last, valid)

                start = time.monotonic()
                error = None
                rc = None
                with patch.object(r, 'select_record', log_offer):
                    try:
                        rc = r.playback({'size': lambda: (pipe.cols, pipe.rows), 'event_key': lambda _: None},
                                        pipe, item, output, [100, False], folder / 'stats')
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                        error = str(exc)
                records.append(dict(segment=item['media'].name, duration_s=item['duration'],
                                    has_audio=item['audio'], last_offered_frame=frames[-1] if frames else 0,
                                    frame_count=len(item['index']), wall_s=time.monotonic() - start,
                                    error=error, rc=rc, actual_offers_after_first=len(frames)))
            evidence = dict(segments=records, transfer_error=pipe.error,
                            playback_stats=(folder / 'stats').read_text(), ffmpeg_and_mpv_log=(folder / 'pipeline.log').read_text())
            print(json.dumps(evidence, indent=2))
            args.log.write_text(json.dumps(evidence, indent=2) + '\n')
        finally:
            os.close(output)
            pipe.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
