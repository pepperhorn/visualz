# Handoff: 0034-t1 — Live stage mirror (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0034 · **Spec/plan:** quick task; [dispatch brief](2026-12-03-0034-t1-stage-mirror--lead-to-codex.md)
- **Branch:** orch/0034-t1-stage-mirror
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-45e29853-f92f773e522950f8
- **Base commit:** 2c66c36 (dispatch documents on main)
- **Initial implementation:** 6aed3007de56a7d427370f14528b1e2f84188597
- **Fix round 1:** c396a37e42f97ed6cfbcc601af832dd5a5d52bc6 (reviewed base 1e49a15)
- **Port:** 5541 (no server started)
- **Status:** closed
- **Outcome:** partial — functional implementation complete; Intel hardware performance acceptance pending
- **PR:** https://github.com/pepperhorn/visualz/pull/44 (draft)

## Goal and scope
Publish the composited stage as a demand-driven JPEG at the existing image route.
Owned changes: `visualz/render/__init__.py`, new `visualz/render/mirror.py`, a small
addition to `visualz/state/runtime.py`, new `tests/render/test_stage_mirror.py`,
and the two 0034-t1 handoffs. No server, main-loop, UI, dependency, or ledger edits.

## What changed
- Engine wraps its Context instance swap and restores it on close. GPU downscale
  follows background, scene layers and overlays, before the original swap; CPU
  readback of the mirror FBO runs after the original swap returns.
- GPU blit downsizes the final back buffer to 480×270. Only that small RGBA buffer
  reaches the CPU; there is no full-output `glReadPixels`.
- Default 2 fps, configurable through `FPS`/constructor, with a 5 fps cap.
- A daemon thread encodes JPEG quality 70, with one pending frame. A newer capture
  replaces a waiting frame; it never waits for the encoder.
- Runtime tracks only opted-in image names. A fetch, including an initial 404,
  renews demand for 10 seconds. Idle frames perform no GL work or encoding.
- Metadata in `status.images.stage-mirror`: `width`, `height`, increasing `seq`,
  Unix-seconds `captured_at`, total render-thread `capture_ms`, `downscale_ms`
  (before swap) and `readback_ms` (after swap), plus the existing
  content type and byte count. Sequence gaps indicate dropped waiting frames.
- Runtime returns an image-generation object whose monotonic `expires_at` field
  the renderer reads without acquiring the shared runtime lock. Idle swaps use
  one deadline comparison and the original swap, with no GL or queue operations.
- Capture errors disable the hook until restart and enqueue worker teardown. The
  render thread stores the exception tuple without formatting or logging it, and
  does not acquire Runtime's lock or join the worker. The worker reports it once.
- Explicit close retires the generation and removes its image under the same
  Runtime lock as publication. It may wait for an in-flight publication; failure
  disablement never takes that path. GL resources are released on Engine.close.
- Publication retains the owner generation with its image and metadata. A
  lock-free retirement intent immediately hides that generation from image and
  status readers, even if an in-flight write passed its guard before retirement.
  The worker performs final locked removal after finishing its in-flight work.
- Non-presenting preview contexts without a callable swap are skipped before GL
  capability checks, mirror allocation or warmup.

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

## Fix round 1
Review r1 on `1e49a15` found synchronous pre-swap readback, a one-second failure
join plus late JPEG publication, and an idle path contending for Runtime's lock.
The lead explicitly selected downscale-before-swap/read-after-swap over a PBO
pipeline for this round. No `__main__.py` or Context source edit was required.

Regression tests cover exact downscale/swap/read ordering; both downscale and
read failures with a blocked encoder and a join trap; a publisher paused after
its closed check and resumed after close; and expired demand while another
thread holds Runtime's lock. The delayed publisher is verified to leave no image
even before the worker's final removal, so cleanup alone cannot mask the race.

Verification after orch-deslop:
```text
$ TMPDIR=/dev/shm/visualz-0034-r1 .venv/bin/ruff check .
All checks passed!
$ TMPDIR=/dev/shm/visualz-0034-r1 .venv/bin/pytest --basetemp=/dev/shm/visualz-0034-r1/deslop
671 passed, 254 skipped in 44.37s
$ TMPDIR=/dev/shm/visualz-0034-r1 PYOPENGL_PLATFORM=egl xvfb-run -l -n 211 -s '-screen 0 1280x1024x24 -nolisten unix -nolock' -e /dev/shm/visualz-0034-r1/xserver.log bash -c 'export DISPLAY=localhost${DISPLAY}; exec .venv/bin/pytest --basetemp=/dev/shm/visualz-0034-r1/egl-full'
764 passed, 161 skipped, 1 warning in 101.29s
$ git diff --check
(no output)
$ git diff --stat main...HEAD
Only owned renderer, runtime, unique test and task handoff files changed.
```
The full diff and prose were reviewed with orch-deslop; no additional code
cleanup was needed. The required default suite ran again after that review.
The remaining warning is pygame/pkg_resources; browser tests need Playwright
and are skipped on this host.

Final software benchmark at 1080p, llvmpipe (LLVM 21.1.8, 256 bits): first capture
7.023 ms; warm mean 3.884 ms, max 9.287 ms. Mean before-swap downscale was
3.664 ms; mean after-swap readback and byte copy was 0.220 ms. `capture_ms` sums
the two measured render-thread phases and excludes swap/vsync waiting and JPEG
encoding. These software numbers do not qualify Intel or representative show
loads; the lead owns videopc measurement.

