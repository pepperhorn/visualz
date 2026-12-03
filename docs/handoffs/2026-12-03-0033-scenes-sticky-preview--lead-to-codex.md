# Handoff: 0033 — Scenes page: sticky composite preview with show/hide (lead → codex)

- **Date:** 2026-12-03
- **Type:** quick
- **Ledger:** 0033 · **Spec:** docs/specs/0024-scene-layers.md (Scenes editor, merged in #36) · **Plan:** —
- **Branch:** orch/0033-scenes-sticky-preview · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 483537a
- **Port (if running a server):** 5530
- **Status:** open

## Goal
The human asked for this layout on the Scenes page, and it was never integrated:
- The **composite preview sits at the top of the Scenes page and stays sticky** while the operator scrolls.
- The layer controls and options sit **below** it.
- The preview has a **Show/Hide toggle**.

Today the "Composite preview" card is built after the layer stack in the scene builder (`web/index.html`, the `card("Composite preview", c)` block near line 3889). It scrolls away with the page.

## Files you own
- `web/index.html` (Scene builder layout and CSS only)
- a new browser test, `tests/web/test_scene_sticky_preview.py`
- your 0033 handoff files

Open PR #41 (0032, Live overlay tiles) also edits `web/index.html`, in the Live overlay area. Stay out of that area. If your branch conflicts with main after #41 merges, merge main in and resolve.

## Acceptance criteria
- [ ] The preview block holds the image, the elapsed-seconds input and the Refresh button. It is the first thing in the Scenes builder, and it is `position: sticky; top: <below any existing sticky header>` while the controls scroll underneath it.
- [ ] On phones the sticky preview is capped (e.g. `max-height: 40vh`, image scaled to fit) so the controls stay usable. On desktop it can be larger but stays capped.
- [ ] **Show/Hide toggle:**
  - A button in the preview header (`aria-expanded`, `aria-controls`).
  - Hiding collapses the block to a slim sticky header bar and **pauses preview requests**. Showing resumes them and refreshes once.
  - The choice is remembered per device in `localStorage`, wrapped in try/catch. The default is shown.
- [ ] No behaviour change to the preview logic itself (debounce, coalescing, revision checks, object URL revocation), to saving, or to Live recall.
- [ ] Works at 375 px wide with no horizontal scroll, and keyboard-accessible.
- [ ] Browser tests cover:
  - the order (preview before controls)
  - that the preview stays in view after scrolling
  - that toggling hides it and stops requests
  - that the toggle state survives a reload
- [ ] `.venv/bin/ruff check . && .venv/bin/pytest` pass.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
git diff --stat main...HEAD
```

## Receiver ack
I will move the composite preview before the scene controls, keep it sticky with capped phone/desktop sizing, and add an accessible Show/Hide button with local device persistence. Hidden previews will stop scheduling requests; showing refreshes once. I own only Scene builder CSS/layout and its preview visibility gates in web/index.html, tests/web/test_scene_sticky_preview.py, and these 0033 handoffs. I will preserve the existing request/revision/object URL behavior and stay out of PR #41's Live area. No open questions.

## Scope update from the human (2026-12-03)
The human also requested consolidating stacked cards, showing either sliders or numerical entries (sliders by default), and two columns on desktop. This authorizes Scene-specific field presentation changes in the existing owned web/index.html and browser test. Generic form behavior outside Scenes stays unchanged. The existing Scene integration test also needs to select number mode before its numeric entry checks (`tests/web/test_scene_builder.py`).

## Receiver ack — fix round 4
Starting from origin/main fc53544 on orch/0033-r4-sticky-room. I will replace the fixed height cutoff with a measured budget for the preview, navigation/notices, footer and tallest visible focusable control, with hysteresis. I will preserve late-response scroll behavior, add the 501 px cases and height sweeps, update the return, and open a new draft PR. Owned files are web/index.html, tests/web/test_scene_sticky_preview.py and the 0033 handoffs. No open questions.
