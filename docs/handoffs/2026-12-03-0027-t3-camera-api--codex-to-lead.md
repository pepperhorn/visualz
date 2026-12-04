# Handoff: 0027-t3 — Camera API and audio-take link (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027](../specs/0027-tiny-live-feed.md) · **Plan:** [T3](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t3-camera-api
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-18ba8cf4-2c84998f457b6667
- **PR:** https://github.com/pepperhorn/visualz/pull/50 (draft)
- **Base:** merged origin/main, including T7 #51 at 4ce4e66
- **Port:** 5473 (unused)
- **Status:** ready for review (fix round 4: redesign)

## Goal and context
Deliver stage wiring, PTZ control with a dead-man stop, six saved positions and linked video recording. [Dispatch and acknowledgements](2026-12-03-0027-t3-camera-api--lead-to-codex.md), [capture contract](2026-12-03-0027-t1-capture-service--codex-to-lead.md), [PTZ contract](2026-12-03-0027-t2-ptz-control--codex-to-lead.md), [T7 pre-roll contract](2026-12-03-0027-t7-recording-preroll--codex-to-lead.md).

The initial docs-only handback correctly blocked on the original 100 ms simultaneous-start requirement. The human revised AC5 and T7 supplied pre-roll; this implementation consumes that interface. Physical offset accuracy remains T6.

GBrain pages consulted: `projects/visualz-https-control-0030` and `projects/visualz-dmx-engine-safety-pr-37`. The resumed search for `visualz preroll` had no keyword matches. Repository docs govern this task.

## Scope and files owned
- `visualz/server/__init__.py`: HTTP/WS route integration, connection ownership, hold timestamps and recorder subscription. `visualz/camera/service.py`: camera commands, workers, dead-man and recorder-event processing (new module authorized in review fix round 1).
- `visualz/__main__.py`: opt-in live capture configuration, injection into the existing still worker, control startup/cleanup and server wiring.
- `visualz/schema/{defaults.json,settings.json,migrations.py}`: six named pan/tilt/zoom slots, camera settings version 1, record-with-take flag and state migration 4 → 5.
- `visualz/recorder/service.py`: monotonic take-start time and bounded start/stop events exposed through the existing recorder status/WebSocket. `visualz/recorder/api.py` publishes the final stop event before closing its WebSockets on graceful shutdown. No recorder transport routes changed.
- New tests: `tests/camera/test_camera_api.py`, `tests/recorder/test_take_events.py`, `tests/schema/test_camera_positions.py`, `tests/server/test_camera_take_link.py` and `tests/server/test_camera_video_span.py` and `tests/camera/test_take_lifecycle.py`.
- Allowed existing-test exception: `tests/state/test_visual_modes.py` compares its migration result against `SCHEMA_VERSION` rather than literal 4, because adding the camera default advances the state version to 5. No behavior assertion removed.
- Own T3 handoffs only. No UI, renderer, GL, DMX, deployment or other docs changed. PTZ has additive readable/write-only capability flags and a cache of successful hardware writes; status exposes the last written values without reading write-only controls. Capture has additive final-file verification: hash the first selected relay video payload, compare it with ffprobe’s first packet hash after finalization, and expose `first_video_frame_verified` / `first_frame_verification_error`. It also streams finalized packet timestamps with bounded memory to report actual `video_start_monotonic`, `last_video_frame_monotonic`, `video_end_monotonic` and `video_span_error`. Linked Stop waits up to 500 ms for an observed video PTS at or beyond its requested stop time, without assuming a nominal frame duration; final file verification remains authoritative. Packet counting and all existing capture state transitions remain intact; slow probing stays outside the state lock.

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
| `start_recording` | `{}`; manual video. Rejected while a linked take holds the camera |
| `stop_recording` | `{}`; stops manual video only. Stop a linked take from the recorder or by turning the link off |

Commands acknowledge bounded worker submission with `{queued:true}`. Worker completion or errors appear in `camera_control.last_action` / `command_error` or `video.command_error`. Runtime command results still carry normal correlation IDs. Range/step clamping and the global 20 Hz write limit stay in PTZController. One shared per-axis capability filter handles polling, absolute set, hold, recall and save. Explicit unsupported writes fail; recall uses readable/writable axes and reports skipped axes; Save preserves slots for unreadable axes. Write-only controls report cached successful writes rather than being read.

