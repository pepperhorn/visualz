# 0027 — OBSBOT Tiny live feed: PTZ, live effects input and recording

- **Status:** approved (human, 2026-12-03: open questions answered; "dispatch all")
- **Ledger:** 0027 · **Plan:** ../plans/0027-tiny-live-feed.md (after approval)
- **Author:** lead · **Date:** 2026-12-03

## Problem
Visualz uses cameras only for still snapshots (`visualz/camera/__init__.py`). The band wants three things from the OBSBOT Tiny (v1):
- aim it from the phone UI
- use its live picture as an input to the visuals
- record its video to disk alongside the multitrack audio

A webcam can be opened by only one process at a time, so these three can't be separate features that each open the device.

## Measured on videopc (2026-12-03, `v4l2-ctl`)
- **Device:** USB `6e30:fef0` "OBSBOT Tiny", `/dev/video0` (capture), plus a UAC microphone (ALSA card "Tiny").
- **Formats:** `MJPG`, `YUYV`, **`H264`**; sizes 640×360, 960×540, 1280×720, 1920×1080.
- **PTZ controls (standard UVC, writable while streaming):**
  - `pan_absolute` −468000…468000, step 3600. The units are 1/3600°, so ±130°.
  - `tilt_absolute` −324000…324000, step 7200, so ±90°.
  - `zoom_absolute` 0…100. The Tiny v1 zoom is digital.
  - `pan_speed` −160…160 and `tilt_speed` −120…120 (continuous motion; 0 stops).
  - `zoom_continuous` −100…100.
- **Image controls:** brightness, contrast, saturation, gain, white balance auto/temperature, sharpness, backlight compensation, auto exposure/exposure time, power-line frequency.
- **AI tracking and gestures** are not exposed as standard controls. They're out of scope.

## Goals
- G1. **One capture service** owns the camera. It reads **H.264 1080p30** from the Tiny and splits it two ways:
  - **Recording:** a stream copy of the camera's own H.264, with no re-encode, into a fragmented MP4/MKV on `VZREC`, so a crash or power cut leaves a playable file.
  - **Live effects:** decoded and scaled frames at a configurable size (default 640×360, about 30 fps) delivered to the Visualz renderer as a texture source. Decoding uses VAAPI on the 7040, falling back to software.
- G2. **Still snapshots** (existing picture-set capture) come from the same service, so the camera never has to be reopened. Behaviour for picture sets is unchanged.
- G3. **PTZ controls** in the phone UI:
  - a pan/tilt pad and zoom slider (absolute)
  - press-and-hold arrows using the speed controls for smooth moves
  - saved **positions** (pan, tilt, zoom) recalled with one tap, with a configurable glide using the speed controls
  - image controls under "advanced"
- G4. **Live effects input:** the camera feed is selectable as a source or layer in the existing render pipeline, for example a mode or overlay layer with audio-reactive treatments. The exact layer integration follows the 0024 scene-layer contract once that merges.
- G5. **Recording controls:**
  - Start/stop recording from the phone. Status shows elapsed time, file size, free space on `VZREC`, and dropped or late frames.
  - An option to **start and stop together with a multitrack audio take** (spec 0003). The video file name shares the take's timestamp and id.
  - The camera's own microphone is optionally recorded as a reference audio track, useful for lining up video with the multitrack.
- G6. **Generic UVC:** Nothing is Tiny-only. The PTZ UI appears for any camera that reports `pan_absolute`/`tilt_absolute`/`zoom_absolute`, and the service works with the Zoom Q2n HD (MJPEG, no PTZ) too.

## Non-goals
- OBSBOT AI tracking, gesture control or vendor extension units.
- Multi-camera switching, a vision mixer, streaming, overlays burned into the recording, or OBS integration. Those are separate items.
- Re-encoding the recording (no VAAPI encode needed while the camera supplies H.264).
- The Pi 3 as a target for live video. The Pi keeps still snapshots only. Live feed and recording need the 7040.

## Constraints
- **Stack (ADR 0002):** ffmpeg (apt) as a supervised subprocess, with frames passed to Python through a pipe or shared memory. No new Python dependencies beyond apt packages. Live frames must never block the render loop: drop frames rather than stall.
- **Recording safety:**
  - Recording writes only to the real `VZREC` mount, verified as the recorder does (0025 T2 contract), or a pinned USB drive.
  - Recording refuses to start when free space is under a configurable threshold, and stops cleanly before the disk fills.
- **Device ownership:** the capture service is the only process that opens `/dev/video*` for a given camera. The camera module's snapshot path moves onto it.
- **CPU budget on the 7040:** capture, H.264 copy, live decode and scale together stay under about 25 % CPU, leaving the renderer at 55+ fps at 1080p (0025 AC3).
- **PTZ writes are rate-limited** (for example 20 Hz) so dragging the pad doesn't flood USB.

## Acceptance criteria
- [ ] AC1 — On videopc, the Tiny streams H.264 1080p30 into the capture service, and a 30-minute recording on `VZREC` plays back in VLC with no missing frames (ffprobe frame count within 0.5 % of expected).
- [ ] AC2 — Killing the service mid-recording leaves a playable file up to the kill point.
- [ ] AC3 — The live feed shows in the visuals at the default size at ≥25 fps while recording, and the stage still holds ≥55 fps at 1080p.
- [ ] AC4 — The pan/tilt pad, zoom, hold-to-move arrows and saved positions work from the phone. Recall glides smoothly. Values are clamped to the reported ranges.
- [ ] AC5 — With "record with audio take" on, starting a multitrack take starts video too. File names share the take id. The video file always covers the take start, using a pre-roll back to the previous keyframe. The offset from the video file's first frame to the take start is stored with the file, accurate to within 100 ms as measured on videopc (T6). *Changed (human, 2026-12-03): stream copy can only start at a keyframe, and the Tiny's GOP is seconds long, so the original "start times within 100 ms" wasn't achievable; the human chose the pre-roll buffer.*
- [ ] AC6 — Picture-set still capture keeps working through the service, with no device-busy errors.
- [ ] AC7 — The Zoom Q2n HD works as a non-PTZ camera (no PTZ UI shown).
- [ ] AC8 — Unit tests cover range clamping, rate limiting, preset storage and migration, recording file naming, the free-space guard, and service supervision (fake ffmpeg).
- [ ] AC9 — `ruff check . && pytest` pass.

## Dependencies
- 0025 T2: internal `VZREC` recording support (UUID pinning) for the storage guard.
- 0024: the scene-layer contract, for the layer integration (G4).
- 0028: the UI split; the PTZ and recording UI become a new `web/js/camera.js` module.

## Open questions
1. ~~**Positions:**~~ *Answered (human, 2026-12-03): 6 saved positions by default.*
2. ~~**Camera microphone:**~~ *Answered (human, 2026-12-03): yes, as scratch audio inside the video recording.* The Tiny mic is recorded as a reference track in the same file as the H.264 stream (G5), not as a separate audio take.
