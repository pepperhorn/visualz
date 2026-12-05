# Handoff: 0045 — Camera PTZ and live preview (codex → lead)

- **Date:** 2026-12-05
- **Type:** return
- **Ledger:** 0045
- **Branch:** orch/0045-camera-ptz-preview
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-dae30dc1-772462e970078188
- **Base commit:** d74732fb02b6a59abcb0d8a7f8ad82a737795ae4
- **Port:** 5650 (not used)
- **Status:** ready for review
- **PR:** https://github.com/pepperhorn/visualz/pull/62 (draft)

## Goal and context
The operator can frame the camera from the control page. See the [dispatch and receiver acknowledgement](2026-12-04-0045-camera-ptz-preview--lead-to-codex.md), [0027 spec](../specs/0027-tiny-live-feed.md), [0027 plan](../plans/0027-tiny-live-feed.md), and [T3 API for T5](2026-12-03-0027-t3-camera-api--codex-to-lead.md).

## Scope and files owned
- `web/index.html`: Camera navigation entry and self-contained panel JS/CSS, camera telemetry/connection hooks. Existing picture-set still controls remain available.
- `visualz/server/__init__.py`: lifecycle registration and cleanup for the named camera-preview image producer. The existing image route serves the JPEG and renews demand.
- `visualz/camera/preview.py`: new demand-gated worker, 3 fps, JPEG quality 70, bounded at 480×270, capture metadata and generation-safe retirement.
- `visualz/capture/__init__.py`: additive `preview_snapshot()` accessor returns `(owned_image, sequence, captured_monotonic)` or `None` when busy/missing/stale. It takes the lock nonblocking and copies outside the lock. It does not update renderer consumption counters, so a later T4 reader and this preview coexist without changing 0039 drop accounting.
- New tests: `tests/web/test_camera_controls.py`, `tests/server/test_camera_preview.py`, `tests/capture/test_preview_snapshot.py`.
- Own 0045 handoffs only. No recording UI, renderer layer, command semantics, dependencies, deployment, or ledger changes.

## Acceptance criteria
- [x] AC1: WS hold commands refresh at 200 ms; release, cancellation, lost pointer capture, blur, visibility changes, navigation and disconnect clear the hold. Existing backend connection dead-man remains authoritative when the socket disappears. Browser tests check cadence, explicit stop events and stopped refresh after socket loss.
- [x] AC2: hold zoom, six recalled positions, save and rename. Browser tests verify slot arguments, touch input, names from settings and state-driven name updates.
- [x] AC3: preview requests are serialized through decode, at approximately 3 fps; visibility, intersection, section open state, connection and navigation gate polling. Missing frames show a short message. Decoded stale responses and paused requests cannot replace the current image. Capture age expires displayed images after two seconds.
- [x] AC4: fake capture tests prove initial 404, demand renewal, no idle work, JPEG size/type, encoder worker thread, disappearance without frames, lifecycle registration and shutdown. Accessor test proves copying outside the capture lock, nonblocking acquisition, independent readers and stale rejection.
- [x] AC5: non-PTZ telemetry hides movement and positions while the preview continues.
- [x] AC6: browser coverage at 375×667, 667×375, 568×320, 1280×900 checks visible/hit-testable navigation above the footer and no horizontal overflow. Camera content uses normal page flow and a viewport-limited preview. No page scroll calls added. Existing Scenes and On Air tests run in full verification.
- [x] AC7: Ruff and the full suite pass after orch-deslop; Playwright tests ran.

## Verify with
```bash
python3.11 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pip install playwright==1.65.3
mkdir -p .venv/task-tmp
.venv/bin/ruff check .
TMPDIR="$PWD/.venv/task-tmp" SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest
git diff main...HEAD --check
git diff --stat main...HEAD
```

Verification output:
```text
All checks passed!
Before orch-deslop:
1323 passed, 1 skipped, 1 warning in 1214.43s (0:20:14)
After orch-deslop:
1323 passed, 1 skipped, 1 warning in 1214.74s (0:20:14)
```
The skip requires two-screen Xvfb. Playwright 1.65.3 / Chromium ran, including all eight Camera cases, sticky Scenes and the full On Air viewport sweep. The warning is pygame's existing pkg_resources deprecation.

## Known gotchas / decisions made
- GBrain consulted: `projects/visualz-camera-api-0027-t3`; no GBrain writes.
- Software EGL is required for full rendering verification here. DISPLAY alone produces OpenGL context failures; the isolated renderer reproduction passed with EGL. The first DISPLAY-only full run was interrupted and replaced with the documented software-EGL run from the 0037 handoff.
- The Camera page lives in More, alongside Audio and Scenes, and uses a collapsible Live camera section. Keeping it in normal page flow avoids adding another sticky panel to short screens. Later T5 can extract the grouped functions to camera.js.
- Hold speed uses half of the reported directional range. The existing API still clamps and rate-limits hardware writes.
- Preview demand expires one second after the last image request; no snapshot/encoding work happens without active demand. A viewer's first request may return 404 while the worker obtains its first frame.
- PTZ command errors retain the existing client error handling; successful hold/stop acknowledgements suppress repeated success notices.

## Open questions / follow-ups
No implementation questions. Lead reviews the draft PR and performs hardware qualification after the deployment freeze. No deployment performed. T4 should use its independent `latest_frame()` reader; preview_snapshot does not consume that reader's counters. No ADR proposed.

## Return
- **Outcome:** done, ready for independent review.
- **orch-deslop:** Reviewed the owned diff and handoff prose. Removed empty movement-button click handlers and repeated image-clearing code; clearing expired blob URLs also prevents state re-renders from revealing stale frames. Full verification rerun after cleanup.
- **For GBrain (lead to promote):** A preview reader must not advance the renderer's frame-consumption accounting; copy the published frame off the capture lock and carry its capture age through the JPEG route.
