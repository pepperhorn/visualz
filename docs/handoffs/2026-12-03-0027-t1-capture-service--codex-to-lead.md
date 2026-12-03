# Handoff: 0027-t1 — Capture service (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027](../specs/0027-tiny-live-feed.md) · **Plan:** [T1](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t1-capture-service
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-ec8bf0ed-6f752ce955a5f121
- **PR:** https://github.com/pepperhorn/visualz/pull/49 (follow-up; #43 merged at e5c59bd)
- **Base commit:** 406c626
- **Port:** 5471 (unused)
- **Status:** closed

## Goal
Deliver T1's single-owner UVC capture, snapshots, guarded stream-copy recording and supervision. Dispatch and receiver acknowledgement: [lead-to-codex](2026-12-03-0027-t1-capture-service--lead-to-codex.md).

## Context you need
- [ADR 0002](../decisions/0002-native-renderer.md) governs subprocess and dependency choices.
- [0025 storage contract](../plans/0025-x86-show-host.md) specifies the ext4 VZREC mount and UUID pinning. Recorder internal storage support is still pending; capture implements its guard locally without modifying recorder files.
- GBrain pages consulted: **Visualz x86 setup guide merged (OptiPlex 7040)** and **Visualz recorder installer merged**.

## Scope
- **In / files owned:** `visualz/capture/**`, `visualz/camera/__init__.py`, `tests/capture/**`, own 0027-t1 handoffs. Only these files changed.
- **Out:** server, main wiring, schema, UI, PTZ, renderer and recorder changes. The running-worker regression in `tests/camera/test_camera.py` covers owned-device discovery and unowned-camera snapshots.

## Acceptance criteria
- [x] One supervised camera-owner ffmpeg supplies RGB live frames and encoded video/reference audio.
- [x] Latest-frame replacement and bounded recording queues prevent consumer backpressure from blocking capture. Queue overflow stops recording with an error.
- [x] H.264 stream copy to fragmented MP4; MJPEG stream copy to Matroska; Tiny microphone defaults to ALSA `hw:CARD=Tiny,DEV=0`, encoded AAC in the video file. Set `microphone=None` for cameras without a mic, or supply their ALSA device.
- [x] VAAPI decode attempted for H.264; software fallback and process restart covered with fake ffmpeg.
- [x] Worker uses shared service snapshots when configured, retaining mirror/rotation/brightness, retention, save and delete behavior; old still-only path remains the default.
- [x] Mount/UUID/label/ext4 checks, descriptor validation, exclusive file creation and configurable disk reserve tested. Low-space recording shutdown tested.
- [x] Real ffmpeg with synthetic input confirms H.264/AAC and MJPEG/AAC recordings still probe and decode after killing the recording muxer. No camera or real recording drive used.
- [x] Verification and orch-deslop completed (output below).

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions made
- `Service.start()` / `close()` manage ownership. T3 injects it via `Worker(store, capture_service=service)`; the worker does not start or close the injected service.
- `latest_frame()` returns an owned RGB PIL image or `None`; it never waits for a frame. `snapshot()` returns a copy and rejects missing/stale frames or lock contention. Consumers can modify returned images safely.
- `start_recording(take_id=None, *, take_timestamp=None)` accepts a recorder UUID and an optional exact `YYYY-MM-DD_HH-MM-SS` timestamp. Pass both from T3 for shared names. Standalone names use UTC plus a generated ID. Existing files are never overwritten.
- The capture process continuously emits bounded Matroska clusters and raw RGB on separate pipes. A recording muxer receives cached track headers and subsequent complete clusters; it never opens the camera. H.264 is never re-encoded. Default reserve: 256 MiB, minimum allowed: 16 MiB.
- Status includes streaming/decoder, frame and overwritten-frame counts, restarts, recording/pending/finalizing state, verified video packet count, elapsed time, filename, size, available bytes and errors. Dropped-frame counts describe unconsumed live frames, not recording loss.
- Recording stays pending until a Matroska cluster containing a video keyframe arrives. Stopping before video reaches the output fails validation. T1 does not qualify the AC5 100 ms audio/video alignment requirement; T3/T6 must measure this on the Tiny and address its GOP/probing latency if needed.
- Storage intentionally accepts only UUID-pinned ext4 VZREC at `/srv/visualz-recordings`. No directories or mounts are created. This meets T1's explicit VZREC guard; optional USB selection remains future integration.

