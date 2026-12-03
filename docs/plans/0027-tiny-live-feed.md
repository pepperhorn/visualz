# Plan 0027: Tiny live feed (PTZ, live effects input, recording)

- **Spec:** ../specs/0027-tiny-live-feed.md
- **Verification:** `.venv/bin/ruff check . && .venv/bin/pytest`, plus on-device checks on videopc (AC1–AC7)

## Approach
Build in layers. Each layer can be tested with a fake ffmpeg and fake V4L2:
1. **Capture service** (`visualz/capture/`):
   - one supervised ffmpeg per camera
   - H.264 stream copy, plus the camera mic as a reference track, into a fragmented container on VZREC
   - decoded, scaled frames handed to Python, dropping frames rather than blocking
   - stills served from the latest frame
2. **PTZ control** (`visualz/camera/ptz.py`):
   - UVC control discovery
   - absolute and speed moves with clamping
   - 20 Hz rate limiting
   - glide-to-position
3. **API, presets and the record-with-take link:** these touch `visualz/server/__init__.py` (owned by 0030 until #40 merges) and the state schema.
4. **Renderer layer:** waits for the 0024 scene-layer contract.
5. **UI:** a `web/js/camera.js` module, after the 0028 split.

## Tasks

### T1: Capture service, recording and still snapshots
- **Depends on:** nothing
- **Route:** implement (default)
- **Owns:** `visualz/capture/**` (new), `visualz/camera/__init__.py` (snapshot path moves onto the service; picture-set behaviour unchanged), `tests/capture/**` (unique basenames), `tests/camera/test_camera.py` and `tests/camera/test_camera_review.py` (only where the snapshot source changes)
- **Acceptance:** spec G1, G2, G5 (service level: start/stop, status, file naming hook, mic track), G6 (MJPEG cameras), AC2 and AC6 in tests with a fake ffmpeg, plus the parts of AC8 for naming, the free-space guard and supervision
- **Notes:**
  - Use ffmpeg from apt as a subprocess. Pass frames through a pipe or shared memory. No new Python dependencies.
  - **Storage guard:** write only to a mounted ext4 filesystem labelled `VZREC` at `/srv/visualz-recordings`, checked the same way 0025's contract defines it. Refuse to start below a configurable free-space threshold, and stop cleanly before the disk fills.
  - Expose a small interface for T3 and T4: `start_recording(take_id=None)`, `stop_recording()`, `status()`, `latest_frame()`, `snapshot()`.
  - Use VAAPI decode on Intel, with a software fallback.
  - The Pi keeps the old still-only path when no capture service is configured.
  - Don't touch `visualz/__main__.py`. Wire-up happens in T3.

### T2: PTZ control library
- **Depends on:** nothing (parallel with T1)
- **Route:** implement (default)
- **Owns:** `visualz/camera/ptz.py` (new), `tests/camera/test_ptz.py`
- **Acceptance:**
  - Discover `pan_absolute`, `tilt_absolute`, `zoom_absolute`, `pan_speed`, `tilt_speed`, `zoom_continuous` and the image controls with their ranges and steps, through V4L2 ioctls (`VIDIOC_QUERYCTRL`, `G_CTRL`/`S_CTRL`, or the `EXT_CTRLS` variants).
  - Clamp values and snap them to the step.
  - Rate-limit writes to 20 Hz, coalescing to the latest value.
  - Glide to a saved position (pan, tilt, zoom) using the speed controls, or interpolated absolute steps.
  - Hold-to-move start and stop. Stop must always zero speed.
  - Works while the capture service is streaming: controls can be set on an open device.
  - Report "no PTZ" for cameras without these controls.
  - Spec AC4 (library level) and the AC8 clamping and rate-limit tests.
- **Notes:** the measured Tiny ranges are in the spec. Units for pan and tilt are 1/3600°.

### T7: Recording pre-roll and take offset (added 2026-12-03, before T3)
- **Depends on:** T1 (#43, #49) merged
- **Route:** implement (default)
- **Owns:** `visualz/capture/**`, `tests/capture/**` (new test files, plus existing ones only where the start behaviour changes)
- **Why:** T3 stopped at AC5 (see `docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md` (on branch `orch/0027-t3-camera-api`, draft PR #50: `git fetch origin orch/0027-t3-camera-api && git show FETCH_HEAD:docs/handoffs/2026-12-03-0027-t3-camera-api--codex-to-lead.md`)). A recording waits for the next keyframe, so video can start seconds after the audio take. The human chose a pre-roll buffer.
- **Acceptance:** spec AC5 (revised), service side. Recording starts from the most recent keyframe at or before the requested start, so there is no pending wait for the next keyframe. The take-start offset is stored with the file and returned to the caller.

### T3: API, presets and record-with-take
- **Depends on:** T1, T2, 0030 (#40) merged
- **Owns:** camera routes in `visualz/server/__init__.py`, wiring in `visualz/__main__.py`, preset storage (6 positions by default) in state, the recorder take hook
- **Acceptance:** AC4 and AC5 end to end; AC8 preset storage and migration

### T4: Live effects layer
- **Depends on:** T1, and 0024 merged
- **Acceptance:** AC3 and G4

### T5: Camera UI
- **Depends on:** T3, and 0028 (UI split)
- **Owns:** `web/js/camera.js`
- **Acceptance:** AC4 and AC7 in the UI

### T6: Hardware check on videopc
- **Route:** the human and the lead
- **Acceptance:** AC1–AC7

## Merge order
T1 ∥ T2 → T7 → (#40) T3 → (0024) T4 → (0028) T5 → T6
