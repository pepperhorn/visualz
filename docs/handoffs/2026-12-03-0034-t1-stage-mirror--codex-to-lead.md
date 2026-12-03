# Handoff: 0034-t1 — Live stage mirror (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0034 · **Spec/plan:** quick task; [dispatch brief](2026-12-03-0034-t1-stage-mirror--lead-to-codex.md)
- **Branch:** orch/0034-t1-stage-mirror
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-45e29853-f92f773e522950f8
- **Base commit:** 2c66c36 (dispatch documents on main)
- **Implementation commit:** 6aed3007de56a7d427370f14528b1e2f84188597
- **Port:** 5541 (no server started)
- **Status:** closed
- **Outcome:** partial — functional implementation complete; Intel hardware performance acceptance pending
- **PR:** draft against main (linked in the final implementation report)

## Goal and scope
Publish the composited stage as a demand-driven JPEG at the existing image route.
Owned changes: `visualz/render/__init__.py`, new `visualz/render/mirror.py`, a small
addition to `visualz/state/runtime.py`, new `tests/render/test_stage_mirror.py`,
and the two 0034-t1 handoffs. No server, main-loop, UI, dependency, or ledger edits.

## What changed
- Engine attaches a before-swap callback to its Context instance and restores it
  on close. Capture runs after the background, scene layers and overlay rendering.
- GPU blit downsizes the final back buffer to 480×270. Only that small RGBA buffer
  reaches the CPU; there is no full-output `glReadPixels`.
- Default 2 fps, configurable through `FPS`/constructor, with a 5 fps cap.
- A daemon thread encodes JPEG quality 70, with one pending frame. A newer capture
  replaces a waiting frame; it never waits for the encoder.
- Runtime tracks only opted-in image names. A fetch, including an initial 404,
  renews demand for 10 seconds. Idle frames perform no GL work or encoding.
- Metadata in `status.images.stage-mirror`: `width`, `height`, increasing `seq`,
  Unix-seconds `captured_at`, and render-thread `capture_ms`, plus the existing
  content type and byte count. Sequence gaps indicate dropped waiting frames.
- Capture errors disable the mirror and preserve stage swapping. Close releases
  GL resources, stops the worker and removes the last published image.

## Acceptance and verification
Functional coverage: rate limit and 5 fps cap; demand start, expiry and restart;
missing-image fetches; stale-frame replacement under a blocked encoder; actual
worker thread; JPEG bytes and metadata; increasing sequence; close and failure;
low-profile disablement. The real GL test exercises a 1080p back buffer with two
colours, correct top/bottom orientation, and black output after blackout.

Exact required verification:
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

Final verification after orch-deslop:
```text
$ .venv/bin/ruff check . && .venv/bin/pytest
All checks passed!
668 passed, 254 skipped in 44.42s
$ xvfb-run -a .venv/bin/pytest
761 passed, 161 skipped, 92 warnings in 91.45s (0:01:31)
$ git diff --stat main...HEAD
Only the owned renderer, runtime, unique test and task handoff files changed.
$ git diff --check
(no output)
```
Browser-dependent tests were skipped because Playwright is unavailable; Xvfb
exercised the real GL tests. Warnings are the existing pygame/pkg_resources
warning and unavailable Xvfb vsync. No post-review code cleanup was needed;
orch-deslop reviewed the code diff and this prose, then verification ran again.

Final 1080p benchmark on llvmpipe (LLVM 21.1.8, 256 bits): first capture 4.873 ms;
11 warm captures averaged 2.844 ms, max 3.731 ms. This measures blit, small RGBA
readback and CPU byte copy on the render thread; JPEG encoding is excluded.
It does **not** meet the Intel target on this software renderer, nor measure
representative show shaders. A previous concurrent run measured 9.811 ms mean,
21.435 ms max, showing that these software timings depend on host load.

## Decisions made / known gotchas
- **Pi/low profile: disabled.** GLES2 lacks core framebuffer downscale blitting.
  There is no full-resolution readback fallback. High-profile hardware requires
  GLES 3; unsupported contexts continue with the mirror disabled.
- GL entry-point loading, framebuffer creation, GPU blit warmup and worker startup
  happen before the show loop. After that, only demanded captures perform GL work.
- The blit/readback is synchronous. JPEG encoding is asynchronous. A small readback
  can still wait for preceding GPU work: this is not a guarantee of sub-ms timing.
- This host has llvmpipe, not Intel hardware. Intel <1 ms and 1080p/60 Hz acceptance
  remain unverified; no videopc access or deployment was attempted. Keep this
  qualification visible in review and before deployment.
- GBrain pages read: **Visualz stage engine merged**, **Visualz overlay renderer
  merged**. Their notes separate off-device tests from physical qualification.

## T2 integration / follow-ups
Poll `GET /api/stage/image/stage-mirror` only while the thumbnail is visible,
about twice a second. Retry the initial 404: that request starts capture. Avoid
HTTP cache reuse (e.g. a cache-busting query), since every request must reach the
route to renew demand. Unsupported/Pi contexts keep returning 404. When polling
stops, capture ends within 10 seconds; the last JPEG remains available while idle.
Blackout mirrors actual output, including the existing option to retain overlays
when only background blackout is enabled.

For hardware qualification, run the new real-GL test on Intel with a display and
inspect `capture_ms` during a representative show at 1080p/60 Hz. This build host
cannot validate vsync. If the <1 ms target fails, use asynchronous PBO readback
before enabling this on the show machine.

## Open questions
None for implementation. Intel performance/vsync qualification remains with lead.

## For GBrain (lead to promote)
The final composition is available immediately before Context.swap; capturing at
the end of Engine.draw misses scene layers and overlays. Missing-image fetches
must renew demand, otherwise a demand-driven feed can never bootstrap.
