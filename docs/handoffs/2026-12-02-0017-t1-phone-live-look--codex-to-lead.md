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
# Reproduce the 47 layout tests and six screenshots:
VISUALZ_LAYOUT_ARTIFACTS=/tmp/visualz-0017-layout xvfb-run -a .venv/bin/pytest tests/web/test_phone_layout.py -q
```

Initial implementation verification output after orch-deslop:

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


## R1 review fixes

Addressed review `PRR_kwDOVuEbFM8AAAABbmMfGw` on exact head `12f1a045a4e1228f3f19603612a3642fbf403c95` in the same draft PR. Ownership and product scope remain T1.

1. **Scene recall ordering:** clicking a scene directly from a dirty exact Brightness field triggered a blur save, but the cue POST bypassed the save queue. Look recalls now append to `saveTail` synchronously. Earlier saves finish before the cue; later authored edits append after it. The cue uses the existing connection guard and refresh invalidation so protected state converges after recall. Other stage actions and the editor save guards are unchanged.
2. **Short-phone keyboard access:** document bottom padding did not keep intermediate focused controls above the fixed transport. Root scroll padding now reserves the measured navigation/More and footer heights plus 12 px. ResizeObserver tracks layout changes, including More visibility and Blackout/Restore height. Native focus scrolling remains in control.
3. **Selected-mode focus:** the pressed-mode outline had higher specificity than the generic focus rule. A mode-specific `:focus-visible` rule adds a separate white 3 px ring at 4 px offset; the selected mode keeps its lime treatment after focus moves away.

### R1 evidence and verification

- Before fixes, regressions reproduced all three findings. Log: `/tmp/visualz-0017-r1-reproduce.log`.
- Scene tests click directly from dirty Brightness into recall at 360, 412 and 1280 px, with both ordinary requests and 700 ms delays on state reads. They assert the cue wins, then hold another cue while a later edit is authored and verify request order PATCH → POST → PATCH and final committed value 1.23.
- Fresh 360×568 and 412×640 tests retain default expanded More, Tab through every overlay tile and Auto-cycle, and use `elementFromPoint` at each focused target's center to verify it is uncovered.
- Focus tests Tab onto the already selected Plasma tile and compare computed outlines before and after leaving it, retaining its selected state.
- All 20 layout cases passed before full verification. Full suite before cleanup: 447 passed, one existing pygame warning, in 155.10 s.
- Orch-deslop removed a redundant forwarding test route and unused request trace fields; production cleanup only aligned formatting. Complete post-cleanup verification:

```text
.venv/bin/ruff check .: All checks passed!
xvfb-run -a .venv/bin/pytest -q: 447 passed, 1 warning in 156.45s (0:02:36)
git diff --check: clean
```

Post-cleanup log: `/tmp/visualz-0017-r1-verified.log`. The sole warning is the existing pygame/pkg_resources deprecation. Refreshed Live/Look screenshots are in `/tmp/visualz-0017-r1-layout/`.

No Pi access, deployment, merge, watch or child work. Independent exact-head re-review is next. Short-phone and queue tests provide an auditable reproduction; screenshot generation remains available through `VISUALZ_LAYOUT_ARTIFACTS`.

## R2 review fixes and entry-point audit

Addressed [review 6147151442](https://github.com/pepperhorn/visualz/pull/22#pullrequestreview-6147151442) on `bd44a3e29f05111a243561a81b280c0bfbc41a04`. Scope and ownership remain T1.

R1 ordered Look fields and recalls, but direct shortcuts and captures still bypassed that ordering. The shared `orderedAction` helper now appends related work synchronously to the existing save tail. Capture reads committed state inside the queue, rather than copying optimistic local state before earlier work finishes.

| Entry point audited | Result |
|---|---|
| Schema fields, including Look, mode parameters, source selection and saved scene/picture-set edits | Already use the existing ordered `edit` path; unit guards, draft protection and failure handling remain intact. |
| Live mode, Assets “Use as kaleido source”, picture-set “Use in gallery” | Settings patches touching `mode`, `modes`, `look`, `picture_set` or `source_asset` now use the shared ordering path. |
| Look scene buttons and Scenes “Take live” | Both use ordered `recallScene`; connection guard and authoritative refresh invalidation remain. |
| Scene and picture-set deletion | Ordered after earlier work. Picture-set deletion clears current and saved `picture_set` references on the server, so it belongs with these writes. Scene deletion must not remove a cue before an earlier recall executes. |
| Save current scene in Look and Scenes | Both call the same create function. Inside the queue it fetches `/api/state`, copies all five scene-owned fields, and commits the new scene before later queued edits. |
| System backup ZIP | Queues native download initiation after earlier actions, with waiting feedback. The transfer itself does not hold the queue. It still uses the iframe download and can use HTTP if the websocket is disconnected. |
| Overlay export | Exports the stored overlay template and its assets; it does not capture scene-owned settings. Existing native link remains unchanged. |
| Blackout, overlay Previous/Next/Clear and toggles, gallery Previous/Next, camera capture/delete, refresh/reload/restart commands | Keep their existing independent transport paths. Blackout patches do not touch scene-owned fields and bypass the ordering queue. Camera snapshots capture images, not a copy of the scene settings. |
| Uploads, asset deletion and non-scene template creation | Existing paths retained. Asset deletion rejects referenced assets; it does not silently rewrite scene-owned settings. |

### R2 regression evidence

- Pre-fix probes reproduced a later Prism selection being overwritten by the older Plasma cue, and a stored scene copy containing Off instead of Pixel. Logs: `/tmp/visualz-0017-r2-reproduce.log` and `/tmp/visualz-0017-r2-capture-reproduce.log`.
- Cross-page tests hold state reads after dirty Brightness, queue a scene, then choose Live Prism, Scenes Take live, an asset source, or a gallery set. They await both operations and inspect committed settings and references. Blackout commits while the read is still held.
- Capture tests hold recall, then use Save current scene from Look or Scenes, or System backup. They inspect the actual stored scene or ZIP payload for all five scene-owned fields. Backup capture also checks Blackout before releasing the cue.
- Resource deletion tests hold state reads before recall and verify cue POST 200 precedes DELETE 200; picture-set references are cleared in settings and the stored scene.
- R1's dirty-input ordering, later edit, short-phone hit-testing and focus-ring regressions remain present. New R2 probes passed all 27 cases before final full verification.

Full pre-cleanup run passed 468 tests in 205.70 s with the existing pygame warning; the six deletion cases passed separately in 9.37 s. Orch-deslop removed repeated local asyncio imports and an unnecessary async callback, then aligned formatting. Post-cleanup full verification:

```text
.venv/bin/ruff check .: All checks passed!
xvfb-run -a .venv/bin/pytest -q: 474 passed, 1 warning in 213.49s (0:03:33)
git diff --check: clean
```

The warning is the existing pygame/pkg_resources deprecation. Log: `/tmp/visualz-0017-r2-verified.log`. Refreshed screenshots: `/tmp/visualz-0017-r2-layout/`. All 47 layout cases, including all R1 regressions and 27 R2 probes, are included in this full run. Independent exact-head re-review remains the next step. No backend, API, schema, editor overhaul, Pi, deployment, merge, watch or child work.
