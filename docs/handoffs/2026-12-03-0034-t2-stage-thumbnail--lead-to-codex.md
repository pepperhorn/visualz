# Handoff: 0034-t2 — Stage mirror thumbnail in the control UI (lead → codex)

- **Date:** 2026-12-03
- **Type:** dispatch
- **Ledger:** 0034 · **Spec:** — (suggestion S26, accepted: "build the live s26") · **Plan:** — (T1 backend merged as #44; this is T2, the UI)
- **Branch:** orch/0034-t2-stage-thumbnail · **Worktree:** created by T3
- **PR:** <url once opened>
- **Base commit:** main after #52 (0033 final) merged
- **Port (if running a server):** 5542
- **Status:** open

## Goal
The operator can see what the projector shows from their phone. The control page gets a "Stage" thumbnail of the live output, fed by the T1 mirror endpoint. It polls only while it is visible and adds no cost when it is hidden.

## Context you need
- T1 dispatch: `docs/handoffs/2026-12-03-0034-t1-stage-mirror--lead-to-codex.md`.
- T1 return handoff, especially "T2 integration / follow-ups": `docs/handoffs/2026-12-03-0034-t1-stage-mirror--codex-to-lead.md`.
- How the endpoint behaves (from T1):
  - `GET /api/stage/image/stage-mirror` returns a 480×270 JPEG of about 16 KB.
  - Each request renews demand for 10 s.
  - The first request after idle returns 404 and starts capture; retry it.
  - Contexts without mirror support, such as the Pi, keep returning 404.
  - The mirror makes at most 2 frames per second. Measured on videopc, fps is unchanged.
  - Use a cache-busting query on every request so each one reaches the server.
- The Scenes page already has a sticky composite preview with Show/Hide (0033, #45/#48). Read how it handles sticky height, short landscape viewports and focus. Don't regress it.
- The header (`web/index.html`, `<header>`) shows the connection state and fps.

## Scope
- **In:**
  - A "Stage" toggle button in the header, next to the connection and fps status, labelled "Show stage" or "Hide stage" with `aria-expanded`.
  - When open, a panel directly under the header shows the thumbnail at 16:9. It is available on every page and is **not sticky**, to avoid stacking with the Scenes sticky preview.
  - Collapsed by default. The open or closed choice is remembered per browser in `localStorage`, wrapped in try/catch.
  - Polling about twice a second, only while the panel is open, the document is visible (`visibilitychange`), and the previous request has finished (never overlapping).
  - Swap images without flicker: decode the next frame before showing it.
  - If it stays at 404 for more than about 5 s, or the stage reports a `mirror_error` in status, show a short message: "Stage preview unavailable on this device" or the error. Keep retrying slowly, about every 5 s.
- **Out:** backend changes (T1 is done), and changing the Scenes preview behaviour.
- **Files you own:** `web/index.html`, `tests/web/test_stage_thumbnail.py` (new), and your own handoff files for 0034-t2.
- **Do not touch:** `visualz/**`, other tests, other docs.

## Acceptance criteria
- [ ] AC1: The toggle opens and closes the thumbnail on every page; the state survives a reload.
- [ ] AC2: No requests to `/api/stage/image/stage-mirror` while the panel is closed or the tab is hidden; at most one request in flight; about 2 requests a second while open.
- [ ] AC3: A 404 on the first request is retried and the image appears once frames arrive. A persistent 404 shows the unavailable message, and the page stays usable.
- [ ] AC4: At 375×667, 667×375 and 1280×900, the open panel doesn't cover the nav, footer or focused controls. The Scenes sticky preview still works with the panel open, including its Tab focus behaviour.
- [ ] AC5: Headless Chromium tests cover AC1–AC4, using a stubbed endpoint in the existing web test style.
- [ ] AC6: `ruff check . && pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
```

## Known gotchas / decisions already made
- **0033 outcome (human decision, #52):** no JavaScript on the control page may scroll the page programmatically: no `scrollIntoView`, `scrollTo`, `scrollBy` or `scrollTop` writes. Focus visibility relies on CSS `scroll-padding` and `scroll-margin` from measured heights, kept up to date by a ResizeObserver. If the open thumbnail panel changes the header area's height, feed that into the same measured variables and keep the same no-programmatic-scroll rule. The Scenes tests in `tests/web/test_scene_sticky_preview.py` record programmatic scrolls and must keep passing with the panel open.
- Lead decision: the panel is not sticky. Two sticky regions on a landscape phone left no room for controls in 0033's reviews.
- /tmp on the build host has a small quota, so keep scratch files in your worktree.
- GBrain: `projects/visualz-https-control-0030`. The page may be served over HTTPS on 443 as well as HTTP on 3502, so use relative URLs only.

## Open questions
None.

---
## Receiver ack
Adopted existing PR #53 on lead instruction, using local branch t2-adopt to
preserve checkout isolation. I will merge origin/main, retain its final Scenes
code and native focus behavior, and verify Stage polling and Scenes coexistence.
The lead confirmed Text overlap accepted in #52 must be compared open versus
closed, rather than repaired. Picker/compact-Look scrolling remains out of scope.
I will fix the review's stale-JPEG finding using capture sequence/timestamp
metadata and a real-route regression. Only the assigned HTML, thumbnail tests
and task handoffs change relative to main. GBrain pages read: Visualz preview
picker for styled choices; Visualz stage engine merged.

---
## Return (implementer → lead; write as …--codex-to-lead.md)
