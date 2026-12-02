# Handoff: 0013 — Live overlay toggle and fade clarity (Codex → lead)

- **Date:** 2026-12-02
- **Type:** return
- **Ledger:** 0013
- **Branch:** `orch/0013-live-overlay-toggle`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-482307a6-8bb5cfc87ecd5895`
- **PR:** https://github.com/pepperhorn/visualz/pull/19
- **Base commit:** `56ab4fc`
- **Port:** 5330 (no server left running)
- **Status:** closed
- **Outcome:** done

## Goal and context

Live overlay thumbnails toggle on/off using the existing endpoints. Existing template animation settings identify Fade in and Fade out and explain their shared duration. Scope and acceptance criteria come from [dispatch](2026-12-02-0013-live-overlay-toggle--lead-to-codex.md); this quick item has no spec or plan.

## Scope

- **Owned and changed:** `web/index.html`, `tests/web/test_live_overlay_toggle.py`, the dispatch acknowledgment and this return handoff.
- **Out:** other UI work, APIs, schema, stage implementation, font picker, Pi access and deployment. No ledger changes.

## Acceptance criteria and changes

- [x] Each thumbnail and its caption form one native button. Clicking an inactive overlay calls its take-live endpoint; clicking the current one calls clear; selecting another switches.
- [x] Visible On/Off text and `aria-pressed` reflect shared state. Two Chromium clients verify clicks, Enter/Space, switches, Previous/Next/Clear, Blackout/Restore, mode changes and Now playing edits.
- [x] Chromium-driven state changes reach the real GL Overlay renderer. Tests check active identity and rendered RGB pixels, including clear and switching. No stage code changed.
- [x] Existing Enter/Leave selects show Fade in/Fade out for their existing `fade` value. Duration help explains seconds, both directions, and the outgoing template's Leave behavior.
- [x] Editor tests save Cut, Slide, MTV and Fade in each direction, save duration, check a second client, and reload to confirm values. Other animation values remain intact.
- [x] Installed fractional sliders remain unchanged; their existing Chromium regressions pass in the full suite.

## Verification

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

```text
All checks passed!
281 passed, 1 warning in 70.07s (0:01:10)
```

The warning is pygame's existing pkg_resources deprecation. All tests ran, including Chromium and GL tests; no skips. Orch-deslop reviewed code and prose: no cleanup edits needed. Full verification passed before and after review; the output above is the final run.

## Decisions made

- Keep overlay names as stable accessible button names; show On/Off in the caption and expose state through `aria-pressed`.
- Test the production Overlay renderer against browser-driven Store state under Xvfb, with no stage changes or Pi access.
- Preserve schema values and existing Enter/Leave field names; only option labels and help text change.

## Known gotchas / GBrain

Consulted GBrain pages: **Visualz overlay renderer merged**, **Visualz overlay integration merged**, **Visualz web controls merged**, **Visualz stage engine merged**. No GBrain writes.

Default overlay order is Logo bug, Lower third, Title card. Logo bug starts empty. The display buffer's alpha remains opaque when cleared; stage pixel assertions compare RGB.

## Open questions and follow-ups

None. Lead should review the exact PR head and route it through the normal review/merge process. No merge, watch, deployment or new child was started.
