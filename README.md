# Terminal Cinema

**Terminal Cinema V6.5 series** · A full-color terminal video player for Termux.

[Releases](https://github.com/J2Cplus/terminal-cinema/releases) · [Report a bug](https://github.com/J2Cplus/terminal-cinema/issues/new) · [Build status](https://github.com/J2Cplus/terminal-cinema/actions)

Terminal Cinema brings a keyboard-driven video browser and buffered, pre-rendered video playback to a terminal. It is designed for Android devices and Chromebooks running Termux, without requiring root or developer mode.

> **Public beta:** performance varies by device, video and connection. Terminal Cinema is an independent project, not affiliated with YouTube, Google or the SCP Foundation. Use it only for content you are authorized to access, on networks and devices where its use is permitted.

## Features

- Search videos, open video URLs, and browse channels by handle or URL.
- High-resolution color thumbnails, full-screen previews, favorites, watch history, and recent searches.
- One Adaptive HD playback profile: a 1080p source where available, with a device-calibrated rendering density and frame-rate target of up to 30 FPS.
- A one-time offline benchmark using generated HD footage, actual terminal writes and the native frame encoder. Results are saved locally.
- Rolling local media segments and pre-rendered full/delta terminal frames, rather than waiting for half a video to download.
- Audio-clock playback, next-segment audio preparation and reduced screen flicker at ordinary segment boundaries.
- Twenty local, unpaid community showcase spots in the V6.5.1 source, featuring useful software and public resources. No paid sponsor affiliation or ad tracking.
- Asynchronous terminal output with bounded pending frames, improved clock handling, and stricter video integrity checks.
- Atomic versioned installation and rollback when a previous installation is retained.
- Optional GitHub-based automatic updates with release-asset SHA-256 integrity checks. The proposed security-hardened source requires an independently pinned signing key before installing a newer release.

## Installation

V6.5.1 is the cleaned interface maintenance release. Once the gated publication workflow succeeds, its installer and SHA256SUMS will be available on the [releases page](https://github.com/J2Cplus/terminal-cinema/releases). The pinned V6.5 installation below remains a verified fallback.

### New installation (Termux)

Install Termux from a trusted distribution supported by your device. Open Termux and install curl:

```bash
pkg install curl
```

Download the current stable Version 6.5 installer and verify its published SHA-256 before executing. The [stable release page](https://github.com/J2Cplus/terminal-cinema/releases/tag/v6.5) also contains the tested source and regression evidence.

```bash
curl -fL https://github.com/J2Cplus/terminal-cinema/releases/download/v6.5/youtube-update.sh -o terminal-cinema-v65.sh && \
  printf '%s  %s\n' '5a66654c91ec6f9f409686a3f4a1f538cb079e87f8892d2d1d7124e8ffff1678' terminal-cinema-v65.sh | sha256sum -c - && \
  bash terminal-cinema-v65.sh && YouTube
```

The standalone installer includes the app, native encoder source and updater. It installs missing Termux dependencies and compiles the frame encoder for your device. It preserves existing local library and calibration files when upgrading. A working Termux package repository, available storage and permission to install packages are required. A successful first launch runs the local benchmark once; subsequent launches reuse its results.

### Prerelease policy

V6.4 remains unpublished. V6.5 passed the [full automated integration suite](https://github.com/J2Cplus/terminal-cinema/actions/runs/49631456349), including real mpv IPC with Linux null audio output, and was promoted after positive owner device feedback. Physical display and audio validation across devices and production signing remain outstanding; see the release notes and audit register. V6.3 remains available as a fallback.

### Existing installations

If automatic updates are already configured for this repository:

```bash
YouTube --update
YouTube
```

The Version 6.5 release is a complete installer, so there is no need to apply the older incremental patches individually.

### Optional automatic updates

Only configure an update repository you trust to execute code on your device. The security-hardened updater requires a separately authenticated public key and a signed release manifest. Until a trusted key and signed release are published, install verified releases manually. Previously published installers retain their original behavior. See [the security maintenance guide](SECURITY.md).

```bash
YouTube --update-repo J2Cplus/terminal-cinema
YouTube --updates-on
YouTube --update-status
```

## Controls

| Key | Browser action |
| --- | --- |
| / | Search, open a URL, or enter a channel handle |
| Left / right | Select video |
| Up / down | Change page (or navigate Home) |
| Enter | Open selection |
| T | Full-detail thumbnail |
| S | Toggle favorite |
| C | Browse selected channel |
| H / F | History / favorites |
| O | Adaptive HD settings and diagnostics |
| Q / Esc | Back or exit |

During playback: **Space** pauses/resumes, **M** toggles mute, **9 / 0** adjusts volume, and **Q / Esc** returns to the browser. Seeking across the rolling buffer is not currently supported.

## Diagnostics

```bash
YouTube --benchmark-status
YouTube --stats
YouTube --benchmark
YouTube --restore-font
YouTube --updates-off
```

Run the benchmark manually after a major display/font or hardware change. The full benchmark is not required on every launch. If playback is interrupted and the terminal font is left very small, use the restore-font command.

## How playback works

1. Select an authorized HD media source and download short compressed segments.
2. Decode, resize and convert upcoming segments into compressed terminal-frame data using FFmpeg and a native C encoder.
3. Play prepared frames against the local audio clock, skipping late updates when required.
4. Refill the rolling buffer in the background, delete consumed temporary media, and adapt detail within the measured device limits.

A 1080p source does **not** mean that the text terminal physically renders 1920 × 1080 independent pixels. The terminal character grid, font, device load and screen-drawing capacity determine visible detail. The benchmark measures completed terminal writes rather than physical display refresh. Startup time and frame rate are not guaranteed. Videos without a suitable 1080p stream may fail instead of silently lowering quality.

## Public beta support

When filing a bug, include the app version, Termux version, device model if comfortable, a description of the issue, and the output of `YouTube --stats` or `YouTube --benchmark-status`. Remove private URLs, media-server tokens and personal information before sharing logs.

The application stores preferences, history, favorites, benchmark data and temporary playback files locally. It makes network requests for video metadata/media, thumbnails and optional release checks. No analytics service is part of the documented player architecture.

## Project and builds

Version 6 consolidates the Version 5 development series into a standalone release. The repository includes historical update scripts under `updates/` and the public release packaging workflow. Dependencies include Python, FFmpeg, mpv, yt-dlp, zlib, a C compiler, and optional font calibration support. Their respective licenses apply.

No project-wide license has been selected yet; do not assume the repository grants additional redistribution rights.
