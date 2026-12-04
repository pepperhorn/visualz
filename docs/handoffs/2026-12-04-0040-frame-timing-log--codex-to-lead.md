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

- In: `visualz/__main__.py` render timing and status publication; new `visualz/frame_timing.py`; new `tests/test_frame_timing*.py`; additive timestamp and refresh-query hooks in `visualz/gl/__init__.py` (authorized in review fix round 1); these 0040 handoffs.
- Out: renderer, pacing behavior, swap interval, vsync, and deployment. No changes to the ledger or other task files.

## What changed

Start Visualz with `--frame-timing` to add `stage.frame_timing` to `/api/stage/status`, published alongside fps about once a second. The window holds the last 600 intervals between **flip returns**, before the software pacing sleep. The first flip establishes the baseline. The existing fps sampler keeps its post-pacing cadence.

The summary has `samples`, `interval_ms` (p50, p95, p99, max), `display_refresh_hz`, `pacing_period_ms`, `refresh_period_ms`, `refresh_period_source`, `slow_frames`, `slow_frames_by_longest_phase`, and `phase_max_ms`. A slow interval is strictly greater than 1.5 times the reported display period. If SDL cannot report a rate, `display_refresh_hz` is null and the period comes from the median interval, labeled `median_interval`. The software pacing target stays separate and retains its existing fallback.

Phase names are `drain_commands`, `store.snapshot`, `engine.draw`, `overlay.draw`, `context.flip`, `between_frames`, and `software_pacing`. Each flip interval includes the **preceding** pacing wait and subsequent event/status work. `slow_work_before_flip_ms` summarizes the four current render-loop work phases for slow intervals; `slow_elapsed_before_flip_ms` also includes preceding pacing and between-frame work. Both report p50/max, or null if there are no slow intervals. Longest-phase attribution describes time spent, not the cause of a missed deadline. No raw arrays or dump route are published.

## Acceptance criteria

- [x] Fake-clock tests verify percentiles, all phase durations, strict 60 Hz slow-frame threshold, attribution, median fallback, and eviction.
- [x] Window is bounded and the summary has a fixed shape under 1.5 KB in the test.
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

- Timing is opt-in to avoid per-frame instrumentation when unused. The enabled path uses four phase clock reads plus a flip-return timestamp and bounded storage; summary work runs at the existing fps cadence.
- The opt-in path queries the uncapped SDL mode rate through `display_mode_refresh`. Unknown is explicit; only then is the rolling median used. Existing `display_refresh` still supplies the software fallback without changing pacing.
- Percentiles use linear interpolation at `(n - 1) * percentile`. Phase durations are CPU wall-clock measurements, with flip blocking and software pacing separated; they do not measure GPU execution separately. `engine.draw` timing includes the existing `audio.snapshot()` argument evaluation.
- Optional raw dumping was omitted; the summary is sufficient for the requested first measurement.

## Known gotchas

GBrain was searched for visualz and fps. `projects/visualz-pi-installer-pr-8` documents off-device Xvfb verification versus hardware qualification. Task-specific evidence came from the repo docs; the fps keyword search had degraded coverage. No GBrain writes were made.

## Open questions and follow-ups

No open implementation questions. After review and merge, the lead should enable `--frame-timing` on videopc and capture `stage.frame_timing` alongside fps. Hardware measurement and any resulting fix remain separate work.

## Return

- **Outcome:** done
- **Commits:** receiver acknowledgement `952bea5`; implementation and this return `108304e`; PR reference `c61c07a`; review r1 implementation `6918f12`, followed by this verification update.
- **Out-of-scope issues found:** none
- **For GBrain (lead to promote):** use `between_frames` attribution to distinguish status/event work from measured render/swap phases; use the uncapped SDL display mode rate, distinct from capped software pacing, and label unknown rates explicitly.

## Review fix round 1

Read [review r1](https://github.com/pepperhorn/visualz/pull/57#pullrequestreview-6184589267) in full. Changes address all four findings:

1. `Context.swap(timed=True)` returns flip-return and post-pacing timestamps. Its default call has no extra clock reads. Pacing and vsync logic are unchanged. Timing uses the flip gap and assigns the preceding pacing wait to that interval; slow-frame summaries expose pre-flip work/elapsed time independently from longest-phase attribution.
2. The opt-in path queries the uncapped SDL mode refresh. Tests cover 120 Hz, unknown rate, and the reviewer's 599 × 16.967 ms plus 1 × 25.2 ms case: reported 60 Hz gives one slow interval; median fallback gives zero.
3. Moved `--frame-timing` after `--recorder-url`, away from 0039's microphone changes. Against 0039 head `b111e47d5d0d23207cef4efc7f8690e3474f8c45`, `git merge-tree --write-tree HEAD origin/orch/0039-tiny-mic-and-preview-drops` exits 0 with tree `9e020dce621eb9632ae0f0fb710eaf45ccfc1a5f` and no conflicts.
4. Status builds one payload; only the opt-in branch adds the timing field. Disabled status publication no longer builds or merges an empty dict.

The real `Context.swap` running against a fake 60 Hz vblank display with 0.5 ms render work and 0.30 ms sleep overshoot reproduces **10 missed vblanks in 600 intervals**. The revised summary reports all 10, with a 33.33 ms maximum flip interval, while the old post-pacing gaps stay below 18 ms. Thus post-flip software pacing overshoot can produce the S27 symptom in simulation; videopc measurement is still needed to establish its actual cause. No pacing fix was made.

A separate fake-display test shows 8 ms engine draw plus 9 ms overlay draw as 17 ms pre-flip work, even when the flip wait is the longest phase. The 21 focused timing/display tests pass. Full Xvfb verification before cleanup:

```text
All checks passed!
1027 passed, 216 skipped, 92 warnings in 259.13s (0:04:19)
```

Orch-deslop reviewed the code diff and return/PR prose; no further cleanup was needed. Setup, Ruff, and the full Xvfb suite were repeated afterward:

```text
All checks passed!
1027 passed, 216 skipped, 92 warnings in 260.31s (0:04:20)
```

Only the owned files and the explicitly authorized GL timing/query hooks changed. All four review findings are addressed. The lead should request a fresh review of the pushed head.
