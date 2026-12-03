# Handoff: 0027-t2 — PTZ control library (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0027 · **Spec:** [0027](../specs/0027-tiny-live-feed.md) · **Plan:** [T2](../plans/0027-tiny-live-feed.md)
- **Branch:** orch/0027-t2-ptz-control
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-8f28a564-cce2b1bbab0dd5d4
- **PR:** https://github.com/pepperhorn/visualz/pull/42
- **Base commit:** 406c626
- **Port:** 5472 (unused)
- **Status:** closed

## Goal
Deliver the standalone V4L2 PTZ library for task T2. Implementation is complete; API, UI and hardware qualification remain in the later plan tasks.

## Context you need
- [Dispatch and receiver acknowledgement](2026-12-03-0027-t2-ptz-control--lead-to-codex.md).
- [Native renderer ADR](../decisions/0002-native-renderer.md).
- `PTZController(device)` accepts a path or a borrowed integer descriptor. A path opens a control-only handle; neither form configures or claims capture buffers.
- `controls` exposes discovered ranges, steps, flags and defaults. `get(name)` reads the current value. `status()` reports capabilities, pending work, failed zero-write axes in `stop_pending`, shutdown progress in `closing`, and the last device error. A terminally unavailable descriptor reports `gone=True`, `closed=True` and `moving=None`; this does not confirm a physical stop.
- `set(**values)` and `hold(**speeds)` queue commands; hold updates change only the supplied axes in place through the same limiter; `stop()` cancels motion and immediately attempts zeros for every writable speed control. Failed axes remain `stop_pending` and retry on worker ticks; new motion is rejected until all zeros succeed. Call `stop()` on release and `close()` on shutdown.
- `glide(position, duration=1.0)` accepts a mapping keyed by `pan_absolute`, `tilt_absolute`, `zoom_absolute`. It normalizes targets and interpolates absolute values from the device's current values. It does not store presets.

## Scope
- **In / files owned:** `visualz/camera/ptz.py`, `tests/camera/test_ptz.py`, this return document and the receiver acknowledgement in the dispatch document.
- **Out / do not touch:** camera still worker, capture service, HTTP routes, main, state, renderer, recorder and web UI. No other files changed.

## Acceptance criteria
- [x] Query standard PTZ and measured image control IDs through QUERYCTRL; read/write through G_CTRL/S_CTRL.
- [x] Clamp to the reported range and snap to the step anchored at the minimum.
- [x] Coalesce latest values with a global 20 Hz ordinary-write limit.
- [x] Recall a position through interpolated absolute steps; hold start/stop and immediate zero-speed stop.
- [x] Borrow an already-open descriptor without opening/closing it or touching streaming configuration.
- [x] Report `no PTZ` for image-only/empty cameras; skip disabled controls and reject writes to read-only controls.
- [x] Fake-V4L2 tests cover clamping, coalescing, timing, glide, cancellation, motion-mode switches, worker errors and descriptor cleanup. No camera or ffmpeg needed for T2.

