# Handoff: 0027-t3 — Camera API and audio-take link (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027](../specs/0027-tiny-live-feed.md) · **Plan:** [T3](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t3-camera-api
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-18ba8cf4-2c84998f457b6667
- **PR:** https://github.com/pepperhorn/visualz/pull/50 (draft)
- **Base:** merged origin/main, including T7 #51 at 4ce4e66
- **Port:** 5473 (unused)
- **Status:** ready for review

## Goal and context
Deliver stage wiring, PTZ control with a dead-man stop, six saved positions and linked video recording. [Dispatch and acknowledgements](2026-12-03-0027-t3-camera-api--lead-to-codex.md), [capture contract](2026-12-03-0027-t1-capture-service--codex-to-lead.md), [PTZ contract](2026-12-03-0027-t2-ptz-control--codex-to-lead.md), [T7 pre-roll contract](2026-12-03-0027-t7-recording-preroll--codex-to-lead.md).

The initial docs-only handback correctly blocked on the original 100 ms simultaneous-start requirement. The human revised AC5 and T7 supplied pre-roll; this implementation consumes that interface. Physical offset accuracy remains T6.

GBrain pages consulted: `projects/visualz-https-control-0030` and `projects/visualz-dmx-engine-safety-pr-37`. The resumed search for `visualz preroll` had no keyword matches. Repository docs govern this task.

## Scope and files owned
- `visualz/server/__init__.py`: CameraAPI workers, stage camera commands, hold timestamps, recorder status subscription and camera/video telemetry.
- `visualz/__main__.py`: opt-in live capture configuration, injection into the existing still worker, control startup/cleanup and server wiring.
- `visualz/schema/{defaults.json,settings.json,migrations.py}`: six named pan/tilt/zoom slots, camera settings version 1, record-with-take flag and state migration 4 → 5.
- `visualz/recorder/service.py`: monotonic take-start time and bounded start/stop events exposed through the existing recorder status/WebSocket. `visualz/recorder/api.py` publishes the final stop event before closing its WebSockets on graceful shutdown. No recorder transport routes changed.
- New tests: `tests/camera/test_camera_api.py`, `tests/recorder/test_take_events.py`, `tests/schema/test_camera_positions.py`, `tests/server/test_camera_take_link.py`.
- Allowed existing-test exception: `tests/state/test_visual_modes.py` compares its migration result against `SCHEMA_VERSION` rather than literal 4, because adding the camera default advances the state version to 5. No behavior assertion removed.
- Own T3 handoffs only. No UI, renderer, GL, DMX, deployment or other docs changed. No additive changes were needed in capture or PTZ libraries.

## API for T5
POST `/api/stage/command` or send the existing WS command envelope, with target `camera`:

| Name | Args |
|---|---|
| `absolute` | Any of `pan`, `tilt`, `zoom` (reported integer UVC units) |
| `hold` | `pan`, `tilt`, `zoom` speeds; omitted axes stop; refresh faster than 500 ms |
| `stop_motion` | `{}` |
| `save_position` | `slot` (0–5); save current hardware values |
| `rename_position` | `slot`, `name` (at most 80 characters) |
| `recall_position` | `slot`, optional `duration` seconds (default 1) |
| `start_recording` | `{}` |
| `stop_recording` | `{}` |

Commands acknowledge bounded worker submission with `{queued:true}`. Worker completion or errors appear in `camera_control.last_action` / `command_error` or `video.command_error`. Runtime command results still carry normal correlation IDs. Range/step clamping and the global 20 Hz write limit stay in PTZController.

GET `/api/stage/status` and existing telemetry expose:
- `camera_control`: PTZ availability, control ranges/defaults/steps, current `values`, motion/gone/closed/stop-pending state, device error and last command error.
- `video`: capture/recording status from Service (elapsed, file, size, free bytes, dropped frames and error), T7 offset/clock/fallback fields, `linked_take`, `take_covered`, `coverage_error`, recorder connection `link_error` and worker `command_error`. A negative offset, pending recording or fallback never claims covered audio start.
- Existing `camera` still-worker status is preserved.

Settings at `settings.camera`: `version:1`, six `positions` objects `{name,pan,tilt,zoom}`, and `record_with_take:false` by default. Use the existing settings PATCH route to enable linking or edit positions; presets are validated and persisted by Store.

