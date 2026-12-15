# Terminal Cinema V6.5 — second audit integration and release gates

**Status: revised local development candidate. NOT published or approved for target-device installation.**

Reopened original Codex V6.4 audit and all 50 finding IDs; original full archive SHA-256 `e992f7d03b48a880bac60fdb2768b4ecdc4f75f5f91484f53651e43372a18aff`. All ten original patches remain integrated. Full original archive preserved separately. This package includes relevant audited baseline source, original tests and patches, revised implementation, derived tests, build and CI, and local evidence; does not duplicate the full 5,700-file audit or generated media fixtures. A finding marked implemented is not a claim of all-platform proof.

## Second pass changes and release decision

- Production output worker decouples scheduling and terminal writes. One active and one latest pending frame; full/delta/bridge selected against actual completed frame; failure invalidates reference, cancellation checks throughout write. Healthy PTY 72/72 frames, 24 FPS; 650 ms forced reader stall 19.3 FPS, 13 coalesced, final index 71, one incomplete, max input polling gap 10.4 ms, max frame gap 677.3 ms. Quit detected during stall, returned in about 11 ms. No claim of uninterrupted physical frames.
- Adaptive audio clock based on observed cadence; stale and malformed clock data rejected, authoritative discontinuity fails explicitly. 59 simulated cases, 192/192 at 250 ms, max interval 42 ms. True stall visual lead 125 ms (previous 333 ms), still 1.242 s display gap. Actual audio integration unverified.
- Signed manifest verification with independently pinned public key, commit binding, payload inventory and SHA-256, tested with disposable keys. No production private key included or trusted. Bounded rollback retention and redirect policy verified.
- Real HTTP interrupted transfer and exact played-prefix validation tested: production run state machine refreshed once and played three distinct prepared segments with no repeats; playback substituted by recording sink, reduced startup threshold. This does not prove seamless playback of arbitrary streams.
- Long-GOP startup transcode trial reduced first-ready time but increased total latency and introduced lossy encoding; kept disabled. No forced quality compromise.
- Final reruns: original selftest, verifier, 13 browser unit, 19 browser PTY, 20 media pipeline, heavy stress, activation, updater, installer, clock, output worker, security, recovery, EOF and contract tests passed. Native benchmark first invocation used directory instead of C source, failed before compiling; corrected QA runner and preserved failure log. Corrected rerun completed: 48 measurements / 24 matching original-versus-candidate pairs; all eight test geometries/scenes passed, including ASan/UBSan. No sanitizer diagnostics.
- Real mpv unavailable locally (missing libdisplay-info.so.2 and libXpresent.so.1). GitHub CI runner and device gates remain unexecuted. No claim of physical screen tearing, audio output, actual image resolution or thermals.
- Public repository README fixed and V6.4 auto-publication disabled. Latest stable remains V6.3. No V6.5 source or release pushed. All candidate source is local. Original V6.3 installer untouched.

## Final release gates

Do not publish until actual mpv tests, including both serial and worker paths, short audio-tail and controls, pass. Test Termux/ChromeOS physical presentation, sound, font restoration, resize, long sessions, actual density/quality and rollback on a representative device. Sign the final release with an owner-managed key and verify its identity independently. Further open work includes full FFmpeg redirect policy, actual shared filesystem reservation, unrestricted stream range recovery, continuous long-GOP partitioning and complete deadline traces. None is silently marked complete.

## Finding-by-finding register

**Implemented/tested** refers only to the listed local evidence. **Partial** means the mitigation is implemented, but remaining work or a missing environment prevents closure. **Open** means the recommended design or operational task is not complete. These labels are not release approval.

