# Handoff: 0040 — Frame timing summary (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0040 (quick; no separate spec or plan)
- **Branch:** orch/0040-frame-timing-log
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-07f0bcb1-282d990a1b97ba5c
- **PR:** https://github.com/pepperhorn/visualz/pull/57 (draft)
- **Status:** closed
- **Base commit:** 3ae3432af7796063b53b3cc8dbc5ae0b06e84049

## Goal and context

Measure the phases and swap intervals behind videopc's roughly 59 fps output. The [dispatch brief](2026-12-04-0040-frame-timing-log--lead-to-codex.md) defines acceptance criteria. See the [qualification record](../guides/x86-qualification.md) and [ledger S27](../wip/LEDGER.md) for the hardware evidence.

## Scope and owned files

- In: `visualz/__main__.py` render timing and status publication; new `visualz/frame_timing.py`; new `tests/test_frame_timing.py` and `tests/test_frame_timing_loop.py`; these 0040 handoffs.
- Out: renderer, GL context, swap interval, vsync, and deployment. No changes to the ledger or other task files.

## What changed

Start Visualz with `--frame-timing` to add `stage.frame_timing` to `/api/stage/status`, published alongside fps about once a second. The window contains the last 600 completed swap intervals (about 10 seconds at 60 fps); the first swap establishes the baseline.

The summary has `samples`, `interval_ms` (p50, p95, p99, max), `refresh_period_ms`, `refresh_period_source`, `slow_frames`, `slow_frames_by_phase`, and `phase_max_ms`. A slow interval is strictly greater than 1.5 times the refresh period. Attribution counts the longest CPU phase for each slow interval. Phase names are `drain_commands`, `store.snapshot`, `engine.draw`, `overlay.draw`, `context.swap`, and `between_frames`. The latter includes event polling and status/summary publication after the previous swap. No raw arrays or dump route are published.

## Acceptance criteria

- [x] Fake-clock tests verify percentiles, all phase durations, strict 60 Hz slow-frame threshold, attribution, median fallback, and eviction.
- [x] Window is bounded and the summary has a fixed shape under 1 KB in the test.
- [x] Disabled path retains the original frame calls behind one timing check; no timing object, extra clock reads, or per-frame buffers. Status publication adds only an opt-in field check.
- [x] Main-loop tests verify both flag states and unchanged fps cadence.
- [x] Full ruff/pytest verification complete, including the post-deslop rerun.

## Verify with

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
mkdir -p .venv/task-tmp
.venv/bin/ruff check . && TMPDIR="$PWD/.venv/task-tmp" xvfb-run -a .venv/bin/pytest
```

First clean full run (Xvfb):

```text
All checks passed!
1019 passed, 216 skipped, 92 warnings in 261.15s (0:04:21)
```

The skipped tests require optional Playwright browser tooling. An initial run collected the new main-loop fixture before its required `--size` argument was added and failed those two tests; the corrected fixture passed the fresh full run above.

Orch-deslop reviewed code and prose and reformatted two new test files. Setup and full verification were repeated after cleanup:

```text
All checks passed!
1019 passed, 216 skipped, 92 warnings in 258.83s (0:04:18)
```

## Decisions made

- Timing is opt-in to avoid per-frame instrumentation when unused. The enabled path uses four extra clock reads and bounded storage; summary work runs at the existing fps cadence.
- The context exposes `frame_period`, a software pacing target capped at 60 Hz, rather than physical refresh. Main therefore estimates the period from the rolling median and labels it `median_interval`. The helper accepts a reported period for deterministic tests and future callers.
- Percentiles use linear interpolation at `(n - 1) * percentile`. Phase durations are CPU wall-clock measurements, including swap blocking/pacing; they do not measure GPU execution separately. `engine.draw` timing includes the existing `audio.snapshot()` argument evaluation.
- Optional raw dumping was omitted; the summary is sufficient for the requested first measurement.

## Known gotchas

GBrain was searched for visualz and fps. `projects/visualz-pi-installer-pr-8` documents off-device Xvfb verification versus hardware qualification. Task-specific evidence came from the repo docs; the fps keyword search had degraded coverage. No GBrain writes were made.

## Open questions and follow-ups

No open implementation questions. After review and merge, the lead should enable `--frame-timing` on videopc and capture `stage.frame_timing` alongside fps. Hardware measurement and any resulting fix remain separate work.

## Return

- **Outcome:** done
- **Commits:** receiver acknowledgement `952bea5`; implementation and this return `108304e`; PR reference recorded in the following docs commit.
- **Out-of-scope issues found:** none
- **For GBrain (lead to promote):** use `between_frames` attribution to distinguish status/event work from measured render/swap phases; refresh estimate comes from swap intervals because context pacing is capped.
