# 🔥 Terminal Cinema — The Official Pornhub Terminal Player

**Version 6.6 — Love at First Byte (and every hole after)**  
The only terminal video player that gets you hard *and* renders in 1080p.

[Releases](https://github.com/J2Cplus/terminal-cinema/releases) · [Report a bug](https://github.com/J2Cplus/terminal-cinema/issues/new) · [Build status](https://github.com/J2Cplus/terminal-cinema/actions)

Terminal Cinema brings a keyboard-driven video browser and buffered, pre-rendered video playback straight to your terminal. Built for Android devices and Chromebooks running Termux — no root, no developer mode, just pure filth in your shell.

> **Public beta warning:**  
> Performance varies by device, video, and how hard your connection can take it. Terminal Cinema is an independent project, not affiliated with YouTube, Google, the SCP Foundation, or any actual porn company (yet). Use it only for content you’re authorized to fuck with, on networks and devices where its use is permitted.

## Features (all of them are nasty)

- Search for videos, open URLs, or just type a channel handle and start stroking
- High-resolution color thumbnails that look better than most paid sites
- Full-screen previews, favorites, watch history, and recent searches so you can go back for seconds
- One Adaptive HD profile: 1080p source when available, device-calibrated density, up to 30 FPS of pure terminal filth
- A one-time offline benchmark using generated HD footage, actual terminal writes and the native frame encoder. Results are saved locally so it remembers how deep it can go
- Rolling local media segments and pre-rendered full/delta terminal frames — no more waiting for half a video to download before the action starts
- Audio-clock playback, next-segment audio preparation and reduced screen flicker at ordinary segment boundaries
- Twenty local, unpaid community showcase spots in the current development source (basically free ads for other degenerates). No paid sponsor affiliation or ad tracking
- Asynchronous terminal output with bounded pending frames, improved clock handling, and stricter video integrity checks
- Atomic versioned installation and rollback when a previous installation is retained — because sometimes you need to go back to a previous position
- Optional GitHub-based automatic updates with release-asset SHA-256 integrity checks and optional independently pinned signing keys

## Installation (get it inside you)

### New installation (Termux)

Install Termux from a trusted distribution supported by your device. Open Termux and install curl:

```bash
pkg install curl
```

Download the current installer and verify its published SHA-256 before executing. The [release page](https://github.com/J2Cplus/terminal-cinema/releases) also contains the tested source.

```bash
curl -fL https://github.com/J2Cplus/terminal-cinema/releases/download/v6.6/youtube-update.sh -o terminal-cinema.sh && \
  bash terminal-cinema.sh && YouTube
```

The standalone installer includes the app, native encoder source and updater. It installs missing Termux dependencies and compiles the frame encoder for your device. It preserves existing local library and calibration files when upgrading. A working Termux package repository, available storage and permission to install packages are required. A successful first launch runs the local benchmark once; subsequent launches reuse its results.

### Existing installations

If automatic updates are already configured for this repository:

```bash
YouTube --update
YouTube
```

### Optional automatic updates (for people who like it on demand)

Only configure an update repository you trust to execute code on your device.

```bash
YouTube --update-repo J2Cplus/terminal-cinema
YouTube --updates-on
YouTube --update-status
```

## Controls (how to work this thing)

| Key | Browser action |
| --- | --- |
| / | Search, open a URL, or enter a channel handle |
| Left / right | Select video (swipe through the options) |
| Up / down | Change page (or navigate Home) |
| Enter | Open selection (stick it in) |
| T | Full-detail thumbnail (zoom in on the goods) |
| S | Toggle favorite (save for later) |
| C | Browse selected channel |
| H / F | History / favorites |
| O | Adaptive HD settings and diagnostics |
| Q / Esc | Back or exit (pull out) |

During playback: **Space** pauses/resumes, **M** toggles mute, **9 / 0** adjusts volume, and **Q / Esc** returns to the browser. Seeking across the rolling buffer is not currently supported.

## Diagnostics (when something goes soft)

```bash
YouTube --benchmark-status
YouTube --stats
YouTube --benchmark
YouTube --restore-font
YouTube --updates-off
```

Run the benchmark manually after a major display/font or hardware change. The full benchmark is not required on every launch. If playback is interrupted and the terminal font is left very small, use the restore-font command.

## How the magic works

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

---

**Terminal Cinema**  
Making your terminal dirty since 2025.
