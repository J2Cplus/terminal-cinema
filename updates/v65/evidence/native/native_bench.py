#!/usr/bin/env python3
"""Validate a byte-preserving native formatting experiment."""
import argparse
import csv
import hashlib
from pathlib import Path
import random
import re
import resource
import subprocess
import tempfile
import time

import numpy as np


def samples(w, h, frames, scene):
    rng = np.random.default_rng(1027)
    y, x = np.ogrid[:h, :w]
    for i in range(frames):
        if scene == "noise":
            yield rng.integers(0, 256, (h, w, 3), np.uint8).tobytes()
            continue
        moving = ((x + i * 2) % w < w // 4) & ((y + i) % h < h // 2)
        red = (x * 7 + y * 3 + (i * 3 if scene == "gradient" else 0)) % 256
        green = np.where(moving, (y * 8 + x * 4) % 256, (x+y) % 128)
        blue = (x * 3 + y * 12) % 256
        yield np.stack((red, green, blue), axis=-1).astype(np.uint8).tobytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("experiment", type=Path)
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    version = {"original": args.original, "experiment": args.experiment}
    rows = []
    with tempfile.TemporaryDirectory(prefix="native-compare-") as d:
        d = Path(d)
        for sanitized in (False, True):
            executables = {}
            for name, src in version.items():
                out = d/f"{name}-{sanitized}"
                flags = ["-g", "-O1", "-fsanitize=address,undefined",
                         "-fno-omit-frame-pointer", "-fno-sanitize-recover=all", "-no-pie"] if sanitized else ["-O3"]
                cmd = ["cc", "-std=c11", *flags, str(src.resolve()), "-lz", "-o", str(out)]
                print(subprocess.list2cmdline(cmd), flush=True)
                subprocess.run(cmd, check=True)
                executables[name] = out
            cases = [(2, 2, 12, "gradient", 1), (512, 512, 6, "noise", 64),
                     (80, 44, 12, "motion", 4), (320, 180, 12, "noise", 4)] if sanitized else [
                (112, 62, 110, "gradient", 4), (192, 108, 110, "motion", 4),
                (320, 180, 110, "motion", 4), (320, 180, 80, "noise", 4)]
            for w, h, frames, scene, step in cases:
                raw = d/"input-rgb"
                with raw.open("wb") as output:
                    for data in samples(w, h, frames, scene):
                        output.write(data)
                digests = set()
                for run in range(1 if sanitized else 5):
                    order = list(version)
                    random.Random(run).shuffle(order)
                    for name in order:
                        out = d/"output-frames"
                        args_run = [str(executables[name]), str(w), str(h), "9", "4", str(step), str(out)]
                        before = resource.getrusage(resource.RUSAGE_CHILDREN)
                        start = time.perf_counter()
                        with raw.open("rb") as input_file:
                            proc = subprocess.run(args_run, stdin=input_file, capture_output=True)
                        duration = time.perf_counter() - start
                        after = resource.getrusage(resource.RUSAGE_CHILDREN)
                        cpu = after.ru_utime+after.ru_stime-before.ru_utime-before.ru_stime
                        lines = proc.stderr.decode(errors="replace")
                        if proc.returncode or lines:
                            print(name, "sanitized", sanitized, "exit", proc.returncode, lines, flush=True)
                            raise RuntimeError("Encoder failed")
                        digest = hashlib.file_digest(out.open("rb"), "sha256").hexdigest()
                        digests.add(digest)
                        rows.append(dict(mode="sanitized" if sanitized else "optimized",
                                         run=run, version=name, width=w, height=h, frames=frames,
                                         scene=scene, step=step, wall_s=round(duration, 6),
                                         cpu_s=round(cpu, 6), cpu_fps=round(frames/cpu,2),
                                         bytes=out.stat().st_size, sha256=digest, status="pass"))
                assert len(digests) == 1, (w, h, scene, digests)
                print(f"{'Sanitizer' if sanitized else 'Benchmark'} {w}x{h}, {scene}, identical {next(iter(digests))}", flush=True)
    with (args.out/"native.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, rows[0])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
