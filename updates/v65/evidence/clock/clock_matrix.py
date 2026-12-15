"""Exercise the exact playback loop with virtual scheduler time and a frame-record sink."""
import argparse
import csv
import importlib.util
import json
import math
from pathlib import Path
import random
import re
import struct
import tempfile
from types import SimpleNamespace
import zlib


def load(path):
    spec = importlib.util.spec_from_file_location(path.parent.name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(path, frame_count):
    with path.open("wb") as stream:
        for i in range(frame_count):
            record = zlib.compress(f"frame={i};".encode())
            for _ in range(3):
                stream.write(struct.pack("<I", len(record)))
                stream.write(record)


def quantile(values, p):
    if not values:
        return float("nan")
    items = sorted(values)
    return items[math.ceil(len(items) * p) - 1]


class Timer:
    def __init__(self):
        self.now = 10.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Audio:
    def __init__(self, timer, scenario, cadence, duration):
        self.timer = timer
        self.scenario = scenario
        self.cadence = cadence
        self.duration = duration
        self.proc = SimpleNamespace(poll=self.returncode)
        self.started = None
        self.paused_since = None
        self.pause_total = 0.0
        self.events = [(0.0, 0.0)]
        self.event_i = 0
        self.value = 0.0
        self.closed = False
        generator = random.Random(9835)
        if scenario == "no_sample":
            self.events[0] = (0.0, None)
        else:
            for i in range(1, math.ceil(duration/cadence) + 1):
                stamp = i * cadence
                when = stamp
                value = stamp
                if scenario == "stalled" and 2.0 <= stamp <= 3.2:
                    value = 2.0
                if scenario == "stalled" and stamp > 3.2:
                    value = stamp - 1.2
                if scenario == "jitter":
                    when += generator.uniform(0, cadence * 1.15)
                if scenario == "missing" and 1.5 <= stamp < 2.8:
                    continue
                if scenario == "burst":
                    when = math.ceil(when / .4) * .4
                if scenario == "repeated":
                    value = math.floor(value * 5) / 5
                if scenario == "out_of_order" and i % 3 == 1:
                    when += cadence * 1.6
                if scenario == "backward" and stamp >= 2:
                    value = stamp - 1.0
                if scenario == "jitter_backward" and i % 3 == 1:
                    value = max(0.0, stamp - .025)
                if scenario == "delayed_reply":
                    when += .16
                if scenario == "delayed_initial" and stamp < .6:
                    continue
                self.events.append((when, value))
        self.events.sort()
        if scenario in {"delayed_initial", "no_sample"}:
            self.value = None
            if scenario == "delayed_initial":
                self.events.pop(0)

    def wall_elapsed(self):
        return 0.0 if self.started is None else self.timer.now - self.started

    def elapsed(self):
        paused = 0 if self.paused_since is None else self.timer.now-self.paused_since
        return self.wall_elapsed()-self.pause_total-paused

    def truth(self):
        now = self.elapsed()
        if self.scenario == "stalled":
            if 2 <= now <= 3.2:
                return 2.0
            if now > 3.2:
                return now - 1.2
        if self.scenario == "backward" and now >= 2:
            return now - 1
        return now

    def send(self, *args):
        if args == ("set_property", "pause", False):
            if self.started is None:
                self.started = self.timer.now
            elif self.paused_since is not None:
                self.pause_total += self.timer.now-self.paused_since
                self.paused_since = None
        if args == ("set_property", "pause", True):
            self.paused_since = self.timer.now

    def returncode(self):
        if self.scenario == "crash" and self.elapsed() >= 2:
            return 17
        return 0 if self.elapsed() >= self.duration else None

    def poll(self):
        now = self.elapsed()
        if self.scenario == "eof" and now >= 2:
            raise ValueError("Audio IPC ended before mpv exited")
        while self.event_i < len(self.events) and self.events[self.event_i][0] <= now:
            self.value = self.events[self.event_i][1]
            self.event_i += 1
        return self.value

    def close(self):
        self.closed = True


def run(version, module, tmp, fps, scenario, cadence, duration=8.0):
    timer = Timer()
    module.time = timer
    audio = Audio(timer, scenario, cadence, duration)
    module.ready_audio = lambda *a: audio
    trace = []
    start = timer.now

    def draw(_fd, data, timeout=.35):
        match = re.search(rb"frame=(\d+);", data)
        if match:
            frame = int(match.group(1))
            trace.append((frame, timer.now-start, audio.truth(), int(audio.paused_since is not None)))
        return True

    module.draw = draw
    keys = iter(((2.0, ' '), (3.0, ' ')) if scenario == "pause" else ())
    pending = next(keys, None)

    def event_key(_):
        nonlocal pending
        if pending is not None and audio.wall_elapsed() >= pending[0]:
            key = pending[1]
            pending = next(keys, None)
            return key

    cache = tmp / f"{fps}.bin"
    if not cache.is_file():
        fixture(cache, int(duration*fps))
    item = dict(index=module.index_frames(cache), cache=cache, duration=duration, height=1080,
                audio=True, offset=0.0, w=92, h=52, sw=92, sh=52, step=4, media=tmp/'media.mkv')
    pipe = SimpleNamespace(fps=fps, cols=94, rows=28, sync=False, tune=lambda *args: None)
    stats = tmp/'stats.txt'
    stats.unlink(missing_ok=True)
    rc = None
    error = ""
    try:
        rc = module.playback({"size": lambda: (94, 28), "event_key": event_key},
                             pipe, item, 0, [100, False], stats)
    except ValueError as exc:
        error = str(exc)
    assert audio.closed
    intervals = [(b[1]-a[1])*1000 for a,b in zip(trace, trace[1:])]
    phase = [(frame/fps-truth)*1000 for frame, _, truth, _ in trace]
    live = [entry for entry in trace if not entry[3]]
    changes = [b[0]-a[0] for a,b in zip(trace, trace[1:])]
    summary = dict(version=version, scenario=scenario, cadence_ms=round(cadence*1000), target=fps,
                   rc=rc, error=error, writes=len(trace), unique_frames=len({row[0] for row in trace}),
                   rewinds=sum(d<0 for d in changes), skipped_ids=sum(max(0, d-1) for d in changes),
                   repeats=len(trace)-len({row[0] for row in trace}),
                   deadline_interval_misses=sum(delta > 1000/fps+6.001 for delta in intervals),
                   interval_p50_ms=quantile(intervals,.5), interval_p90_ms=quantile(intervals,.9),
                   interval_p95_ms=quantile(intervals,.95), interval_p99_ms=quantile(intervals,.99),
                   interval_max_ms=max(intervals,default=0),
                   interval_jitter_ms=(sum((delta - 1000/fps)**2 for delta in intervals)/max(1,len(intervals)))**.5,
                   lead_max_ms=max(phase,default=0), lag_max_ms=-min(phase,default=0),
                   abs_phase_p95_ms=quantile([abs(p) for p in phase],.95),
                   live_writes=len(live), phase_last_ms=phase[-1], virtual_runtime_s=timer.now-start,
                   production_stats=stats.read_text().strip())
    return summary, [dict(version=version, scenario=scenario, cadence_ms=summary["cadence_ms"],
                          target=fps, frame=frame, wall_s=wall, audio_truth_s=truth, paused=paused)
                     for frame,wall,truth,paused in trace]


def csv_write(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path, help="Directories with prerender_v59.py")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    out, traces = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for source in args.sources:
            module = load(source/'prerender_v59.py')
            tests = [("fixed", ms/1000) for ms in (10,25,50,100,150,250,350,500,1000)]
            for fps in (12,15,20,24,30):
                cases = tests if fps != 24 else tests + [
                    (name, .1) for name in ("jitter","missing","burst","out_of_order","repeated",
                                           "backward","jitter_backward","delayed_reply","pause","stalled",
                                           "crash","eof","delayed_initial","no_sample")]
                for scenario, cadence in cases:
                    summary, trace = run(source.name, module, Path(tmp), fps, scenario, cadence)
                    out.append(summary)
                    traces.extend(trace)
    csv_write(args.out/'clock-matrix.csv', out)
    csv_write(args.out/'clock-frame-trace.csv', traces)
    for row in out:
        if row["target"] == 24:
            print(json.dumps(row))


if __name__ == "__main__":
    main()
