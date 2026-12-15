#!/usr/bin/env python3
"""Experiment with matching-content cache compression trade-offs."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import resource
import struct
import subprocess
import tempfile
import time
import zlib


def decode_records(p):
    digest = hashlib.sha256()
    count = 0
    with p.open('rb') as f:
        while header := f.read(4):
            compressed_size, = struct.unpack('<I', header)
            payload = zlib.decompress(f.read(compressed_size)) if compressed_size else b''
            digest.update(struct.pack('<I', len(payload)))
            digest.update(payload)
            count += 1
    return digest.hexdigest(), count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('encoder', type=Path)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    source = args.encoder.read_text()
    assert source.count('p,n,1)') == 1
    rows = []
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        binary = {}
        for level in [0, 1, 3]:
            program = root / f'encoder-{level}.c'
            program.write_text(source.replace('p,n,1)', f'p,n,{level})'))
            binary[level] = root / f'encoder-{level}'
            subprocess.run(['gcc', '-O3', '-std=c11', str(program), '-lz', '-o', str(binary[level])], check=True)
        for w, h in [(144, 80), (320, 180)]:
            input_file = root / 'rgb.raw'
            output_file = root / 'frames.bin'
            subprocess.run(
                ['ffmpeg', '-nostdin', '-y', '-v', 'error', '-threads', '2', '-filter_threads', '2',
                 '-f', 'lavfi', '-i', f'testsrc2=size={w}x{h}:rate=24:duration=3',
                 '-pix_fmt', 'rgb24', '-f', 'rawvideo', str(input_file)], check=True,
            )
            orders = [0, 1, 3] * 4
            random.Random(64).shuffle(orders)
            for level in orders:
                with input_file.open('rb') as stdin:
                    elapsed = time.monotonic()
                    before = resource.getrusage(resource.RUSAGE_CHILDREN)
                    subprocess.run([str(binary[level]), str(w), str(h), '1', '1', '4', str(output_file)],
                                   stdin=stdin, check=True)
                    after = resource.getrusage(resource.RUSAGE_CHILDREN)
                    elapsed = time.monotonic() - elapsed
                digest, count = decode_records(output_file)
                assert count == 216
                row = dict(columns=w, rows=h, zlib_level=level, wall_s=elapsed,
                           cpu_s=after.ru_utime+after.ru_stime-before.ru_utime-before.ru_stime,
                           cache_bytes=output_file.stat().st_size, decoded_records=count, ansi_sha256=digest)
                rows.append(row)
                print(json.dumps(row), flush=True)
            assert len({row['ansi_sha256'] for row in rows if row['columns'] == w}) == 1
    args.results.write_text(json.dumps(rows, indent=2) + '\n')


if __name__ == '__main__':
    main()
