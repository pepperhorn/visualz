# Handoff: 0035 — Stage fps sampler (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0035 · **Spec:** [0025, AC3](../specs/0025-x86-show-host.md) · **Plan:** quick item
- **PR:** https://github.com/pepperhorn/visualz/pull/46 (draft; independent review pending)
- **Branch:** orch/0035-fps-sampler
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-4f6fb0bd-a8e3688c441c6560
- **Base commit:** 46973b7
- **Status:** closed

## Goal
Report completed swaps over the interval between post-swap timestamps, including
the first published fps sample.

## Context you need
[Dispatch and receiver ack](2026-12-03-0035-fps-sampler--lead-to-codex.md).

## Scope
- **In / files owned:** sampler in `visualz/__main__.py`,
  `tests/test_fps_sampler.py`, and the 0035 handoffs.
- **Out:** rendering, pacing, public APIs, deployment, and other docs.

## Acceptance criteria
- [x] Deterministic 60 Hz swaps publish 60.0 ± 0.1 from the first sample onward.
- [x] Draw timestamps, frame count, and requested profile publication are preserved.
- [x] Ruff and full pytest pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
```
For full GL coverage with SDL offscreen EGL and scratch space outside the exhausted
temporary-file quota:
```bash
.venv/bin/ruff check . && TMPDIR=/dev/shm PYOPENGL_PLATFORM=egl SDL_VIDEODRIVER=offscreen DISPLAY=:0 .venv/bin/pytest --basetemp /dev/shm/visualz-fps-0035-final --tb=short
```

## Known gotchas / decisions already made
GBrain searched: `projects/visualz-stage-engine-pr-12`,
`projects/visualz-five-mode-renderers-pr-24`, `projects/visualz-five-mode-catalog-pr-29`,
`projects/visualz-scene-builder-pr-36`, `projects/visualz-scene-renderer-pr-32`.
No sampler-specific guidance was returned. GBrain code-callers and blast tools
are unavailable to remote agents; local search identified the CLI entry point.

## Open questions
None.

## Return
- **Outcome:** done.
- **Implementation commit:** eccc586e7372983ecd7224c289e753ebcf41d512.
- **What changed:** timestamp after swap; first swap establishes the baseline;
  subsequent swaps supply the count and elapsed interval. Test the actual main
  loop at 30, 60, and 120 Hz with a deterministic clock and a startup delay.
- **Regression evidence:** the new test fails against the old main loop at all
  three rates: first samples are 31, 61, and 121 fps. All three pass with the fix.
- **Decisions made:** no helper extracted; mock the existing main-loop dependencies
  so the regression also covers timestamp placement and draw behavior.
- **Environment:** pip dependency installation and the first full verification hit
  disk quota errors. The local venv reads existing dependencies from the main
  checkout venv, with this worktree installed editable. A `/var/tmp` retry exposed
  an unrelated HTTPS installer test path-substitution assumption; use `/dev/shm`.
- **Cleanup:** orch-deslop reviewed the code and prose. Normalized regression
  test formatting; no redundant comments, guards, or abstractions to remove.
- **Final verification output (exit 0, after orch-deslop):**
  ```text
  All checks passed!
  948 passed, 1 warning in 461.51s (0:07:41)
  ```
  Warning: existing pygame `pkg_resources` deprecation.
- **Initial full result:** 948 passed, 1 warning in 434.58s under EGL/Xvfb.
  The Xvfb wrapper returned 1 after pytest passed; final verification uses SDL
  offscreen EGL without the Xvfb wrapper.
- **Out-of-scope issues found:** no product issues.
- **Follow-ups:** independent review and merge by the lead.
- **For GBrain:** no new cross-project decisions.
