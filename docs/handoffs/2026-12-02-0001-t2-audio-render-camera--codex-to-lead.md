# Handoff: 0001-t2 — Audio, render engine and camera (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0001 · **Spec:** [0001](../specs/0001-audio-reactive-visuals.md) · **Plan:** [T2](../plans/0001-audio-reactive-visuals.md#t2--audio-render-engine-eight-modes-camera-worker)
- **Branch:** orch/0001-t2-audio-render-camera
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-03b66aab-a30d50002b37c8d0
- **PR:** https://github.com/pepperhorn/visualz/pull/12 (draft)
- **Base commit:** 5f82dd900ce4b8e344da4c1948dbbc6c7c62f59b
- **Implementation commit:** 0d2380f
- **Port:** 5212 (no dev server started)
- **Status:** closed (PR #12 merged; physical acceptance tracked in ledger)

## Goal

Replace the T1 audio, render and camera stubs with the T2 stage implementation. Off-device implementation and verification are complete. Actual Pi performance and peripheral acceptance remain unverified.

## Context you need

Read the [dispatch and acknowledgement](2026-12-02-0001-t2-audio-render-camera--lead-to-codex.md), [T1 contract](2026-11-14-0001-t1-scaffold--codex-to-lead.md), [native renderer ADR](../decisions/0002-native-renderer.md), spec and plan above. GBrain consulted: `projects/visualz-overlay-integration-pr-11`; related search results confirmed the merged overlay and control work. No GBrain writes.

## Scope

- **In:** `visualz/audio/**`, `visualz/render/**`, `visualz/camera/**`, their corresponding test directories, and this task's handoffs.
- **Out:** mixer control, recording, deployment, Pi access, merge, monitoring, shared schemas/server/UI/main-loop changes.
- **Files owned:** precisely the paths above; all changes remain inside ownership.
- **Do not touch:** ledger, other task files or shared call sites.

## Acceptance criteria

- [x] Audio features: immutable level, stereo levels/waveforms, spectrum, smoothed bass/mid/treble, auto-gain and onset detection. Synthetic tests cover quiet/loud signals, opposite-phase stereo and silence.
- [x] Native ALSA capture on a worker, configurable device and channels, mono duplication, neutral absent/unplugged-device behavior and retry. Representative X32 tests configure 32 channels / 44.1 kHz / S32_LE together before capture, select channels 30/31 from real-shaped integer buffers and exercise unplug/recovery.
- [x] Eight distinct ES 1.00 modes compile and animate in software GLES; pixel readback tests show idle motion and audio response in each. Shared post processing supports pixel size, 4–256 quantisation levels, dither, custom palettes, brightness/contrast/saturation and dot/line/diamond mono/duotone/CMYK screens.
- [x] Mode fade/cut and time/beat auto-cycle use the immutable settings contract and nonblocking Store.submit. Scene persistence/recall remains in the existing shared state/server implementation.
- [x] Chromascope draws stereo waveform points with ping-pong feedback and an idle orbit. Waveform texture uploads retain the two-row contract.
- [x] Gallery prepares current/next sources off the GL thread, limits source textures to two, supports five transition treatments, continuous amount-driven distortion, sequential/shuffled selection, manual/time/beat triggers, picture/camera mixtures, fill/blurred-fill and a kaleido source.
- [x] One serial ffmpeg decoder worker supplies bounded raw frames. Loop/ping-pong/beat-jump positions and audio speed are supported. Real converted MP4 decoding is tested; existing ingest tests cover source WebM/MP4/GIF conversion.
- [x] Optional UVC worker discovers usable capture nodes, queues snaps and interval captures, retains M photos, publishes latest JPEG, applies mirror/rotation/brightness, defaults to memory, optionally saves/restores JPEGs and deletes photos. Tests cover missing devices, retention, save/restore/delete and capture transforms.
- [x] Required verification and orch-deslop complete; draft PR opened.
- [ ] Physical AC16 fps targets and full camera/mixer acceptance: do not infer these from Xvfb tests.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Initial implementation output after cleanup (superseded by review round 1 below):

```text
All checks passed!
collected 242 items
229 passed, 13 skipped, 1 warning in 23.62s
```

The initial 13 skips were optional Playwright browser tests; the warning is pygame's upstream pkg_resources deprecation. GL lifecycle, stage process/restart, software GLES modes/looks/gallery and real ffmpeg decoding passed. No physical camera, mixer or Pi was accessed.

## Known gotchas / decisions already made

- ALSA probing uses libasound directly without configuring a stream. pyalsaaudio's default stereo/S16 constructor can fail before capability inspection on a fixed-width mixer, and its getchannels() scans an unbounded plugin range. The new probe bounds channel tests to 256, reports unbounded plugin widths as unknown, then passes width/rate/format together to PCM. Candidate rates are 44.1/48/32/96 kHz; formats are S32_LE, S16_LE and FLOAT_LE. Native C signatures were checked against the pyalsaaudio source; the null-plugin probe is tested locally.
- Capture enumeration may report a busy/plugin device's channel count as unknown. Active capture publishes its negotiated width/rate/format separately. USB devices are never assumed stereo.
- Shader sources are Python package modules so packaging needs no shared package-data change. Six internal FBOs provide two mode outputs and separate chromascope/gallery feedback pairs. Crossfade renders the outgoing mode only while fading.
- Stereo chromascope coordinates use a small dynamic VBO; this avoids depending on vertex texture fetch, which ES 2 hardware need not support. A 256×2 waveform texture also feeds the fragment pass. Mode fragments use at most two texture reads and a maximum six-iteration constant loop.
- Per-mode `params` supports `speed` (0–5), `zoom` (0.25–4) and `intensity` (0–2). Liquid quality changes the bounded blob count. Unknown mode ids fall back to plasma while preserving settings.
- Image sources are prepared at internal resolution. Texture storage is reused for clip frames; the palette texture updates only when palette colours change. One clip decodes at a time; the outgoing rendered frame supplies feedback. Ping-pong seeks backward rather than retaining an entire clip in RAM; its cost needs physical measurement.
- Camera capture requests 640×360 MJPEG, matching the qualified OBSBOT mode. Other UVC formats/resolutions are not yet qualified. Saved photos live under `data/camera/<set-id>/`; runtime-only photos are not inserted into persistent picture-set items.
- orch-deslop removed duplicate texture cleanup and unnecessary imports, and reviewed all new code and prose. Whole verification passed again afterward.

## Open questions / shared-contract gaps

1. `visualz/__main__.py` creates Context using stage_size before the engine can detect GL hardware. T2 resolves internal dimensions and quality from the detected/overridden profile, but cannot raise an already-created auto output window to 1920×1080 on a high-profile GPU. The lead should schedule shared-main wiring for that behavior; no shared files were edited.
2. Physical validation remains: measure all eight modes at 480×270/30 fps on Pi 3 and 320×180/24 fps on Pi 2, including fades, gallery clips, reverse seeking, feedback, looks, CPU/memory/temperature and control latency. Check every mode's intended look on a projector.
3. When peripheral power is resolved, test OBSBOT interval/snap/mixed-gallery/preview/retention/save/delete and unplug behavior. Keep the camera disconnected from the show Pi until then. Repeat real X32 (and later XR18) capture and channel selection; the representative tests are not a hardware qualification.

## Receiver ack

The lead acknowledges this return through the ledger. No implementer ledger edits.

## Return

- **Outcome:** T2 off-device implementation complete; ready for review with the hardware checks and shared-main gap above.
- **Commits:** receiver acknowledgement 208fcf5; implementation 0d2380f; this return is committed separately.
- **What changed:** audio capture/analysis, eight modes, shared look pass, gallery/clip preparation and optional camera stills; 16 additional tests.
- **Verification output:** recorded above.
- **Decisions made:** recorded above; no dependency or shared-schema changes.
- **Out-of-scope issues found:** high-profile auto output initialization in the shared main loop.
- **Follow-ups:** review this branch, address the shared-main initialization separately, then physical acceptance without implying deployment approval.
- **For GBrain (lead to promote):** fixed-width ALSA mixers require negotiating all PCM parameters before constructor setup; bounded native probing avoids both default-stereo failure and unbounded plugin scans. Software GLES proves shader compilation and lifecycle, not VideoCore fps.


## Review round 1 — all six findings addressed

Review: https://github.com/pepperhorn/visualz/pull/12#pullrequestreview-6141716683 at `9b0a61f20a5f1ae5d7c0423eee72a5eed06d29fd`. Same branch and ownership; no shared-main changes. This section supersedes the initial behavior and verification above.

1. **Repeated shuffled assets:** gallery shuffle chooses another item index, even when both slots refer to the same asset. The generic successor helper also chooses by index. A Store-validated two-slot repeated-asset regression advances in both directions without an empty random-choice population.
2. **Negotiated PCM:** after opening with a candidate, `pcm.info()` supplies the applied width, rate and numeric format. Those values drive decoding and status. Unsupported formats, impossible channel selections and invalid rates close/reject the PCM; period byte lengths are checked against the applied configuration. A worker regression requests 32-channel S32 / 44.1 kHz, receives 32-channel S16 / 48 kHz, and checks 1024 correctly decoded frames, selected stereo samples and telemetry. Separate cases cover a supported changed width and rejection/close of unsupported results. The original matching-X32 and unplug/recovery tests remain.
3. **Durable beat delivery:** audio snapshots carry cumulative `beat_sequence`, retained across silence, errors and reopen. Render-side cycles consume sequence differences rather than a capture-period boolean. The engine exposes each newly seen sequence to visuals and clip jumps. Tests put an onset entirely between 24/30 fps render ticks, then verify mode cycling, gallery cycling and beat-jump at a false-boolean snapshot without double-counting on the next draw. Repeated references to one clip update its playback position once per frame.
4. **Source lifetime and camera caching:** source work runs only for active/fading gallery or kaleido. Inactive or removed sets submit an empty request and release GL textures. Worker request generations cancel obsolete reads and prevent stale publication; the worker closes its decoder when the current clip is no longer requested. Fitted camera images are cached by photo ID, dimensions and fit, preserving publication stamps and avoiding repeated GL uploads. Regressions cover active/fading/inactive/removal, cancellation barriers, empty/still-only requests and unchanged camera photos. The real ffmpeg regression also verifies the old decoder process is reaped on a clip-to-still request.
5. **Delayed clip transitions:** while an incoming clip has no ready texture, gallery copies its last rendered frame unchanged. The fade and incoming playback clocks start when that texture arrives. A deterministic two-clip GL regression delays the incoming frame by several fade lengths, requires identical outgoing pixels throughout the wait, then checks the full fade from red through mixed pixels to blue. No idle flash or consumed fade remains.
6. **Camera jobs and shutdown:** image registry keys use a stable bounded digest of the set ID. Restore/delete/capture failures are contained per job and reported through status. Stop checks prevent subsequent due captures; active ffmpeg communication polls cancellation, kills/reaps the process in `finally`, and close joins the worker. Tests use a valid 100-character set ID for snap/clear, inject restore/delete errors and confirm subsequent work, and stop a real sleeping child during the first of three due sets. Exactly one subprocess starts, is reaped, and the worker exits before close returns.

### Verification and cleanup

```text
$ .venv/bin/ruff check .
All checks passed!
$ xvfb-run -a .venv/bin/pytest
collected 256 items
256 passed, 1 warning
```

Chromium 159.0.8154.6 and Playwright were available locally; all 13 browser tests ran, with zero skips. Playwright was installed only in this worktree's dev venv; dependency manifests were not changed. The warning remains pygame's pkg_resources deprecation. The suite passed before and after orch-deslop. Cleanup flattened PCM setup, removed a duplicate cache-key assignment and an unused test-helper option, and made media consumer selection explicit. There are 14 new review regression cases (30 T2 tests total).

The original physical Pi/mixer/camera checks and shared-main auto output sizing remain separate. No Pi access, deployment, merge or watch. Ready for a fresh review at the pushed head reported by the implementer.

## Review round 2 — Bookworm binding and gallery failure paths

Review: https://github.com/pepperhorn/visualz/pull/12#pullrequestreview-6141884268 at `9e9276ffbb61e5a2d67a8a24cc911ef3136cd170`. All three blockers addressed within T2 ownership. This section supersedes the earlier capture API and failure-path descriptions.

1. **Actual Bookworm compatibility:** bindings without `PCM.info` use `NativePCM`, a ctypes adapter over libasound. It opens one nonblocking capture handle, sets interleaved access/format/channels/rate/period/buffer parameters before applying them, then reads applied channels/rate/format/period back from that same handle. Reads use the applied frame size, handle EAGAIN/overrun and close the owned handle on failure. The newer binding path retains its negotiated-parameter validation and prior mismatch regressions. No dependency, install script or shared interface changed.
2. **Corrupt sources:** the source worker publishes failures with the request generation. An automatic gallery skips a failed waiting slot on the next draw, retaining its outgoing frame until a working source becomes ready. A pending successful source still receives its full fade. Failure publication and generation validation share the worker condition lock; playback configuration changes also change the generation. New Store-validated regressions use a real source worker and ffprobe on red PNG / corrupt MP4 / green PNG in both time and beat modes. They verify the held red pixels and eventual green output. A separate regression rejects an obsolete generation's failure.
3. **Duplicate clip settings:** playback positions are computed from the current item first; an upcoming item sharing its asset cannot overwrite them. The regression switches both ways between loop/no-audio-speed and beat-jump/audio-speed slots sharing one clip. It checks the active loop's 0.1-second position during a beat, the active beat-jump's selected seek, subsequent audio-driven speed and the return to loop. Existing shuffle and duplicate-asset regressions remain.

### Actual package used

The reviewer-extracted Debian Bookworm amd64 package was reused without installing it into the OS or replacing the dev venv's newer binding:

```text
Package: python3-alsaaudio
Version: 0.8.4-1.1+b7
Architecture: amd64
SHA256: 5ca5d8343dd4973f459a840870f5fa6114ae9e9f9dd184330c658d3296f216d7
Extracted module: /tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages/alsaaudio.cpython-311-x86_64-linux-gnu.so
```

The compatibility subprocess imports that real extension, verifies the 0.8.4 metadata and missing `PCM.info`, reproduces the seven-keyword constructor TypeError, then opens native stereo and 32-channel capture on ALSA's `null` plugin. Applied configuration and 1024-frame byte counts are checked. Three additional real libasound cases check native S32_LE, S16_LE and FLOAT_LE at 32 channels / 48 kHz. This is off-device amd64 binding/host-libasound validation, not ARM or physical USB qualification. Bookworm's Raspbian armhf revision cited in review is 0.8.4-1.1+b4; the binding API version is the same.

### Verification

First, the full suite ran with the venv's newer binding and the actual Bookworm compatibility subprocess:

```bash
.venv/bin/ruff check .
VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages xvfb-run -a .venv/bin/pytest
```

```text
All checks passed!
264 passed, 1 warning in 47.77s
```

After orch-deslop, the full suite ran with the actual Bookworm binding taking precedence for the whole application/test process as well:

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages xvfb-run -a .venv/bin/pytest
```

```text
All checks passed!
264 passed, 1 warning in 47.97s
```

Both runs include all 13 Chromium browser tests, zero skips. There are eight added regression cases in this round (38 T2 tests total). The sole warning is pygame's pkg_resources deprecation. To reproduce elsewhere, extract a Bookworm python3-alsaaudio deb with `dpkg-deb -x` and substitute its `usr/lib/python3/dist-packages` directory in the two variables above; no extracted binary is committed to this branch.

Cleanup retained the native resource-release guards, named stable ALSA enum constants, corrected the void return signature and kept current-slot selection explicit. The source failure path reports ffprobe diagnostics instead of a secondary JSON key error. Prior negotiated-format, onset, decoder-lifetime, delayed-transition and camera-shutdown regressions remain passing.

No Pi access, deployment, merge or watch. Physical acceptance and shared-main auto output sizing remain separate. Ready for independent review at the reported pushed head.

## Review round 3 — scoped recovery and continuous clip speed

Fourth implementation round, addressing both findings in https://github.com/pepperhorn/visualz/pull/12#pullrequestreview-6142012712 at `107baaca46e774e950e2df436bb00dac992a18f9`. Changes stay within render, render tests and this return handoff. Audio and Bookworm compatibility code are unchanged.

1. **Queued recovery cannot become manual input:** corrupt-source recovery has its own pending token containing gallery key, slot index, source request generation and automatic trigger. The token is cleared on gallery changes/source release and revalidated against the current slot, source request (including fit/resolution/playback settings) and automatic trigger before consumption. Next/Previous commands retain their own field. A real-worker, Store-validated regression queues recovery from red / corrupt MP4 / green, selects a separate blue / yellow manual set before the next draw, and verifies slot zero and visible blue output without any Next command. Three further cases change trigger, fit or slot content between scheduling and consumption and require that no advance or stale recovery remains. Stable automatic-corrupt-source recovery from the prior round still passes.
2. **Speed changes advance phase instead of rescaling history:** `ClipClock` integrates the current speed times the draw delta, keyed to the active gallery/slot/asset/playback mode. Ping-pong retains its unfolded phase modulo twice the duration so reverse motion survives speed changes. The clock resets on a new selection or inactive clip and pauses while an incoming texture is unavailable. Upcoming clips are prepared at their initial position without advancing the active slot's clock; beat-jump seeks remain intentional. Store-validated duplicate-clip regressions hold an audio-speed loop and ping-pong at level zero for 20 seconds, then raise the level for one 30 fps tick: each advances from 10.000 to 10.050 seconds. A reverse ping-pong case moves from 50.000 to 49.950 seconds after the same speed change. Prior distinct duplicate-slot, retained-onset and delayed-full-fade regressions remain passing.

### Verification and cleanup

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages VISUALZ_BOOKWORM_ALSA_DIR=/tmp/visualz-bookworm-review.nkbmUI/usr/lib/python3/dist-packages xvfb-run -a .venv/bin/pytest
```

```text
All checks passed!
271 passed, 1 warning in 49.68s
```

The full suite passed before and after orch-deslop with the actual Bookworm 0.8.4 extension active, its compatibility subprocess and all 13 Chromium browser tests. Zero skips; the sole warning remains pygame's pkg_resources deprecation. Seven new regression cases bring T2 coverage to 45 tests. The newer-binding focused audio/render/camera suite also passed all 45 cases before cleanup.

Cleanup removed the obsolete whole-elapsed-time playback fields, kept recovery separate from command input, named the failed slot and playback clock key separately, and made the source test double advance generations when a request changes. No dependency or shared-main change. Package provenance/reproduction details from round 2 remain valid. Physical ARM/USB, UVC, VideoCore/projector acceptance and shared-main auto output sizing remain separate. No Pi access, deployment, merge or watch. Ready for independent review at the pushed head reported by the implementer.
