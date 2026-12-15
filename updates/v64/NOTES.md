# Version 6.4 Prerelease Test

A targeted response to real-device reports of poor image detail and low FPS despite fast completed terminal writes.

- Request mpv clock updates at 100 ms intervals, interpolate bounded gaps up to 350 ms, and prevent backward frame selection due to clock jitter.
- Handle the socket-close/process-exit race and reject unexpected IPC loss.
- Don't lower spatial detail solely because the audio scheduler misses frames when writer pressure is low.
- Preserve the V6.3 calibration and old adaptive state. A separate V6.4 adaptive state enables a modest initial +16-column detail probe on profiles with substantial measured headroom. Further increases require sustained healthy playback; severe overload backs off.
- Add clock update count and maximum observed gap to playback statistics.
- Unchanged C encoder, 1080p source selection, rolling buffer, V6.3 transfer validation, updater, and compatibility presentation fallback.

Includes source archive, renderer diff, audit guide, test outputs and checksums. This is an opt-in prerelease. Stable auto-updates remain on V6.3. Physical display tearing, Android audio output and actual image quality on the reported Chromebook remain unverified.

After installing, compare `YouTube --benchmark-status` and `YouTube --stats` on the same video. Detail targets are requested font densities, not guaranteed sample dimensions. Actual resolution may still be limited by terminal geometry.
