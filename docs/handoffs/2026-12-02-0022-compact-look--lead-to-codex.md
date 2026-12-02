# 0022 · Compact Look on phones

- Date: 2026-12-02 · quick brief · ledger 0022
- Branch: `orch/0022-compact-look` · Port: 5420
- Dispatch after 0021 releases the shared template. Build on 0018's compact controls and 0019's Live palette move.

Replace the stacked Look cards with a single visual flow. Keep Pixel, Halftone and Off prominent. Lay out everyday adjustments as compact labeled rows with the slider and exact value close together rather than duplicating values on separate lines. Preserve full-size touch targets, labels, focus and the fixed transport. Keep the Scenes link as an inline shortcut, not a dedicated card. Put detailed theme, custom palettes and mode/source settings behind clearly named disclosures and remove redundant borders. Keep every current control reachable. No cue, save, sync, schema, or backend changes. Do not add a second quick palette picker after it moves to Live.

Own Look UI in `web/index.html`, focused phone regressions and task handoffs. Verify 360 and 412 px portraits including short-height keyboard access, desktop, no horizontal overflow, existing exact entry and slider saves, and access to advanced settings. Run Ruff, full Chromium/Xvfb, diff checks and orch-deslop. Draft PR with exact head and verification. No Pi access, merge, watch or child work.