## Wiring and decisions made
- Live capture is opt-in: `python -m visualz --live-camera /dev/video0 --recording-uuid <VZREC-UUID>`. Defaults use Tiny H.264 and its ALSA scratch mic. For a generic MJPEG camera use `--camera-format mjpeg --camera-microphone ''`. Without `--live-camera`, the existing still-only path remains active. Deployment configuration and hardware runs belong to the lead/T6.
- `--recorder-url` defaults to `http://127.0.0.1:5212`; the take link requires a loopback URL because monotonic timestamps must share the same host clock. Both stage and recorder need this code deployed.
- PTZ execution and capture I/O use separate queues/workers. An independent watchdog stops expired holds even if a position save or recording setup is blocked. HTTP/WS receipt stamps the deadline before the stage queue; a delayed hold cannot start motion after expiry. Release invalidates queued motion and requests zeros. Controller startup/reconnect zeros speed controls; shutdown closes PTZ and capture after workers exit. Recoverable failed zeros remain PTZController's responsibility and retry path; physical stop cannot be confirmed after device removal.
- The recorder captures `time.monotonic()` under its lock when it enters `recording`, before accepting take samples. It publishes a session ID and 64 sequenced start/stop events (32 complete takes), including error-induced stops. Pause/resume retain the same start and do not split the video.
- The existing recorder WebSocket transports full snapshots at 10 Hz. Graceful recorder shutdown sends its final stop event before retiring that transport. A coalesced latest snapshot retains its bounded event log while disk setup is busy. Normal reconnect replays only unseen sequences. Recorder restart reconciles the active take; event-log overrun stops linked video, reports loss and reconciles on the next snapshot. No recorder HTTP request is sent by the stage.
- A take start passes its exact ID, monotonic `start_at` and wall timestamp to Service. Video/sidecar naming and pre-roll remain entirely in T7. Manual video and linked video have separate ownership: an audio stop cannot stop an unrelated manual video; a conflicting start reports an error. Disabling linking stops an owned linked video, even without another recorder snapshot.

## Acceptance criteria
- [x] AC4 API: fake V4L2 covers absolute range clamping, speed refresh/release/timeout, delayed commands, WebSocket disconnect, save/rename/recall and missing/unplugged/non-PTZ behavior.
- [x] AC5 API: real recorder HTTP/WS with SimCapture and fake ffmpeg verifies linked start/stop, shared ID, exact `start_at`, matching sidecar offset and reported coverage. Short takes between snapshots, reconnect replay, error stops, lost events and fallback status are covered.
- [x] AC8: old versions 0–4 load six defaults without show-state loss; settings persist across restart; existing schema migration expectations remain valid.
- [x] Missing camera and non-PTZ errors remain in status; HTTP and worker threads continue. T1/T2 supervision/device-removal behavior is reused.
- [x] Full verification passed after orch-deslop; output below.

## Verify with
```bash
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
git diff --stat origin/main...HEAD
```

## Open questions
None for the software scope. T6 still measures physical media clock accuracy, motion and hardware performance on videopc. The take link reports connection failure and preserves active video during a recorder outage; unseen stop events reconcile after reconnect. A recorder that never returns requires an operator video Stop.

## Receiver ack
Lead acknowledges through the ledger; implementer does not edit it.

## Return
- **Outcome:** done; ready for independent review.
- **Verification output:**
  ```text
  $ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
  All checks passed!
  ================= 878 passed, 278 skipped in 200.84s (0:03:20) =================
  ```
  All 24 new task cases ran. Remaining skips require optional browser/display/media capabilities. No hardware or real recording filesystem was used.
- **orch-deslop:** reviewed the full diff and prose after the first full pass (875 passed, 278 skipped). Removed repeated local queue imports and the unused recording payload; corrected the worker description. Final verification rerun passed (878 passed, 278 skipped). A separate real-WebSocket shutdown check confirmed delivery of the final recorder stop event.
- **Follow-ups:** T5 consumes the command/status contract above; lead configures live-camera flags and restarts both services for T6. Hardware timing accuracy is not claimed by the fake-media tests.
- **For GBrain (lead to promote):** monotonic take timing travels through the recorder's existing WebSocket event history; motion deadlines must remain independent of recording and settings I/O.