| Audit ID | Status | Integration and outstanding work |
|---|---|---|
| REL-01 | Partial — release blocker | EOF lifecycle and bounded drain integrated; socket tests pass. Real consecutive mpv segments and Termux still required. |
| REL-02 | Implemented/tested | Immutable generations, fsync, atomic activation/rollback; six fault tests and bounded four-generation retention, active-session and unrelated-data protection. |
| REL-03 | Partial — release blocker | Optional pinned-public-key signed manifest verification implemented; ephemeral key positive, tampered manifest, missing signature, commit mismatch and private-key rejection tested. Owner-controlled production key and attestation remain unprovisioned. |
| REL-04 | Implemented/live | README corrected on main, stable v6.3 URL and verified asset digest; commit 2aee6750b36027f7ca0420148e196fc8e75f4c79. |
| REL-05 | Implemented/live; CI candidate pending | Historical V6.4 publication disabled, read-only manual replay and failure evidence retention committed at 6757db2ab59cf13aade3dd84281d79fae6dbc044. V6.5 read-only gate is packaged, not executed in GitHub. |
| REL-06 | Implemented/tested for config; retry changed | Object/type validation, reset path, separate short attempt cooldown and successful-check cadence. No live remote update performed. |
| REL-07 | Partial | Normalized deterministic archive metadata; two builds match. Existing-release validation, pinned runner image/dependency snapshot and publishing checks remain pending. |
| TC-AUD-01 | Partial — release blocker | Natural EOF, drain watchdog and error distinction tested with real socketpair; actual mpv gate required. |
| TC-AUD-02 | Implemented/tested | Unknown startup holds initial picture and errors after bounded deadline. |
| TC-AUD-03 | Partial | Adaptive interpolation cap based on measured receipt cadence, simulated stall lead reduced 333 to 125 ms, all 192 frames at 250 ms cadence. Real stall still produces 1.242 s gap; actual audio delay and controlled slew remain. |
| TC-AUD-04 | Implemented/tested in simulation | Unique IDs and one pending query; malformed/stale events rejected; three authoritative large backward replies explicitly fail rather than rewinding. Real mpv discontinuity verification pending. |
| TC-AUD-05 | Partial | Independent output worker with bounded latest-frame queue, 35 ms IPC timeout, clock RTT/ready metrics. PTY responsiveness verified. IPC remains synchronous and actual audio process verification pending. |
| TC-AUD-06 | Partial | Cancellable asynchronous startup and preloaded future; pipe stop checked during socket connect; readiness, socket, and first sample timestamps. Real mpv startup and cancellation still need validation. |
| TC-AUD-07 | Partial | Separate offered/actual/unchanged/skipped/coalesced frames, cache and write time, accepted bytes, input and clock diagnostics. Physical presentation and complete deadline trace remain. |
| TC-AUD-08 | Implemented/tested | Malformed JSON/non-object/boolean/NaN/huge integer and stale event test; finite bounded position check; confirmed discontinuity rejected. Exhaustive wire fuzzing remains future assurance. |
| REND-01 | Implemented/tested | Persist measured fixed viewport rather than requested probe. New profile separate from V6.3; PTY calibration pass. |
| REND-02 | Implemented/tested | Corrupt compressed cache rejected via normal error path, bounded decompression. |
| REND-03 | Implemented/tested in synthetic geometry | Window pixel geometry used if available; 0.45 and 0.60 ratios verified; actual Termux window pixel reports unverified. |
| REND-04 | Implemented/tested | Timeline advancement separate from terminal updates; demand-gated recovery rejects static or low-FPS observations. |
| REND-05 | Implemented/tested on PTY | Dedicated output worker selects record against completed frame, measures output pressure, drops stale pending work; backpressure and cancellation test passes. |
| REND-06 | Partial | Correct geometry invalidation on resize and demand-gated quality recovery; queue lead and requested/prepared tiers exposed. Prepared buffer can delay detail changes; target-device validation remains. |
| REND-07 | Implemented/tested | Reuse full record compression; 24 paired native hash comparisons matched. |
| REND-08 | Implemented | Preserve mixed keystrokes around capability probe, handle cancellation; real terminal capability path pending. |
| PACE-01 | Implemented/tested on PTY | Dedicated worker with one active plus one newest pending frame; final frame recovery, 13 coalesced, 19.3 FPS under forced stall, max input polling gap 10.4 ms; healthy 72/72 at 24 FPS. Actual display and tearing unverified. |
| PACE-02 | Partial | New independent update/no-op/partial byte and timing metrics, but not physical refresh or complete frame deadline trace. |
| PACE-03 | Implemented/tested | Byte-preserving native decimal formatting optimization, 24 matching hash pairs. |
| PIPE-01 | Implemented/tested | Strict FFmpeg and independent video timeline validation; intact-audio/truncated-video fixture now errors. |
| PIPE-02 | Partial — release blocker | Packet-aware empty-audio handling and clean audio tail clock integrated; local pipeline verifies frames; real mpv short-track tail tests required. |
| PIPE-03 | Experiment completed; production design open | Opt-in internal startup transcode tested: 18 s fixture, 432 frames, first-ready 0.889 to 0.699 s; wall time 0.890 to 1.675 s; lossy re-encode. Kept disabled because total processing cost and fidelity tradeoff. Continuous partition design remains open. |
| PIPE-04 | Partial | Native exact byte ceiling verified 258995 <= 262144; aggregate monitor and free space margin. Shared filesystem quota remains sampled, not an OS-enforced reservation. |
| PIPE-05 | Implemented bounded recovery; partial | One metadata refresh, exact independently hashed played packet prefix up to 30 seconds, reject changed content. Production run state machine real HTTP cut then three distinct segments with no replay (recording playback sink, reduced startup threshold). Arbitrary long range resume and real audible playback remain. |
| PIPE-06 | Implemented/tested | Independent 20-case suite asserts healthy and truncated split/single transfers; further packet-aligned and audio-only EOF cases desirable. |
| UI-01 | Implemented/tested | Nonzero empty extractor result now fails rather than displaying no videos. |
| UI-02 | Implemented/tested | Cancel active search process, prompt exit in PTY fixture. |
| UI-03 | Implemented/tested | Bounded thumbnail scheduling and cancellation. |
| UI-04 | Implemented/tested | Lock/merge library mutations against latest snapshot; concurrency regression passes. |
| UI-05 | Implemented/tested | Preserve save failure notices. |
| UI-06 | Implemented/tested | Bare existing local path dispatched as file. |
| UI-07 | Implemented/tested | Canonicalize YouTube identity for history and favorites. |
| UI-08 | Implemented/tested | Deduplicate and bound navigation stack. |
| UI-09 | Implemented/tested | Updated help, honest tiny viewport preview. |
| UI-10 | Implemented/tested | Anchor selected item across terminal resize and async result changes. |
| QA-01 | Partial | 59 independent clock scenarios rerun; 192/192 at 250 ms, no backward frame selection; actual mpv and hardware outstanding. |
| QA-02 | Partial | Real socketpair EOF, malformed response, geometry and demand contracts, PTY output worker. Actual mpv integration outstanding. |
| QA-03 | Implemented/tested on Linux PTY | 324 frame records, 569 randomized presentations, 2596800 color samples, 24 invalid caches; 66.12 s HD soaks and no orphan workers in four interruptions; dedicated output worker stall test. Hardware gate remains. |
| QA-04 | Partial | 13/13 browser unit, 19/19 PTY browser; CI gate now includes original and worker-mode real mpv tests, not executed locally. Physical device gate remains. |
| SEC-01 | Implemented/tested | Compressed and inflated record bounds, require stream termination, reject trailing bytes and malformed caches. |
| SEC-02 | Partial | Thumbnail/update redirect destination validated before following; ffmpeg HTTP(S) protocol and restricted headers, redacted diagnostics. FFmpeg redirects are not independently host-validated at every hop; comprehensive credential path audit remains. |
| SEC-03 | Implemented/tested | Checked native numeric parsing and cursor bounds; sanitizer equivalence cases passed. |
| SEC-04 | Implemented/tested for persistence | Session/library/config locks, immutable version activation, fsync, four-generation retention with active-session protection, interrupted-font restoration. Physical font state still needs testing. |

