# 0023-t2 · Five-mode catalog and Live tiles

- Date: 2026-12-02 · staged dispatch · ledger 0023
- Branch: `orch/0023-t2-visual-mode-catalog` · Port: 5432
- Requires renderer merge `359abe7` and an available shared web template. Start from main at dispatch.
- [Spec](../specs/0023-five-visual-modes.md) · [plan](../plans/0023-five-visual-modes.md) · [T1 return](2026-12-02-0023-t1-five-visual-renderers--codex-to-lead.md)

Expose spectrum-grid, oscilloscope, star-tunnel, ribbons and beat-mosaic in Live with distinct compact tiles and in the optional Auto-cycle choices. Use the existing cue and save paths. Never append to configured sequences or change the active mode. Include new modes in fresh and existing installs, preserving custom settings and compatible saved scenes. Be explicit about restart, backup and rollback implications. Work against the palette-aware version 2 state, including older upgrades. Avoid altering the renderer or creating new public endpoints. Respect the Auto-cycle compact controls and avoid making the enlarged mode grid dominate the phone.

Own catalog and related state/schema tests, the Live tile styling/labels, relevant browser expectations, and task handoffs. Verify all thirteen are visible and selectable on phone, reload persists, existing Auto-cycle order and active mode remain unchanged after upgrade, and selecting/recalling a new mode works end to end. Ruff, diff, full GL and Chromium/Xvfb, orch-deslop and independent exact-head review. No Pi access, merge, watch or child work. Lead owns physical Pi benchmark and rollout.

## Receiver ack

I will install the five renderer keys into fresh and upgraded catalogs, preserve active modes, custom parameters, palettes, scenes and Auto-cycle lists, and expose compact distinct Live tiles through the existing save/cue paths. I own settings/catalog integration, Live styling, related tests and task handoffs. I will verify Chromium phone layout, persistence and real GL/full tests, run orch-deslop, then open a draft PR for lead review. No Pi, merge, watch or child work. GBrain consulted: `projects/visualz-stage-engine-pr-12` and `projects/visualz-phone-layout-pr-22`. No open questions.
