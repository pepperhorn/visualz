# Handoff: 0043 — Deadline frame pacing (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0043 (quick; no spec or plan)
- **Branch:** orch/0043-deadline-pacing
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-1ab33a82-aa70a15219169912
- **Base commit:** 6bf0489
- **Port:** 5630 (not used)
- **Status:** closed; ready for lead review

## Goal
Keep software pacing at the requested display period despite sleep overshoot, recover from stalls without a catch-up burst, and preserve timed swap measurements.

## Context you need
[Dispatch handoff](2026-12-04-0043-deadline-pacing--lead-to-codex.md). The lead authorized modifying the existing display timing test on 2026-12-04: replace its old drift expectation, retain its timing assertions, and prove real missed vblanks still register.

## Scope
- **In:** absolute deadline pacing, oversleep/stall regression tests, timing measurement checks.
- **Out:** vsync policy, GL context changes, renderer changes, deployment.
- **Files owned:** visualz/gl/__init__.py (pacing only), tests/gl/test_deadline_pacing_0043.py, tests/test_frame_timing_display.py (authorized extension), own 0043 handoffs.
- **Do not touch:** ledger, other code or docs.

## Acceptance criteria
- [x] 600-interval mean within 0.5% with sleep overshoot of 0.1–0.3 ms; compare the original algorithm.
- [x] A 40 ms render stall or sleep stall resets the deadline; every following frame sleeps and the next 600 periods do not drift.
- [x] Timing-on/off pacing matches; mirror wrapper tests unchanged.
- [x] Simulated sleep overshoot causes zero missed vblanks; 20 ms rendering still counts a slow frame attributed to engine.draw. Original drift attribution assertions remain exercised against the legacy reference.
- [x] Full verification and Xvfb display tests pass.

## Verify with
```bash
mkdir -p .venv/task-tmp
TMPDIR="$PWD/.venv/task-tmp" python3.11 -m venv .venv
TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pip install -e '.[dev]'
.venv/bin/ruff check . && .venv/bin/pytest --basetemp=.venv/task-scratch/pytest-normal
TMPDIR="$PWD/.venv/task-tmp" xvfb-run -a -s '-screen 0 640x480x24 -screen 1 1920x1080x24' .venv/bin/pytest --basetemp=.venv/task-scratch/pytest-after
```

## Known gotchas / decisions made
- `last_swap` now anchors the schedule rather than storing the last wakeup. It advances by one period per frame. `sampled_at` separately records the actual wakeup for timing. This keeps fixture churn at zero.
- Reset the anchor to actual sampled time when more than a period late. Checking after sleep also handles a scheduler stall during sleep. No spin or yield loop is needed to meet the mean-rate criterion.
- The legacy drift case is retained as a test reference, including all its existing timing-attribution assertions. Corrected pacing runs the same vblank scenario with zero missed vblanks. A separate long-render case validates actual missed-vblank detection.
- Optional vsync status omitted: stage status is assembled outside the owned pacing files. No need to expand scope for this fix.
- GBrain search returned no pacing-specific pages. It returned unrelated release pages (projects/visualz-five-mode-catalog-pr-29, projects/visualz-scene-builder-pr-36, projects/visualz-scene-renderer-pr-32, projects/visualz-phone-layout-pr-22); none informed this change. GBrain code_callers/code_blast are unavailable to remote agents; local references were inspected instead.

## Open questions
None. Hardware measurement remains with the lead after merge.

## Return
- **Outcome:** done
- **PR:** https://github.com/pepperhorn/visualz/pull/60
- **Commits:** receiver ack 3874d8c; implementation and verification 4cb8080; final PR link in this handoff commit
- **What changed:** Context.swap carries an absolute deadline through sleep overshoot and resets after a stall. Tests compare old/new pacing and preserve timing/mirror coverage.
- **Measurement:** 600 simulated flip intervals, 1 ms render work, 0.28 ms sleep overshoot: relative pacing 16.946667 ms (59.008655 fps, 1.680000% period error); deadline pacing 16.667133 ms (59.998320 fps, 0.002800% period error). The small remaining mean offset is the first wakeup overshoot divided by 600.
- **Verification output:**

```text
Before orch-deslop (normal full suite):
All checks passed!
990 passed, 318 skipped in 213.74s (0:03:33)

Focused pacing, 0040 timing, and unchanged 0042 mirror tests:
60 passed, 1 skipped in 0.60s

Two-screen display-timing tests with original 0040 geometry:
14 passed, 1 warning in 0.45s

After orch-deslop (full two-screen Xvfb suite):
All checks passed!
1084 passed, 224 skipped, 93 warnings in 279.28s (0:04:39)
```

Orch-deslop reviewed the code diff and authored prose. No code cleanup was needed. Full setup, Ruff, and Xvfb verification repeated afterward. Optional browser tests skip because Playwright is not installed.
- **Out-of-scope issues found:** none. An initial two-screen Xvfb run used a larger screen 0 and smaller screen 1 and failed the existing monitor-selection test identically on the base GL module. The original 0040 geometry (640×480 screen 0, 1920×1080 screen 1) resolves it: 14 display-timing tests pass. Use that geometry for this regression.
- **Follow-ups:** lead re-measures videopc with --frame-timing after merge; no hardware fps claim from simulation alone.
- **For GBrain (lead to promote):** relative sleeps accumulate scheduler overshoot; absolute deadlines bound it, while resyncing after stalls avoids a backlog. Keep actual sampled time separate from the scheduled anchor for telemetry.
