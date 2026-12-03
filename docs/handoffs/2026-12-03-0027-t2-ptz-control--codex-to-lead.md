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
- `controls` exposes discovered ranges, steps, flags and defaults. `get(name)` reads the current value. `status()` reports capabilities, pending work and the last worker error.
- `set(**values)` and `hold(**speeds)` queue commands; `stop()` cancels motion and immediately zeros all available writable speed controls. Call `stop()` on release and `close()` on shutdown.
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
.venv/bin/ruff check . && .venv/bin/pytest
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
- **What changed:** standalone threaded PTZ controller and 12 tests using packed V4L2 ioctl fakes.
- **Verification output:**

```text
All checks passed!
====================== 674 passed, 251 skipped in 41.33s =======================
```

- **Decisions made:** Interpolated absolute glides use reported units and avoid assuming a speed-to-degrees calibration. Three axes share the global 20 Hz budget, so the final queued targets may drain just after the requested duration. Stops bypass this limit for prompt release, including when switching from a hold to absolute positioning. Stop attempts all available axes even if one ioctl fails. Borrowed descriptors are never closed; callers must keep them valid until controller shutdown.
- **orch-deslop:** reviewed code and prose; normalized formatting to the repository's Python style. No unrelated abstractions or dependencies added. Full verification rerun after cleanup.
- **Out-of-scope issues found:** none.
- **Follow-ups:** T3 should map HTTP/preset data onto the canonical control names, stop on hold release/disconnect and close on shutdown. T6 must verify motion and simultaneous streaming on the actual Tiny and absence of PTZ on the Q2n.
- **For GBrain (lead to promote):** Stop requests need to bypass queued PTZ moves; zero every available speed axis before returning, even if another axis errors.
