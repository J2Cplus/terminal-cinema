# V6.3 reliability and recovery follow-up

The original [V6.3 build](https://github.com/J2Cplus/terminal-cinema/actions/runs/49608815278) passed its targeted audit regression gates but stopped on an obsolete V6.2 stress assertion that required a failed write during an induced stall.

Verified results:
- At 320 columns and 2 MB/s pseudo-terminal throughput, 4 nonempty writes completed, zero incomplete writes; measured 2.5 FPS (recovery, not smooth playback).
- Entirely failed writes correctly reported 0.0 FPS, and playback stopped after three failures.
- New multi-scene calibration chose 80 columns/30 FPS at 2 MB/s and 144 columns/24 FPS at 5 MB/s. Unseen high-motion scrolling/noise attained 30 and 23.9–24 FPS, respectively, without incomplete writes. These are lower rendering densities than the previous optimistic benchmark; no claim of unchanged visual detail.
- Healthy 24 FPS stress playback remained at 24 FPS. Induced stall recovered at 20.3 FPS with zero incomplete writes, versus one incomplete write in V6.2.

The full build now requires recovery at >=18 FPS and at most one incomplete write for the induced-stall workload rather than requiring a failed write. The original V6.2 test remains unchanged.

## Startup recovery candidate

[Targeted candidate validation](https://github.com/J2Cplus/terminal-cinema/actions/runs/49609449473) passed all four production run-function scenarios with deterministic mocked queues:
- partial prepared segment + transfer failure -> discard partial startup data, refresh source metadata once, play only the successful second attempt;
- second transfer failure -> report failure, no further retry;
- insufficient storage -> report failure immediately, do not retry;
- healthy startup -> one metadata call, normal playback.

All mocked pipelines closed. The candidate additionally restores synchronized terminal mode on exit even after a failed frame disabled synchronized rendering, and kills the downloader process group for safety-budget violations. Those cleanup changes still require full real-process regression validation. This candidate is not published. Neither simulated terminal throughput nor mocked startup behavior proves real Chromebook display performance or live YouTube recovery.
