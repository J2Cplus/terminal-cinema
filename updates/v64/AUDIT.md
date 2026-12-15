# V6.4 independent audit guide

Baseline: published V6.3 source SHA-256 `da2663a24da46046b073d3918315a327eb41a6f08f2a8cf82c80a64fad317ae4`. V6.4 is opt-in. The native encoder, updater and buffer input config remain byte-identical.

## Symptoms and evidence

Reported device: 92x52 samples, 24 FPS target, 12.8–17.4 completed FPS, 3–6% writer load, no incomplete writes, compatibility presentation. The baseline's 100 ms audio interpolation cap can reproduce 12 FPS with 250 ms notification intervals. The first candidate produced 24 FPS in that synthetic test but failed real mpv IPC on socket shutdown. The revised candidate handles expected process EOF separately from unexpected live socket loss.

## Review targets

- `updates/v64/clock.py`: clock sampling, finite values, monotonic frame index, pause/resume, bounded extrapolation (350 ms), request pacing and process shutdown race.
- `updates/v64/quality.py`: bounded +16-column detail probes, state separation, adaptation conditioned on writer pressure, observed frame rate and multiple healthy segments, backoff and profile persistence; check quantized terminal geometry and whether recovery happens reliably on actual zoom sizes.
- `updates/v64/test_clock.py`, `test_quality.py`, `build.sh`: test assertions, packaging and release gates. Inspect exact `RENDERER.diff` against verified V6.3 source.
- `tests/v62/audio_queue.py` and stress harness: real Linux mpv null audio and pseudo-terminal tests; not physical display or Android audio output.
- Check A/V drift after a genuinely stalled audio clock, rapid pause/resume, segment transitions, and audio IPC errors. The extrapolation cap trades smoother motion for possible bounded visual lead. No seeking regression is claimed because seeking is not implemented by this playback path.
- Check that automatic detail probes don't overrun terminal capacity and the existing V6.3 calibration cap is treated as a baseline rather than a guaranteed stable maximum.
- Verify latest public release remains V6.3; V6.4 is not auto-installed by the stable updater.

The independent audit should not treat a green CI run as proof of real device smoothness. Synchronized output is unavailable on the reported device, and terminal write success does not prove atomic physical presentation. No physical tearing or audio-latency measurements are available. The separate V6.3.1 startup retry candidate is not included; V6.3 transfer detection remains intact.
