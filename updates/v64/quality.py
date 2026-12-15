"""V6.4 quality recovery and versioning; keep the V6.3 benchmark as a baseline."""
from pathlib import Path
import sys
root=Path(sys.argv[1]);p=root/'prerender_v59.py';s=p.read_text()
def rep(a,b):
    global s
    if s.count(a)!=1:raise ValueError('Unexpected source: '+a[:110])
    s=s.replace(a,b,1)
# New adaptive file; keep old V6.3 tuning for rollback, but don't inherit
# quality reductions caused by clock starvation.
s=s.replace('adaptive-hd-v63.json','adaptive-hd-v64.json')
rep("    if all(busy<.25 for fps,busy in recent):","    if all(fps>=22 and busy<.53 for fps,busy in recent):")
rep("    cap=int(d['columns']) if d else 144\n    try:return max(min(80,cap),min(cap,int(json.loads((app/'adaptive-hd-v64.json').read_text())['columns'])))\n    except (OSError,ValueError,TypeError,KeyError):return cap",'''    base=int(d['columns']) if d else 144
    try:return max(min(80,base),min(320,int(json.loads((app/'adaptive-hd-v64.json').read_text())['columns'])))
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        # One modest upward probe on a measured profile with ample headroom.
        if d and d['stable'] and d['load']<=.20 and d['prep_fps']>=2*d['fps']:
            return min(320,base+16)
        return base''')
rep("    d=benchmark_profile(app);cap=int(d['columns']) if d else 144\n    target=min(cap,next_columns(cols,observations))",'''    d=benchmark_profile(app);base=int(d['columns']) if d else 144
    target=next_columns(cols,observations)
    # Never extend the probe without three healthy segments and a real
    # completed-frame rate near target. Back off immediately under pressure.
    if target>cols and (len(observations)<3 or not all(f>=22 and b<.25 for f,b in observations[-3:])):
        target=cols
    if target<cols and cols>base:target=min(base,target)
    target=min(320,target)''')
rep("f\"Calibrated font target: {d['columns']} columns | current target: {profile_columns(app)}\\n\"","f\"Calibrated baseline: {d['columns']} columns | adaptive detail target: {profile_columns(app)}\\n\"")
# Separate clock cadence from terminal-write pressure in --stats.
rep("lastpos=-1.;advance=start;observed=start","lastpos=-1.;advance=start;observed=start;clock_updates=0;max_clock_gap=0.")
rep("                    if pos!=lastpos:lastpos=pos;advance=observed=now",
    """                    if pos!=lastpos:
                        if lastpos>=0 and not paused:max_clock_gap=max(max_clock_gap,now-observed)
                        clock_updates+=1;lastpos=pos;advance=observed=now""")
rep("| incomplete={failed} | bytes={bytes_written}\\n\")","| incomplete={failed} | bytes={bytes_written} | clock_updates={clock_updates} | clock_gap_ms={max_clock_gap*1000:.0f}\\n\")")
# Calibration self-test expects short, healthy observations not to exceed the
# baseline. New dedicated tests cover exploratory growth after three segments.
compile(s,str(p),'exec');p.write_text(s)
p=root/'app.py';s=p.read_text().replace("VERSION='6.3'","VERSION='6.4'").replace('YouTube V6.3 Terminal Cinema','YouTube V6.4 Terminal Cinema').replace('Terminal Cinema 6.3 | Local diagnostics','Terminal Cinema 6.4 | Local diagnostics')
compile(s,str(p),'exec');p.write_text(s)
p=root/'verify_v6.py';s=p.read_text().replace('6.3','6.4');compile(s,str(p),'exec');p.write_text(s)
print('V6.4 bounded detail recovery and version metadata applied.')
