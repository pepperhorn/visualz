# Handoff: 0037 — On Air short viewport (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0037 (quick; no separate spec or plan)
- **Branch:** orch/0037-onair-short-viewport
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-ee7d0f0b-21efbe8465d6e087
- **PR:** https://github.com/pepperhorn/visualz/pull/54 (draft)
- **Implementation commit:** 6c01ee4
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

The measured room now gates polling and panel visibility. Below 48 px, the panel collapses to the header toggle, labelled “Hide stage (no room)”. Resize and More toggles recalculate room; eligible polling resumes when room returns. Hiding the whole panel removes its padding and border from the navigation's path.

The corrupt-JPEG test uses one route: two valid responses, followed by corrupt responses. It holds the third request until the valid image is visible and its src recorded, then waits for the fourth request, which proves that the third decode finished. There is no route swap or timed wait for this assertion.

## Acceptance criteria

- [x] At 568×320, 667×375 and 375×667, with More open and closed, visible navigation is hit-testable above the footer before any page scroll.
- [x] At 568×320 the panel collapses and requests stop. Enlarging the viewport restores a nonzero frame and polling; shrinking it pauses again.
- [x] Corrupt-JPEG test passed 50 consecutive runs.
- [x] No programmatic scrolling added; all 29 sticky Scenes tests and the stage-open Scenes regressions passed.
- [x] Ruff and all 1,174 tests passed, with Playwright tests running and zero skips.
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
7 passed, 21 deselected in 18.59s  (focused viewport + corrupt tests)
1174 passed, 1 warning in 823.16s (0:13:43)
50 consecutive corrupt-JPEG runs: 1 passed, 27 deselected per run
```

The warning is pygame's existing `pkg_resources` deprecation. An initial full run with DISPLAY alone failed in renderer tests and was stopped; the software EGL run above passed every test. No hardware qualification or deployment performed.

## Decisions made / known gotchas

- Use 48 px as the minimum useful preview height; preserve the user's shown preference while temporarily collapsed. A 568×320 viewport is too short even with More closed, so it stays paused until room returns.
- A collapsed details element can leave descendant layout boxes in Chromium. Navigation assertions use `checkVisibility()` to exclude those hidden buttons.
- GBrain page consulted: **Visualz preview picker for styled choices** (`projects/visualz-preview-picker-pr-31`), especially the warning that dev extras omit Playwright. Installed Playwright explicitly; no GBrain writes.

## Open questions, follow-ups, and lead action

No open implementation questions or out-of-scope issues. Lead should review the draft PR and update the ledger. No ADR proposed. For GBrain: software EGL settings above are needed for a full zero-skip run on this host.
