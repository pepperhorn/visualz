# 0019 · Live palette picker and twelve presets

- Date: 2026-12-02 · dispatch · ledger 0019
- Branch: `orch/0019-live-palettes` · base `49caae5` · port 5390
- [Spec](../specs/0019-live-palettes.md) · [plan](../plans/0019-live-palettes.md)
- GBrain: `projects/visualz-phone-layout-pr-22`

Own the palette-specific Live/Look blocks, preset data and additive installation path, their browser/state tests and task handoffs. Move quick selection and swatches to Live near the mode controls, leaving custom editing in Look Advanced. Update tests that look for the quick picker on Look without weakening assertions. Use the approved spec for preset count and existing-install compatibility. Prefer the smallest approach and record deliberate removals, name collisions, repeat restarts and rollback implications. Do not touch mode registration (0023) or the Auto-cycle control. No broader cue ordering changes, external calls or dependencies.

Verify actual selection/persistence in Chromium on phones and verify upgrade compatibility in state tests. Run Ruff, full Chromium/Xvfb, diff and orch-deslop. Push draft PR; report exact head, returned decisions and tested upgrade/rollback behavior. No Pi, merge, watch, or child work.

## Receiver ack

Implement compact Live palette selection and swatches using the current save path, retain Look Advanced custom editing, and install exactly twelve new presets once without replacing collisions or changing selection. Verify upgrade/restart/removal behavior and phone selection persistence. Scope excludes modes, Auto-cycle, cue changes and Pi work. No open questions.
