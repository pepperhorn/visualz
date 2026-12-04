# Handoff: 0040 — Per-frame timing to explain the ~59 fps on videopc (S27) (lead → codex)

- **Date:** 2026-12-04
- **Type:** quick
- **Ledger:** 0040 (suggestion S27, accepted by the human on 2026-12-04)
- **Branch:** orch/0040-frame-timing-log · **Worktree:** created by T3
- **Base commit:** current main
- **Port (if running a server):** 5600
- **Status:** open

## Goal
videopc presents about 59 fps on a 60 Hz mode: about one missed vblank per second, in every mode. S27 in `docs/wip/LEDGER.md` has the evidence, and `docs/guides/x86-qualification.md` has the AC3 table.

Add lightweight, opt-in per-frame timing so the lead can see on videopc where the missed frame comes from. Don't fix the cause in this task; measure it.

## Scope
- In the render loop in `visualz/__main__.py` (around lines 155–178), time each phase of every frame:
  - `drain_commands`
  - `store.snapshot`
  - `engine.draw`
  - `overlay.draw`
  - `context.swap`
- Also measure the interval between swaps.
- Keep a bounded rolling window, for example the last 600 frames. Cost when off must be negligible, and small when on.
- **Publish a summary in stage status** about once a second, with the same cadence as `fps`:
  - frame interval p50, p95, p99 and max
  - the count of intervals longer than 1.5× the display's refresh period over the window
  - for those slow frames, which phase took the most time
  - the refresh period, if the context can report it; otherwise derive it from the median interval
- **Enable it with a flag:** a CLI flag such as `--frame-timing`, an env var, or a stage command. If it's cheap enough, always-on summary status is also fine. Record the choice.
- Optionally, add a debug dump of the raw window via an existing route or a stage command, so the lead can capture about 10 s of raw data on videopc.
- **Out:** changing swap interval, vsync, the GL context or the renderer.

## Files you own
- `visualz/__main__.py`: the render loop and its status publishing only. 0039 may edit lines 45–51, the `--camera-*` args, at the same time; your new flag can go after them.
- a new small module, e.g. `visualz/frame_timing.py`
- new tests under `tests/`
- your own 0040 handoff files

## Acceptance criteria
- [ ] A deterministic test with a fake clock shows:
  - correct percentiles
  - correct slow-frame counting against a 60 Hz period
  - correct attribution of the slowest phase
- [ ] The window is bounded, and status stays small: summary only, no raw arrays.
- [ ] With timing off, the loop does no extra work beyond a flag check.
- [ ] `ruff check . && pytest` pass.

## Verify with
```bash
python3.11 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest
```
Keep scratch files in the worktree, not /tmp, because /tmp has a small quota. The lead runs the measurement on videopc after merge.

---
## Receiver ack

Acknowledged by codex on 2026-12-04. I will add opt-in phase timings and a bounded 600-interval summary to stage status at the existing fps cadence, with deterministic clock tests. Rendering, swap pacing, and the GL context remain outside scope. Only the declared code/test files and my 0040 handoffs will change. No open questions. GBrain search: visualz project outcome pages reviewed; the fps keyword search returned no task-specific guidance (coverage degraded).

---
## Return (implementer → lead; write as …--codex-to-lead.md)
