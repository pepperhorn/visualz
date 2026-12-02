# Handoff: 0017-t1 — Phone navigation, Live and Look (lead → Codex)

- **Date:** 2026-12-02 · **Type:** dispatch · **Ledger:** 0017
- **Branch:** `orch/0017-t1-phone-live-look` · Base includes `671b64b`
- **Worktree:** isolated T3 · **Dev port:** 5371
- **Spec:** [phone UI mockup alignment and audit](../specs/0017-phone-ui-mockup-alignment.md) · [plan](../plans/0017-phone-ui-mockup-alignment.md)
- **Mockups:** [docs/mockups/index.html](../mockups/index.html) · **Status:** open

## Goal and ownership

Own `web/index.html`, `tests/web/test_phone_layout.py` and T1 handoffs. Implement A1–A3 and A5 for Live, Look, and navigation. The approved spec is authoritative where the original mockups also show features not implemented in this app. The overlay editor layout, font picker, recorder, network mixer, new assets from external services, APIs, schemas, and Pi changes are out of scope.

- Live: compact recognisable static mode art, show overlay tiles ahead of expanded settings, move mode auto-cycle details into a discoverable disclosure, show actual audio level and one-based USB slots. Keep Previous/Next/Clear/Blackout reachable without opening an editor, including at 360 px. Keep the production overlay toggle state machine and fade behavior.
- Look: direct Pixel/Halftone/Off selection, preview palette swatches, bring commonly used sliders and scene recall forward. Keep exact numeric entry, advanced settings, and existing multi-client autosave.
- Phone: primary tabs and explicit usable More for secondary pages without horizontal clipping. Desktop navigation remains usable. The newly merged System Download backup ZIP must remain discoverable and work through More. Maintain a11y names, focus, keyboard actions, changing/disconnected state, and guard pending controls.
- Browser acceptance: 360 px and 412 px portrait plus desktop. Verify actual Chromium layout order, hit areas, disclosures, navigation, selected/saved states and preserved controls. Capture representative Live and Look screenshots as test artifacts or provide an auditable reproduction. No external resources.

GBrain context: `projects/visualz-fractional-sliders-pr-14`, `projects/visualz-overlay-tile-release-pr-19`, `projects/visualz-backup-backend-pr-15`. Backend contracts are unchanged.

## Verify

Ruff, full Xvfb/Chromium suite, diff check and orch-deslop. Draft PR and return exact head, layout evidence and limitations. No Pi access, merge, watch or child work. No open scope questions.

## Receiver ack

I will implement A1–A3 and A5 for phone navigation, Live and Look in the owned HTML and new phone-layout tests, preserving exact entry, autosave, overlay toggles and backup download. I read the spec/audit, plan, original mockups and GBrain slider/overlay release context. No scope questions. Base is 2094a1c; no editor overhaul, backend, Pi access or child work.

### Layout-only split acknowledgement

I read the approved addendum at `cff4fba` and R3 review 6147406888. I will preserve phone layout, real telemetry and keyboard visibility/focus, restore action and capture paths from deployed `671b64b`, remove Look scene shortcuts in favor of Scenes navigation, and replace broader-ordering tests with deployed-flow parity tests. Scene ordering is deferred. No scope questions.
