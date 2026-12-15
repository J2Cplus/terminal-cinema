# Version 6.0.1 Test Release

An opt-in quality-of-life and reliability update. Stable Version 6.0 is unchanged.

## Changes
- Shorter terminal-write deadlines to avoid falling far behind the audio clock.
- Optional playback information bar (I), with elapsed time, FPS target, volume and queued segments.
- Volume, mute and information-bar preferences persist locally.
- Keyboard help (?) and :help.
- Paste common YouTube links without an https:// prefix.
- :clear-history clears watch and search history after confirmation, retaining favorites.
- Bounded completed-search cache and retryable thumbnail requests (R).
- Atomic library writes and validation of malformed calibration and updater data.
- Local --doctor command for dependency, storage and calibration checks.
- Retry cooldown after failed update checks.
- Existing 1080p Adaptive HD profile, rolling prerender and flicker fix retained.

## Test installation

Download youtube-update.sh from this specific release, review it, then run it in Termux. Stable automatic updates deliberately skip this prerelease.

```bash
curl -fL https://github.com/J2Cplus/terminal-cinema/releases/download/v6.0.1/youtube-update.sh -o terminal-cinema-test.sh
bash terminal-cinema-test.sh
YouTube
```

Run `YouTube --doctor` and `YouTube --stats` when reporting problems; remove any personal information from logs before sharing.

## Validation and limitations

The release workflow builds from the checksum-pinned V6.0 source archive and runs the native offline media and frame-cache tests, handoff tests, and additional application regression tests. Actual Android/ChromeOS display performance, audio transitions and live media retrieval require device testing. No guaranteed FPS or startup speed.

To return to the stable version, reinstall the V6.0 standalone installer from its release page. User library and calibration files are retained.
