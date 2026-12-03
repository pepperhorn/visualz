# Handoff: 0033 — Scenes sticky preview (codex → lead)

- **Date:** 2026-12-03
- **Type:** return
- **Ledger:** 0033 · **Spec:** [0024](../specs/0024-scene-layers.md) · **Plan:** quick item
- **Dispatch:** [0033 brief and receiver ack](2026-12-03-0033-scenes-sticky-preview--lead-to-codex.md)
- **Branch:** orch/0033-r4-sticky-room
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-074afdc1-a8e1fa152d1425bb
- **PR:** https://github.com/pepperhorn/visualz/pull/52 (round 4); original #45 and follow-up #48 are merged
- **Base commit:** fc53544 (current origin/main before round 4)
- **Port:** 5530 (no server started)
- **Status:** closed

## Goal
Keep the composite preview visible above scene controls and let the operator hide it without preview traffic. The human expanded the task during implementation: flatten stacked cards, use either sliders or number entries (sliders by default), and arrange fields in two columns on desktop.

## Scope
- **In / files owned:** Scene builder layout/CSS and preview visibility gates in `web/index.html`; `tests/web/test_scene_sticky_preview.py`; the numeric-entry integration case in `tests/web/test_scene_builder.py`; the 0033 dispatch ack and this return.
- **Out / do not touch:** Live overlay styling (PR #41), saving, Recall, server and renderer behavior, dependencies, ledger and other docs.

## Acceptance criteria
- [x] Composite image, elapsed input and Refresh are before draft controls. The preview is sticky only when measured viewport room clears the tallest focusable draft control plus a margin; otherwise it scrolls normally.
- [x] The reserved image frame scales with viewport height, bounded at 90–355 px. Its dimensions are the same in sticky and normal flow, and notices do not squeeze it.
- [x] Native Show/Hide button has aria-expanded and aria-controls; hidden body leaves a slim sticky header.
- [x] Hidden previews stop debounce/retry scheduling and request dispatch. Showing schedules one fresh request through the existing coalescing pipeline.
- [x] Device choice uses localStorage with guarded reads/writes, shown by default.
- [x] Browser tests cover order, scrolling, 375 px width, keyboard/focus, hidden edits, one refresh on show, persistence of both choices, blocked storage and an in-flight 503 retry.
- [x] Existing revision fences, coalescing, URL cleanup, saving and Recall behavior preserved.
- [x] Scene fieldsets use flat separators, one column on phones and two columns from 900 px; default sliders and optional number inputs are mutually exclusive, including bounded integer fields. Other pages keep their current controls.

## Verify with
```bash
.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest -q
git diff --check
git diff --stat main...HEAD
```

Initial implementation verification (later fix rounds below):
```text
.venv/bin/ruff check .
All checks passed!
xvfb-run -a .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-final-verify
919 passed, 93 warnings in 440.66s (0:07:20)
git diff --check
(no output)
```

## Known gotchas / decisions already made
GBrain pages consulted: **Visualz Scene Builder release** (`projects/visualz-scene-builder-pr-36`), **Visualz layered scene rendering and preview** (`projects/visualz-scene-renderer-pr-32`), and **Visualz preview picker for styled choices** (`projects/visualz-preview-picker-pr-31`). Browser tests need Playwright in addition to dev extras. The initial latest-version wheel download failed; dependencies installed in a fresh Python 3.11 venv and the already installed Playwright package from the 0032 worktree supplied the matching cached Chromium driver. No project dependency files changed.

## Open questions
None. Lead must arrange independent review and any required merge approval. No deployment performed.

## Return
- **Outcome:** done
- **Commits:** receiver ack 666985e; implementation ac89ba0; return document follows
- **What changed:** Scoped sticky preview styles, preview header/body layout, persistent visibility state and request gates; six new browser cases and one existing test selecting number mode.
- **Verification output:** Ruff clean; full suite before orch-deslop: `919 passed, 93 warnings in 478.26s (0:07:58)`. The post-deslop rerun hit shared `/tmp` disk quota errors (Errno 122) late in fixture teardown and backup tests. Setting TMPDIR globally also caused GL context failures; that run was interrupted. A GL preflight passed with the display environment unchanged and only pytest data moved. Final isolated run passed: `919 passed, 93 warnings in 440.66s (0:07:20)`. Ruff, `git diff --check`, and ownership diff passed. Warnings are pygame pkg_resources deprecation and unavailable regular vsync under Xvfb. The initial suite began before the scope update and retained the old numeric-entry test; selecting number mode fixed it. The first column test parsed a fieldset's CSS serialization; it now checks actual control positions, and both sizes pass.
- **orch-deslop:** Reviewed the code diff and handoff/PR prose. No code cleanup needed; trimmed the return wording. Whole verification block repeated after the review.
- **Decisions made:** Use existing `--control-top` to clear both navigation and any notice. Keep the in-flight request allowed to finish; hiding gates later work without changing response publication or revision handling. Use the existing debounce/coalescing path on show. One switch chooses the input style for the whole draft. Scene CSS hides the inactive input labels; the existing handlers retain validation, keyboard behavior and checks for stale edits. Add visible labels to Scene sliders. No ADR needed.
- **Out-of-scope issues found:** None.
- **Follow-ups:** PR #41 and #40 landed during verification. `git merge-tree --write-tree HEAD origin/main` returned clean against bd72054; no conflict resolution needed. Tests run on this branch, without those later main changes. Lead should review this head and perform its normal merged-main verification.
- **For GBrain (lead to promote):** The Scenes preview now remembers visibility per device and hidden drafts do not generate preview requests.

## Fix round 1 — keyboard focus below the sticky preview
- **Review:** r1 on 33a7a24 requested changes because Tab from Refresh focused Update scene behind the sticky preview on phone and desktop.
- **Root cause:** Focus scrolling cleared navigation and notices, but did not reserve space for the preview.
- **Fix:** The Scene controls' focus handler measures the current preview height, assigns that height plus 12 px as the focused element's scroll margin, and scrolls it into view on the next animation frame. Existing root scroll padding continues to clear navigation, notices and the footer. Measuring on each focus accounts for shown, hidden and resized previews.
- **Regression:** Chromium at 375×667 and 1280×900 tabs from Refresh (or the collapsed toggle) through twelve draft controls and checks each focused rectangle clears both the preview and footer. Repeat for shown → hidden → shown. The test fails on the reviewed head with Update covered and passes after the fix.
- **Scope:** Only web/index.html, tests/web/test_scene_sticky_preview.py and this handoff changed in this round.
- **orch-deslop:** Reviewed the seven-line handler and test diff; no cleanup needed.
- **Focused verification:** Ruff passed; `8 passed in 31.43s` for the sticky preview browser tests.
- **Full verification:** Passed after orch-deslop. Software EGL and headless Chromium avoid shared Xvfb failures; isolated pytest data avoids the shared /tmp quota. The warning is pygame's existing pkg_resources deprecation.

```text
.venv/bin/ruff check .
All checks passed!
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-r1-verify
921 passed, 1 warning in 462.18s (0:07:42)
git diff --check
(no output)
```
- **Next:** Lead arranges independent re-review of the pushed head. No deployment.

## Fix round 2 — late preview arrival and landscape phones
- **Review:** r2 on dd10bc9 found that the first image could cover or push the already-focused Update button offscreen, and the shown preview at 667×375 left only 38 px above the footer.
- **Fix:** Reserve an aspect-ratio image frame before the request completes. The decoded image fills that frame without changing layout. Cap the preview using both a viewport limit and the available height after navigation, notices and footer, leaving 112 px for draft controls. Short landscape screens use a compact row with a 44 px thumbnail and preview controls, capped at 30dvh.
- **Focus:** Reuse the measured focus clearance from round 1 on preview resize, viewport resize and header/footer/notice inset changes. Observe the reconciled preview and disconnect when it disappears. This also keeps a control already focused during Show/Hide or resizing visible.
- **Regression:** Add 667×375 to the shown/hidden/reshown Tab sequence. Three delayed-response cases focus Update before releasing the first image, check stable preview height, then preserve that focus through Show/Hide and viewport resizing. Coverage includes 375×667, 1280×900 and 667×375.
- **Scope / orch-deslop:** Only the owned HTML, preview browser tests and return handoff changed. Reviewed the diff and prose; kept one focus helper shared by the focus and resize handlers.
- **Focused verification:** Ruff passed; `12 passed in 39.26s` before removing a redundant internal frame-size assertion. Full verification below covers that cleanup.
- **Full verification:** Passed after orch-deslop; software EGL and headless Chromium, isolated test data in /dev/shm. The warning is pygame's existing pkg_resources deprecation.

```text
.venv/bin/ruff check .
All checks passed!
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-r2-verify
925 passed, 1 warning in 477.16s (0:07:57)
git diff --check
(no output)
```
- **Next:** Lead arranges independent re-review. No deployment.


## Fix round 3 — usable preview with notices, no unwanted scroll restoration
- **Review:** r3 on 1cc9531 found a zero-height preview body on short/narrow screens, clipping after the normal Scene saved notice, and deliberate scrolling undone by an unchanged preview response.
- **Fix:** Use normal page flow for all viewports at most 500 px tall and whenever a notice is shown. Short screens reserve a 90–160 px image frame; remove the notice-dependent height formula and compact row that could clip controls. Taller screens without notices retain the sticky preview.
- **Observer / focus:** Keep the observer attached to the same reconciled node. Establish its baseline height on attachment and ignore unchanged heights. Focus scrolling checks the actual visible bounds before scrolling, and reserves preview clearance only when it is sticky. Preview inputs also use the header/footer clearance in normal flow.
- **Regression:** Five notice cases cover 600×375, 667×375, 568×320, 375×667 and 1280×900, including shown/hidden/reshown controls and image height. Three delayed-response cases wheel 700 px into the draft while leaving Update focused, then assert the image leaves scrollY, focus and preview height unchanged. Existing focus/resize regressions remain.
- **Scope / orch-deslop:** Reviewed only the owned HTML, preview tests and handoff diff. Removed the narrow-screen special row and unnecessary observer reconnections; kept one bounds-aware focus helper.
- **Focused verification:** Ruff passed; `20 passed in 58.03s` before a formatting-only cleanup.
- **Full verification:** Passed after orch-deslop with software EGL and headless Chromium. Test data is isolated in /dev/shm; the warning is pygame's existing pkg_resources deprecation.

```text
.venv/bin/ruff check .
All checks passed!
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-r3-verify
933 passed, 1 warning in 491.71s (0:08:11)
git diff --check
(no output)
```
- **Next:** Lead arranges independent re-review. No deployment.

- **Concurrent merge:** PR #45 merged at 1cc9531 while round 3 was running. The round 3 commit 8744984 is pushed but is not in that merge. Follow-up draft https://github.com/pepperhorn/visualz/pull/48 carries this fix. Main contains the original PR history, so its merge base is 1cc9531 and the follow-up diff contains only the round 3 HTML, tests and handoff changes. No deployment or merge performed by this implementer.


## Fix round 4 — measured sticky room with hysteresis
- **Approval / base:** Human-approved continuation on fresh branch orch/0033-r4-sticky-room from origin/main fc53544, after #48 merged. Receiver ack is committed in the dispatch handoff.
- **Finding:** The fixed 500 px cutoff left Text and Update covered at 667×501 and 320×501 with More open.
- **Fix:** Measure the viewport after navigation/notices and footer insets, subtract the preview's actual height, and require room for the tallest rendered, enabled keyboard control plus 24 px. Enter sticky mode with 16 px extra room; leave as soon as minimum clearance is lost. Both modes have identical dimensions, so switching cannot change the budget or create a resize loop.
- **Re-evaluation:** Persistent ResizeObserver watches the preview and draft controls; resize, image load, render, inset changes and More toggles schedule a batched measurement. More is an absolute panel, so it needs an explicit toggle listener. Refresh its insets when attaching a Scene preview. Compare a geometry key before changing mode or checking focus, preserving deliberate scrolling after unchanged image responses.
- **Scope / orch-deslop:** Only web/index.html, tests/web/test_scene_sticky_preview.py and the 0033 handoffs. Reviewed diff/prose, removed the fixed breakpoint/notice overrides, and formatted the measured helper. No dependencies, renderer or Live changes.
- **Tests:** The two 501 px cases Tab into Update and Text, with More open, and resize Text to 150 px. Sweep every integer height 480–560 in both directions at 320 and 1280 px widths. Verify sticky returns with sufficient room, find its actual exit threshold, jitter within the hysteresis band, and check More/notice transitions without clipping focus. All earlier late-image, intentional-scroll, notice, Show/Hide and keyboard regressions remain.
- **Focused verification:** Initial focused suite `24 passed in 81.26s`; extended sweep/More/notice checks `2 passed, 22 deselected in 25.07s`. Full verification covers the subsequent formatting and Scene-scoped inset refresh.
- **GBrain:** Re-read Visualz Scene Builder release, Visualz scene cue and layer contract, and Visualz preview picker for styled choices. Lead may record the absolute More-panel measurement gotcha.
- **Full verification:** Passed after orch-deslop on the fresh main base, including the final Scene-scoped More handler and inset refresh. Software EGL/headless Chromium with isolated test data; warning is pygame's existing pkg_resources deprecation.

```text
.venv/bin/ruff check .
All checks passed!
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-r4-verify
1087 passed, 1 warning in 599.62s (0:09:59)
git diff --check
(no output)
```
- **Next:** Lead records the new draft PR and arranges independent review. No deployment.

## Fix round 5 — user-scroll veto for background focus repair
- **Review:** PR #52 at 2928c7d. Native-resize Text from 100 to 150 px, leave it focused, wheel away, then deliver the delayed preview. Reconciliation resets its inline size and changes the room key; the old broad focus check scrolls back toward Text.
- **Policy:** Background repair requires a measured two-dimensional intersection between the focused draft control and the currently sticky preview, and no user scroll since that control received focus. Losing footer/nav clearance alone is not a background repair trigger.
- **Approved clarifications:** The human explicitly kept the existing viewport-resize footer/nav correction, then also approved the existing explicit Show/Hide correction. Both exceptions require no user scroll since focus. Neither exception is called for image loads, field resize or other background layout updates. The original tests demonstrated the conflict: normal-flow Update at bottom 348 behind footer 310 after viewport resize, and Update at bottom 1004 behind footer 835 after Show.
- **Tracking:** A focus epoch resets the user-scroll veto. Wheel, touch, scroll keys and pointer input establish user intent; captured scroll events set the veto. Our own instant scrollIntoView corrections are marked separately through their scroll-event delivery and do not set the user flag.
- **Tests:** New delayed-response reproductions drag the actual native Text resize handle at phone and desktop sizes, then wheel up 700 px and retain focus/scroll position when the image arrives. Additional cases leave the focused Update button geometrically covered, then exercise wheel, keyboard, real touch events and a native scrollbar drag; a programmatic-scroll control case distinguishes non-user motion. Native scrollbars are enabled only for the scrollbar fixture case. Existing keyboard, sizing, notice, More, image and hysteresis cases remain.
- **Scope / orch-deslop:** Only owned HTML, preview tests and this return. Reviewed diff and prose; use one marked programmatic scroll function and keep direct-layout exceptions separate from background repair.
- **Focused verification:** `31 passed in 108.27s`. After adding a three-frame wait for settled resize callbacks, the four input-source vetoes plus non-user control case passed again: `5 passed, 26 deselected in 12.88s`. Ruff and diff checks passed. Full verification covers the final formatted code.
- **Full verification:** Passed after orch-deslop, including every prior case and the seven new regressions. Software EGL/headless Chromium; isolated test data in /dev/shm. Warning is pygame's existing pkg_resources deprecation.

```text
.venv/bin/ruff check .
All checks passed!
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/visualz-0033-r5-verify
1094 passed, 1 warning in 646.13s (0:10:46)
git diff --check
(no output)
```
- **Next:** Lead arranges independent re-review of PR #52, including the two human-approved direct-layout exceptions. No deployment.
