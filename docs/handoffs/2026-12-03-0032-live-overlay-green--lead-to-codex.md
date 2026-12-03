# Handoff: 0032 — Green Live overlay tiles (lead → codex)

- Date: 2026-12-03 · Type: quick · Status: open
- Ledger: 0032 · Branch: orch/0032-live-overlay-green · Base: 0a931a76db192462a362fa6901dc8151df231979 · Port: 5520

## Goal

The operator can identify the On overlay immediately. Fill the full Live overlay tile green, including the large preview area, not only the border or label.

## Files you own

Live overlay styles/markup in web/index.html, targeted browser coverage in tests/web/, and the 0032 handoffs. No API, stage rendering, or deployment changes.

## Acceptance criteria

- Style the tile from the authoritative On/Off state already reflected in aria-pressed, not hover or focus. Keep the explicit On/Off label.
- The green fill is visible across the preview area even where the thumbnail has opaque dark pixels. Keep preview content and the label legible and preserve a visible, distinct keyboard focus indicator.
- Off tiles stay neutral, including after toggling off or switching overlays. No behavior change to toggling, pending state or previews outside Live.

## Verify with

Ruff, git diff --check, and targeted Chromium browser coverage for On/Off, including the opaque preview area and focus. Run the full suite if practical. Run orch-deslop before pushing.

## Receiver ack

I will style Live tiles from `aria-pressed` so the full On tile stays green over opaque preview pixels. I will preserve labels, keyboard focus, toggle and pending behavior, add targeted Chromium coverage, and return a draft PR without deployment or merge. No open questions.
