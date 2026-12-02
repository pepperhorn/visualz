# Handoff: 0012 — Fractional control sliders (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0012 (quick; no separate spec or plan)
- **Branch:** orch/0012-fractional-control-sliders
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-0e4dc859-fcdd8a5c5320810b
- **PR:** https://github.com/pepperhorn/visualz/pull/14 (draft)
- **Implementation commit:** 0fc3ace
- **Acknowledgement commit:** ae86ef4
- **Base commit:** c749198
- **Port:** 5320 (not used; tests use temporary aiohttp ports)
- **Status:** closed
- **Outcome:** done

## Goal and context

[Dispatch and acceptance criteria](2026-12-02-0012-fractional-control-sliders--lead-to-codex.md). Give bounded fractional controls phone-friendly sliders, preserve exact entry, and save numerical values on commit without interrupting active editing.

## Scope and files owned

Changed web/index.html, tests/web/test_review_regressions.py and this task's dispatch/return handoffs only. No schema, API, saved-value format, audio processing, channel routing or integer-control changes. No Pi access, deployment, merge or watch.

## Acceptance criteria met

- Native keyboard/touch sliders expose current values and accessible names, values and units. Every slider retains its original exact number input with step=any and original bounds.
- Gain is explicitly linear, labels 1× as unity, and covers 0–32×. Its first 40% covers 0–2× in 0.01× steps; the remaining 60% covers 2–32× in 0.1× steps. Exact entry retains finer precision.
- Input events update local displays; change events save numbers through the existing ordered edit pipeline. Chromium touch dispatch verifies zero requests during movement and one numeric PATCH on release.
- Reconciliation preserves the entire paired control while its source input has a draft. Release/commit clears that draft, allowing remote updates to refresh the value even while the slider retains focus. Reload and precise-entry synchronization are covered.
- Existing channel numbering, integer controls, nullable fields and validation remain covered by the full suite.

## Fractional-field audit and decisions

All rendered numeric fields with inclusive finite lower and upper bounds get a slider plus exact entry:

- Audio: Gain, sensitivity, smoothing.
- Look settings and scene Look editors: brightness, contrast, saturation, speed, reactivity; halftone dot size, angle and audio pulse.
- Live settings: mode fade duration and auto-cycle interval. The shared builder also supports blackout fade duration where rendered.
- Overlay editors: logo size/margin/opacity; text x/y/size/letter spacing/padding/outline width/shadow x/shadow y when present; animation duration/show seconds/repeat minutes.
- Picture sets: interval and amount. Camera tools outside the editor's main fields also use the shared builder: interval and brightness get sliders, while keep count and rotation retain their integer/select controls.

Other slider steps are 0.01 for spans up to 10, 0.1 up to 200, and 1 for larger spans. Exact number entry preserves all valid intermediate values, including subpixel positions and long-interval fractions. Outputs show seconds/minutes, pixels, degrees, or beats as appropriate; normalized controls remain unitless. Slider interaction does not quantize an existing stored value unless the slider itself is moved.

Unbounded mode-parameter objects stay in their existing JSON editor because they have no schema-defined limits. Integer/enum fields stay numeric/select. Nullable/constant unions keep their existing text/unset handling. The logo-loop upload manifest's fps and exclusive-positive duration are not editable web controls; uploads remain unchanged. No other hand-built fractional controls were found outside the shared form builder; the separate camera tools were audited and tested.

## Verification

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest
```

Python 3.11 virtualenv with Playwright 1.65.3 and installed Chromium. First full run: 276 passed in 56.39s; one existing pygame/pkg_resources deprecation warning. Final post-deslop run: 276 passed in 56.13s, with the same warning and no skips. Ruff: All checks passed!

Three new Chromium tests cover Gain keyboard/precision/reload/remote synchronization, actual touchscreen drag plus commit count and active draft protection, and overlay/scene/picture-set/camera controls. The shared phone fixture now enables touch support.

## Known gotchas / decisions already made

GBrain read: “Visualz web controls merged” (`projects/visualz-web-controls-pr-9`), “Visualz stage engine merged” (`projects/visualz-stage-engine-pr-12`). Existing autosave and reconciliation remain the basis for this change. No GBrain writes by the implementer.

The touch test centers the slider before sending physical coordinates because the sticky bottom controls can cover an input positioned at the bottom of the viewport.

## Orch-deslop

Reviewed the branch diff and prose. Removed redundant tracking of both inputs and synthetic blur calls; only the input being edited owns a draft. This also allows updates after commit without requiring blur. Re-ran the entire verification block after cleanup.

## Open questions and follow-ups

None. Lead should review and merge under repository policy; no deployment was performed.

## Review round 1 fixes

Canceled gestures discard their draft, so a delayed native change cannot overwrite a newer remote value. After a rejected numeric edit, blur restores both controls from current state, including in an unchanged collection editor. Manual picture sets no longer show a beats unit. Chromium covers all three cases.

## Review round 2 fixes

Reconcile a fractional control from the current projection whenever its draft ends, even when editor state was already rendered while the control was protected. Chromium covers rejected Size after a remote reorder, canceled Interval after a remote trigger change, and separate gallery/camera units for a document named `camera`.

## Review round 3 fix

Remember an interval's displayed trigger when its draft begins. Refuse the write if the current projected state or the fresh HTTP state used by the save queue has a different trigger. The browser regressions cover a visible remote change in a picture set and a delayed WebSocket update in auto-cycle.
