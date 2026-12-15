# V6.2 measured performance audit

**Subject:** exact public V6.2 prerelease, source archive SHA-256 `4ba0a8553fd6a20bc91dc38204d90d2a9c63f3a5220bb1169f4d2a1dd685fe92`.

This report records synthetic tests on Linux CI using the released C encoder and Python playback implementation. A pseudo-terminal measures writes, not Android GPU composition or physical screen refresh. The results do not certify tear-free playback on a Chromebook.

## Reproducible data

- [72 performance trials and 8 control tests](performance-matrix.json) — [workflow](https://github.com/J2Cplus/terminal-cinema/actions/runs/49606472952).
- [Stress, audio and calibration data](regression-audio-calibration.json) — [stress workflow](https://github.com/J2Cplus/terminal-cinema/actions/runs/49605552840), [audio workflow](https://github.com/J2Cplus/terminal-cinema/actions/runs/49606649793), [calibration workflow](https://github.com/J2Cplus/terminal-cinema/actions/runs/49606918836).
- [Transport and resource data](network-resource.json) — [experiment](https://github.com/J2Cplus/terminal-cinema/actions/runs/49607103366) — separate run.

## Confirmed observations

1. Pixel correctness: 120 source frames, 2,596,800 RGB samples, 324 record comparisons, 569 successful randomized presentations and 24 rejected malformed caches. Original release validation independently checked 48 frames; the mixed-motion skip-one workload reduced output bytes by 16.4% at 1.07x baseline encoding time.
2. The 72-case matrix completed, but this means the harness executed, not that all playback trials were smooth. At 320 columns and a 2 MB/s reader limit, six trials had zero successful nonempty frame writes and six incomplete writes apiece. Reported FPS was 0.5 because the initial failed frame is incorrectly credited. Lower-throughput presentation can get stuck in a full-redraw loop.
3. The existing calibration clip is optimistic. At 2/5/10 MB/s, it selected 144/240/320 columns at 30 FPS. Sparse playback reached 29.9 FPS in each test, but high-motion scrolling and noise reached only 10.1/9.1/10.1 FPS. Busy-time reached approximately 92% under these validation workloads. Actual content complexity must influence the terminal byte budget.
4. Healthy pseudo-terminal playback at 24 FPS delivered the target; an injected terminal stall reduced the reported rate to 20.3 FPS with one incomplete write. The real PTY writer recovered after backpressure. All 8 matrix pause/quit control cases passed.
5. The HD pipeline processed 132.24 seconds across 2 soak trials; 3,566 frames. The ready queue stayed at its capacity of 3 under intentional saturation, yet the media-file throttle briefly allowed 11 files. The saturated run observed approximately 126 MiB of temporary files; this is workload-specific. Four cancellation tests and real mpv IPC handoffs left no live children or workers.
6. Actual mpv IPC using the Linux null audio driver passed pause/resume, mute/volume, simultaneous socket, preloaded handoff and quit tests. First audio startup was about 101 ms. Android OpenSL ES behavior is not measured.

7. Controlled HTTP transport completed 30.068 seconds of media at 5, 0.75 and 1.5 MB/s (the last with an induced 0.8-second stall). Initial buffered startup targets took 2.082, 9.891 and 6.055 seconds respectively. Observed simultaneous native child RSS peaked at 165.27 MiB; this excludes Python and the emulator. A forced disconnect delivered only 11.954 of 30 seconds but the pipeline set no error: premature EOF can masquerade as a successful transfer. Simulated low storage produced an explicit cache-space error and cleaned up all children.

## Prioritized engineering changes

| Priority | Change | Required evidence before release |
| --- | --- | --- |
| P0 | Count only completed frames; expose incomplete frames and real write duration | All-failure case reports zero completed FPS; instrumented counts agree |
| P0 | Prevent repeated full-redraw starvation | At constrained bandwidth, bound recovery time and demonstrate actual completed frames; never treat partial writes as commits |
| P0 | Multi-scene calibration and throughput-aware selection | Validate selected settings on unseen low-, medium- and high-motion clips, not just the calibration fixture |
| P1 | Preserve native pixel accuracy while reducing output bytes | Compare baseline/new frame images using independent ANSI cell interpreter; measure byte savings by scene |
| P0 | Detect premature end of known-duration transfers and retry or surface an explicit failure | Controlled HTTP truncation is never silently accepted as a full video |
| P1 | Tighten rolling-cache and downloader budgets | Producer cannot grow past documented queue/storage limits under fast download and slow consumer |
| P1 | Improve runtime adaptation with hysteresis and bandwidth headroom | Long, changing-complexity runs; measure pacing, incomplete writes, recovery, cache use and stability |
| P2 | Measure end-to-end performance on an actual supported Android/ChromeOS terminal | Physical presentation and audio tests; separate source resolution, sampling density, writes and display refresh |

No playback or installer changes are made by the measurement commits. V6.0 remains the stable release and V6.2 remains opt-in. The next renderer revision should be gated on comparison with these exact baseline workloads rather than a single synthetic clip.
