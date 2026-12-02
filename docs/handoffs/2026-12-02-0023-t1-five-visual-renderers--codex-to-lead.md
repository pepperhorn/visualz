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

## Initial implementation decisions (review changes below)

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

## Initial return

- **Outcome:** done
- **Commits:** `be464a7` acknowledges dispatch; `6a80bdd` contains the verified renderer/test implementation and return document. This final documentation commit adds the PR URL; the code and tests match the 470-test run. Exact final head is reported in the T3 task result.
- **Out-of-scope issues found:** none.
- **For GBrain (lead to promote):** none beyond the existing hardware qualification gate.

## Review fix round 1

[Exact-head review](https://github.com/pepperhorn/visualz/pull/24#pullrequestreview-6149581737) covered `9cd9af278a0f9054eedc6727d533b82336755b4d`. All four findings are addressed within the existing renderer/test ownership:

1. Scope samples history in untransformed screen coordinates, with the existing Y flip. Trace coordinates still honor mode zoom. Each positive frame interval subtracts at least one RGBA8 code value in addition to exponential decay, preventing low-level rounding plateaus; zero-delta draws preserve history. Readback regressions cover zoom .5/2 at 30/60 Hz and exact convergence to frozen idle output at 30/60/120 Hz.
2. Mosaic advances by the nonnegative cumulative beat-sequence delta, modulo 64. Tunnel triggers one burst for the latest snapshot. Tests compare detailed/sparse snapshots, initial jumps, wraparound, held/decreasing counters, and boolean rising edges; held boolean input preserves pixels.
3. Tunnel and Mosaic use a bounded 16×16 seed permutation instead of a large sine-product fraction. The integer arithmetic stays below 256 and is exact in binary16. Tests simulate each operation in NumPy float16, verify 256 distinct seeds, 60 distinct seeds in every Mosaic layout with no unchanged seeds on adjacent layouts, and compare actual mediump GL output to the half-precision reference. This is an arithmetic simulation and Mesa GL verification, not a Pi precision measurement.
4. Tunnel background phase follows integrated travel, as the stars do. Pixel-exact regressions change mode speed to 0, .25 and 2 at the same timestamp after 40 seconds; both travel and the complete image remain continuous.

### Renderer overhead suggestion (separate from required fixes)

Implemented within renderer scope: Scope lazily allocates one history target, reused across frames and released on resize/close. Copying from the separate mode target into that history avoids a second history framebuffer. The GL lifecycle regression checks zero initial allocation, one reused target, deletion on resize and recreation at the new size. Scope history allocation is zero before first use and half its previous size after use. FFT packing/upload is limited to current or outgoing Grid frames; the upload-count regression covers activation, fade-out and completed transitions. No timing or hardware performance claim is made for these reductions.

### Fix-round verification

Post-deslop verification passed:

- Ruff: `All checks passed!`; `git diff --check` clean.
- Forced GLES 2.0 renderer suite: `67 passed, 1 warning in 16.81s`, no skips.
- Full Chromium/Xvfb suite: `492 passed, 1 warning in 147.20s (0:02:27)`, no skips.
- Context probe: `OpenGL ES 2.0 Mesa 26.0.8-1ubuntu0.3`, `llvmpipe (LLVM 21.1.8, 256 bits)`.
- An earlier full run terminated with exit 143 without a test failure or summary. The successful final run used dedicated display 223.
- orch-deslop reviewed code/prose and removed a redundant empty history list from the resize-clear pass; verification above followed that cleanup.

Actual final commands:

```bash
.venv/bin/ruff check .
MESA_GLES_VERSION_OVERRIDE=2.0 xvfb-run -n 223 .venv/bin/pytest tests/render -q -rs
xvfb-run -n 223 .venv/bin/pytest -q -rs
git diff --check
```

Scope, acceptance criteria, open questions and hardware limitations above still apply. No changes to catalog, browser, audio capture, Pi or persisted state. No child work, merge or watch.


### Fix-round return

Outcome: done. Final commit contains the four review fixes, the separately described overhead reductions, deterministic regressions and this updated handoff. The T3 task result and PR response report the exact pushed head. Independent re-review remains with the lead. No hardware qualification or additional product decisions were made.
