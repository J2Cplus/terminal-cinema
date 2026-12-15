# Version 6.0.2 Recovery Test

V6.0.1 caused severe lag, tearing, freezing and lower image quality on the reported Chromebook. This opt-in recovery build restores the exact published V6.0 playback engine, calibration code, native encoder, buffer configuration and updater. Build checks enforce byte-for-byte equality of those source files.

Retains browser-only improvements: keyboard help, URL normalization, bounded search cache, thumbnail retry, confirmed history clearing, atomic library writes and local diagnostics. Removes V6.0.1's shortened frame-write deadlines, playback HUD and playback preference additions. No new renderer optimization is claimed.

Existing calibration and learned display settings remain on disk. If V6.0.1 lowered the learned rendering target, users can back up the adaptive-hd-v59.json file and launch again to restore the calibrated default; this is optional and can increase terminal workload.

Install manually from this prerelease. V6.0 remains the stable public release. Actual Chromebook playback must be tested; Linux tests cannot measure physical screen tearing.