GET `/api/stage/status` and existing telemetry expose (shape revised in round 4):
- `camera_control`: PTZ availability, control ranges/defaults/steps, current `values`, motion/gone/closed/stop-pending state, device error and last command error.
- `video` top level: live capture truth from Service: capture health (`streaming`, `capture_error`, pre-roll, frames, dropped frames, restarts) and the file capture currently holds or last finalized (`recording`, `file`, elapsed, size, free bytes, `recording_error`, T7 offset/clock/fallback fields). A take outcome never overwrites these.
- `video.manual`: `{state, reason, file, error}` for the latest manual recording; `state` is `starting`, `recording`, `stopping`, `stopped` or `failed`. `null` before the first one.
- `video.take`: the latest linked take. `take_phase` is `armed`, `starting`, `recording`, `stopping`, `finalized`, `failed` or `interrupted`; `take_error` gives the reason, `take_late` marks a take linked after it began. Coverage fields (`take_covered`, `coverage_state`, `coverage_error`, `take_start_at`, `take_stop_at`) and the file's verification fields are live while the take holds capture and frozen once it is terminal. Coverage stays `pending_verification` while recording or finalizing. `take_covered:true` requires the `finalized` phase, successful finalization, positive verified packet count, a matching first video payload, valid first-frame timing and nonnegative offset without fallback, and a file interval spanning `take_start_at` through `take_stop_at` (first frame no later than start; last frame plus its duration reaches stop).
- `video.linked_take` (open take id or `null`), `video.take_results` (latest 32 terminal summaries), recorder `link_error` and worker `command_error`.
- Existing `camera` still-worker status is preserved.

Settings at `settings.camera`: `version:1`, six `positions` objects `{name,pan,tilt,zoom}`, and `record_with_take:false` by default. Use the existing settings PATCH route to enable linking or edit positions; presets are validated and persisted by Store.

## Wiring and decisions made
- Live capture is opt-in: `python -m visualz --live-camera /dev/video0 --recording-uuid <VZREC-UUID>`. Defaults use Tiny H.264 and its ALSA scratch mic. For a generic MJPEG camera use `--camera-format mjpeg --camera-microphone ''`. Without `--live-camera`, the existing still-only path remains active. Deployment configuration and hardware runs belong to the lead/T6.
- `--recorder-url` defaults to `http://127.0.0.1:5212`; the take link requires a loopback URL because monotonic timestamps must share the same host clock. Both stage and recorder need this code deployed.
- PTZ execution and capture I/O use separate queues/workers. An independent watchdog stops expired holds even if a position save or recording setup is blocked. HTTP/WS receipt stamps the deadline before the stage queue; a delayed hold cannot start motion after expiry. WS holds also carry a per-connection token, checked under the same lock as starting motion. Disconnect invalidates that token and immediately stops its active hold; it cannot stop a different connection’s hold. Release invalidates queued motion and requests zeros. Controller startup/reconnect zeros speed controls; shutdown closes PTZ and capture after workers exit. Recoverable failed zeros remain PTZController's responsibility and retry path; physical stop cannot be confirmed after device removal.
- The recorder captures `time.monotonic()` under its lock when it enters `recording`, before accepting take samples. The Stop event carries the actual monotonic `stop_at`. It publishes a session ID and 64 sequenced start/stop events (32 complete takes), including error-induced stops. Close marks the recorder closing before waiting for the transport operation; a take still arming is aborted before publishing start. An already-published start is finalized with a stop before writer exit. Pause/resume retain the same start and do not split the video.
- The existing recorder WebSocket transports full snapshots at 10 Hz. Graceful recorder shutdown sends its final stop event before retiring that transport. Round 4 replaced snapshot coalescing with an ordered inbox; see "Fix round 4". No recorder HTTP request is sent by the stage.
- A take start passes its exact ID, monotonic `start_at` and the audio writer’s allocated filename timestamp to Service. The timestamp is returned explicitly with the writer result, extracted from its canonical name (including a gig prefix or collision suffix); it is never resampled after slow arming. This keeps the writer outside this task’s file ownership unchanged. Video/sidecar naming and pre-roll remain entirely in T7. The controller retains up to 64 runtime take records without evicting an open take. Take and manual-recording states are defined in round 4. Existing video/offset sidecars remain unchanged. `capture_error` is live; `recording_error` belongs to the file.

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
None for the software scope. T6 still measures physical media clock accuracy, motion and hardware performance on videopc. A recorder disconnect stops owned linked video even without a stop event; an interrupted take is not silently resumed into another file. Hardware qualification remains T6.