Default-temp verification attempts were interrupted after `OSError: [Errno 122]
Disk quota exceeded`. Temporary data and logs moved to task-specific `/dev/shm`
paths; no code changes were made for the host quota issue. Plain Xvfb also could
not write `/tmp/.tX211-lock`, and the subsequent full GL run failed with
`Attempt to retrieve context when no valid context`. The successful GL probe
used explicit `PYOPENGL_PLATFORM=egl` and authenticated Xvfb over TCP with
`-nolisten unix -nolock`; the default suite does not need an X server.

## Fix round 2
Review r2 on `b8feadd` reproduced publication after the in-lock generation guard,
and capture failure blocked by a logging handler. The round-one before-guard
publication test did not cover the first interleaving. This round adds locked
final closure plus owner filtering for immediate, nonblocking retirement on a
capture failure. Actual `generation.closed` changes only under Runtime's lock;
`generation.retiring` records the render thread's lock-free retirement intent.

New regressions pause publication inside Runtime immediately after its guard.
The explicit-close case verifies that close serializes with that publication.
The failure case deliberately allows the late internal assignment, holds the
worker before cleanup, and verifies both public readers hide the image and its
metadata. Tests with a blocked logging sink cover downscale and read failure;
logging runs only on the worker and cannot delay either swap path. The preview
regression traps both GL capability checks and Readback allocation for a context
without swap.

Round 2 code is committed separately from these return notes; see the latest
`fix: retire mirror publications atomically and defer failure logging` commit.

After orch-deslop review, the failure sentinel was moved after the fallback swap
so no queue notification or diagnostic precedes presentation on that path. The
blocking-handler regression also asserts presentation precedes worker logging.

Final verification:
```text
$ .venv/bin/ruff check .
All checks passed!
$ TMPDIR=/dev/shm/0034-r2 .venv/bin/pytest --basetemp=/dev/shm/0034-r2/final
676 passed, 254 skipped in 42.98s
$ TMPDIR=/dev/shm/0034-r2 PYOPENGL_PLATFORM=egl SDL_VIDEODRIVER=offscreen DISPLAY=:offscreen .venv/bin/pytest tests/render/test_stage_mirror.py -q --basetemp=/dev/shm/0034-r2/gl-final
15 passed, 1 warning in 0.68s
$ git diff --check
(no output)
$ git diff --stat main...HEAD
Only owned renderer, runtime, unique test and task handoff files changed.
```
The full default suite ran after the final code adjustment. The EGL run uses a
real SDL offscreen GL context; its warning is pygame/pkg_resources. Browser tests
need Playwright and remain skipped. `/dev/shm` avoids the existing /tmp quota.

Current 1080p llvmpipe benchmark: first capture 8.539 ms; warm mean 1.768 ms,
max 2.164 ms; pre-swap mean 1.573 ms and post-swap mean 0.195 ms. These are
informational software-renderer timings, with Intel qualification still owned
by the lead.

## Fix round 3
Review r3 on `9e83d64` confirmed the round-two fixes and found that Thread.start
failure left a swap hook without a worker. Startup now installs the hook only
after Thread.start succeeds. A worker construction/start exception closes the
mirror, retires its demand generation and frees its readback before propagating
to attach's existing startup-error handler. The original context swap remains
installed. `status.stage.mirror_error` records the startup failure.

The new regression injects a Thread.start exception through the real attach path,
checks the original swap even at the moment start is attempted, verifies closed
readback and retired demand, and then fetches stage-mirror and swaps. The fetch
returns no image and the swap performs zero GPU captures.

Verification after orch-deslop (no further cleanup needed):
```text
$ .venv/bin/ruff check .
All checks passed!
$ TMPDIR=/dev/shm/0034-r3 .venv/bin/pytest --basetemp=/dev/shm/0034-r3/final
677 passed, 254 skipped in 41.28s
$ TMPDIR=/dev/shm/0034-r3 PYOPENGL_PLATFORM=egl SDL_VIDEODRIVER=offscreen DISPLAY=:offscreen .venv/bin/pytest tests/render/test_stage_mirror.py -q --basetemp=/dev/shm/0034-r3/gl
16 passed, 1 warning in 0.78s
$ git diff --check
(no output)
$ git diff --stat main...HEAD
Only owned renderer, runtime, unique test and task handoff files changed.
```
The full default suite ran again after the diff/prose review. Temporary data
still uses /dev/shm to avoid the existing /tmp quota; the EGL warning is the
existing pygame/pkg_resources warning. Browser tests require Playwright and
remain skipped. The latest EGL software benchmark measured 2.204 ms warm mean,
3.778 ms max (pre-swap mean 1.939 ms, post-swap mean 0.265 ms). These software
measurements do not replace the lead's Intel qualification.

## Decisions made / known gotchas
- **Pi/low profile: disabled.** GLES2 lacks core framebuffer downscale blitting.
  There is no full-resolution readback fallback. High-profile hardware requires
  GLES 3; unsupported contexts continue with the mirror disabled.
- GL entry-point loading, framebuffer creation, GPU blit warmup and worker startup
  happen before the show loop. After that, only demanded captures perform GL work.
- CPU readback is synchronous after the original swap, so it can still consume
  time before the next frame begins. Downscale is issued before presentation.
  JPEG encoding is asynchronous. These changes do not guarantee sub-ms timing.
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
cannot validate vsync. The lead will measure Intel on videopc; software-GL
timings are informational.

## Open questions
None for implementation. Intel performance/vsync qualification remains with lead.

## For GBrain (lead to promote)
The final composition is available immediately before Context.swap; capturing at
the end of Engine.draw misses scene layers and overlays. Missing-image fetches
must renew demand, otherwise a demand-driven feed can never bootstrap.
