# Handoff: 0014 — Preview picker for styled choices (lead → codex)

- **Date:** 2026-12-02
- **Type:** dispatch
- **Ledger:** 0014 · **Spec:** docs/specs/0014-preview-picker.md · **Plan:** docs/plans/0014-preview-picker.md (T1)
- **Branch:** orch/0014-preview-picker · **Worktree:** created by T3
- **PR:** —
- **Base commit:** 50c0c7f52ab8ccf4f435629df8e8f11030132659 (plus this docs commit)
- **Port (if running a server):** 5340
- **Status:** closed

## Goal
Replace the native `<select>` for palette, font, font asset, media asset and position/corner fields with one reusable popup picker. It shows a visual preview of every option (swatches, real type samples, thumbnails, position diagrams) and commits through the existing save path. Everything else stays as it is.

## Context you need
- Spec (source of truth for behaviour and ACs): `docs/specs/0014-preview-picker.md`
- Where choices come from: `choices()` and `choiceLabel()` at `web/index.html:1445-1519`; the select is built in `inputField()` at `web/index.html:1765-1784`. Use the same `save(...)` call.
- Existing palette swatches: `web/index.html:2152-2164` (CSS `.palette-preview` near line 191). Asset thumbnails and the missing-thumbnail fallback: `web/index.html:1018-1027`, `2400-2425`.
- Reconciliation and focus protection, which the popup must survive: `web/index.html:1337`, `2096`.
- Server routes: `visualz/server/__init__.py:472-498`. Bundled fonts: `visualz/fonts/<family>/*.ttf`, family names listed in `choices()`.

## Scope
- **In:** picker component and its CSS; using it for the fields listed in the spec; a read-only bundled-font route; browser and server tests.
- **Out:** mode and animation previews, schema/state/renderer changes, new dependencies, external requests.
- **Files you own:** `web/index.html`; the font route and handler in `visualz/server/__init__.py`; new test files `tests/web/test_preview_picker.py` and `tests/server/test_font_route.py` (or extend existing web tests only for regressions your change causes); your 0014 handoffs.
- **Do not touch:** schema, state, renderer, recorder, deploy files, other items' docs. 0024-T1 is changing state and schema in parallel.

## Acceptance criteria
- [ ] Spec AC1–AC8.
- [ ] Existing web tests still pass. If one has to change because a select became a picker, change it minimally and say so in the return handoff.

## Verify with
```bash
.venv/bin/ruff check . && .venv/bin/pytest
```
Attach 360 px and 1280 px screenshots of the palette, font and asset pickers to the PR.

## Known gotchas / decisions already made
- Don't load fonts from Google or any CDN. The Pi often has no internet at gigs.
- Load fonts lazily with `FontFace`, not as 17 `@font-face` downloads at page load.
- Keep stored values identical to today's, including `null` for "None / automatic" and asset paths.
- Broadcasts have no revisions (comment near `web/index.html:1029`), so read the current value from state when the popup opens and after each render.
- GBrain: `projects/visualz-live-palettes-pr-25`, `projects/visualz-asset-names-pr-27`, `projects/visualz-phone-layout-pr-22`.

## Open questions
None. If the font route needs anything beyond a GET handler (for example new package data), stop and write it in the return handoff.

---
## Receiver ack
I will implement one reusable preview picker for the specified styled fields, preserve the existing save values and reconciliation, add a restricted bundled-font GET route, and verify keyboard, broadcasts, responsive layout and real font loading. I will change only the owned files, run the full suite and deslop, and return a draft PR with screenshots. No open questions.

---
## Return
(in `2026-12-02-0014-preview-picker--codex-to-lead.md`)
