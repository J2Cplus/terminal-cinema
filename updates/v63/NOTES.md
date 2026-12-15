# Version 6.3 Reliability Test

A data-driven prerelease based on the archived V6.2 audit. Stable releases remain unchanged.

- Progressive frame writes: a frame may finish within a bounded 1.25-second deadline while the terminal is making progress, with a 350-ms idle limit. This avoids repeatedly throwing away large frames at a fixed 350-ms deadline. Three consecutive failures stop playback rather than looping indefinitely.
- Honest completed-frame counting: a failed initial frame is no longer credited.
- Two-scene device calibration: HD decode plus a deliberately demanding moving texture. One new calibration runs on first interactive launch, preserving old V6.2 calibration files for rollback. Highest measured stable spatial detail remains the preference; severe bandwidth constraints may require lower resolution or FPS.
- Faster response to sustained overload, conservative recovery of quality, and emergency spatial sampling reduction for severe pressure. The 1080p source, Lanczos filtering, native color encoder, synchronized-output detection, local rolling buffer and audio path remain.
- Known-duration transfer validation: premature EOF is explicitly reported rather than mistaken for a complete video. Reopening retries the video; seamless in-place retry is not implemented.
- Tighter media-download high-water mark and temporary cache safety budget. These are monitored soft limits, not instantaneous hard caps.
- Regression gates reproduce the previous all-failure case, zero-frame accounting, multi-scene calibration, random frame loss, saturated buffering, actual mpv IPC on Linux, controlled network truncation, low storage, and standalone installation. Reports are attached to the release.

Install manually from the test release. `YouTube --benchmark-status` reports the new saved profile; `YouTube --visual-test` uses offline HD test content. Real Android/ChromeOS physical presentation and audio output require device testing. An overloaded terminal cannot be guaranteed to sustain high resolution and FPS simultaneously.