## Verify with
```bash
.venv/bin/ruff check . && TMPDIR=/var/tmp .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- Python 3.11 verified; no dependencies added.
- GBrain searched for `visualz` and `visualz PTZ Tiny`. No PTZ-specific keyword matches. Background page consulted: “Visualz stage engine merged” (`projects/visualz-stage-engine-pr-12`); repository spec and plan govern this task.
- Hardware streaming and glide smoothness still need T6 on videopc.

## Open questions
None.

## Receiver ack
For the lead: acknowledge through the ledger; do not edit this branch's handoff.

## Return
- **Outcome:** done
- **Commits:** receiver acknowledgement `b311e0a`, followed by the PTZ implementation and this handoff.
- **What changed:** standalone threaded PTZ controller and 37 tests using packed V4L2 ioctl fakes.
- **Verification output:**

```text
All checks passed!
====================== 699 passed, 251 skipped in 54.33s =======================
```

- **Decisions made:** Interpolated absolute glides use reported units and avoid assuming a speed-to-degrees calibration. Three axes share the global 20 Hz budget, so the final queued targets may drain just after the requested duration. Stops bypass this limit for prompt release, including when switching from a hold to absolute positioning. Stop attempts all available axes even if one ioctl fails, retains failed axes, and retries them before any ordinary write. Read failures trigger the same cleanup. Idle and glide-to-glide requests issue no immediate writes; their absolute targets share the normal limiter. Borrowed descriptors are never closed; callers must keep them valid until controller shutdown.
- **orch-deslop:** reviewed code and prose; normalized formatting to the repository's Python style. No unrelated abstractions or dependencies added. Full verification rerun after cleanup.
- **Out-of-scope issues found:** none.
- **Follow-ups:** T3 should map HTTP/preset data onto the canonical control names, stop on hold release/disconnect and close on shutdown. T6 must verify motion and simultaneous streaming on the actual Tiny and absence of PTZ on the Q2n.
- **For GBrain (lead to promote):** Stop requests need to bypass queued PTZ moves; attempt every speed axis, retain failed zeros for retry, and block new motion until they succeed.

## Fix round 1
- **Reviewed head:** `279d2c0cd2874552c3e471ac68e6486ff0438086`.
- **Root causes:** public G_CTRL failures did not run motion cleanup, failed zeros were dropped, and every glide request unconditionally issued three immediate zeros.
- **Changes:** read and worker-write errors cancel motion and request all speed zeros. Each failed axis stays stop-pending until a successful zero; retry passes run before ordinary writes. Switching from a live hold to absolute positioning stops it and removes its queued speed axes. Idle/glide supersession performs no redundant zeros and replaces old targets.
- **Shutdown:** close makes up to three synchronous stop passes. If any zero still fails, it raises, retains the descriptor and keeps the worker retrying. Once zeros succeed the worker closes the owned descriptor and exits. With `autostart=False`, tick or close must be called again for recovery. Persistent recoverable errors remain visible as stop-pending; physical stopping cannot be confirmed until a zero ioctl succeeds. Terminal device-removal handling is described in fix round 3.
- **Regression coverage:** nonzero holds followed by read/write errors, transient stop failures across all axes, partial failures, failed hold replacement with queued motion, failed glide reads, shutdown retry/recovery, and 50-request idle and superseding glide bursts using a speed-capable fake.
- **orch-deslop:** reviewed the full owned diff and return prose; removed duplicate cancellation calls and retained the motion state required for these failures. Full verification rerun passed: Ruff clean, 684 passed and 251 skipped.

## Fix round 2
- **Reviewed head:** `1f37f8176ce72f06771fdd5293c91c2c48815200`.
- **Root cause:** the speed-command branch called `_request_stop()` for every update to an active hold. The new regression reproduced 68 writes in the first second before the fix.
- **Change:** removed that stop call. Speed and direction updates now replace queued targets in place through the existing global 20 Hz limiter. Explicit release, fault cleanup, hold-to-absolute transitions and stop retries retain their existing behavior.
- **Regression:** 10 ms hold updates with 1 ms ticks issue at most 20 ordinary writes per second, with no intermediate zero. An explicit stop clears a queued update and prevents it from restarting motion. The two existing supersession-error tests now use a hold-to-absolute transition so they continue testing stop-error recovery rather than ordinary speed updates.
- **orch-deslop:** reviewed the two-line implementation removal, regression and prose; no further cleanup needed. Verification rerun recorded in the Return section. The default shared `/tmp` run hit EDQUOT in 12 unrelated state tests (673 passed, 251 skipped); a second run hit EDQUOT writing its log to `/tmp`. The final rerun uses `TMPDIR=/var/tmp` with its log also under `/var/tmp`, without source changes.
- **Final verification:** `.venv/bin/ruff check . && TMPDIR=/var/tmp .venv/bin/pytest` passed: Ruff clean; 685 passed, 251 skipped in 61.43s. Only the owned PTZ files and return handoff changed.

## Fix round 3
- **Reviewed head:** `e48c52c6e93cf47ad0361f71723bb01253e7bcb0`.
- **Root cause:** stop retries treated removal of the device as recoverable, leaving an unusable owned descriptor and worker alive forever.
- **Change:** `ENODEV`, `ENXIO`, `ESHUTDOWN` and `EBADF` end the controller. Pending motion and stop retries are cancelled, only an owned descriptor is released, and the worker exits. Status retains the device error and reports `gone=True`, `closed=True`, `moving=None` rather than claiming a confirmed stop. Close does not raise for a removed device. Read/write and retry paths also detect removal. Motion commands cannot queue work after a terminal stop result.
- **Recoverable errors:** `EBUSY`, `EAGAIN`, `EINTR` and other nonterminal failures still keep failed zeros pending for retry.
- **Regression coverage:** unplug during a nonzero hold for both owned and borrowed descriptors across all four terminal errors; recoverable stop errors followed by recovery; removal detected during reads, writes and stop retries.
- **orch-deslop:** reviewed code, tests and prose; no unrelated changes. Full verification rerun recorded in the Return section.
- **Final verification:** Ruff clean; 699 passed, 251 skipped in 54.33s with `TMPDIR=/var/tmp`. The 37 PTZ cases pass. Only the owned PTZ module, its tests and this return handoff changed in this round.
