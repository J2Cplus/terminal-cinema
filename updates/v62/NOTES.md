# Version 6.2 Prerelease Test

Opt-in rendering test based on V6.0.2 Recovery Test (original V6.0 renderer), not the regressed 6.0.1 renderer.

- Lossless two-frame deltas reduce full viewport rewrites when exactly one frame is skipped. High-motion scenes retain full-frame recovery.
- Smaller relative cursor commands for sparse changes.
- Synchronized output (DEC private mode 2026) only when the terminal explicitly reports support. Older or incompatible terminals use ordinary presentation; any failed synchronized frame releases the batch and falls back.
- Original V6.0 frame-writing timeout, scaling, calibration, adaptive detail logic, audio and rolling buffer retained.
- New diagnostics: completed full/delta/bridge draws, incomplete writes, bytes written and presentation capability.
- Offline `YouTube --visual-test` plays generated 1080p motion and color patterns with audio; no internet needed.

## Installation

Download and review the installer for this specific prerelease, then run it in Termux. Stable users are not automatically switched to this build.

If synchronized output causes issues, use `TERMINAL_CINEMA_SYNC=off YouTube` or `TERMINAL_CINEMA_SYNC=off YouTube --visual-test`. No separate playback-quality mode is introduced.

## Validation

FRAME-TESTS.txt records the independent ANSI cell interpreter's pixel-exact comparison with the baseline encoder, simulated skipped-frame output-volume comparison and Linux encode-time ratio. The usual offline HD pipeline and installer checks also run. These tests verify frame integrity and protocol handling, not physical Android/ChromeOS screen refresh or camera-recorded tearing. A real-device visual test is still necessary. No claim of guaranteed tear-free playback on unsupported terminal emulators.

The original mixed-motion benchmark recorded 16.4% fewer terminal output bytes when skipping alternate frames. This release requires at least 10% savings on that test and retains all pixel-exact assertions. This is not an FPS or physical tearing measurement.