## Receiver ack
Lead acknowledges through the ledger; implementer does not edit it.

## Return
- **Outcome:** done; ready for independent review.
- **Verification output:**
  ```text
  $ TMPDIR="$PWD/.venv/task-tmp" .venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest
  All checks passed!
  ================= 909 passed, 278 skipped in 213.85s (0:03:33) =================
  ```
  All 55 task cases ran (round 4; the oracle is one case). Remaining skips require optional browser/display/media capabilities. No hardware or real recording filesystem was used.
- **orch-deslop:** round 4 cleanup is recorded under "Fix round 4". Final verification passed on the exact code: 909 passed, 278 skipped.
- **Follow-ups:** T5 consumes the command/status contract above; lead configures live-camera flags and restarts both services for T6. Hardware timing accuracy is not claimed by the fake-media tests.
- **For GBrain (lead to promote):** monotonic take timing travels through the recorder's existing WebSocket event history; motion deadlines must remain independent of recording and settings I/O.

## Fix round 1
- **Review:** [r1](https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6181788655), reviewed head `5e624f87705d0bd6d3dbecbe8d1cbb483943309b`.
- **Findings 1–2:** connection-owned holds reject queued work after WS disconnect, under the motion lock. Recorder close serializes with arming, rejects later starts and pairs published starts with stops. The stage stops linked video on process/connection loss.
- **Finding 3:** enable-time tracking preserves the event cursor and replays newly enabled short takes, while excluding already-completed older takes.
- **Finding 4:** coverage is confirmed only from a finalized, error-free recording with positive video packets and a first encoded packet matching the pre-roll frame. Zero-packet and mismatched-first-packet probes cannot claim coverage; raw offsets remain visible.
- **Finding 5:** linked filenames use the writer’s original timestamp even when arming crosses a second boundary.
- **Finding 6:** omitted read-only speed axes are skipped; explicit nonzero motion on those axes still fails. Writable pan remains usable.
- **Finding 7:** camera workers now live in `visualz/camera/service.py`; HTTP retains transport integration.
- **Regressions:** stage-queue and worker-queue holds after disconnect; active-owner isolation; gated real HTTP/WS shutdown during arming; recorder loss without stop; immediate completed take after enable; older-take exclusion; real capture with zero-packet and mismatched-first-packet probes; slow arming timestamp; writable pan with read-only tilt.
- **Verification / orch-deslop:** Ruff clean; final full suite **889 passed, 278 skipped in 203.73s**. All 35 task cases passed separately too. Real ffmpeg checks with the existing synthetic camera fixture confirmed matching first-packet hashes after finalization for H.264 (49 video packets) and MJPEG (14 video packets). No hardware accuracy claim changes. Scope remains the original owned files plus the authorized `visualz/camera/service.py`; the audio writer file is unchanged.

## Fix round 2
- **Review:** [r2](https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6182031483), reviewed head `1f0960c47db67da3beaadbee7d2cf56a4537ac21`.
- **Finding 1:** `Control.readable` recognizes WRITE_ONLY (0x40). PTZ records successful hardware writes and rejects direct reads of unreadable controls before any ioctl. Polling reads only readable controls and reports cached write-only values. Real read/write fault cleanup and the single write limiter remain unchanged.
- **Finding 2:** recorder stop events carry `stop_at`. Capture streams the finalized file’s video packet PTS/duration through a 30 s bounded probe with bounded memory and maps them using the verified first video packet. Coverage requires both ends of the complete take to lie in the video interval. Stop optionally drains relay input for at most 500 ms; this cannot establish coverage without final-file evidence. Raw offsets and actual start/end remain visible for clipped files.
- **Finding 3:** snapshots and disconnects are processed in arrival order. Adjacent same-session snapshots coalesce without crossing EOF. Received start/stop pairs finish normally even if EOF arrives while the consumer is busy; only a still-open take becomes interrupted. Input is bounded; overflow reports an explicit error. Each event is handled independently: failed starts/stops and event-log gaps cannot discard retained later takes. Failed-start outcomes remain visible in take history.
- **Finding 4:** absolute, hold, recall, Save and polling use one capability selector. Recall filters unreadable or read-only axes, moves the remaining axes, and reports `skipped_axes`; it errors cleanly if none qualify. Save can read read-only axes, skips unreadable axes without overwriting their saved values, and explicit absolute/hold writes still reject unsuitable axes.
- **Regressions:** repeated write-only holds survive polling and expose successful write values; mixed read-only/write-only Save, recall and absolute operations; real one-frame MP4 intervals before start, clipped before stop and covering the whole take; real WS final completed snapshot plus EOF with a blocked consumer.
- **Verification / orch-deslop:** Ruff clean; final full suite **895 passed, 278 skipped in 213.62s** after cleanup. All 41 task cases are included. Real ffmpeg H.264 and MJPEG checks confirmed measured finalized video intervals span the requested full take (49 and 14 video packets respectively). The packet-span probe is bounded to 30 seconds and streams output with bounded memory; missing or invalid timestamps cannot establish coverage. Only owned files changed. Hardware clock accuracy remains T6.