## Open questions
None for T1. Hardware CPU/fps, VAAPI support, Tiny/Zoom format behavior and 30-minute recordings remain T6 qualification.

## Return
- **Outcome:** done
- **PR:** https://github.com/pepperhorn/visualz/pull/49 (follow-up; #43 merged at e5c59bd)
- **Commits:** receiver acknowledgement 5b9e0eb; implementation dfee27c, fix round 1 at 431e7e4, fix round 2 at 5d042d1, fix round 3 at 10d2238, fix round 4 at e5c59bd, and fix round 5 on this task branch.
- **Verification output:**
  ```text
  $ .venv/bin/ruff check . && .venv/bin/pytest
  All checks passed!
  ================= 720 passed, 251 skipped in 91.88s (0:01:31) ==================
  ```
  The skipped tests require optional browser/GL/display or media capabilities. All 52 capture tests ran, including real ffmpeg/ffprobe decoded-frame checks for both formats.
- **orch-deslop:** reviewed committed/staged changes and prose; no redundant comments or abstractions to remove. Re-ran full verification.
- **Out-of-scope issues found:** recorder guard currently supports USB only; 0025 T2 still owns that change.
- **Follow-ups:** T3 configures service, UUID, microphone and linked-take timestamp; T6 measures startup alignment and performance on videopc.
- **For GBrain (lead to promote):** stream-copy recording can start without reopening UVC by forwarding complete Matroska clusters with cached track headers. Synthetic H.264 and MJPEG kill tests validate recoverable output containers; hardware qualification remains separate.


## Fix round 1
Review: https://github.com/pepperhorn/visualz/pull/43#pullrequestreview-6163486142 (reviewed 8c5c915).

1. **Video-free success:** time-limited Matroska clusters could start mid-GOP. ffmpeg stream copy discarded non-key video while copying audio, and the original tests checked only declared codecs and decoder exit. The relay now parses SimpleBlock keyframe flags for video track 1 (the first mapped track), holds the recording pending until a keyframe cluster, and sends no audio-only prefix. Finalization probes the pinned output descriptor and requires video packets. A stopped pending take fails. Synthetic tests now use a 120-frame GOP, start mid-GOP, and require decoded frames after both normal stop and muxer kill. A separate test stops before the next keyframe.
2. **Durability:** output flushes packets, MP4 fragments every one second, and Matroska clusters every one second. The recording worker fsyncs the file every second and at finalization. Creating the file fsyncs the containing directory. Regression tests observe active-worker and final file syncs, plus directory sync. This bounds the intended recovery window to a few seconds when storage honors sync; physical power-loss qualification remains T6 and is separate from SIGKILL/container tests.
3. **Camera behavior:** service inventory supplies the owned camera. Discovery skips that path before `os.open`. Explicit unowned devices retain the existing one-shot ffmpeg still path. A running worker test covers both cameras and asserts the owned device is never opened by discovery and only the unowned device is opened for a still.
4. **Frame reads:** both frame accessors try the frame lock without waiting, retain an immutable image reference, then copy outside the lock. Contention returns no live frame or a snapshot busy error. Deterministic tests gate a snapshot copy and separately hold the frame lock while checking both callers finish.
5. **Shutdown:** a dedicated state lock serializes start/closing transitions and process publication. Close binds its join to the current worker and prevents start from clearing its stop event while closing. Only the supervisor terminates/reaps capture, and its pipe reader polls the stop event. The frame pipe stays open until capture is reaped and the frame reader has joined. A gated exiting worker test reproduces the reviewed interleaving, verifies start is rejected during close, and checks a later explicit start/close reaps its new child too. Existing supervision tests also kill capture while recording and check muxer finalization.

