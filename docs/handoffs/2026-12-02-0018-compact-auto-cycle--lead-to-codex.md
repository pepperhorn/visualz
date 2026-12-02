# 0018 · Compact Live Auto-cycle panel

- Date: 2026-12-02 · quick dispatch · ledger 0018
- Branch: `orch/0018-compact-auto-cycle` · Base: `1cb29ca` · Port: 5380
- Context: [phone layout release](2026-12-02-0017-t1-layout-only--lead-to-codex.md). GBrain: projects/visualz-phone-layout-pr-22 and projects/visualz-fractional-sliders-pr-14.

## Goal and scope

The user's screenshot shows Live → Auto-cycle as a card around double nested fieldsets, with zero-based mode labels and separate rows for each action. Flatten that panel into a single surface. Keep the Auto-cycle disclosure, and group enable, trigger, interval and fade under clear labels. Keep exact numeric entry, but avoid showing duplicate oversized value fields and readouts. Show each mode in one compact row with its selector and accessible move/remove buttons, one-based sequence labeling where shown, and one Add mode action. Use subtle separators and the existing visual language. Preserve comfortable touch targets, keyboard focus, and the fixed live controls. Scope style changes to this panel; do not redesign generic forms or touch Look, overlays, or transport behavior.

## Owns and acceptance

Own `web/index.html`, a focused phone layout regression in `tests/web/test_phone_layout.py`, and 0018 handoffs. Reuse the existing save machinery, schema, unit/race guards, mode order, add/remove/reorder behavior and duration limits. No request path, persistent format, dependencies, firmware or backend changes. No nested bordered cards in this panel. Verify at 360 and 412 px, including short viewport, and desktop with a real Chromium render, no horizontal overflow, one-line mode rows and reachable controls. Exercise enable, trigger/interval, fade slider and exact entry, and mode add/remove/reorder against committed state. Follow the optional Chromium fixture conventions. Capture an artifact if useful, without requiring historical Git objects.

## Verify and return

Ruff, full Chromium/Xvfb and diff checks, then orch-deslop and re-verify. Keep original main checkout untouched. Open a draft PR and return its exact head, evidence, tradeoffs and any open questions. No Pi access, merge, watch or child work.

## Receiver ack

I will flatten only Live Auto-cycle into one surface, with compact one-line mode rows and exact numeric entry. Existing save, unit/race guards and sequence operations will remain in place. I own web/index.html, the focused phone regression and 0018 handoffs; I will verify Chromium at phone/short-phone/desktop sizes and committed control actions, then return a draft PR. No open questions.