## Fix round 3
- **Review:** [r3](https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6182247136), reviewed head `bee20921cf3a9c89b691f51de4399103fcbccc8c`.
- **Finding 1:** explicit per-take arming/recording/finalizing and terminal states isolate failures. The event loop catches individual take failures and continues later events before EOF. Failed starts and failed finalization have their own retained result/error. A received Stop is tracked even for an already-failed take. Event-log gaps also continue through retained complete takes, and missing starts receive an explicit failed outcome.
- **Finding 2:** Stop waits for `last_relay_frame >= stop_at`, without adding a guessed frame interval. The 500 ms wait remains outside `Service._lock`; known capture faults/closing still end the wait. The deterministic real-mux test gates the waiter after 0/33 ms frames, injects the 67 ms frame while Stop waits for 66.2 ms, and verifies all three packets and the 100 ms file end.
- **Finding 3:** capture status separates live `capture_error` from `recording_error` and signals completed file finalization. The controller stores a copied terminal result once, including coverage, verification and endpoints. Later polls publish live capture health alongside that fixed result. A spontaneous recording failure is captured once as failed; recorder Stop, disconnect, replay or later camera recovery cannot revise it.
- **Lifecycle matrix:** 18 table-driven scenarios inject recorder disconnect or camera unplug at arm, start, start failure, stop, finalise and after finalization. Early stages cover both already-completed logs and still-open takes. Every scenario checks exactly one terminal transition per take, retained completed takes, processing of an unrelated later take, and unchanged terminal results after repeated faults/replays.
- **Other regressions:** one snapshot with failed A start or Stop followed by completed B and EOF; event-log gap followed by completed B; real MP4 owner exit during recording versus after finalization.
- **Verification / orch-deslop:** Ruff clean; final full suite **919 passed, 278 skipped in 208.12s**. All 65 task cases ran, including the 18-row lifecycle matrix, first-start/Stop failure isolation, delayed real-mux tail and real owner exits before/after finalization. Cleanup reviewed bounded retention, terminal snapshot copies, active phase publication and fresh live capture telemetry. Only owned files changed; hardware timing and motion remain T6.

