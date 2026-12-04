# Handoff: 0034-t2 — On Air panel (codex → lead)

- **Date:** 2026-12-04
- **Type:** return
- **Ledger:** 0034; quick task, no separate spec/plan
- **Dispatch / acceptance criteria:** [T2](2026-12-03-0034-t2-stage-thumbnail--lead-to-codex.md)
- **Context:** [T1 return](2026-12-03-0034-t1-stage-mirror--codex-to-lead.md), [Scenes return](2026-12-03-0033-scenes-sticky-preview--codex-to-lead.md)
- **Branch:** orch/0034-t2-stage-thumbnail
- **Worktree:** /home/t3box/.t3/worktrees/visualz/t3-68d4c991-658de4379f6addcf
- **Base:** exact PR #52 head 040e42c8b24b6d18387a3ca452c6b4f5b32723c2; current main 5b38124 inspected, with no runtime dependency differences
- **Port:** 5542 (no development server started)
- **Status:** closed; outcome done
- **PR:** https://github.com/pepperhorn/visualz/pull/53 (draft, stacked on #52)

## Goal and scope
The operator can open a non-sticky On Air thumbnail of actual stage output on
any control page. Owned files are web/index.html, new
tests/web/test_stage_thumbnail.py, the dispatch ack and this return. Backend,
Scenes behavior, other tests, dependencies, ledger and deployment are outside
scope. Scenes changes are inherited from #52, not copied or edited. An initial merge
of current main brought only unrelated docs; it was removed from this task
branch so the stacked diff contains only owned files.

## What changed
- Header Show/Hide On Air toggle with aria-expanded and aria-controls. Collapsed
  by default; localStorage remembers the choice, with denied-storage fallback.
- A 16:9 panel in normal document flow immediately below the header. Its width
  is bounded by 480 px, available width and viewport height on short phones.
- Cache-busted relative GET requests at about 2 fps. One fetch/blob/decode chain
  runs at a time. Decode completes before replacing the visible frame; superseded
  object URLs are revoked. An 8-second timeout bounds network waits.
- Closing, scrolling the panel off screen, hiding the document, disconnecting or
  leaving the page cancels demand. Epoch checks discard late frames. Reopening,
  scrolling back, visibility restoration and reconnection resume demand.
- Initial 404s retry at the normal rate. Five seconds of failures shows the
  unavailable message and slows retries to 5 seconds. mirror_error telemetry
  shows its text and selects slow retries immediately; clearing it resumes normal
  polling. Corrupt images cannot replace a decoded frame.

## Acceptance and verification
Chromium coverage includes default/persisted/denied-storage choice, cache busting
and polling rate, initial and persistent 404, slow responses, hidden document,
reconnect, corrupt frames, delayed decode with close/reopen, and layout/focus at
375×667, 667×375 and 1280×900. Coexistence cases open Scenes, add Text and Tab
through controls while checking nav/footer/sticky-preview clearance. They also
check that scrolling away stops On Air requests and scrolling back restarts them.

Commands:
```bash
.venv/bin/ruff check .
SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/0034-t2-final
git diff --check
git diff --stat origin/main...HEAD
git diff --stat origin/orch/0033-r4-sticky-room...HEAD
```

Pre-cleanup full verification: `1106 passed, 1 warning in 680.46s (0:11:20)`.
The first full run collected seven new tests. Extended targeted verification,
including the eighth delayed-decode case and Scenes regressions: `44 passed in
155.43s (0:02:35)`. Final full run after orch-deslop:

```text
$ .venv/bin/ruff check .
All checks passed!
$ SDL_VIDEODRIVER=offscreen PYOPENGL_PLATFORM=egl EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 DISPLAY=:99 .venv/bin/pytest -x -q --basetemp=/dev/shm/0034-t2-final
1107 passed, 1 warning in 678.32s (0:11:18)
$ git diff --check
(no output)
```
All tests ran, including Chromium and software EGL; no skips. The warning is the
existing pygame pkg_resources deprecation. Scope relative to exact #52 head is
only the four owned files; main also shows inherited, separately reviewed Scenes
changes until #52 merges. Implementation commit: 9887e8b.

## Orch-deslop
Reviewed the owned diff and return prose. Removed unused error detail from the
poll failure path and formatted the added HTML/JS to match its surroundings.
No Scenes code was changed. The final full verification passed after this review.

## Decisions made / known gotchas
- The current approved brief calls the operator UI “On Air”; the backend image
  name and stage-preview-shown storage key retain “stage”.
- IntersectionObserver pauses demand when the open panel scrolls out of view.
  The panel does not reserve any sticky clearance; Scenes keeps its existing
  measured room and focus rules without changes.
- Repeated errors, including decode errors and HTTP failures, use the same
  unavailable/backoff policy. Socket loss reports reconnection separately.
- Setup uses Python 3.11 and Playwright 1.65.3 with cached Chromium revision 1255;
  no dependency files changed. Test scratch goes in /dev/shm for host /tmp quota.
- GBrain pages read: Visualz Scene Builder release; Visualz phone layout release;
  visualz 0030 — HTTPS control UI on videopc. Requests use relative URLs for both
  HTTP and HTTPS. No secrets or deployment access was needed.

## Open questions / follow-ups
None for implementation. Lead arranges independent review and merges after #52.
The endpoint's hardware qualification remains T1/lead work; these tests stub
JPEGs and do not qualify live Intel performance or Pi capture support.

## For GBrain (lead to promote)
On Air demand includes HTTP fetch and image decoding in one serialized operation.
A non-sticky panel avoids adding another sticky obstruction above Scenes.
