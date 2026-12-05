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
- [ ] AC7 (current head): Ruff and all Camera tests pass. The full run has the baseline On Air header-timing failure noted in r1; its isolated rerun passes. See fix-round results.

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

Initial implementation verification output:
```text
All checks passed!
Before orch-deslop:
1323 passed, 1 skipped, 1 warning in 1214.43s (0:20:14)
After orch-deslop:
1323 passed, 1 skipped, 1 warning in 1214.74s (0:20:14)
```
The skip requires two-screen Xvfb. Playwright 1.65.3 / Chromium ran, including the original eight Camera cases, sticky Scenes and the full On Air viewport sweep. The warning is pygame's existing pkg_resources deprecation.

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

## Fix round 1

- **Review:** [r1](https://github.com/pepperhorn/visualz/pull/62#pullrequestreview-6200378983), reviewed head `e4180c6c5f98123c9a37adb15b643c9e24cad003`. Read the complete review, including its baseline On Air header-height timing note.
- **Pointer ownership:** Chromium emits `pointermove` when the initiating left button is released while another mouse button remains pressed. The move handler now stops on loss of that button's bit. Exactly one pointer owns a hold: additional pointer-downs are ignored, and only the owner's pointerup, pointercancel or lostpointercapture stops it. Blur, hidden tabs, navigation and disconnection still stop globally. The first pointer retains ownership until release; another finger already held down does not inherit movement.
- **Polling:** scheduling preserves an eligible timer instead of postponing it. The timer clears its marker when it fires or is suspended. Re-rendering only changes the IntersectionObserver subscription if the actual Camera panel node changed, and queued notifications for retired nodes are ignored.
- **Optional browser setup:** the fixture uses `pytest.importorskip` for Playwright and skips a missing Chromium executable. Unexpected browser launch errors still fail. No dependency manifests changed.
- **Regression evidence:** all four new cases fail against the reviewed page (mouse chord, both touch release orders, and state bursts); all 12 Camera cases pass with the fixed page. The state-burst reproduction makes zero image requests on the old page; the regression requires 2–4 fps and no overlapping requests during settings edits every 125 ms for 2.75 seconds. Touch tests use real Chromium multi-touch input, and the mouse case keeps the right button pressed for 850 ms after releasing the left.
- **Clean-install checks:** a new Python 3.11 venv with only `-e '.[dev]'` reports `12 skipped in 0.93s`, without setup errors. With Playwright installed but an empty browser cache, it reports `12 skipped in 9.03s`, without setup errors. The normal Playwright-enabled targeted run reports `12 passed in 45.38s`.
- **orch-deslop:** reviewed the fix diff, tests and return prose; no additional cleanup edits were needed. Full verification ran after that review.
- **Full verification:** Ruff and `git diff --check` pass. Playwright 1.65.3 ran, including all 12 Camera cases and the entire On Air viewport sweep.
  ```text
  $ .venv/bin/ruff check .
  All checks passed!
  $ TMPDIR="$PWD/.venv/task-tmp" SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest
  FAILED tests/web/test_stage_thumbnail.py::test_threshold_viewport_request_rate
  1 failed, 1326 passed, 1 skipped, 1 warning in 1329.08s (0:22:09)
  $ DISPLAY=:99 TMPDIR="$PWD/.venv/task-tmp" .venv/bin/pytest tests/web/test_stage_thumbnail.py::test_threshold_viewport_request_rate -q
  1 passed in 2.23s
  ```
  The full-run failure is the exact header-height change (127 → 142 px) reproduced on both the merge-base and reviewed page in r1. It is outside the owned Camera JS scope and remains unchanged; this run is not reported as fully green. The skip requires two-screen Xvfb; the warning is pygame's existing pkg_resources deprecation. Lead can track the baseline telemetry/header timing race separately.
- **Scope:** only Camera JS in `web/index.html`, the owned Camera test file and this return handoff changed in this round. No deployment, recording, renderer, ledger or baseline On Air timing changes.
