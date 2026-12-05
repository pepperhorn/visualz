# Handoff: 0043 — Fix the ~59 fps on videopc: deadline-based frame pacing (S27) (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0043 (S27 fix; the measurement came from 0040 #57 and 0042 #59)
- **Branch:** orch/0043-deadline-pacing · **Worktree:** created by T3
- **Base commit:** current main (e2bf72a or later)
- **Port (if running a server):** 5630
- **Status:** open

## Goal
videopc renders at about 59 fps on a 60 Hz mode (S27). On 2026-12-04 the lead measured it with `--frame-timing`: four 10-second windows of 600 flip intervals each, at 1920×1080p60, with the stage mirror and live camera on.

| fps | p50 interval | p95 | p99 | slow frames (>25 ms) per 600 |
|---|---|---|---|---|
| 58.65–59.10 | 16.71–16.79 ms | 19.4–19.8 ms | 21.0–22.0 ms | 1–3 |

What the numbers show:
- **A slow loop, not missed deadlines:** slow frames are rare, so a missed deadline isn't the cause. The whole loop runs slightly slow: the median interval is about 0.1 ms over 16.667 ms, and the mean is about 16.95 ms.
- **The flip isn't waiting for vblank:** intervals spread evenly between 16.7 and 22 ms instead of clustering at multiples of 16.67 ms. So the flip isn't blocking on vblank, and software pacing sets the rate. The display shows a repeated frame roughly every 60–70 frames, which matches "about one missed vblank per second".
- **The pacing drifts:** `Context.swap()` (`visualz/gl/__init__.py:128–141`) sleeps `frame_period - (flipped_at - last_swap)`, then sets `last_swap = time.monotonic()` *after* the sleep. Every sleep overshoot, and every frame that runs long, carries over into the next frame and is never caught up.

## Scope
- **Deadline-based pacing.** Keep an absolute `next_deadline` and add `frame_period` to it each frame. Sleep until that deadline; for precision, a short coarse sleep followed by a brief spin or yield is fine. If the loop falls more than one period behind, resync to now rather than bursting to catch up. Average fps should then lock to `1/frame_period` when there's headroom.
- **Frame timing stays correct.** Keep the `timed=True` return contract of `(flipped_at, sampled_at)`, along with the 0042 mirror wrapper behaviour and the 0040 "timing doesn't change pacing" property.
- **Optional, only if cheap and safe:** report whether vsync was actually granted, i.e. whether `set_mode(vsync=1)` succeeded, as a field in stage status, so the lead can see it on videopc. Don't change vsync behaviour.
- **Out:** changing vsync, the GL context or the renderer; and spin loops that burn a whole core.

## Files you own
- `visualz/gl/__init__.py`: `Context.swap` and its pacing state only, plus the optional vsync status field via the existing status path if that's trivial; otherwise note it.
- new tests under `tests/`
- your own 0043 handoff files
- **Added 2026-12-04 at the implementer's request:** `tests/test_frame_timing_display.py` and `tests/gl/test_display_pacing_0031.py`, for pacing fixture state and the drift expectation only.
  - Rewrite the old "ten missed vblanks from overshoot" test so it asserts that overshoot no longer accumulates.
  - Keep, or add, a test showing that genuine slow pre-flip work is still counted as slow frames with the right phase attribution.

## Acceptance criteria
- [ ] With a fake clock where sleep overshoots by 0.1–0.3 ms, the mean frame interval over 600 frames equals `frame_period` within 0.5%. The current code measures about 1.7% slow in the same test; show both.
- [ ] After a single 40 ms stall, pacing resyncs. It doesn't burst more than one extra frame, and it doesn't drift afterwards.
- [ ] With `timed=True`, the existing 0040 and 0042 tests pass unchanged.
- [ ] `ruff check . && pytest` pass, including the display tests under Xvfb where available.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota. After merge, the lead re-measures on videopc with `--frame-timing`. The target is 60.0 fps with p50 at 16.67 ms.

---
## Receiver ack

I will replace relative sleeps with an absolute deadline, resync after stalls, preserve timed swap results and timing-on/off pacing equivalence, add deterministic oversleep/stall tests, and run full verification plus Xvfb where available. No vsync or renderer changes.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
