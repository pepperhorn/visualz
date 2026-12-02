# Handoff: 0013 — Live overlay toggle and fade controls (lead → Codex)

- **Date:** 2026-12-02
- **Type:** quick
- **Ledger:** 0013
- **Branch:** `orch/0013-live-overlay-toggle`
- **PR:** pending
- **Base commit:** `00f1105` plus this brief
- **Port:** 5330
- **Status:** open

## Goal

Make Live overlay thumbnails behave like on/off toggles. Make the existing per-overlay fade-in, fade-out and duration easier to find and understand.

## Scope

- **Files owned:** `web/index.html`, `tests/web/test_live_overlay_toggle.py` and your handoffs.
- **Out:** architecture, new schema or API, global fades, logo transparency, font picker, broad phone UI redesign and live Pi access.

## Acceptance criteria

- [ ] Tap an inactive overlay to take it live. Tap the current one to clear it. Tap a different one to switch to it. Use the existing take-live and clear endpoints.
- [ ] Show a visible On/Off indicator and `aria-pressed` from shared overlay state. Verify a second operator's changes update the toggles and keep keyboard access and footer Previous, Next, Clear, and Blackout working.
- [ ] In the overlay editor, make the existing per-template Enter/Leave animation choices visibly identifiable as Fade in and Fade out in their respective selects, and explain the shared duration in seconds. Preserve Cut, Slide, MTV and any current settings. The outgoing template's own Leave setting still controls clearing or switching away from that template.
- [ ] Verify normal toggle, two-client synchronization, and editing both fade directions with real Chromium. Do not overlap the later phone redesign or change rendering behavior just to test the interface.

## Verify with

```bash
.venv/bin/ruff check .
PYTHONPATH=/tmp/visualz-t6-playwright xvfb-run -a .venv/bin/python -m pytest
```

## Receiver ack

I will make Live overlay thumbnails toggle using the existing live/clear endpoints, reflect shared state with visible On/Off and aria-pressed, and clarify the existing fade options and duration without changing rendering or installed sliders. I own only web/index.html, tests/web/test_live_overlay_toggle.py and task handoffs. I will verify with Chromium, run full verification and orch-deslop, and return a draft PR without Pi access or merge. No open questions.

GBrain consulted: Visualz overlay renderer merged; Visualz overlay integration merged; Visualz web controls merged; Visualz stage engine merged.
