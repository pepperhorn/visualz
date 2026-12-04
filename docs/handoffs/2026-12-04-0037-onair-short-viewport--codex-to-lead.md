# Handoff: 0037 — On Air short viewport (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0037 (quick; no separate spec or plan)
- **Branch:** orch/0037-onair-short-viewport
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-ee7d0f0b-21efbe8465d6e087
- **PR:** https://github.com/pepperhorn/visualz/pull/54 (draft)
- **Initial implementation commit:** 6c01ee4; review r1 fixes follow c602ba0
- **Base commit:** 409202f
- **Port:** 5570 (no server started)
- **Status:** closed
- **Outcome:** done

## Goal and context

Fix both findings in [the dispatch handoff](2026-12-04-0037-onair-short-viewport--lead-to-codex.md), from [PR #53's final review](https://github.com/pepperhorn/visualz/pull/53#pullrequestreview-6182890159): empty preview polling and navigation overlap at 568×320, and the corrupt-JPEG route-swap race.

## Scope

- **In / files owned:** On Air CSS/JS in `web/index.html`, `tests/web/test_stage_thumbnail.py`, and this task's handoffs.
- **Out / do not touch:** Scenes preview logic, backend, dependencies, deployment, ledger, and other docs. None changed.

## What changed

The measured room gates polling and panel visibility. Below 48 px, the panel collapses to the header toggle, labelled “Stage paused”. Resize and More toggles recalculate room; eligible polling resumes when room returns. Hiding the whole panel removes its padding and border from the navigation's path.

[Review r1](https://github.com/pepperhorn/visualz/pull/54#pullrequestreview-6183400245) found that the longer initial paused label could change header height, trigger a feedback loop at 350×413, and cover navigation at 375×312. The toggle now has a fixed 140 px width and one line in every state, so room measurement is independent of its label and panel visibility. At heights up to 400 px, the header uses one row containing connection status and the toggle. Branding, FPS, and save-status details are hidden in that short layout. This also clears the two-row More menu at 320×280.

`aria-expanded` follows actual panel visibility. `aria-pressed` exposes the saved enabled preference, including while temporarily paused. The paused button's tooltip explains why polling is paused and how to turn it off.

The corrupt-JPEG test uses one route: two valid responses, followed by corrupt responses. It holds the third request until the valid image is visible and its src recorded, then waits for the fourth request, which proves that the third decode finished. There is no route swap or timed wait for this assertion.

## Acceptance criteria

- [x] At 568×320, 667×375 and 375×667, with More open and closed, visible navigation is hit-testable above the footer before any page scroll.
- [x] Small viewports with insufficient room collapse and stop requests. With the compact header, some previously paused viewports now fit a nonzero preview.
- [x] Swept 198 combinations: widths 320, 350, 375, 400, 568, 600, 601, 667, 700; heights 280, 300, 312, 320, 360, 375, 381, 400, 413, 440, 480; More open and closed. Each checks navigation hit tests at scroll Y=0, aria-expanded, stable visibility, no hidden polling, and at most three requests per 1.1 seconds while visible.
- [x] Dedicated 350×413 regression checks request count and unchanged header bounds after enabling the stage.
- [x] Corrupt-JPEG test passed 50 consecutive runs.
- [x] No programmatic scrolling added; all 29 sticky Scenes tests and the stage-open Scenes regressions passed.
- [x] Fix round 1: Ruff and all 1,176 tests passed, with Playwright and software EGL running and zero skips.
- [x] orch-deslop reviewed the code diff and prose; no cleanup changes were warranted. No unrelated files changed.

## Verify with

Setup: Python 3.11 editable dev install, Playwright 1.65.3, cached Chromium 1255. Full verification requires the same software EGL settings used for PR #53. Keep scratch in this worktree.

```bash
mkdir -p .venv/task-tmp
.venv/bin/ruff check .
TMPDIR="$PWD/.venv/task-tmp" SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest
for i in $(seq 50); do TMPDIR="$PWD/.venv/task-tmp" DISPLAY=:99 .venv/bin/pytest -q -x tests/web/test_stage_thumbnail.py -k corrupt || break; done
git diff main...HEAD --check
git diff --stat main...HEAD
```

Verification output:
```text
All checks passed!
Fix round 1:
8 passed, 22 deselected in 272.84s (0:04:32)
Includes the 198-case sweep and the threshold request-rate regression.
1176 passed, 1 warning in 1126.81s (0:18:46)
Zero skips; full run repeated the sweep successfully.
Original implementation: 1174 passed, 1 warning in 823.16s (0:13:43)
Original corrupt-JPEG repetition: 50 consecutive passes
```

The warning is pygame's existing `pkg_resources` deprecation. An initial implementation run with DISPLAY alone failed in renderer tests; software EGL resolved those environment failures. No hardware qualification or deployment performed.

## Decisions made / known gotchas

- Use 48 px as the minimum useful preview height and preserve the user's enabled preference while temporarily collapsed. Measure header, navigation, and footer only; the panel contributes nothing to the room calculation. Fix the toggle's footprint to remove the label-dependent measurement feedback.
- Use a compact header at heights up to 400 px so even the narrow two-row More menu clears the footer across the requested 280–480 px sweep. This CSS depends only on viewport height, never room eligibility.
- A collapsed details element can leave descendant layout boxes in Chromium. Navigation assertions use `checkVisibility()` to exclude those hidden buttons.
- GBrain page consulted: **Visualz preview picker for styled choices** (`projects/visualz-preview-picker-pr-31`), especially the warning that dev extras omit Playwright. Installed Playwright explicitly; no GBrain writes.

## Open questions, follow-ups, and lead action

No open implementation questions or out-of-scope issues. Lead should review the draft PR and update the ledger. No ADR proposed. For GBrain: software EGL settings above are needed for a full zero-skip run on this host.
