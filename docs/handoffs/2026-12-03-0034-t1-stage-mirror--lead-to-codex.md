# Handoff: 0034-t1 — Live stage mirror: capture and serve (lead → codex)

- **Date:** 2026-12-03
- **Type:** quick
- **Ledger:** 0034 (suggestion S26, accepted by the human: "build the live s26") · **Spec:** — · **Plan:** — (T1 is the backend here; T2, the UI, follows after 0033 merges)
- **Branch:** orch/0034-t1-stage-mirror · **Worktree:** created by T3
- **PR:** —
- **Base commit:** abf303e
- **Port (if running a server):** 5541
- **Status:** open

## Goal
The operator wants to see on the phone what the projector is showing. The renderer publishes a small JPEG of the **final composited stage output** (visuals plus overlays and scene layers, exactly as scanned out) at a low rate. The control UI can then fetch it from the existing `GET /api/stage/image/{name}` route (`visualz/server/__init__.py:544`). `Runtime.publish_image(name, bytes, content_type, metadata)` already exists (`visualz/state/runtime.py:185`, 2 MiB cap). Today only the camera uses it.

## Files you own
- `visualz/render/**` (the mirror capture), or a new `visualz/render/mirror.py`
- `visualz/state/runtime.py`, only if a small addition is needed (for example, a demand flag)
- new tests `tests/render/test_stage_mirror.py` (unique basename)
- your 0034-t1 handoff files

Don't touch `visualz/__main__.py` or `visualz/server/**` (0030 owns them in #40), or `web/**` (0033 owns it). If the frame loop in `__main__.py` must call into the mirror, put the hook in the renderer or Context instead. If that's truly impossible, say so in the return handoff.

## Acceptance criteria
- [ ] Image name `stage-mirror`.
  - JPEG, default 480×270, quality about 70.
  - Default 2 fps, configurable by constant or setting default, capped at 5 fps.
  - Metadata includes width, height, a monotonically increasing `seq` and a capture timestamp.
- [ ] **Never stalls the stage:**
  - Read back from a small downscaled framebuffer, never full 1080p `glReadPixels`.
  - Read at most once per mirror interval.
  - Do JPEG encoding off the render thread, in a worker thread with a size-1 queue that drops the stale frame.
  - On videopc the stage must still hold its vsync rate (about 60 fps at 1080p). Measure the per-capture cost on the render thread in a test or benchmark and report it. Target: under 1 ms per capture on Intel.
- [ ] **Demand-driven:**
  - If nobody has fetched `stage-mirror` in the last ~10 s, capture stops entirely (zero cost).
  - A fetch restarts it within one interval.
  - Implement this with a timestamp the image route already touches through `Runtime.image()`, or a tiny addition in runtime. Don't edit the server.
- [ ] The image matches what's on screen, including overlays and blackout. Blackout gives a black mirror.
- [ ] It works on the Pi (GLES2, low profile) at a lower default (1 fps), or is disabled there if the read-back cost is too high. Document which.
- [ ] Unit tests with fakes cover: rate limiting, demand start and stop, the drop-stale queue, metadata `seq`, and the blackout frame.
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Notes
- T2, later, adds the control-page view: a sticky, collapsible "Stage" thumbnail polling `/api/stage/image/stage-mirror` while visible. It's not in this task. Note anything T2 needs in your return handoff.

## Receiver ack
I will capture the final stage framebuffer immediately before Context.swap, publish
480×270 JPEGs as stage-mirror through Runtime, and keep encoding in a bounded
worker. Runtime.image() will record demand even on the initial missing-image
fetch. I will change only render files, a small runtime addition, the assigned
new test, and this task's handoffs. Pi capture will be disabled unless its
readback cost can be qualified; Intel timing and vsync require hardware evidence.
GBrain read: Visualz stage engine merged; Visualz overlay renderer merged.