Verification after fixes and orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 696 passed, 251 skipped in 71.47s (0:01:11) ==================
```
All 31 capture tests ran. The running-worker test also covers explicit, null and empty device selections. The concurrent stop/close/capture-exit test verifies both capture and recording children are reaped. Diff and prose reviewed under orch-deslop; no redundant code or comments to remove. Only T1-owned files changed.

## Fix round 2
Reviewed head: 431e7e4. Both findings reproduced with failing regressions before the fixes.

- Unexpected camera-owner exit or stall is now latched on the active recording before finalization. Live capture health can recover independently; restarting capture cannot erase the take's failure. Recording-worker errors preserve an earlier failure. The supervision regression kills capture, waits for the replacement to stream, then checks Stop still reports the interrupted take with verified video packets. A failed new start preserves that failure; a successful new take starts with a clear error. A deliberate service close is separately tested and does not fail a valid take.
- Discovery exclusion and snapshot ownership compare `os.path.realpath` results. The running-worker regression uses a real symlink as the service device, with picture sets using the canonical node or automatic selection. Discovery never opens the owned canonical node, and still capture uses the service frame. A genuinely different camera retains its old still path.

Verification after fixes and orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 700 passed, 251 skipped in 71.99s (0:01:11) ==================
```
All 32 capture tests ran. Reviewed the diff and prose under orch-deslop; no unnecessary code or comments to remove. Only T1-owned files changed.

## Fix round 3
Review: https://github.com/pepperhorn/visualz/pull/43#pullrequestreview-6165242448 (reviewed 5d042d1).

- Capture publication/retirement, frame publication, recording publication and logical Stop now use one shared state lock. Each recording retains its exact capture-owner process object. Stop polls that owner and latches failure before setting the take's end flag, so a dead owner cannot become a clean operator stop while the supervisor is delayed. Close uses the same logical-stop helper before intentional capture shutdown.
- Start captures the owner generation with its header, leaves drive/muxer/worker setup outside the frame lock, then rechecks owner identity, process liveness and closing state before committing the take. The prepared recording worker waits on a commit event; it writes nothing until this final check succeeds. A failed setup aborts and reaps the unused muxer/worker, removes the setup file through the pinned directory descriptor and preserves the previous recording object. Discard verifies the exact created inode before unlinking and syncs the directory.
- The audit also checks owner health before publishing a cluster, retires a generation under the lock before reaping it, rejects stale frame-reader publications, makes streaming status reflect actual owner liveness and rejects a muxer that has already exited during setup. Blocking process waits, file cleanup and drive setup stay outside the shared lock.
- Deterministic tests gate stdout EOF after confirmed capture death and invoke Stop before supervisor handling; the failure persists after restart. Start tests gate file creation, muxer launch and recording-worker startup, then kill capture or begin Close and wait for retirement. They require synchronous rejection, removal of the empty file, retention of the previous take and child reaping. Another test rejects an already-dead prepared muxer. Storage tests cover setup-file discard and refusal to delete a replacement inode.

Verification after fixes and orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 709 passed, 251 skipped in 83.42s (0:01:23) ==================
```
All 41 capture tests ran. Reviewed the code and prose under orch-deslop; no redundant comments or abstractions to remove. Only T1-owned files changed. Physical hardware and power-loss qualification remain as listed above.

## Fix round 4
Review: https://github.com/pepperhorn/visualz/pull/43#pullrequestreview-7481724168 (reviewed 10d2238).

- The capture generation now has one explicit state: `starting`, `online`, `failed`, `closing` or `offline`. All transitions run under the shared lock through one helper. Declaring failure atomically changes state and invalidates header/frame publication; retirement and reaping can follow later. Start and Stop use the same owner-health check, which accepts only `online` and also detects an unreported process exit. Closing no longer depends on a separate set of flags in the recording checks. Status includes `capture_state`.
- The live-stall regressions SIGSTOP the fake ffmpeg, wait for the real five-second watchdog, and gate the supervisor after the fault transition but before retirement. The process is still alive. Status is non-streaming, Stop retains the stall on an active take, Start refuses before opening a drive, and a new generation recovers to `online`.
- `RecordingDrive.create()` now rolls back its own exclusive creation when descriptor validation or directory sync fails, while it still owns the descriptor. It uses the inode-checked discard path, closes the descriptor and re-raises the original error; cleanup failures are attached as exception notes. Tests inject both validation and persistent directory-sync failures, verify the same name can be retried after removing the fault, and verify a replacement inode is preserved without hiding the original sync error.

Verification after fixes and orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 714 passed, 251 skipped in 94.99s (0:01:34) ==================
```
All 46 capture tests ran. The earlier Close/setup matrix now accepts the explicit `closing` rejection reason. Reviewed the code and prose under orch-deslop; no unnecessary code or comments to remove. Only T1-owned files changed.