## Fix round 4 (redesign, Claude Opus)
- **Review:** [r4](https://github.com/pepperhorn/visualz/pull/50#pullrequestreview-6182578426), reviewed head `ee45ee0cf27a76d146b3a3a96ba78e669bad9f62`. The human approved a redesign of the take link in `visualz/camera/service.py`. PTZ, saved positions, the covering-frame wait and the coverage definition are unchanged. Only `visualz/camera/service.py` and camera/server tests changed in this round; no capture, recorder or server code changed.
- **Ordered inbox.** Every input that can change recording ownership is one item in a single deque, applied by the recording worker one at a time in arrival order: recorder `event`, `session` (new recorder process), `gap` (events missing from the recorder's window), `open` (see below), `disconnect` (EOF), `link` (setting toggled, stamped with the enable time), `manual` start/stop, and `shutdown`. Receipt (`recorder_status`, `recorder_disconnected`, the Store subscriber, the two commands, `close`) only appends under `inbox_lock`, with no I/O. Receipt keeps a per-session cursor and appends each event with a higher sequence exactly once; snapshots are never merged, so a rolling window cannot erase an event already received. An event that arrives while the inbox holds 1024 items is not consumed; the cursor stays put and the next snapshot offers it again, or a `gap` item reports it lost. Disconnect and session items are always appended.
- **`open` item.** After a new session, a gap or enabling the link, the first snapshot that carries all its fresh events also appends the recorder's currently open take (if any). Applying it links that take late (`take_late: true`) unless it is already tracked. This replaces the old snapshot-state check for a take already running when the stage connects or the link is enabled.
- **Take state machine.** `TRANSITIONS["take"]`: `armed → starting | failed`, `starting → recording | failed`, `recording → stopping | failed`, `stopping → finalized | failed | interrupted`. `Recording.move` raises on any other transition, so a terminal take cannot be settled twice. Its result is a deep copy taken once in `_settle`. Failed from `armed`: manual video owns the camera, or the start event was lost. Failed from `recording`: capture ended the file on its own. Leaving `stopping`: `interrupted` when cut short (EOF, recorder restart, lost events, link off, a newer take, shutdown), `failed` on a recording error, otherwise `finalized` with coverage computed as before.
- **Manual recording** has its own record and table: `starting → recording | failed`, `recording → stopping | failed`, `stopping → stopped | failed`. One owner holds capture at a time (`capture_owner`). A manual Start is rejected while a linked take holds capture; a linked start while manual video records settles that take `failed` without calling capture. A rejected command never replaces the manual record. Manual Stop no longer stops a linked take (decision: "the other way round" in the brief); the recorder Stop or turning the link off does.
- **Camera faults.** Before each item and after each batch the worker reads capture status. If the current owner is `recording` and capture reports `recording_finalized`, the owner fails with capture's recording error. Only an owner in `recording` is affected; terminal results are never re-read.
- **Shutdown.** `close()` stops intake and appends `shutdown` under the same lock, so every input received earlier is applied first. Applying `shutdown` interrupts an open take ("Stage shutdown") and stops manual video, then the worker exits. If the worker never started, `close()` applies the inbox itself.
- **r4 findings:** (1) a manual Start is preceded by the capture check, so the linked take fails with the camera error before manual video starts; its later Stop and EOF are no-ops (`test_manual_start_after_camera_recovery_settles_linked_take_first`, and with real capture `test_real_capture_manual_start_after_recovery_settles_linked_take`). (2) The refused take is recorded in `video.take` and `take_results`; top-level file status and `video.manual` still show the manual file (`test_rejected_linked_start_keeps_manual_recording_visible`, real capture `test_real_capture_rejected_linked_start_keeps_manual_file_status`). (3) 33 completed takes delivered as 64-event rolling windows to a held worker, then EOF: 66 events queued, all 33 finalized (`test_rolling_window_cannot_erase_received_take_before_eof`). (4) Real worker thread gated while arming A; Stop A, complete B and EOF queued, then `close()`: A and B both finalize and covered, inbox empty (`test_stage_shutdown_drains_queued_stop_and_eof`).
- **Oracle replaces the 18-row matrix.** `test_random_event_orders_match_reference_model` (seed 20261204, 3000 sequences of 1–40 operations): recorder start/stop, delivery, EOF, reconnect, recorder restart (graceful or crash), bursts of 31–33 takes that roll the window, manual start/stop, camera unplug/recover, one-shot capture start failure, partial worker drains of random length, and stage shutdown at the end of every sequence. A test-side receipt spec predicts the inbox and is compared to it before every drain. A reference model written from the rules above predicts each take's exact state and reason, and each manual state. After every drain it checks that the take set and states match, terminal results never change, and running manual video stays visible in status. After shutdown it checks that every take whose start and stop were delivered was applied, and nothing is left open. Injected bugs (no capture check before an item, manual start ignoring the linked owner, linked start ignoring manual video, EOF not interrupting, unplug settling as interrupted, keeping only the latest two events per snapshot, ignoring a lost start, shutdown not stopping manual video) each fail it. Retention (64 records, never evicting an open take) has its own test.
- **Status shape for T5** changed: see the revised `video` description in "API for T5".
- **Verification / orch-deslop:** Ruff clean; full suite **909 passed, 278 skipped in 213.85s** (the 18 matrix rows were replaced by the oracle and 8 targeted tests). The oracle runs in about 13 s. Cleanup removed an unused alias property and a duplicated error helper. Hardware timing and motion remain T6.
