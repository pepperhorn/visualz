# Handoff: 0014 — Preview picker for styled choices (codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0014 · **Spec:** [0014-preview-picker](../specs/0014-preview-picker.md) · **Plan:** [T1](../plans/0014-preview-picker.md)
- **Branch:** orch/0014-preview-picker
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-f03ec664-1d33b90253d92fc1
- **PR:** https://github.com/pepperhorn/visualz/pull/31
- **Base commit:** 7516220a2d47a5fc0efe846d2bf01e2a91cf2c34 (dispatch documentation)
- **Port:** 5340 (not used; browser tests use isolated test servers)
- **Status:** closed

## Goal
Show styled choices before committing them through the existing save path. Palette, font, uploaded font, media asset, text position and logo corner fields now share a preview picker.

## Context you need
- [Specification and acceptance criteria](../specs/0014-preview-picker.md)
- [Plan](../plans/0014-preview-picker.md)
- [Dispatch and acknowledgement](2026-12-02-0014-preview-picker--lead-to-codex.md)

## Scope
- **In:** the reusable picker, local font previews and font route, browser and server tests, screenshots.
- **Out:** schema, state, renderer, recorder, deployment, mode and animation previews, dependencies.
- **Files owned:** `web/index.html`; font handler and route in `visualz/server/__init__.py`; `tests/web/test_preview_picker.py`; `tests/server/test_font_route.py`; the 0014 handoffs and their screenshot evidence.
- **Existing tests adapted:** `tests/web/test_asset_library.py`, `test_browser.py`, `test_phone_layout.py`, `test_review_regressions.py`. Changes replace native select operations and option inspection for migrated fields with picker operations. Their original assertions remain.

## Acceptance criteria
- [x] AC1: styled fields use the picker through `inputField`; other enums keep native selects.
- [x] AC2: swatches, actual bundled/uploaded type samples, lazy still thumbnails, media badges and position diagrams.
- [x] AC3: existing save closure and authored array context preserve saved values; reload and cancellation covered.
- [x] AC4: listbox/option semantics, selected mark, keyboard navigation, Enter/Space and Escape, focus restoration.
- [x] AC5: bottom sheets at 360/412 px and a bounded desktop popover; current option stays visible with a separate list scroll area.
- [x] AC6: palette and font broadcasts update selection without closing the popup or losing filter focus/text.
- [x] AC7: bundled TTF files only, resolved path containment, explicit dot-segment rejection, traversal/non-font rejection; browser tests reject external requests.
- [x] AC8: Ruff and all 577 Chromium/Xvfb tests pass after review fixes.

## Verify with
```bash
export LIBGL_ALWAYS_SOFTWARE=1 PYOPENGL_PLATFORM=egl SDL_VIDEO_X11_FORCE_EGL=1
.venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest -q
```
Xvfb supplies the display needed by the renderer tests. Playwright Chromium is installed in this worktree's dev environment.

## Known gotchas / decisions already made
GBrain pages read: `projects/visualz-live-palettes-pr-25`, `projects/visualz-asset-names-pr-27`, `projects/visualz-phone-layout-pr-22`, `projects/visualz-web-controls-pr-9`.

## Open questions
None.

## Return
- **Outcome:** done. Draft PR #31 is ready for independent review.
- **What changed:** shared popup with search for lists longer than eight options, phone sheet/desktop popover, keyboard and cancellation controls, unavailable option handling, preserved broadcasts and authored saves. Local FontFace loading starts only for mounted font triggers or an opened picker. Read-only `/fonts/{path}` serves packaged TTFs.
- **Verification output:**
  ```text
  $ export LIBGL_ALWAYS_SOFTWARE=1 PYOPENGL_PLATFORM=egl SDL_VIDEO_X11_FORCE_EGL=1
  $ .venv/bin/ruff check . && xvfb-run -a .venv/bin/pytest -q
  All checks passed!
  577 passed, 1 warning in 317.01s (0:05:17)
  ```
  Saved exit status: 0. The latest run used explicit EGL under Xvfb; earlier results are recorded below.
- **Decisions made:** use a second modal dialog for the picker so it can appear above the existing editor dialog. Keep it outside the reconciled form and reconcile its option list separately. Capture the array context when opening; supply it to the same save closure when selecting. Resolve font paths and check containment rather than exposing the whole font directory as static content. Keep the filter and close control outside the list scroll area.
- **What was tried:** initial tests found select-specific test APIs, duplicate accessible labels, checkmark text in option names and a closed-font trigger loading gap; all were corrected. Foreground full runs were terminated before a summary; tracked runs save their exit status. An unavailable font exercises disabled current values because Store rejects dangling media references.
- **Deslop:** removed unused popup configuration state, clarified font fallback samples, replaced a selection glyph with a CSS dot, and reviewed the diff and prose. Ruff and all 577 tests passed after cleanup with explicit EGL.
- **Out-of-scope issues found:** renderer-context failures during verification, recorded below. No renderer files changed.
- **Follow-ups:** independent review and lead merge decision. Deploy HTML with the new server route; an HTML-only update cannot serve bundled font previews. No deployment performed.
- **For GBrain (lead to promote):** mounted picker triggers must copy their configuration during reconciliation. The popup uses a separate modal layer to work above the overlay editor; FontFace loads are cached and fallback samples are labelled as such until loaded.

## Review round 1

