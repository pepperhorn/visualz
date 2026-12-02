# Handoff: 0023-t1 — Five visual renderers (codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0023 · **Spec:** [Five visual modes](../specs/0023-five-visual-modes.md) · **Plan:** [T1](../plans/0023-five-visual-modes.md)
- **Branch:** `orch/0023-t1-five-visual-renderers`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-b133eefe-e3716e80fe581a44`
- **Base commit:** `c230f2e` (dispatch commit; dispatch document records earlier base `46e1523`)
- **PR:** https://github.com/pepperhorn/visualz/pull/24
- **Port:** 5431 (no server started)
- **Status:** closed

## Goal

Implement Spectrum Grid, Oscilloscope, Star Tunnel, Ribbons and Beat Mosaic in the native renderer with existing audio features and bounded ES 2 work. Renderer implementation is complete; catalog exposure and hardware qualification remain T2 and follow-up work.

## Context you need

- [Dispatch and receiver acknowledgement](2026-12-02-0023-t1-five-visual-renderers--lead-to-codex.md)
- Approved spec and plan linked above. No unresolved product choices.

## Scope

- **In / files owned:** `visualz/render/`, `tests/render/` and this task's handoffs.
- **Out / do not touch:** settings catalog/schema, browser, persisted state, audio capture, Pi, deployment, merges and watches.

## Acceptance criteria

- [x] All five keys compile and produce distinct, nonblank idle output under real Xvfb GL.
- [x] Actual FFT bands control Grid columns; stereo waveforms control separate Scope traces; analysed stereo tones change all five modes.
- [x] Mosaic layout changes only on new beat sequence events or boolean rising edges; held events do not rearrange it.
- [x] Tunnel integrates speed and exponential kick decay, with equivalent 30/60 FPS travel and no onset or speed-change phase jump.
- [x] Scope trails fade, stay separate from Gallery/Chromascope, clear on re-entry, resize safely and avoid intensity feedback amplification.
- [x] Shared crossfades, palette processing, blackout and all eight original modes remain covered.
- [x] Ruff, actual GL renderer tests and full Chromium/Xvfb suite verified; orch-deslop completed.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest tests/render -q
xvfb-run -a .venv/bin/pytest -q
git diff --check
git diff --stat c230f2e...HEAD
```

## Verification output

- Ruff: `All checks passed!`
- Focused renderer suite before final cleanup: `45 passed, 1 warning in 8.69s`.
- Initial full Xvfb/Chromium run: `463 passed, 1 warning in 141.15s`; later additions expand coverage.
- Final post-deslop full Xvfb/Chromium rerun: `470 passed, 1 warning in 142.73s (0:02:22)`, with no skips.
- Chromium launch verified with installed Playwright Chromium `159.0.8154.6`.
- The warning is pygame's existing `pkg_resources` deprecation.
- No Pi or hardware performance measurement was attempted. Xvfb results do not qualify Pi performance or Auto-cycle readiness.

## Decisions made

- Grid uses one 64×1 RGBA FFT texture, with neighbouring FFT values sampled into 32 columns. A reused CPU array holds the upload.
- Scope uses two additional internal-resolution RGBA history targets, at most three texture reads per fragment, nearest history filtering, time-based decay and intensity applied to incoming traces rather than repeatedly multiplying history.
- Ribbons uses a fixed four-iteration loop; the other new shaders have no loops. No particles, external resources or unbounded per-frame collections.
- Tunnel integrates a decaying burst analytically and wraps depth at a matching 64-cell shader period. Mode speed is integrated, rather than multiplying accumulated phase.
- Mosaic and Tunnel skip the legacy whole-frame beat gain: Mosaic updates its event-driven layout; Tunnel changes travel speed. The shared look/post pass is unchanged.
- Existing mode programs remain first in their original order; the old eight-distinct-output assertion is preserved alongside the explicit 13-key assertion.
- orch-deslop simplified the fragment gain selection and reviewed the complete diff and this prose; full verification repeated afterwards.

## Known gotchas / GBrain

GBrain consulted: `projects/visualz-stage-engine-pr-12` (stage engine has separate physical qualification). GBrain code graph tools denied remote access; local call-site search covered Engine and shader entry points instead. No GBrain writes from this implementer.

## Open questions

None for T1.

## Follow-ups

Lead: independent exact-head review, then T2 catalog and phone tiles. Pi performance qualification against existing modes is still required before recommending the modes for Auto-cycle. No catalog entries or saved-state changes are included here.

## Return

- **Outcome:** done
- **Commits:** `be464a7` acknowledges dispatch; `6a80bdd` contains the verified renderer/test implementation and return document. This final documentation commit adds the PR URL; the code and tests match the 470-test run. Exact final head is reported in the T3 task result.
- **Out-of-scope issues found:** none.
- **For GBrain (lead to promote):** none beyond the existing hardware qualification gate.
