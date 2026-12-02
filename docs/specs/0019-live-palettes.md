# 0019 — Live palette selection and 12 new presets

- Status: approved by request · Ledger: 0019
- Depends on 0018 for the shared Live template.
- Context: GBrain `projects/visualz-phone-layout-pr-22`.

Put a compact palette picker and swatch preview on Live, next to the mode controls and ahead of detailed configuration. Move the quick picker there from Look. Keep custom palette editing under Look → Advanced. Use the existing selection and save path. Do not change what scene recall captures or when cues go live.

Add exactly 12 distinct presets with readable names and a useful range of dark-to-light contrast, including warm, cool, monochrome and high-energy looks. Keep Neon, Sunset, Ice and all existing custom palettes and the selected palette. Check that new presets are available on the already-configured Pi as well as a fresh install. Changing defaults alone is insufficient because Store loads a persisted state in place of defaults. Use an additive installation approach that does not overwrite any palette on name collision, change the active selection, or silently recreate an intentionally removed preset on every restart.

Acceptance: at 360 and 412 px, pick a palette from Live and see its swatches and committed choice update, including after reload. Custom editing remains available. Verify all 12 presets are valid and visibly distinct, no existing state is lost during upgrade, and an already-upgraded install remains stable. Run Chromium/Xvfb and Ruff. No new dependencies, transport changes or external asset requests.
