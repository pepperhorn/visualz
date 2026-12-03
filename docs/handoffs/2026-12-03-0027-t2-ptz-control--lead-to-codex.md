# Handoff: 0027-t2 — PTZ control library (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0027 · **Spec:** docs/specs/0027-tiny-live-feed.md · **Plan:** docs/plans/0027-tiny-live-feed.md (task T2)
- **Branch:** orch/0027-t2-ptz-control · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 2c656bc
- **Port (if running a server):** 5472
- **Status:** open

## Goal
Deliver plan task T2 exactly as written in the plan: its Owns, Acceptance and Notes sections are your scope and your acceptance criteria. The spec's "Measured on videopc" section has the real Tiny formats and control ranges.

## Context you need
- Spec: `docs/specs/0027-tiny-live-feed.md`, especially the Goals, Constraints and Acceptance criteria.
- Plan: `docs/plans/0027-tiny-live-feed.md`, task T2.
- The existing still-camera worker is `visualz/camera/__init__.py`. It handles UVC discovery through VIDIOC_QUERYCAP and its picture-set behaviour must be preserved.
- Stack: ADR 0002 (`docs/decisions/0002-native-renderer.md`). Use apt packages only, no new Python dependencies, and keep the code compatible with Python 3.11.

## Scope
- **In:** plan task T2.
- **Out:** HTTP routes, `visualz/__main__.py`, state schema, `web/**`, renderer, recorder (T3–T5).
- **Files you own:** listed under the plan task's Owns, plus your own 0027-t2 handoff files.
- **Do not touch:** anything else. In particular, don't touch `visualz/server/**` or `visualz/__main__.py`, because 0030 (#40) is editing them.

## Acceptance criteria
- [ ] Plan T2 acceptance is met.
- [ ] Tests use fakes (a fake ffmpeg and a fake V4L2). No real camera is needed.
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Known gotchas / decisions already made
- Name test files uniquely (for example `test_capture_service.py`, `test_ptz.py`). pytest module basenames clash across folders.
- videopc runs Python 3.14. The Pi runs 3.11.
- Six saved positions by default (decided by the human). The camera mic is recorded as a reference track in the video file (decided by the human).

## Open questions
None.

---
## Receiver ack
I will implement V4L2 control discovery, range/step normalization, coalesced 20 Hz writes, hold start/stop and timed position glides in `visualz/camera/ptz.py`, with fake-ioctl tests in `tests/camera/test_ptz.py`. I will preserve the still-camera worker and leave API, state and UI integration to T3. No open questions.

---
## Return