## Fix round 5
Review: https://github.com/pepperhorn/visualz/pull/43#pullrequestreview-6165660437 (reviewed e5c59bd). Implements the human-approved shared-lock design. PR #43 was merged at e5c59bd while this fix was underway. The fix is commit 3865eb5, reviewed through follow-up draft PR https://github.com/pepperhorn/visualz/pull/49; it is not part of the original merge.

The parser now only parses bytes. The per-owner input deadline lives in Service, and the supervisor, Start, Stop and status check that same deadline under `Service._lock`. Timeout comparison and failure publication happen in that single critical section. Pipe selection/reads, process/thread spawning, disk operations and all joins/reaping run outside it. Spawn results and prepared recording workers are rechecked under the lock before publication. Capture launch has a per-generation completion event so Close can wait outside the lock even when thread/process creation is paused.

### State transitions and their lock

| Transition | Decision and publication | Lock held |
|---|---|---|
| Reserve initial launch/restart → `starting` | Bind worker generation; reserve owner state | `Service._lock` |
| Spawn result → owner `starting` | Recheck cancellation/closing; publish process and initial deadline | `Service._lock` |
| Input accepted → deadline refresh / `online` | Recheck owner identity, exit and deadline; parse; publish complete clusters/header and keyframe handoff | `Service._lock` |
| Timeout / process exit / EOF / invalid input → `failed` | Decide fault; invalidate frames/header; latch fault on active take before release | `Service._lock` |
| Owner retirement → `offline` | Invalidate generation before slow reaping | `Service._lock` |
| Prepared take → recording/pending | Recheck owner/deadline and muxer; publish take and release prepared worker | `Service._lock` |
| Pending → receiving video | Recognize keyframe and enqueue its cluster | `Service._lock` |
| Operator Stop / Close → take ending | Check owner/deadline, latch any fault, then set end flag | `Service._lock` |
| Writer/muxer/storage/validation fault → failed take | Record error/end; preserve earlier failure | `Service._lock` |
| Take finalization → finished | Publish size, verified packet count, validation error and finish time | `Service._lock` |
| Rejected prepared take → cancelled | Cancel/release prepared worker; join and discard outside lock | `Service._lock` for cancellation |
| Close → `closing` → `offline` | Logical Stop before closing; publish completed shutdown after waits | `Service._lock` |

`_lifecycle` only serializes API requests during slow preparation/finalization; it does not own health decisions. API lock order is `_lifecycle` then `_lock`. The supervisor releases `_lock` before acquiring `_lifecycle` for cleanup. No join, pipe wait or disk operation holds `_lock`.

Start and Stop therefore linearize either before the watchdog's timeout decision or after its fault publication. If the watchdog is paused between comparison and publication, it still holds `_lock`, so API health checks cannot enter. If the supervisor is paused before deciding, Start/Stop compare the shared deadline themselves and publish the fault before changing take state. The deterministic tests cover both orderings for both operations, check error persistence after restart, and cover Close during thread and process launch with the state lock available and no child left behind.

Verification after fixes and orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
================= 720 passed, 251 skipped in 91.88s (0:01:31) ==================
```
All 52 capture tests ran. Reviewed code and prose under orch-deslop; the PR body now describes the final design instead of repeating prior review rounds. Only T1-owned files changed. Hardware qualification remains pending as listed above.
