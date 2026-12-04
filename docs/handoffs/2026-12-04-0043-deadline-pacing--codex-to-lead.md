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
- Reset the anchor when actual work since the previous paced sample takes at least one period, or when sampled time is at least one period behind the deadline. Preserve the schedule through sub-period inherited sleep error. The previous paced timestamp is retained separately from the scheduled anchor, with the initial anchor as the first-call baseline. No spin or yield loop is needed.
- The legacy drift case is retained as a test reference, including all its existing timing-attribution assertions. Corrected pacing runs the same vblank scenario with zero missed vblanks. A separate long-render case validates actual missed-vblank detection.
- Optional vsync status omitted: stage status is assembled outside the owned pacing files. No need to expand scope for this fix.
- GBrain search returned no pacing-specific pages. It returned unrelated release pages (projects/visualz-five-mode-catalog-pr-29, projects/visualz-scene-builder-pr-36, projects/visualz-scene-renderer-pr-32, projects/visualz-phone-layout-pr-22); none informed this change. GBrain code_callers/code_blast are unavailable to remote agents; local references were inspected instead.

## Open questions
None. Hardware measurement remains with the lead after merge.

## Return
- **Outcome:** done
- **PR:** https://github.com/pepperhorn/visualz/pull/60
- **Commits:** receiver ack 3874d8c; initial implementation 4cb8080; PR link 1285e6f; round 1 fix 024ef18; round 2 fix and verification in the final branch commit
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


## Review fix round 1
[Review r1](https://github.com/pepperhorn/visualz/pull/60#pullrequestreview-6187061046) requested changes on 1285e6f. Its 30 ms stall reproduction produced two consecutive 2 ms flip intervals; the old resync threshold waited until a whole period beyond the deadline, so a smaller overrun could carry a backlog across two flips.

The recovery rule at the round 1 head was (superseded by round 2 below):
- When the flip timestamp is at or beyond the next deadline, set the anchor to actual post-pacing time, even if lateness is less than one period.
- When the flip is early, sleep to the absolute deadline and retain that deadline as the anchor. Ordinary sub-period sleep overshoot therefore stays bounded. A scheduler stall during sleep that wakes at least a full period beyond the deadline also resets the anchor.
- Swap still flips before pacing. Thus a stalled swap can be followed by one immediate flip (one extra catch-up frame); that swap sleeps to the reset deadline, and the following flip interval is a full period. A 10 ms stall plus 2 ms render work at 60 Hz does not miss its deadline and produces one 6.667 ms recovery interval. Stalls of 17, 30 and 40 ms plus 2 ms render work reset the anchor and produce one 2 ms recovery interval, followed by 16.947 ms and then stable 16.667 ms intervals. The 0.280 ms settling offset is the first wakeup overshoot, not accumulated drift.

Added 60 Hz regressions for all four stalls, checking at most one short interval, the immediate recovery intervals, and 600 subsequent intervals within 0.5% of the requested period. Added the reviewer's 30 Hz/15 ms work/40 ms stall case. Kept the original oversleep mean-lock test and timing/mirror coverage. Updated the previous late-frame test to expect a reset instead of retaining the missed deadline.

Verification:
```text
Ruff: All checks passed!
Focused pacing, timing and mirror: 65 passed, 1 skipped in 0.50s
Full two-screen Xvfb before orch-deslop: 1089 passed, 224 skipped, 93 warnings in 273.44s (0:04:33)
Full two-screen Xvfb after orch-deslop: 1089 passed, 224 skipped, 93 warnings in 276.26s (0:04:36)
```

Orch-deslop reviewed the fix diff and authored prose; no cleanup was needed. Ruff and the full two-screen Xvfb suite were rerun afterward.


## Review fix round 2
[Review r2](https://github.com/pepperhorn/visualz/pull/60#pullrequestreview-6197802452) confirmed bounded catch-up on 024ef18 but found +0.85% mean interval error with 16.65 ms work and 0.30 ms sleep overshoot. Resetting on any late flip mistook inherited sleep error for work exceeding its budget. The new sweep reproduced six failures on that head, including constant 0.20/0.30 ms overshoot and cycling 0.10/0.20/0.30 ms overshoot in timed and untimed modes.

The current rule preserves both constraints:
- Retain the absolute deadline through inherited sleep error below a period.
- Reset to actual post-pacing time when work from the previous actual paced sample through the current flip takes at least one period, or when post-pacing time is at least one period beyond the deadline. The latter also handles stalls during sleep.
- Store the previous actual paced time in `last_paced_at`, independently of the scheduled `last_swap` anchor. On the first call, use the initial anchor as the work baseline. Reuse the existing clock samples; timed/untimed read order and return values stay unchanged.

Resetting only when a whole period behind would revive the round 1 double-catch-up bug. The work-duration condition also resets single work overruns before they create that backlog, while avoiding resets for work that fits the period but inherited sleep overshoot.

Added 48 steady-work cases: 2/8/15/16/16.5/16.65 ms work; constant 0.1/0.2/0.3 ms and cycling overshoot; timing on/off. Each checks the last 600 flip intervals after warmup against the 0.5% tolerance. Existing 60 Hz 10/17/30/40 ms stall tests, 30 Hz heavy-work stall, sleep-stall test, and original old/new mean-lock comparison remain unchanged and pass.

Verification:
```text
Ruff: All checks passed!
Focused pacing, timing and mirror: 113 passed, 1 skipped in 0.59s
Full two-screen Xvfb before orch-deslop: 1137 passed, 224 skipped, 93 warnings in 272.91s (0:04:32)
Full two-screen Xvfb after orch-deslop: 1137 passed, 224 skipped, 93 warnings in 276.28s (0:04:36)
```

Orch-deslop reviewed the round 2 diff and authored prose; no cleanup was needed. Ruff and the full two-screen Xvfb suite were rerun. The reviewer trace with 16.65 ms work and 0.30 ms overshoot now averages 16.666500 ms (-0.001000% period error, 60.000600 fps).