Addresses [review 6159631656](https://github.com/pepperhorn/visualz/pull/31#pullrequestreview-6159631656) on `8e465c6`.

1. Picker array guards now allow a change only to the chosen field. Both the projected-state check and fresh-server-state check compare the rest of the original array unchanged. Row content changes and reorders still reject the selection. Browser tests assert the stored VT323 value after a remote Space Mono edit, and assert no write after a row edit or reorder.
2. A shared clamp runs after option reconciliation, popup size changes and viewport resize. Tests grow a short asset list, preserve a focused filter across another broadcast, and check bounds after two resizes.
3. The picker tracks its parent dialog. Parent deletion closes the child before the editor; explicit parent close also closes the child. Focus moves to the active navigation control when the original trigger is gone or hidden in the closed parent. Both paths have browser coverage.
4. Capture-phase Escape handling prevents a search input from consuming the key. Trigger accessible descriptions expose the selected value and update after saving. Tests retain the parent editor and restore trigger focus after Escape with search text.
5. The picker fixes the background body in place, restores its prior scroll position and inline offsets on close, and temporarily locks parent-dialog overflow. The list contains overscroll. Browser wheel tests check the backdrop and the end of the list; nested Escape remains covered.

First full verification after review fixes: Ruff passed; 569 tests passed in 320.61s, exit 0. The focused picker suite passed all 14 cases. A separate scroll check also passed from a nonzero page position.

Deslop: reviewed the code and prose, kept the shared clamp instead of duplicate positioning code, matched the existing formatting, and shortened the handoff. No further code changes were needed.

The post-deslop default-GL run reported 568 passed and one existing renderer failure: `tests/render/test_five_modes.py::test_crossfade_uses_shared_stage_mix_and_palette[oscilloscope]` raised “no valid context” alongside EGL device-access warnings. The same case passed immediately in isolation (0.67s). No renderer files changed. The complete post-deslop Xvfb rerun with `LIBGL_ALWAYS_SOFTWARE=1` passed: Ruff clean; 569 passed, 1 warning in 304.03s, exit 0.

## Review round 2

Addresses [review 6160090852](https://github.com/pepperhorn/visualz/pull/31#pullrequestreview-6160090852) on `4a49ad5`.

- Option reconciliation captures the focused option key before moving nodes. It restores the same enabled option afterward, or chooses a surviving selected/first option and then an in-picker control when none remain. Roving tab stops follow the restored focus. Three browser cases remove a neighbour, remove the focused option, or make it unavailable; each continues with arrow-key navigation after the broadcast.
- Picker close now falls back to a control in a connected, open parent dialog. Navigation is the fallback only when that parent is absent or closed. A separate row-deletion test asserts that the editor stays open, Close receives focus and Enter still closes it. The existing document-deletion and explicit-parent-close tests continue to pass.

Focused verification: all 18 picker tests passed. The first full run reported 572 passed and one existing renderer “no valid context” failure. With SDL and PyOpenGL explicitly set to EGL, all 44 tests in that renderer file passed, followed by Ruff and the full suite: 573 passed, 1 warning in 299.19s, exit 0.

Deslop: renamed the captured key to `focusedKey`, reviewed the code diff and shortened the handoff prose. The full post-deslop rerun passed: Ruff clean; 573 passed, 1 warning in 304.07s, exit 0, with `LIBGL_ALWAYS_SOFTWARE=1 PYOPENGL_PLATFORM=egl SDL_VIDEO_X11_FORCE_EGL=1` under Xvfb. No renderer files changed.

## Review round 3 (final authorized fix round)

Addresses [review 6160520208](https://github.com/pepperhorn/visualz/pull/31#pullrequestreview-6160520208) on `2253833`.

- An index-keyed trigger does not establish row survival. Refresh now dismisses an array-backed picker when the authored array differs beyond the chosen field, then focuses a surviving editor control. With no stable row IDs in the schema, this is conservative: unsafe array changes already rejected by the save guard now close the stale popup instead of allowing it to retarget another row. A change only to the chosen field still keeps the picker open and rebases its save.
- Focus fallback checks that each candidate actually received focus. It tries the active navigation button, then the More summary, then other navigation buttons. A 360 px scene-deletion test collapses More before opening the picker, checks focus on the visible summary after deletion, and opens the menu with Enter.
- Selection uses an inset teal border and dot. Keyboard focus uses a separate white outline. The browser test compares the selected option before/after keyboard focus, checks `:focus-visible`, and navigates away and back. The rendered cue was also inspected in `/tmp/0014-selected-keyboard-focus.png`.

Edge cases rechecked: first, middle and last authored row deletion all dismiss the picker, preserve the remaining data and send no PATCH; row content changes and reorders dismiss without retargeting or writing; same-field remote changes still save VT323. The focused picker suite passed all 22 cases.

First full verification for round 3: Ruff clean; 577 passed, 1 warning in 314.81s, exit 0, with explicit EGL under Xvfb.

Deslop: expanded the dense style probe, required an actual element in the focus-success check, and reviewed the code diff and handoff prose. Full post-deslop verification passed: Ruff clean; 577 passed, 1 warning in 317.01s, exit 0. The run used the explicit EGL/Xvfb environment shown above.

## Screenshots
Palette, font and asset sheets/popovers at 360 px and 1280 px are in `0014-preview-picker-screenshots/`, linked from the PR body. The browser test reproduces them under `/tmp/0014-screenshots/`.
