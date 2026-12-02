# Handoff: 0017-t1 — Phone navigation, Live and Look (Codex → lead)

- **Date:** 2026-12-02 · **Type:** return · **Ledger:** 0017
- **Spec:** [approved spec and audit](../specs/0017-phone-ui-mockup-alignment.md)
- **Plan:** [T1](../plans/0017-phone-ui-mockup-alignment.md)
- **Dispatch:** [scope and acknowledgement](2026-12-02-0017-t1-phone-live-look--lead-to-codex.md)
- **Branch:** `orch/0017-t1-phone-live-look`
- **Worktree:** `/home/t3box/.t3/worktrees/visualz/t3-815b2c39-0dfe225b1e48d347`
- **Base:** `2094a1c` (includes backup control `671b64b`)
- **Port:** 5371 (temporary local fixture only; no Pi)
- **Status:** complete; review pending
- **PR:** https://github.com/pepperhorn/visualz/pull/22 (draft)

## Goal and scope

Implement A1–A3 and A5 for phone navigation, Live and Look. Owned files are `web/index.html`, `tests/web/test_phone_layout.py` and T1 handoffs. No overlay editor overhaul, font picker, recorder, backend, schema, API, dependency, deployment or Pi changes. The original mockups were read as visual direction; no mixer placeholders or external resources were added.

## Result

- Live has eight static CSS mode illustrations in two rows, followed by a three-column overlay thumbnail grid, real audio level, and one-based configured USB input slots. Auto-cycle and fade settings follow Now playing inside a disclosure.
- Previous, Next, Clear and Blackout fit one fixed row at 360 px. Clear retains its accessible name. Existing overlay toggle/pending/conditional-clear and animation behavior is unchanged.
- Look has direct Pixel/Halftone/Off buttons, selected palette swatches, scene recall/save and common controls. Exact inputs and existing fractional sliders still use the ordered autosave/draft handling. Contrast, halftone, theme, palettes, modes and source configuration remain in an advanced disclosure.
- Phone primary navigation is Live, Look, Overlays and More. More exposes Audio, Scenes, Assets and System without clipping. Desktop exposes every page. System's native backup ZIP control and error handling are preserved.

## Acceptance and evidence

- A1: Chromium asserts eight mode targets in two rows, three overlay tiles on one row, tiles before auto-cycle details, and no document overflow at 360, 412 and 1280 px.
- A2: live meter receives actual runtime level 0.63; configured zero-based inputs 16/17 display as USB inputs 17/18. All fixed footer targets share a row and are at least 44 px high. Existing web regressions cover overlay pending state and fade controls.
- A3: tests save exact brightness 1.23456, change style and palette, save and recall a scene, and retain a draft/focus through a second client's broadcast.
- A5: tests exercise More with Enter, every existing page, desktop resize after collapsing More, disclosure persistence, selected styles/modes and a real native backup ZIP with RESTORE.txt. Existing reconnect, concurrent autosave, backup failure and overlay toggle tests are included in full verification.
- Shared T3 Chromium preview independently confirmed no overflow at 360, 412 and 1280 px. At 360 px modes measured about 72 × 70 px; each footer action was about 80 px wide.
- Screenshots: `/tmp/visualz-0017-layout/live-{360,412,1280}.png` and `look-{360,412,1280}.png`. Screenshots show selected/saved state after interactions. Tests scroll to the top before capture; the fixed footer is at viewport height inside full-page captures.

## Verify with

```bash
.venv/bin/ruff check .
xvfb-run -a .venv/bin/pytest -q
git diff --check
# Reproduce the nine layout tests and six screenshots:
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0017-layout xvfb-run -a .venv/bin/pytest tests/web/test_phone_layout.py -q
```

Verification output after orch-deslop:

```text
All checks passed!
436 passed, 1 warning in 119.30s (0:01:59)
git diff --check: clean
```

The warning is the existing pygame/pkg_resources deprecation. Final log: `/tmp/visualz-0017-verified.log`. One earlier run ended with signal 143 before completion; the recorded rerun completed successfully. The separate layout run passed all nine tests in 15.43 s.

## Decisions made

- More and both settings disclosures start expanded so existing settings and secondary pages remain visible on first use. Users can collapse them with pointer or keyboard; disclosure state persists across renders and page switches for the session. More retains its state across navigation; expanding desktop width opens it so every desktop page stays visible.
- Artwork is static local CSS, not a stage preview. Overlay thumbnails retain the existing real preview endpoint and toggle state machine.
- Scene recall reuses the existing live endpoint. There is no invented active-scene indicator because the backend does not report one.
- Kept integer/union exact fields and bounded fractional sliders as implemented by 0012. No changes to unit guards, authored triggers or save ordering.
- Orch-deslop reviewed the complete diff and prose. Removed an unused background-size declaration and unrelated formatting edits; no new defensive wrappers or dependencies.

## Known gotchas and limitations

GBrain pages read: `projects/visualz-fractional-sliders-pr-14`, `projects/visualz-overlay-tile-release-pr-19`, `projects/visualz-backup-backend-pr-15`, `projects/visualz-system-backup-pr-21`. Repo docs and current code take precedence over earlier release notes.

Chromium only; no Safari, real handset hardware, stage rendering performance or Pi deployment was tested. Overlay previews remain server-rendered; CSS mode artwork is illustrative. T2 owns the overlay editor layout; 0014 font-picker work remains out of scope.

## Open questions / follow-ups

None blocking. Lead should arrange independent review of the exact PR head. No merge, watch or child work was performed.
