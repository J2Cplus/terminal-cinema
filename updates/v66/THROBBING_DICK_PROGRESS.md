# Throbbing Dick Progress Bar

This patch turns the loading / ad-break progress bar into a throbbing dick that grows with the percentage and pulses.

## What it looks like

```
8=====D          (grows with %)
8====~D          (throbbing alternate frame)
```

At 0% → short  
At 50% → medium shaft  
At 100% → full length  
While estimating → keeps pulsing even without exact %

## How to apply

In `updates/v66/src/app.py`:

### 1. Add this function just above `def ad_lines`:

```python
def throbbing_dick(pct, elapsed, w):
    """Progress bar shaped like a throbbing dick that grows with percentage."""
    max_shaft = max(1, w - 5)
    shaft_len = max(1, int(max_shaft * max(0, min(100, pct)) / 100))
    throb = int(elapsed * 3.5) % 2
    if throb:
        bar = '8' + '=' * shaft_len + 'D'
    else:
        bar = '8' + '=' * max(1, shaft_len - 1) + '~D'
    if len(bar) < w:
        bar = bar + ' ' * (w - len(bar))
    return bar[:w]
```

### 2. Replace the progress-bar block inside `ad_lines`

Find this block:

```python
        if progress is not None:
            pct,eta,speed,rate=progress
            filled=max(0,min(w,int(w*pct/100)))
            detail=f'{pct:5.1f}% prepared  ·  ETA {eta_label(eta)}'
            if speed>0:detail+=f'  ·  {speed:.2f}x real time'
            if rate>0:detail+=f'  ·  {rate/1048576:.2f} MiB/s output'
            footer.extend([(detail,green),('━'*filled+'─'*(w-filled),green)])
            if remaining is not None:footer.append((f'Ad break: {remaining}s minimum remaining',MUTED))
        elif remaining is None:
            span=min(7,w);n=(elapsed*3)%max(1,w-span+1)
            footer.extend([('Estimating preparation time…',green),('─'*n+'━'*span+'─'*(w-n-span),green)])
        else:
            filled=max(0,min(w,int(w*(60-remaining)/60)))
            footer.extend([(f'Intermission · {remaining:02d}s remaining' if remaining else 'Ad complete · finishing preparation…',green),('━'*filled+'─'*(w-filled),green)])
```

Replace it with:

```python
        if progress is not None:
            pct,eta,speed,rate=progress
            detail=f'{pct:5.1f}% loaded  ·  shaft lengthening  ·  ETA {eta_label(eta)}'
            if speed>0:detail+=f'  ·  {speed:.2f}x real time'
            if rate>0:detail+=f'  ·  {rate/1048576:.2f} MiB/s output'
            footer.extend([(detail,green),(throbbing_dick(pct, elapsed, w),green)])
            if remaining is not None:footer.append((f'Ad break: {remaining}s minimum remaining — keep stroking',MUTED))
        elif remaining is None:
            footer.extend([('Estimating how long this load will take…',green),(throbbing_dick(15 + (elapsed*7)%40, elapsed, w),green)])
        else:
            pct = max(0, min(100, (60-remaining)/60*100)) if remaining else 100
            label = f'Intermission · {remaining:02d}s remaining' if remaining else 'Ad complete · finishing the load…'
            footer.extend([(label,green),(throbbing_dick(pct, elapsed, w),green)])
```

That's it. The loading bar will now be a throbbing dick during every ad break / preparation screen.
